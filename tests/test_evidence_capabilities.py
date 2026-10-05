from perfsage.vnext.evidence_capabilities import source_capabilities
from perfsage.trace_pipeline_vnext import snapshot,file_digest,query_snapshot
from perfsage.analysis.explanations import investigate


def test_raw_binder_events_inventory_does_not_invent_service_causality(tmp_path):
    path=tmp_path/'binder.ftrace'
    path.write_text(''.join([
        'main-10 ( 100) [000] .... 1.000000: sched_switch: prev_pid=20 prev_state=R ==> next_pid=10\n',
        'main-10 ( 100) [000] .... 1.001000: print: B|100|BinderProxy.transact\n',
        'main-10 ( 100) [000] .... 1.002000: binder_transaction: transaction=42 dest_node=1 dest_proc=200 dest_thread=20 reply=0 flags=0 code=1\n',
        'main-10 ( 100) [000] .... 1.003000: sched_switch: prev_pid=10 prev_state=S ==> next_pid=20\n',
        'worker-20 ( 200) [000] .... 1.008000: binder_transaction_received: transaction=42\n',
        'worker-20 ( 200) [000] .... 1.019000: sched_wakeup: pid=10 success=1\n',
        'worker-20 ( 200) [000] .... 1.020000: sched_switch: prev_pid=20 prev_state=R ==> next_pid=10\n',
        'main-10 ( 100) [000] .... 1.021000: print: E|100\n',
        'main-10 ( 100) [000] .... 1.022000: sched_switch: prev_pid=10 prev_state=S ==> next_pid=20\n',
    ]),encoding='utf-8')
    raw=snapshot(path,file_digest(path),dict(max_bytes=100000,max_events=1000,lexer_backend='python'))
    source=dict(source_id='synthetic',status='observed',format='text_ftrace')
    families={r['family']:r for r in source_capabilities(source,raw)['families']}
    assert families['binder_endpoint']['event_count']==2
    assert families['binder_delivery']['event_count']==1
    assert families['binder_delivery']['semantics']=='delivery_only_not_service_owner'
    result=query_snapshot(raw,[dict(thread_id=10,start_time_us=1001000,end_time_us=1021000,
        include_frame_trace=True)],'python')[0]
    finding=dict(thread_id=10,start_ns=1001000000,end_ns=1021000000,result=result)
    causes=investigate(finding)['causes']
    delivery=next(c for c in causes if c['root_cause_id']=='ipc_delivery')
    assert delivery['impact_duration_ms']==5
    assert not any(c['root_cause_id']=='ipc_worker_running' for c in causes)


def test_missing_event_and_unreadable_source_are_distinct():
    read=source_capabilities(dict(status='observed',format='text_ftrace'),{})
    failed=source_capabilities(dict(status='failed',format='openharmony_sys_invalid'))
    assert read['families'][0]['event_count']==0 and read['families'][0]['evidence_status']=='unobserved'
    assert failed['families'][0]['event_count'] is None and failed['families'][0]['evidence_status']=='unavailable'
    assert all(r['device_validation']=='not_verified' for r in read['families'])


def test_raw_cpu_limit_reduction_requires_running_on_the_affected_cpu(tmp_path):
    path=tmp_path/'limit.ftrace'
    path.write_text(''.join([
        'worker-20 ( 200) [000] .... 1.000000: cpu_frequency_limits: min=300000 max=2000000 cpu_id=0\n',
        'worker-20 ( 200) [000] .... 1.001000: sched_switch: prev_pid=20 prev_state=R ==> next_pid=10\n',
        'main-10 ( 100) [000] .... 1.002000: cpu_frequency_limits: min=300000 max=1000000 cpu_id=0\n',
        'main-10 ( 100) [000] .... 1.010000: cpu_frequency_limits: min=300000 max=2000000 cpu_id=0\n',
        'main-10 ( 100) [000] .... 1.020000: sched_switch: prev_pid=10 prev_state=S ==> next_pid=20\n',
    ]),encoding='utf-8')
    raw=snapshot(path,file_digest(path),dict(max_bytes=100000,max_events=1000,lexer_backend='python'))
    def causes(thread):
        result=query_snapshot(raw,[dict(thread_id=thread,start_time_us=1001000,end_time_us=1020000,
            include_frame_trace=True)],'python')[0]
        return investigate(dict(thread_id=thread,start_ns=1001000000,end_ns=1020000000,result=result))['causes']
    assert not any(c['root_cause_id']=='resource_frequency_cap' for c in causes(10))
    result=query_snapshot(raw,[dict(thread_id=10,start_time_us=1001000,end_time_us=1020000,
        include_frame_trace=True)],'python')[0]
    audit=investigate(dict(thread_id=10,start_ns=1001000000,end_ns=1020000000,result=result))['diagnostics']
    item=next(c for c in audit if c.get('root_cause_id')=='resource_frequency_cap')
    assert item['reason']=='mechanism_impact_below_threshold'
    assert item['investigation_detail']['active_limit_overlap_ms']==8
    assert item['investigation_detail']['optimization_benefit_ms'] is None
    assert not any(c['root_cause_id']=='resource_frequency_cap' for c in causes(20))
    # Low frequency with no recorded reduction must not become a limit cause.
    raw['cpu_frequency_limits']={}
    assert not any(c['root_cause_id']=='resource_frequency_cap' for c in causes(10))
