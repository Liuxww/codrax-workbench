"""Saved parent priorities reach final cards through TXT and SYS production ABI."""
import hashlib
import re

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from perfsage.vnext.frame_card_records import prepare
from test_native_priority_semantics import _trace
from test_native_parallel_1_sources_scopes import _config,_source
from test_sys_native_facts import capture


@pytest.mark.parametrize('format',['text_ftrace','openharmony_sys'])
@pytest.mark.parametrize('window',[None,200])
@pytest.mark.parametrize('platform,waiting,worker',[('guest',53,10),('aosp',10,120)])
def test_final_card_keeps_both_saved_parent_priorities(tmp_path,format,window,platform,waiting,worker):
    path=_trace(tmp_path/'priority.ftrace',waiting=waiting,worker=worker)
    text=('com.example.guest10-10 (10) [000] .... 0.997000000: print: B|10|Choreographer#doFrame 9\n'
          'com.example.guest10-10 (10) [000] .... 0.998000000: print: E\n'+path.read_text(encoding='utf8'))
    if format=='text_ftrace':path.write_text(text,encoding='utf8')
    else:
        events=[];cpus=[]
        for line in text.splitlines():
            tid,cpu,stamp,kind,body=re.search(r'-(\d+) \(\s*\d+\) \[(\d+)\].*? ([\d.]+): (\w+): (.*)',line).groups()
            fields={'buf':body} if kind=='print' else {k:int(v) if v.lstrip('-').isdigit() else v for k,v in re.findall(r'(\w+)=([^\s]+)',body)}
            events.append((round(float(stamp)*1e9),kind,int(tid),fields));cpus.append(int(cpu))
        path=capture(tmp_path/'priority.sys',events,cpus=cpus,
            names={10:'com.example.guest10',20:'CookieMonsterCl',40:'other',90:'busy'},
            processes={10:10,20:20,40:40,90:90})
    source=_source('priority',path,format=format,platform='aosp',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    source['priority_semantics']=('linux_sched_lower_number_is_higher' if platform=='aosp' else 'higher_number_is_higher')
    config=_config();config['frame_platform']=platform
    manifest=dict(run_id='priority',config=config,sources=[source],metrics=[],local_scopes=[],comparison_context={})
    request=_request(manifest,'priority','priority',native_unit.implementation_identity(),output_profile='report')
    request.update(final_frame_results=True,frame_cards_only=True,input_assets=[dict(source,cache_directory=str(tmp_path/'facts'))])
    if window is not None:request['frame_fact_window_ms']=window
    outcome=native_unit.execute(request)
    finding=next(f for f in outcome['analysis']['findings'] if f['scope'].get('do_frame_vsync_id')==10)
    cause=next(h for h in finding['hypotheses'] if h.get('mechanism')=='sleep_dependency' and h.get('status')=='supported')
    relation=cause['sleep_detail']['root_cause']['priority_relation']
    assert cause['sleep_detail']['root_cause']['mechanism']=='priority_inversion'
    assert (relation['waiting_priority'],relation['blocker_priority'])==(waiting,worker)
    card=next(f['frame_card'] for f in prepare(outcome,manifest)['analysis']['findings'] if f['frame_card']['target']['vsync_id']==10)
    result=next(c for c in card['target']['analysis_results'] if c.get('native_decision_id')==cause['id'])
    assert result['sleep_detail']['root_cause']['priority_relation']==relation
    assert '等待线程优先级 %s'%relation['waiting_priority'] in result['evidence']
    assert '阻塞线程优先级 %s'%relation['blocker_priority'] in result['evidence']
