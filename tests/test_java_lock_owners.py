from copy import deepcopy

from perfsage.analysis.explanations import append_explanations
from perfsage.analysis.lock_owners import java_lock_owners
from perfsage.analysis.lock_owners import java_lock_events, classify_java_lock_cause


def test_java_wait_explanation_merges_evidence_without_replacing_first_root():
    primary=dict(root_cause='Java锁竞争',root_cause_id='lock_contention',rank=1,
                 lock_kind='java_monitor',evidence='原始锁等待')
    extra=dict(root_cause='Java Monitor 锁等待阻塞绘帧',root_cause_id='android_monitor_wait',
               evidence='补充事件',trace_markers=[dict(name='lock')])
    before=deepcopy(primary)
    result=append_explanations([primary],[extra])
    assert len(result)==1
    assert result[0]['root_cause']=='Java锁竞争'
    assert result[0]['rank']==1
    assert result[0]['trace_markers']==extra['trace_markers']
    assert '补充事件' in result[0]['evidence']
    assert primary==before
    assert append_explanations(result,[extra])==result


def test_non_java_lock_does_not_merge_an_independent_java_wait():
    roots=append_explanations([dict(root_cause_id='lock_contention',root_cause='内核锁')],
                             [dict(root_cause_id='android_monitor_wait',root_cause='Java锁')])
    assert len(roots)==2


def test_explicit_linux_owner_tid_matches_wait_activity():
    name='Lock contention on InternTable lock (owner tid: 30427)'
    finding=dict(result=dict(sleep_investigation=dict(segments=[dict(
        start_ns=10,end_ns=30,blocked_function=name,wakeup_source_graph=dict(nodes=[
            dict(thread_id=30427,states_ns=dict(runnable=19,running=1))]))])))
    owners=java_lock_owners(finding,[dict(name=name,start_ns=10,end_ns=30)])
    assert owners[0]['thread_id']==30427
    assert owners[0]['states_ns']==dict(runnable=19,running=1)
    assert owners[0]['activity_status']=='observed'


def test_art_runtime_thread_id_is_not_a_linux_tid_and_unlinked_activity_is_unknown():
    assert java_lock_owners({},[dict(name='monitor contention with owner Thread-49 (318)')])==[]
    owners=java_lock_owners({},[dict(name='Lock contention (owner tid: 42)')])
    assert owners[0]['activity_status']=='not_observed'


def test_distinct_art_locks_and_monitor_keep_observed_identity_only():
    markers=[dict(name='Lock contention on InternTable lock (owner tid: 30427)'),
             dict(name='monitor contention with owner Thread-49 (318) at boolean AssetManager.getResourceValue()(AssetManager.java:639) waiters=0 blocking from getResourceText()'),
             dict(name='Lock contention on thread list lock (owner tid: 30456)')]
    events=java_lock_events(markers)
    assert [event['lock_kind'] for event in events]==['art_runtime_lock','java_monitor','art_runtime_lock']
    assert [event['lock_name'] for event in events]==['InternTable lock','Java 对象 Monitor','thread list lock']
    # Intentional source-audited correction: AOSP 16 emits GetTid(), not
    # GetThreadId(). An unmapped capture cannot label this an ART runtime ID.
    assert events[1]['owner_reported_id']=='318'
    assert events[1]['owner_id_semantics']=='producer_version_unverified'
    assert 'owner_runtime_id' not in events[1]
    assert 'owner_tid' not in events[1]
    assert events[1]['blocking_from']=='getResourceText()'
    assert 'AssetManager.java:639' in events[1]['wait_location']
    assert all(event['lock_object_id'] is None for event in events)


def test_mixed_classification_preserves_primary_and_merge_idempotence():
    primary=dict(root_cause='Java锁竞争',root_cause_id='lock_contention',rank=1,
                 lock_kind='java_monitor',impact_duration_ms=12,
                 trace_markers=[dict(name='Lock contention on InternTable lock (owner tid: 42)')])
    extra=dict(root_cause_id='android_monitor_wait',evidence='extra',trace_markers=[
        dict(name='monitor contention with owner Worker (318)')])
    before=deepcopy(primary)
    result=append_explanations([primary],[extra])
    assert len(result)==2
    assert result[0]['lock_kind']=='art_runtime_lock'
    assert result[1]['lock_kind']=='java_monitor'
    assert result[0]['root_cause']=='Java锁竞争'
    assert result[0]['impact_duration_ms']==12 and result[0]['rank']==1
    assert primary==before
    assert append_explanations(result,[extra])==result


def test_internal_only_is_not_classified_as_java_monitor():
    cause=dict(root_cause_id='android_monitor_wait',trace_markers=[
        dict(name='Lock contention on thread list lock (owner tid: 42)')])
    assert classify_java_lock_cause(cause)['lock_kind']=='art_runtime_lock'
    kernel=dict(root_cause_id='lock_contention',lock_kind='kernel_lock',trace_markers=cause['trace_markers'])
    assert classify_java_lock_cause(kernel) is kernel


def test_same_method_or_owner_does_not_merge_distinct_waits_as_one_object():
    name='monitor contention with owner Worker (318) at Object.work() waiters=1'
    markers=[dict(name=name,start_ns=1,end_ns=2),dict(name=name,start_ns=3,end_ns=4)]
    assert len(java_lock_events(markers+markers))==2


def test_startup_cached_explanation_uses_shared_lock_classification():
    from perfsage.startup_report import supplementary_evidence
    cause=dict(root_cause='Java锁竞争',root_cause_id='android_monitor_wait',evidence='lock',
               trace_markers=[dict(name='Lock contention on InternTable lock (owner tid: 42)')])
    html=supplementary_evidence(dict(supplementary_explanations=[cause]))
    assert 'ART 内部锁' in html and 'InternTable lock' in html and 'TID 42' in html
    assert 'lock_events' not in cause


def test_art_unknown_owner_sentinel_is_not_a_linux_thread():
    marker=dict(name='Lock contention on ClassLinker classes lock (owner tid: 18446744073709551615)')
    assert java_lock_owners({},[marker])==[]
    event=java_lock_events([marker])[0]
    assert 'owner_tid' not in event and event['owner_tid_raw']=='18446744073709551615'


def test_lock_types_and_locations_keep_separate_groups():
    intern=dict(name='Lock contention on InternTable lock (owner tid: 42)',start_ns=0,end_ns=10_000_000)
    other=dict(name='Lock contention on thread list lock (owner tid: 43)',start_ns=10_000_000,end_ns=20_000_000)
    monitor=dict(name='monitor contention with owner Worker (318)',start_ns=20_000_000,end_ns=30_000_000)
    primary=dict(root_cause='Java锁竞争',root_cause_id='lock_contention',rank=1,
                 lock_kind='java_monitor',trace_markers=[intern],impact_duration_ms=12)
    extra=dict(root_cause_id='android_monitor_wait',trace_markers=[intern,other,monitor])
    result=append_explanations([primary],[extra])
    assert len(result)==3 and result[0]['root_cause']=='Java锁竞争'
    assert result[0]['root_cause_id']=='art_runtime_lock'
    assert result[0]['trace_markers']==[intern] and result[0]['impact_duration_ms']==12
    assert result[1]['trace_markers']==[other] and result[1]['root_cause_id']=='art_runtime_lock'
    assert result[2]['root_cause_id']=='java_monitor'
    assert result[2]['root_cause']=='Java Monitor锁竞争'
    assert append_explanations(result,[extra])==result
