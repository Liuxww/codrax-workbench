"""One measured Running fallback across real Sleep and lock decoder paths."""
import hashlib
import re

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from perfsage.vnext.frame_card_records import prepare
from test_native_parallel_1_sources_scopes import _config,_source
from test_sys_native_facts import capture


@pytest.mark.parametrize('format',['text_ftrace','openharmony_sys'])
@pytest.mark.parametrize('window',[None,200])
@pytest.mark.parametrize('family',['sleep','lock'])
@pytest.mark.parametrize('mode',['dense','empty','gap','specific','supply','excluded'])
def test_measured_running_survives_small_functions_and_missing_scheduler_parts(tmp_path,format,window,family,mode):
    events=[];names={100:'com.example.app',200:'holder'};cpus={100:0,200:1}
    def event(ms,tid,body):events.append((ms,len(events),tid,body))
    def span(a,b,tid,name):
        event(a,tid,f'print: B|100|{name}');event(b,tid,'print: E')
    for tid in names:
        span(-19,-18,tid,'identity')
        if tid!=200 or mode!='gap':event(-20,tid,f'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid={tid} next_prio=120')
        event(210,tid,f'sched_switch: prev_pid={tid} prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')
    span(-1,0,100,'Choreographer#doFrame 41');span(0,200,100,'Choreographer#doFrame 42')
    span(10,110,100,'Lock contention on Shared lock (owner tid: 200)' if family=='lock' else 'waitForWorker')
    event(10,100,'sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')
    event(100,200,'sched_wakeup: comm=com.example.app pid=100 prio=120 success=1 target_cpu=0')
    event(102,100,'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120')
    if mode=='gap':event(50,200,'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=200 next_prio=120')
    if mode=='specific':span(11,99,200,'knownCompute')
    elif mode!='empty':
        for i in range(32):span(11+i*2.75,13.75+i*2.75,200,'piece'+chr(65+i//26)+chr(65+i%26))
    if mode=='supply':
        event(-100,200,'cpu_frequency: state=3000000 cpu_id=1')
        event(-50,200,'cpu_frequency: state=1000000 cpu_id=1')
        event(220,200,'cpu_frequency: state=3000000 cpu_id=1')
    events.sort()
    if format=='text_ftrace':
        path=tmp_path/'blocked.ftrace'
        path.write_text(''.join(f'{names[tid]}-{tid} (100) [{cpus[tid]:03}] .... {2+ms/1000:.9f}: {body}\n' for ms,_,tid,body in events),encoding='utf8')
    else:
        rows=[];processors=[]
        for ms,_,tid,body in events:
            kind,body=body.split(': ',1)
            fields={'buf':body} if kind=='print' else {k:int(v) if v.lstrip('-').isdigit() else v for k,v in re.findall(r'(\w+)=([^\s]+)',body)}
            rows.append((round(1_000_000_000+ms*1_000_000),kind,tid,fields));processors.append(cpus[tid])
        path=capture(tmp_path/'blocked.sys',rows,names=names,processes={100:100,200:100},cpus=processors)
    source=_source('blocked',path,format=format,platform='all',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config=_config();config['frame_platform']='guest'
    if mode=='excluded':config['constraints']['exclude_mechanisms']=['thread_high_load']
    manifest=dict(run_id='blocked',config=config,sources=[source],metrics=[],local_scopes=[],comparison_context={})
    request=_request(manifest,'blocked','blocked',native_unit.implementation_identity(),output_profile='report')
    request.update(final_frame_results=True,frame_cards_only=True,input_assets=[dict(source,cache_directory=str(tmp_path/'facts'))])
    if window is not None:request['frame_fact_window_ms']=window
    result=native_unit.execute(request)
    finding=next(f for f in result['analysis']['findings'] if f['scope'].get('do_frame_vsync_id')==42)
    if family=='lock':
        lock=next(c for c in finding['native_frame_explanations'] if c.get('lock_group'))
        worker=next(c['result'] for c in lock['blocking_chain'] if c['thread_id']==200)
    else:
        investigation=finding.get('sleep_investigation') or finding['result']['sleep_investigation']
        worker=investigation['top_blocker']['result']
    root=worker['primary_conclusion']
    if mode=='excluded':assert root['mechanism']!='thread_high_load';return
    if mode in ('specific','supply'):
        assert root['mechanism']==('function_load' if mode=='specific' else 'cpu_supply')
        return
    if family=='sleep':
        root=next(h['sleep_detail']['root_cause'] for h in finding['hypotheses']
            if (h.get('sleep_detail') or {}).get('blocker_thread_id')==200 and h['sleep_detail']['root_cause'].get('mechanism')=='thread_high_load')
    assert root['mechanism']=='thread_high_load' and root['status']=='supported'
    assert root.get('evidence_kind')=='observed_thread_running_without_specific_cause',root
    assert root['impact_duration_ns']==(50_000_000 if mode=='gap' else 90_000_000)
    assert root['function'] is None and root['function_detail'] is None
    if mode=='gap':assert root['unknown_ns']>0
    card=next(f['frame_card'] for f in prepare(result,manifest)['analysis']['findings'] if f['frame_card']['target']['vsync_id']==42)
    assert any('线程高负载' in c['root_cause'] for c in card['target']['analysis_results'])

