"""Tiny lock waits use the same configured minimum as wakeup investigation."""
import hashlib
import re

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source
from test_sys_native_facts import capture


def run_lock_case(tmp_path,format,window,wait_us,minimum_us,count=1,large=False,long_wall=False,defer=False):
    names={100:'com.example.app',200:'smallOwner',201:'largeOwner'};cpus={100:0,200:1,201:2};events=[]
    def emit(ms,tid,body):events.append((round(ms*1_000_000),len(events),tid,body))
    def call(a,b,tid,name):emit(a,tid,'print: B|100|'+name);emit(b,tid,'print: E')
    for tid in names:
        emit(-20,tid,f'sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm={names[tid]} next_pid={tid} next_prio=120')
        call(-19,-18,tid,'identity')
        emit(210,tid,f'sched_switch: prev_comm={names[tid]} prev_pid={tid} prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120')
    call(-1,0,100,'Choreographer#doFrame 41');call(0,200,100,'Choreographer#doFrame 42')
    call(0,200,200,'smallWork');call(0,200,201,'largeWork')
    def wait(a,us,label,owner,wall=False):
        start=a+.01;end=start+us/1000
        call(a,a+5 if wall else end+.01,100,f'Lock contention on {label} lock (owner tid: {owner})')
        emit(start,100,'sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120')
        emit(end,owner,'sched_wakeup: comm=com.example.app pid=100 prio=120 success=1 target_cpu=0')
        emit(end+.005,100,'sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120')
    for i in range(count):wait(10+i*.2,wait_us,'A',200,long_wall)
    if large:wait(110,20_000,'B',201)
    # This main-thread fixture has no RenderThread. Use the previous doFrame end.
    events.sort()
    if format=='text_ftrace':
        path=tmp_path/'locks.ftrace'
        path.write_text(''.join(f'{names[tid]}-{tid} (100) [{cpus[tid]:03}] .... {1+ns/1e9:.9f}: {body}\n' for ns,_,tid,body in events),encoding='utf8')
    else:
        rows=[];cpu=[]
        for ns,_,tid,body in events:
            kind,body=body.split(': ',1)
            fields={'buf':body} if kind=='print' else {k:int(v) if v.lstrip('-').isdigit() else v for k,v in re.findall(r'(\w+)=([^\s]+)',body)}
            rows.append((1_000_000_000+ns,kind,tid,fields));cpu.append(cpus[tid])
        path=capture(tmp_path/'locks.sys',rows,names=names,processes={tid:100 for tid in names},cpus=cpu)
    source=_source('minimum',path,format=format,platform='all',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config=_config();config['frame_platform']='guest'
    config['analysis_policy']['sleep_wakeup_min_duration_us']=minimum_us
    config['thresholds']['sleep_wakeup_min_duration_us']=minimum_us
    manifest=dict(run_id='minimum',config=config,sources=[source],metrics=[],local_scopes=[],comparison_context={})
    request=_request(manifest,'minimum','minimum',native_unit.implementation_identity(),output_profile='report')
    request.update(final_frame_results=True,frame_cards_only=True,defer_frame_explanations=defer,input_assets=[dict(source,cache_directory=str(tmp_path/'facts'))])
    if window is not None:request['frame_fact_window_ms']=window
    result=native_unit.execute(request)
    return next(f for f in result['analysis']['findings'] if f['scope'].get('do_frame_vsync_id')==42)


@pytest.mark.parametrize('format',['text_ftrace','openharmony_sys'])
@pytest.mark.parametrize('window',[None,200])
@pytest.mark.parametrize('wait_us,minimum_us,eligible',[(249,250,False),(250,250,True),(251,250,True),(1999,2000,False),(2000,2000,True),(1,0,True)])
def test_lock_minimum_matches_wakeup_policy(tmp_path,format,window,wait_us,minimum_us,eligible):
    frame=run_lock_case(tmp_path,format,window,wait_us,minimum_us,defer=True)
    scene=frame['native_frame_work_facts']['scenario_evidence']
    assert scene['lock_analysis_min_duration_ns']==minimum_us*1000
    observations=[o for o in scene['lock_owner_observations'] if o['lock_group']==['art_runtime_lock','A lock']]
    assert bool(observations)==eligible
    if not eligible:
        assert not any(r.get('family')=='lock' for r in scene['records'])
        assert not scene.get('lock_dependency_results')
    java=frame['evidence'].get('java_lock')
    assert bool(java)==eligible
    if eligible:assert java['impact_duration_ns']==wait_us*1000


@pytest.mark.parametrize('format',['text_ftrace','openharmony_sys'])
@pytest.mark.parametrize('long_wall',[False,True])
def test_tiny_lock_uses_blocked_time_and_does_not_accumulate(tmp_path,format,long_wall):
    frame=run_lock_case(tmp_path,format,200,50,250,count=1 if long_wall else 250,large=True,long_wall=long_wall)
    causes=frame['native_frame_explanations']+frame.get('native_frame_explanation_evidence',[])
    assert not any(c.get('lock_group')==['art_runtime_lock','A lock'] and c.get('impact_duration_ns') is not None for c in causes)
    b=next(c for c in frame['native_frame_explanations'] if c.get('lock_group')==['art_runtime_lock','B lock'])
    assert b['impact_duration_ns']==20_000_000
