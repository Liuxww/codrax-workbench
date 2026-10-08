from copy import deepcopy

from perfsage.vnext.lock_owner_trace import mark_lock_owner_relations


def test_explicit_owner_arrow_connects_wait_to_owner_state_and_is_idempotent():
    marker='Lock contention (owner tid: 42)'
    chart=dict(duration_ms=20,main_thread_key='1',tracks=[
        dict(thread_key='1',kind='slice',events=[dict(id='wait',name=marker,start_ms=2,end_ms=12)]),
        dict(thread_key='42',thread_name='worker',kind='state',events=[
            dict(id='owner-state',name='Runnable',start_ms=0,end_ms=20)])])
    causes=[dict(rank=1,lock_owners=[dict(thread_id=42,thread_name='worker',marker=marker,
        start_ns=2_000_000,end_ns=12_000_000)])]
    mark_lock_owner_relations(chart,0,causes)
    relation=chart['relations'][0]
    assert relation['kind']=='lock_owner'
    assert relation['source_thread']=='1' and relation['target_thread']=='42'
    assert relation['source_event_id']=='wait' and relation['target_event_id']=='owner-state'
    assert relation['source_ms']==relation['target_ms']==7
    assert chart['evidence_relations']==[relation['id']]
    assert chart['thread_order']==['1','42']
    before=deepcopy(chart)
    mark_lock_owner_relations(chart,0,causes)
    assert chart==before


def test_missing_owner_lane_does_not_draw_to_an_unrelated_thread():
    chart=dict(duration_ms=10,main_thread_key='1',tracks=[])
    mark_lock_owner_relations(chart,0,[dict(lock_owners=[dict(
        thread_id=42,marker='lock',start_ns=0,end_ns=1_000_000)])])
    assert 'relations' not in chart


def test_no_explicit_owner_means_no_owner_arrow():
    chart=dict(duration_ms=10,tracks=[])
    mark_lock_owner_relations(chart,0,[dict(root_cause='Java锁竞争')])
    assert 'relations' not in chart


def test_java_lock_chart_hides_coincident_threads_but_keeps_other_root_evidence():
    from perfsage.vnext.lock_owner_trace import focus_lock_owner_tracks
    chart=dict(main_thread_key='1',tracks=[
        dict(thread_key=str(tid),events=[dict(id=str(tid))]) for tid in (1,42,99,100)],
        relations=[dict(id='owner',kind='lock_owner',source_thread='1',target_thread='42')],
        evidence_events=[dict(id='100',label='另一个已显示根因的证据')])
    focus_lock_owner_tracks(chart,[dict(lock_kind='java_monitor')])
    assert [track['thread_key'] for track in chart['tracks']]==['1','42','100']
    assert chart['event_count']==3
    before=deepcopy(chart)
    focus_lock_owner_tracks(chart,[dict(lock_kind='java_monitor')])
    assert chart==before


def test_other_analysis_charts_keep_existing_context():
    from perfsage.vnext.lock_owner_trace import focus_lock_owner_tracks
    chart=dict(tracks=[dict(thread_key='99')])
    before=deepcopy(chart)
    focus_lock_owner_tracks(chart,[dict(root_cause='measure高负载')])
    assert chart==before
