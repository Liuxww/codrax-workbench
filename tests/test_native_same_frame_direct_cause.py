"""A matched renderer publishes its work once at the whole-frame boundary."""
import hashlib
import re

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from perfsage.vnext.frame_card_records import prepare
from test_native_frame_report_parity import joint_trace
from test_native_parallel_1_sources_scopes import _config,_source
from test_sys_native_facts import capture


@pytest.mark.parametrize('format',['text_ftrace','openharmony_sys'])
@pytest.mark.parametrize('window',[None,200])
@pytest.mark.parametrize('matched',[True,False])
def test_internal_renderer_function_is_direct_but_other_frame_wait_remains(tmp_path,format,window,matched):
    path=joint_trace(tmp_path/'frame.ftrace',post_wait=False)
    text=path.read_text(encoding='utf8')
    if not matched:text=text.replace('DrawFrame 42','DrawFrame 43')
    lines=text.splitlines(keepends=True)+[
        'com.example.app-100 (100) [000] .... 0.998000000: print: B|100|Choreographer#doFrame 41\n',
        'com.example.app-100 (100) [000] .... 0.999000000: print: E\n']
    lines.sort(key=lambda line:float(line.split('.... ')[1].split(':')[0]))
    text=''.join(lines)
    if format=='text_ftrace':path.write_text(text,encoding='utf8')
    else:
        rows=[];cpus=[]
        for line in text.splitlines():
            tid,cpu,stamp,kind,body=re.search(r'-(\d+) \(\d+\) \[(\d+)\].*? ([\d.]+): (\w+): (.*)',line).groups()
            fields={'buf':body} if kind=='print' else {k:int(v) if v.lstrip('-').isdigit() else v
                for k,v in re.findall(r'(\w+)=([^\s]+)',body)}
            rows.append((round(float(stamp)*1e9),kind,int(tid),fields));cpus.append(int(cpu))
        path=capture(tmp_path/'frame.sys',rows,names={100:'com.example.app',101:'RenderThread'},
            processes={100:100,101:100},cpus=cpus)
    config=_config();config['frame_platform']='guest'
    source=_source('frame',path,format=format,platform='all',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    manifest=dict(run_id='frame',config=config,sources=[source],metrics=[],local_scopes=[],comparison_context={})
    request=_request(manifest,'frame','frame',native_unit.implementation_identity(),output_profile='report')
    request.update(final_frame_results=True,frame_cards_only=True,input_assets=[dict(source,cache_directory=str(tmp_path/'facts'))])
    if window is not None:request['frame_fact_window_ms']=window
    result=native_unit.execute(request)
    frame=next(f for f in result['analysis']['findings'] if f['scope'].get('do_frame_vsync_id')==42)
    wrapped=[h for h in frame['hypotheses'] if h.get('mechanism')=='sleep_dependency' and
        (h.get('sleep_detail') or {}).get('blocker_thread_id')==101]
    if not matched:
        assert wrapped  # A renderer from another frame is still an external dependency.
        return
    assert not wrapped
    direct=next(h for h in frame['hypotheses'] if h['mechanism']=='function_load' and h['thread_id']==101)
    assert direct['impact_duration_ns']==direct['function_detail']['exclusive_running_ns']
    audit=frame['frame_analysis']['candidate_audit']
    assert any(h.get('impact_admission')=='internal_frame_dependency' and h['sleep_detail']['blocker_thread_id']==101 for h in audit)
    card=next(f['frame_card'] for f in prepare(result,manifest)['analysis']['findings'] if f['frame_card']['target']['vsync_id']==42)
    roots=card['target']['analysis_results']
    assert any(c['thread_id']==101 and c['root_cause_id'] in ('function_load','shader_compile') for c in roots)
    assert len([c for c in roots if c.get('thread_id')==101])==1
    assert not any('被RenderThread阻塞' in c['root_cause'] for c in roots)
