from copy import deepcopy

import pytest

from perfsage.vnext.lock_owner_trace import mark_lock_owner_relations


@pytest.mark.parametrize('lock_kind',['java_monitor','art_runtime_lock','mixed_java_locks'])
def test_native_selection_keeps_render_and_all_selected_dependencies(lock_kind):
    from perfsage.vnext.lock_owner_trace import focus_lock_owner_tracks
    selection=dict(schema='native-preview-selection/1',source_id='source',authoritative=True,
                   fixed_thread_ids=[1,2],causal_thread_ids=[42,43],relation_ids=['wake'])
    chart=dict(main_thread_key='1',source_id='source',preview_selection=selection,
               tracks=[dict(thread_key=str(tid),thread_id=tid,kind=kind,
                            events=[dict(id=f'{tid}-{kind}',start_ms=0,end_ms=10)])
                       for tid in (1,2,42,43,99) for kind in ('state','slice')],
               relations=[dict(id='wake',source_thread='42',target_thread='1'),
                          dict(id='coincident',source_thread='99',target_thread='1')],
               evidence_events=[dict(id='1-slice',rank=1)],thread_order=['1','2','42','43','99'])
    render=deepcopy([track for track in chart['tracks'] if track['thread_id']==2])
    focus_lock_owner_tracks(chart,[dict(lock_kind=lock_kind)])
    assert {track['thread_id'] for track in chart['tracks']}=={1,2,42,43}
    assert [track for track in chart['tracks'] if track['thread_id']==2]==render
    assert chart['thread_order']==['1','2','42','43']
    assert [edge['id'] for edge in chart['relations']]==['wake']
    assert chart['event_count']==8
    assert 'display_scope' not in chart
    before=deepcopy(chart)
    focus_lock_owner_tracks(chart,[dict(lock_kind=lock_kind)])
    assert chart==before


def test_invalid_native_selection_is_not_silently_treated_as_legacy():
    from perfsage.vnext.lock_owner_trace import focus_lock_owner_tracks
    chart=dict(preview_selection=dict(schema='native-preview-selection/1',authoritative=True))
    with pytest.raises(ValueError,match='native preview selection'):
        focus_lock_owner_tracks(chart,[dict(lock_kind='java_monitor')])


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


def test_missing_owner_lane_still_hides_unrelated_context():
    chart=dict(duration_ms=10,main_thread_key='1',tracks=[
        dict(thread_key='1',kind='slice',events=[dict(
            id='wait',name='lock',start_ms=0,end_ms=1)]),
        dict(thread_key='99',kind='state',events=[dict(id='unrelated')])],
        thread_order=['1','99'])
    mark_lock_owner_relations(chart,0,[dict(lock_kind='art_runtime_lock',
        lock_owners=[dict(thread_id=42,marker='lock',start_ns=0,end_ns=1_000_000)])])
    assert [track['thread_key'] for track in chart['tracks']]==['1']
    assert chart['relations']==[]
    assert chart['thread_order']==['1']
    assert chart['event_count']==1
    before=deepcopy(chart)
    mark_lock_owner_relations(chart,0,[dict(lock_kind='art_runtime_lock')])
    assert chart==before


def test_focus_keeps_connected_evidence_path_without_owner_arrow():
    from perfsage.vnext.lock_owner_trace import focus_lock_owner_tracks
    chart=dict(main_thread_key='1',tracks=[
        dict(thread_key=str(tid),events=[]) for tid in (1,42,43,99,100)],
        relations=[
            dict(id='second',source_thread='42',target_thread='43'),
            dict(id='first',source_thread='1',target_thread='42'),
            dict(id='unrelated',source_thread='99',target_thread='100')],
        evidence_relations=['second','first','unrelated'])
    focus_lock_owner_tracks(chart,[dict(lock_kind='java_monitor')])
    assert [track['thread_key'] for track in chart['tracks']]==['1','42','43']
    assert chart['evidence_relations']==['second','first']


def test_function_evidence_uses_main_lane_when_context_lane_is_first():
    from perfsage.vnext.legacy_report_adapter import _marked_frame_trace_window
    chart=dict(main_thread_key='1',tracks=[
        dict(thread_key='42',kind='slice',events=[]),
        dict(thread_key='1',kind='slice',events=[])])
    finding=dict(thread_id=1,start_ns=0,end_ns=10_000_000,
        result=dict(frame_trace_window=chart,functions=[dict(
            id=7,thread_id=1,name='measure',start_ns=1,end_ns=5_000_000)]))
    window=_marked_frame_trace_window(finding,dict(
        status='supported',mechanism='function_load',function='measure'))
    assert window['tracks'][0]['events']==[]
    assert window['tracks'][1]['events'][0]['id']=='function:7'
    from perfsage.vnext.lock_owner_trace import focus_lock_owner_tracks
    focus_lock_owner_tracks(window,[dict(lock_kind='art_runtime_lock')])
    assert [track['thread_key'] for track in window['tracks']]==['1']
