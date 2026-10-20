"""Actual C++ lock-fact decoding; no Python parsing fallback."""
import pytest
from perfsage.analysis.lock_owners import _decoded_markers,java_lock_events,java_lock_owners


def test_batch_preserves_order_unicode_and_observed_fields():
    names=['ordinary function','Lock contention on 中文 lock (owner tid: 42)',
           'monitor contention with owner 工作线程 (318) at void App.work()(App.java:4) waiters=0 blocking from App.read()']
    events=java_lock_events([dict(name=name,start_ns=i,end_ns=i+1) for i,name in enumerate(names)])
    assert len(events)==2
    assert events[0]['lock_name']=='中文 lock' and events[0]['owner_tid']==42
    assert events[1]['owner_reported_name']=='工作线程'
    assert events[1]['owner_reported_id']=='318' and 'owner_tid' not in events[1]
    assert events[1]['wait_location']=='void App.work()(App.java:4)'
    assert events[1]['blocking_from']=='App.read()'
    assert [event['start_ns'] for event in events]==[1,2]


@pytest.mark.parametrize('number',['0','2147483648','18446744073709551615','9'*100])
def test_unknown_or_out_of_range_owner_never_becomes_linux_tid(number):
    marker=dict(name='Lock contention on InternTable lock (owner tid: %s)'%number)
    assert java_lock_owners({},[marker])==[]
    event=java_lock_events([marker])[0]
    assert event['owner_tid_raw']==number and 'owner_tid' not in event


@pytest.mark.parametrize('name',['monitor contention with owner Worker (318)',
    'Lock contention on A lock (owner tid: -1)',
    'Lock contention on A lock (owner tid: 42oops)'])
def test_no_name_based_or_malformed_owner_inference(name):
    assert java_lock_owners({},[dict(name=name)])==[]


def test_projection_reuses_native_batch_and_reports_unknown_producer_identity():
    from perfsage.startup_report import supplementary_evidence
    cause=dict(root_cause_id='android_monitor_wait',root_cause='Java锁竞争',evidence='锁等待',
        trace_markers=[dict(name='monitor contention with owner Worker (318)')])
    html=supplementary_evidence(dict(supplementary_explanations=[cause]))
    assert '记录 ID 318' in html and '线程身份待版本核实' in html
    assert 'ART 线程 ID' not in html


def test_decoder_empty_and_rejects_embedded_nul():
    assert _decoded_markers([])==[]
    with pytest.raises(ValueError,match='NUL'):
        _decoded_markers([dict(name='monitor contention\0hidden')])


def test_ordered_dedup_keeps_distinct_wait_intervals():
    markers=[dict(name='Lock contention on A lock (owner tid: 42)',start_ns=i,end_ns=i+1)
             for i in range(2000)]
    events=java_lock_events(markers+markers)
    assert len(events)==2000
    assert [event['start_ns'] for event in events]==list(range(2000))


def test_missing_native_symbol_is_explicit_not_python_fallback(monkeypatch):
    import perfsage.interval_ops
    monkeypatch.setattr(perfsage.interval_ops,'native_library',lambda:None)
    with pytest.raises(RuntimeError,match='rebuilding'):
        java_lock_events([dict(name='monitor contention')])
