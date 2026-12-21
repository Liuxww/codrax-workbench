"""A final nonblocking frame must not keep a folded Sleep candidate's arrow."""
import hashlib
import re

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from perfsage.vnext.frame_card_records import prepare
from test_native_frame_report_parity import joint_trace
from test_native_parallel_1_sources_scopes import _config, _source
from test_sys_native_facts import capture


@pytest.mark.parametrize('format',['text_ftrace','openharmony_sys'])
@pytest.mark.parametrize('window',[None,200])
@pytest.mark.parametrize('render_function',['layout','shader_compile'])
def test_final_root_identity_owns_wakeup_without_hiding_render_tracks(tmp_path,format,window,render_function):
    path=joint_trace(tmp_path/'final.ftrace',post_wait=False)
    text=path.read_text(encoding='utf8').replace('measureWork','layout').replace('shader_compile',render_function)
    if render_function=='layout':
        text=text.replace('1.100000000: print: E','1.300000000: print: E').replace('1.110000000: sched_switch','1.310000000: sched_switch')
    lines=text.splitlines(keepends=True)+[
        'com.example.app-100 (100) [000] .... 0.998000000: print: B|100|Choreographer#doFrame 41\n',
        'com.example.app-100 (100) [000] .... 0.999000000: print: E\n']
    if render_function=='layout':lines += [
        'com.example.app-100 (100) [000] .... 1.100000000: print: B|100|layout\n',
        'com.example.app-100 (100) [000] .... 1.290000000: print: E\n']
    lines.sort(key=lambda line:float(line.split('.... ')[1].split(':')[0]))
    if format=='text_ftrace':path.write_text(''.join(lines),encoding='utf8')
    else:
        events=[]
        for line in lines:
            tid,stamp,kind,body=re.search(r'-(\d+) \(\d+\).*? ([\d.]+): (\w+): (.*)',line).groups()
            fields={'buf':body} if kind=='print' else {k:int(v) if v.lstrip('-').isdigit() else v for k,v in re.findall(r'(\w+)=([^\s]+)',body)}
            events.append((round(float(stamp)*1e9),kind,int(tid),fields))
        path=capture(tmp_path/'final.sys',events,names={100:'com.example.app',101:'RenderThread'},processes={100:100,101:100})
    source=_source('final',path,format=format,platform='all',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config=_config();config['frame_platform']='guest';config['thresholds']['sleep_wakeup_min_duration_us']=250
    manifest=dict(run_id='final',config=config,sources=[source],metrics=[],local_scopes=[],comparison_context={})
    request=_request(manifest,'final','final',native_unit.implementation_identity(),output_profile='report')
    request.update(final_frame_results=True,frame_cards_only=True,input_assets=[dict(source,cache_directory=str(tmp_path/'facts'))])
    if window is not None:request['frame_fact_window_ms']=window
    outcome=native_unit.execute(request)
    raw=next(f for f in outcome['analysis']['findings'] if f['scope'].get('do_frame_vsync_id')==42)
    # Same-frame renderer work is a direct frame root, not a blocking root.
    assert not any(h['mechanism']=='sleep_dependency' and h['status']=='supported' for h in raw['hypotheses'])
    assert not raw['frame_trace_window']['relations']
    f=next(f for f in prepare(outcome,manifest)['analysis']['findings'] if f['frame_card']['target']['vsync_id']==42)
    card=f['frame_card'];chart=card['trace_evidence']['target'];roots=card['target']['analysis_results']
    assert {t['thread_id'] for t in chart['tracks']}=={100,101}
    assert any(t['thread_id']==101 and t['kind']=='slice' for t in chart['tracks'])
    if render_function=='layout':
        assert [c['root_cause'] for c in roots]==['布局高负载']
        assert roots[0]['thread_id']==100
        assert not chart['relations'] and not chart['preview_selection']['relation_ids']
    else:
        assert any(c['thread_id']==101 and c['root_cause_id'] in ('function_load','shader_compile') for c in roots)
        assert not any('被RenderThread阻塞' in c['root_cause'] for c in roots)
        assert not chart['relations'] and not chart['preview_selection']['relation_ids']
