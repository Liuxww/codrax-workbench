"""Lock group accounting and owner activity through the production decoders."""
import hashlib
import re
import ctypes

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from perfsage.vnext.frame_card_records import prepare
from test_native_parallel_1_sources_scopes import _config, _source
from test_sys_native_facts import capture


def test_ipc_merged_into_existing_mechanism_keeps_waiting_thread_identity():
    from perfsage.analysis.conclusion_merge import merge_conclusions
    primary=dict(root_cause='供给不足',root_cause_id='cpu_supply',status='supported',
        root_cause_scope='frame_thread',thread_id=100,impact_duration_ns=20_000_000)
    dependency=dict(root_cause='app被binder阻塞，供给不足',root_cause_id='cpu_supply',status='supported',
        root_cause_scope='blocking_dependency',thread_id=200,waiting_thread_id=100,
        impact_duration_ns=5_000_000,investigation_detail=dict(id='public-ipc:7',worker_tid=200))
    merged=merge_conclusions([primary,dependency])
    assert len(merged)==1
    assert merged[0]['root_cause']=='供给不足' and merged[0]['impact_duration_ns']==20_000_000
    assert merged[0]['waiting_thread_id']==100 and merged[0]['investigation_detail']['worker_tid']==200


@pytest.mark.parametrize('runnable,known,worker,direction,inversion',[
    (10,1,130,1,1),(10,1,110,2,1),(10,1,110,1,0),
    (10,0,130,1,0),(0,1,130,1,None)])
@pytest.mark.parametrize('family',[0,1,2])
def test_lifecycle_priority_inversion_does_not_require_runnable_dominance(runnable,known,worker,direction,inversion,family):
    from perfsage.interval_ops import native_library
    from perfsage.analysis.decision_kernel import _bound
    ip=ctypes.POINTER(ctypes.c_int64)
    class Scope(ctypes.Structure):
        _fields_=[('abi',ctypes.c_uint64),('start',ctypes.c_int64),('end',ctypes.c_int64),
            ('minimum',ctypes.c_int64),('records',ip),('record_count',ctypes.c_size_t),
            ('links',ip),('link_count',ctypes.c_size_t),('states',ip),('state_count',ctypes.c_size_t),
            ('priorities',ctypes.POINTER(ctypes.c_double))]
    records=(ctypes.c_int64*10)(family,1,1,0,0,0,100,100,1,0)
    links=(ctypes.c_int64*3)(0,0,100)
    states=(ctypes.c_int64*8)(0,0,0,100-runnable,0,1,100-runnable,100)
    priorities=(ctypes.c_double*6)(1,120,known,worker,1,direction)
    scope=Scope(2,0,100,1,records,1,links,1,states,2,priorities)
    library=native_library();handle=ctypes.c_void_p()
    assert _bound(library,'perfsage_analyze_scenarios',(ctypes.POINTER(Scope),ctypes.POINTER(ctypes.c_void_p)))(ctypes.byref(scope),ctypes.byref(handle))==0
    try:
        columns=(ip*4)();sizes=(ctypes.c_size_t*4)()
        assert _bound(library,'perfsage_scenario_columns',(ctypes.c_void_p,ctypes.POINTER(ip),ctypes.POINTER(ctypes.c_size_t)))(handle,columns,sizes)==0
        if family==1:
            assert list(sizes)==[0,0,0,0]  # IPC facts never create conclusions or recursive work.
            return
        scheduling=[list(columns[0][i:i+7]) for i in range(0,sizes[0],7) if columns[0][i+1]==11]
        assert ([r[5] for r in scheduling] if scheduling else None)==([inversion] if inversion is not None else None)
    finally:
        release=_bound(library,'perfsage_scenario_free',(ctypes.c_void_p,));release.restype=None;release(handle)


@pytest.mark.parametrize('format', ['text_ftrace', 'openharmony_sys'])
@pytest.mark.parametrize('window', [None, 200])
@pytest.mark.parametrize('mode', ['owner_wake', 'other_wake', 'repeated', 'repeated_late', 'unknown_owner', 'preframe'])
def test_native_group_impact_and_owner_activity(tmp_path, format, window, mode):
    events = []
    def emit(ms, tid, body):
        events.append((round(1_000_000_000+ms*1_000_000), len(events), tid, body))
    def span(a, b, tid, name):
        emit(a, tid, 'print: B|100|' + name); emit(b, tid, 'print: E')
    for tid in (100,200,201,300):
        emit(-20, tid, f'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid={tid} next_prio=120')
        span(-19,-18,tid,'identity')
        emit(210, tid, f'sched_switch: prev_pid={tid} prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')
    span(-1,0,100,'Choreographer#doFrame 41'); span(0,200,100,'Choreographer#doFrame 42')
    span(0,200,200,'criticalOwnerWork'); span(0,200,201,'secondOwnerWork')
    def wait(a, b, end, name, owner):
        span(a,end,100,f'Lock contention on {name} lock (owner tid: {owner})')
        emit(a+.25,100,'sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')
        emit(b,owner if mode!='other_wake' and owner in (200,201) else 300,'sched_wakeup: comm=app pid=100 prio=120 target_cpu=0')
        emit(b+.25,100,'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120')
    if mode in ('repeated','repeated_late'):
        for i in range(24):
            extra=10 if mode=='repeated_late' and i==23 else 0
            wait(10+3*i,12.25+3*i+extra,13+3*i+extra,'A',200)
    elif mode=='preframe':wait(-15,-13.25,-12,'A',200)
    else:wait(10,50.25,60,'A',9999 if mode=='unknown_owner' else 200)
    wait(110,130.25,140,'B',201)
    # This main-thread fixture has no RenderThread. Use the previous doFrame end.
    events.sort()
    cpus={100:0,200:1,201:2,300:3}; names={100:'com.example.app',200:'ownerA',201:'ownerB',300:'notOwner'}
    if format=='text_ftrace':
        path=tmp_path/'locks.ftrace'
        events=[(stamp,order,tid,body.replace('sched_switch: prev_pid=',f'sched_switch: prev_comm={names[tid]} prev_pid=').replace(' ==> next_pid=',' ==> next_comm=app next_pid=').replace('comm=app pid=100','comm=com.example.app pid=100 success=1')) for stamp,order,tid,body in events]
        path.write_text(''.join(f'{names[tid]}-{tid} (100) [{cpus[tid]:03}] .... {1+stamp/1e9:.9f}: {body}\n'
                                for stamp,_,tid,body in events),encoding='utf8')
    else:
        rows=[];cpu_rows=[]
        for stamp,_,tid,body in events:
            kind,body=body.split(': ',1)
            fields={'buf':body} if kind=='print' else {k:int(v) if v.lstrip('-').isdigit() else v for k,v in re.findall(r'(\w+)=([^\s]+)',body)}
            rows.append((stamp,kind,tid,fields));cpu_rows.append(cpus[tid])
        path=capture(tmp_path/'locks.sys',rows,names=names,processes={tid:100 for tid in names},cpus=cpu_rows)
    source=_source('locks',path,format=format,platform='all',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config=_config();config['frame_platform']='guest'
    manifest=dict(run_id='locks',config=config,sources=[source],metrics=[],local_scopes=[],comparison_context={})
    request=_request(manifest,'locks','locks',native_unit.implementation_identity(),output_profile='report')
    request.update(final_frame_results=True,frame_cards_only=True,input_assets=[dict(source,cache_directory=str(tmp_path/'facts'))])
    if window is not None:request['frame_fact_window_ms']=window
    result=native_unit.execute(request)
    finding=next(f for f in result['analysis']['findings'] if f['scope'].get('do_frame_vsync_id')==42)
    locks={tuple(c['lock_group']):c for c in finding['native_frame_explanations'] if c.get('lock_group')}
    if mode=='preframe':
        assert ('art_runtime_lock','A lock') not in locks
        assert locks['art_runtime_lock','B lock']['impact_duration_ns']==20_000_000
        return
    a=locks['art_runtime_lock','A lock'];b=locks['art_runtime_lock','B lock']
    page=next(f['frame_card'] for f in prepare(result,manifest)['analysis']['findings'] if f['frame_card']['target']['vsync_id']==42)
    public=page['target']['analysis_results']
    from perfsage.analysis.results import _display_hypothesis, _hypothesis_title
    primary=_display_hypothesis(finding)
    # A saved call-to-lock receipt owns the display title. Keep the original
    # decision identity and check the exact lock selected by the receipt.
    expected=_hypothesis_title(primary)
    if primary['mechanism']=='lock_contention':
        decisions=finding['lock_conclusion_projection']['decisions']
        receipt=next(d for d in decisions if d['source_call']==primary['wait_detail']['source_call'])
        target=finding['native_frame_explanations'][receipt['target_indices'][0]]
        expected=target['root_cause_display']['title']
        assert any(row.get('lock_group')==target['lock_group'] and row['root_cause']==expected
                   for row in [public[0],*public[0].get('merged_explanations',[])])
    assert public[0]['root_cause']==expected
    assert public[0]['root_cause_id']==primary['mechanism']
    # Aliases explain the original first cause; they must not replace it or
    # lose the distinct native lock groups and their owner evidence.
    public_evidence=[detail for cause in public
                     for detail in [cause]+cause.get('merged_explanations',[])]
    assert {tuple(c['lock_group']) for c in public_evidence if c.get('lock_group')}=={('art_runtime_lock','A lock'),('art_runtime_lock','B lock')}
    assert a['impact_duration_ns']==(58_000_000 if mode=='repeated_late' else 48_000_000 if mode=='repeated' else 40_000_000)
    assert b['impact_duration_ns']==20_000_000
    assert a['impact_duration_ms']==a['impact_duration_ns']/1e6
    if mode in ('repeated','repeated_late'):
        assert a['lock_wait_event_count']==24 and a['markers_truncated']
        assert len(a['trace_markers'])==16
        assert len(a['lock_event_refs'])==24
        if mode=='repeated_late':
            receipt=finding['lock_conclusion_projection']['decisions'][0]
            assert receipt['source_call']['source_call_id'] not in [m['source_call_id'] for m in a['trace_markers']]
    if mode=='unknown_owner':
        assert a['lock_owners'][0]['thread_id']==300
        assert a['lock_owners'][0]['owner_source']=='wakeup_edge'
        assert a['blocking_chain'][0]['result']
    else:
        owner=next(o for o in a['blocking_chain'] if o['thread_id']==200)
        work=owner['result']['primary_conclusion']
        assert work['status']=='supported' and work['function']=='criticalOwnerWork'
        assert work['impact_duration_ns']==a['impact_duration_ns']
        if mode=='other_wake':
            assert not any(c.get('root_cause_id')=='lock_worker_running' and c.get('thread_id')==200
                           for c in finding['native_frame_explanations'])
    page=next(f for f in prepare(result,manifest)['analysis']['findings'] if f['frame_card']['target']['vsync_id']==42)
    assert any(c.get('lock_owners') for c in public_evidence)
    chart=page['frame_card']['trace_evidence']['target']
    calls={(t['thread_id'],str(e['id']).rsplit(':',1)[-1])
           for t in chart['tracks'] if t['kind']=='slice' for e in t['events']}
    for cause in public_evidence:
        for marker in cause.get('trace_markers') or []:
            ref=marker.get('source_function_ref') or {}
            if ref.get('schema')=='native-work-function-ref/1':
                assert (ref['thread_id'],str(ref['id'])) in calls
    assert all(len(t['events'])<=80 for t in chart['tracks'] if t['kind']=='slice')
    if mode!='unknown_owner':
        assert any(t['thread_id']==200 and t['kind']=='slice'
                   for t in page['frame_card']['trace_evidence']['target']['tracks'])


@pytest.mark.parametrize('format', ['text_ftrace','openharmony_sys'])
@pytest.mark.parametrize('window', [None,200])
@pytest.mark.parametrize('oneway', [False,True])
@pytest.mark.parametrize('split', [False,True])
@pytest.mark.parametrize('frequency', [False,True])
def test_ipc_facts_do_not_generate_supplementary_causes(tmp_path,format,window,oneway,split,frequency):
    events=[]
    def event(ms,tid,body):events.append((ms,len(events),tid,body))
    def span(a,b,tid,name):
        event(a,tid,f'print: B|{tid}|{name}');event(b,tid,'print: E')
    for tid in (100,200):
        event(-20,tid,f'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid={tid} next_prio=120')
        span(-19,-18,tid,'identity')
        event(210,tid,f'sched_switch: prev_pid={tid} prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')
    span(-1,0,100,'Choreographer#doFrame 41');span(0,200,100,'Choreographer#doFrame 42')
    span(10,110,100,'binder transaction');span(20,100,200,'parcelDeserialize')
    if split:
        for part in range(10):span(20+part*8,28+part*8,200,f'parcelPart{chr(65+part)}')
    if frequency:
        event(-100,200,'cpu_frequency: state=3000000 cpu_id=1')
        event(-50,200,'cpu_frequency: state=1000000 cpu_id=1')
        event(220,200,'cpu_frequency: state=3000000 cpu_id=1')
    event(11,100,f'binder_transaction: transaction=7 dest_proc=200 dest_thread=200 reply=0 flags={int(oneway)}')
    event(12,100,'sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')
    event(20,200,'binder_transaction_received: transaction=7')
    event(100,200,'binder_transaction: transaction=8 dest_proc=100 dest_thread=100 reply=1 flags=0')
    event(101,100,'binder_transaction_received: transaction=8')
    event(101,200,'sched_wakeup: comm=app pid=100 prio=120 target_cpu=0')
    event(102,100,'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120')
    # This main-thread fixture has no RenderThread. Use the previous doFrame end.
    events.sort()
    names={100:'com.example.app',200:'binderService'};cpus={100:0,200:1}
    if format=='text_ftrace':
        events=[(ms,order,tid,body.replace('sched_switch: prev_pid=',f'sched_switch: prev_comm={names[tid]} prev_pid=').replace(' ==> next_pid=',' ==> next_comm=app next_pid=').replace('comm=app pid=100','comm=com.example.app pid=100 success=1')) for ms,order,tid,body in events]
        path=tmp_path/'ipc.ftrace';path.write_text(''.join(f'{names[tid]}-{tid} ({tid}) [{cpus[tid]:03}] .... {2+ms/1000:.9f}: {body}\n' for ms,_,tid,body in events),encoding='utf8')
    else:
        rows=[];cpu_rows=[]
        for ms,_,tid,body in events:
            kind,body=body.split(': ',1)
            fields={'buf':body} if kind=='print' else {k:int(v) if v.lstrip('-').isdigit() else v for k,v in re.findall(r'(\w+)=([^\s]+)',body)}
            rows.append((round(1_000_000_000+ms*1_000_000),kind,tid,fields));cpu_rows.append(cpus[tid])
        path=capture(tmp_path/'ipc.sys',rows,names=names,processes={100:100,200:200},cpus=cpu_rows)
    source=_source('ipc',path,format=format,platform='all',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config=_config();config['frame_platform']='guest'
    manifest=dict(run_id='ipc',config=config,sources=[source],metrics=[],local_scopes=[],comparison_context={})
    req=_request(manifest,'ipc','ipc',native_unit.implementation_identity(),output_profile='report')
    req.update(final_frame_results=True,frame_cards_only=True,input_assets=[dict(source,cache_directory=str(tmp_path/'facts'))])
    if window is not None:req['frame_fact_window_ms']=window
    result=native_unit.execute(req);finding=next(f for f in result['analysis']['findings'] if f['scope'].get('do_frame_vsync_id')==42)
    causes=finding['native_frame_explanations']
    assert not any((c.get('root_cause_id','').startswith('ipc_') or c.get('root_cause_id') in ('binder_wait','harmony_ipc_wait')) or
                   c.get('investigation_parent',{}).get('family')=='ipc' for c in causes)
    page=next(f for f in prepare(result,manifest)['analysis']['findings'] if f['frame_card']['target']['vsync_id']==42)
    assert not any('IPC服务线程' in c['root_cause'] or c.get('root_cause_id','').startswith('ipc_')
                   for c in page['frame_card']['target']['analysis_results'])


@pytest.mark.parametrize('format',['text_ftrace','openharmony_sys'])
def test_ipc_retains_request_facts_without_extra_worker_queries(tmp_path,monkeypatch,format):
    execute=native_unit.execute
    class EvidenceVerified(Exception):
        pass
    def inspect(request):
        # Full evidence output exposes counters omitted from final card storage.
        for key in ('final_frame_results','frame_cards_only','output_profile'):
            request.pop(key,None)
        result=execute(request)
        finding=next(f for f in result['analysis']['findings'] if f['scope'].get('do_frame_vsync_id')==42)
        scene=finding['native_frame_work_facts']['scenario_evidence']
        records=[r for r in scene['records'] if r.get('family')=='ipc']
        assert records and scene['queries']==0
        for record in records:
            assert record['evidence_refs'] and record['relationship'] and record['worker_thread_name']
            assert 'worker_results' not in record and 'worker_states' not in record
        raise EvidenceVerified()
    monkeypatch.setattr(native_unit,'execute',inspect)
    with pytest.raises(EvidenceVerified):
        test_ipc_facts_do_not_generate_supplementary_causes(tmp_path,format,200,False,True,False)
