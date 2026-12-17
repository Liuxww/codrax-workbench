"""Owner lookup and shared Sleep analysis through the production TXT/SYS ABI."""
import hashlib
import re

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from perfsage.vnext.frame_card_records import prepare
from perfsage.vnext.result_store import ResultReader, write_result
from test_native_parallel_1_sources_scopes import _config, _source
from test_sys_native_facts import capture


def execute_case(tmp_path,format,window,mode,*,platform='guest',priority=130):
    names={100:'com.example.app',200:'holder',300:'upstream',902:'unrelated'}
    cpus={100:0,200:1,300:2,902:3};events=[]
    divergent=mode in ('namespace','collision','ambiguous','cache')
    ns=900 if divergent else 100
    def emit(ms,tid,body):events.append((ms,len(events),tid,body))
    def call(a,b,tid,name,pid=ns):
        emit(a,tid,f'print: B|{pid}|{name}');emit(b,tid,'print: E')
    def switch(ms,tid,state,nxt=0):
        emit(ms,tid,f'sched_switch: prev_comm={names.get(tid,"idle")} prev_pid={tid} prev_prio=130 prev_state={state} ==> next_comm={names.get(nxt,"idle")} next_pid={nxt} next_prio=130')
    for tid in names:
        emit(-400,tid,f'sched_switch: prev_comm=idle prev_pid=0 prev_prio=130 prev_state=R ==> next_comm={names[tid]} next_pid={tid} next_prio=130')
        call(-399,-398,tid,'identity',100 if tid==902 else ns)
        switch(210,tid,'S')
    if divergent:
        # Source identity evidence is outside the 200ms analysis window.
        call(-300,-299,200,'tid:902')
        if mode=='ambiguous':call(-298,-297,300,'tid:902')
    for tid in names:
        switch(-250,tid,'S')
        emit(-20,tid,f'sched_switch: prev_comm=idle prev_pid=0 prev_prio=130 prev_state=R ==> next_comm={names[tid]} next_pid={tid} next_prio=130')
    call(-1,0,100,'Choreographer#doFrame 41')
    call(0,200,100,'Choreographer#doFrame 42')
    raw_owner=902 if divergent else 0 if mode in ('ownerless','idle','missing_wake','new_occupant') else 9999 if mode=='fallback' else 200
    marker=f'Lock contention on Test lock (owner tid: {raw_owner})'
    if mode=='secondary':
        marker='monitor contention with owner holder (200) at void app.AssetManager.list()(AssetManager.java:1303) waiters=0 blocking from void app.AssetManager.getResourceValue()(AssetManager.java:806)'
    call(10,75,100,marker)
    if mode=='nested':call(10.1,74,100,'Lock contention on Twin lock (owner tid: 200)')
    if mode=='secondary':call(80,180,100,'layout')
    call(10,70,200,'holderWork');call(10,70,300,'upstreamWork')
    switch(10.25,100,'S')
    if mode!='missing_wake':emit(70,0 if mode=='idle' else 200,('sched_wakeup_new' if mode=='new_occupant' else 'sched_wakeup')+': comm=com.example.app pid=100 prio=120 success=1 target_cpu=0')
    emit(70.25,100,'sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120')
    if mode in ('sleep','runnable'):
        switch(20,200,'S' if mode=='sleep' else 'R')
        if mode=='sleep':emit(65,300,'sched_wakeup: comm=holder pid=200 prio=130 success=1 target_cpu=1')
        emit(65,200,'sched_switch: prev_comm=idle prev_pid=0 prev_prio=130 prev_state=R ==> next_comm=holder next_pid=200 next_prio=130')
    # Use frame 41's end for this main-thread-only fixture. A positive
    # jank_event_sync would require a corresponding RenderThread drawFrame.
    events=sorted((ms,i,tid,body.replace('prio=130',f'prio={priority}')) for ms,i,tid,body in events)
    if format=='text_ftrace':
        path=tmp_path/'lock.ftrace'
        path.write_text(''.join(f'{names.get(tid,"idle")}-{tid} (100) [{cpus.get(tid,0):03}] .... {2+ms/1000:.9f}: {body}\n' for ms,_,tid,body in events),encoding='utf8')
    else:
        rows=[];processors=[]
        for ms,_,tid,body in events:
            kind,body=body.split(': ',1)
            fields={'buf':body} if kind=='print' else {key:int(value) if value.lstrip('-').isdigit() else value for key,value in re.findall(r'(\w+)=([^\s]+)',body)}
            rows.append((round(1_000_000_000+ms*1_000_000),kind,tid,fields));processors.append(cpus.get(tid,0))
        path=capture(tmp_path/'lock.sys',rows,names=names,processes={tid:100 for tid in names},cpus=processors)
    source=_source('owner',path,format=format,platform='all',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config=_config();config['frame_platform']=platform
    if mode=='budget':config['budgets']['max_investigation_nodes']=0
    manifest=dict(run_id='owner',config=config,sources=[source],metrics=[],local_scopes=[],comparison_context={})
    request=_request(manifest,'owner','owner',native_unit.implementation_identity(),output_profile='report')
    request.update(final_frame_results=True,frame_cards_only=True,input_assets=[dict(source,cache_directory=str(tmp_path/'facts'))])
    if window is not None:request['frame_fact_window_ms']=window
    result=native_unit.execute(request)
    if mode=='cache':
        again=native_unit.execute(request)
        # Runtime query timing is diagnostic, not a cached analysis fact.
        compared=[]
        for index,out in enumerate((result,again)):
            saved=tmp_path/f'cache-result-{index}.json'
            write_result(saved,out)
            compared.append(ResultReader(saved).read()['analysis']['findings'])
        def remove_query_timing(value):
            if isinstance(value,dict):
                ((value.get('resource_context') or {}).get('resource_measurements') or {}).get('runnable_contention',{}).pop('elapsed_ns',None)
                for child in value.values():remove_query_timing(child)
            elif isinstance(value,list):
                for child in value:remove_query_timing(child)
        for findings in compared:remove_query_timing(findings)
        assert compared[0]==compared[1]
    frame=next(f for f in result['analysis']['findings'] if f['scope'].get('do_frame_vsync_id')==42)
    return frame,result,manifest


@pytest.mark.parametrize('platform',['guest','aosp'])
@pytest.mark.parametrize('priority',[0,37])
def test_dependency_priority_label(tmp_path,platform,priority):
    frame,_,_=execute_case(tmp_path,'text_ftrace',None,'runnable',platform=platform,priority=priority)
    lock=next(c for c in frame['native_frame_explanations'] if c.get('lock_group'))
    root=lock['blocking_chain'][0]['root_cause']
    assert root['priority_detail']['selected_priority']==priority
    assert f'优先级 {priority}，Runnable' in lock['evidence']


@pytest.mark.parametrize('format',['text_ftrace','openharmony_sys'])
@pytest.mark.parametrize('window',[None,200])
@pytest.mark.parametrize('mode',['direct','namespace','collision','ambiguous','fallback','ownerless','idle','missing_wake','sleep','runnable','budget','new_occupant','cache'])
def test_lock_owner_uses_shared_deep_analysis(tmp_path,format,window,mode):
    frame,result,manifest=execute_case(tmp_path,format,window,mode)
    if mode=='missing_wake':
        assert all('owner_analysis' not in c for c in frame['native_frame_explanations'] if c.get('lock_group'))
        return
    lock=next(c for c in frame['native_frame_explanations'] if c.get('lock_group')==['art_runtime_lock','Test lock'])
    assert lock['impact_duration_ns']==59_750_000
    if mode in ('idle','missing_wake','new_occupant','budget'):
        assert 'owner_analysis' not in lock and not lock['blocking_chain']
        if mode=='budget':assert '尚未执行深入分析' in lock['evidence']
        return
    sources={'direct':'contention_payload','namespace':'ns_span_derivation','collision':'ns_span_derivation',
             'ambiguous':'wakeup_edge','fallback':'wakeup_edge','ownerless':'wakeup_edge',
             'sleep':'contention_payload','runnable':'contention_payload','cache':'ns_span_derivation'}
    assert {o['thread_id'] for o in lock['lock_owners']}=={200}
    assert {o['owner_source'] for o in lock['lock_owners']}=={sources[mode]}
    assert all(o['activity_status']=='observed' for o in lock['lock_owners'])
    assert 'owner_analysis' not in lock
    assert all('states_ns' not in o and 'analysis' not in o for o in lock['lock_owners'])
    deep=lock['blocking_chain'][0]['result']
    assert deep['states_ns']['running']+deep['states_ns']['runnable']+deep['states_ns']['sleep']==59_750_000
    root=deep['primary_conclusion']
    assert root['status']=='supported'
    if mode=='sleep':
        assert deep['sleep_investigation']['top_blocker']['thread_id']==300
        assert root['mechanism']=='sleep_dependency'
    elif mode=='runnable':assert root['mechanism'] in ('cpu_scheduling_delay','priority_insufficiency','priority_inversion')
    else:assert root['mechanism']=='function_load' and root['function']=='holderWork'
    page=next(f for f in prepare(result,manifest)['analysis']['findings'] if f['frame_card']['target']['vsync_id']==42)
    chart=page['frame_card']['trace_evidence']['target']
    assert any(t['thread_id']==200 and t['kind']=='slice' for t in chart['tracks'])
    if mode=='sleep':
        for kind in ('state','slice'):
            assert any(t['thread_id']==300 and t['kind']==kind for t in chart['tracks'])
        assert 300 in chart['preview_selection']['causal_thread_ids']
        assert any(e['kind']=='wakeup' and e['source_thread']=='300' and e['target_thread']=='200'
                   for e in chart['relations'])
        assert len({(t['thread_id'],t['kind']) for t in chart['tracks']})==len(chart['tracks'])
    if sources[mode]=='wakeup_edge':
        assert any(e['kind']=='wakeup' and e['source_thread']=='200' and e['target_thread']=='100' for e in chart['relations'])
        assert chart.get('evidence_relation_marks')


@pytest.mark.parametrize('source,role',[('wakeup_edge','关联阻塞线程'),('contention_payload','持锁线程')])
def test_owner_display_preserves_identity_evidence(source,role):
    from perfsage.vnext.trace_display_names import resolve_frame_trace_names
    cause=dict(lock_owners=[dict(thread_id=200,thread_name='holder',owner_source=source,
        activity_status='observed',states_ns=dict(running=10_000_000))])
    resolve_frame_trace_names([dict(target=dict(analysis_results=[cause]))],{},[],allow_recovery=False)
    assert cause['evidence'].startswith('；'+role+' holder（TID 200）')


def test_owner_display_does_not_repeat_existing_native_deep_explanation():
    from perfsage.vnext.trace_display_names import resolve_frame_trace_names
    cause=dict(evidence='关联线程 holder：CPU调度延迟',owner_analysis=[dict(thread_id=200)],
               lock_owners=[dict(thread_id=200,thread_name='holder',owner_source='wakeup_edge',
                                activity_status='observed',states_ns=dict(runnable=10_000_000))])
    resolve_frame_trace_names([dict(target=dict(analysis_results=[cause]))],{},[],allow_recovery=False)
    assert cause['evidence']=='关联线程 holder：CPU调度延迟'
