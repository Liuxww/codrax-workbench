"""Only consume recorded native raw context; never derive calls or decisions."""
from copy import deepcopy
import pytest

from perfsage.vnext.native_result_projection import mode_result
from perfsage.vnext.native_preview_projection import preview_window,mark_raw_preview
from perfsage.vnext.window_report import _report_windows
from perfsage.vnext.legacy_report_adapter import _project_frame_trace


def test_marking_shares_read_only_events_but_isolates_annotations_and_track_names():
    chart=preview_window(raw_context())
    chart.update(evidence_events=[],evidence_relation_marks=[],evidence_relations=[],evidence_causes=[])
    original=deepcopy(chart)
    marked=mark_raw_preview(chart,dict(source_id='A',thread_id=10),{},[dict(rank=1,root_cause='wait')])
    marked['tracks'][0]['thread_name']='renamed'
    for key in ('evidence_events','evidence_relation_marks','evidence_relations','evidence_causes'):
        assert marked[key] is not chart[key]
    assert marked['tracks'][0]['events'][0] is chart['tracks'][0]['events'][0]
    assert chart==original


def test_saved_worker_state_reference_clips_highlight_without_matching_names():
    raw=raw_context()
    raw['tracks'].append(dict(kind='state',thread_id=20,thread_key='20',source_id='A',
        events=[dict(id='worker-state',refkind='state_index',source_id='A',thread_id=20,
            name='running',start_ns=100_000_000,end_ns=120_000_000,duration_ns=20_000_000,depth=0)]))
    chart=preview_window(raw)
    cause=dict(root_cause='IPC服务线程执行耗时',rank=2,trace_event_refs=[dict(
        id='worker-state',source_id='A',thread_id=20,refkind='state_index',
        start_ns=105_000_000,end_ns=111_000_000)])
    marked=mark_raw_preview(chart,dict(source_id='A',thread_id=10),{},[cause])
    assert marked['evidence_events']==[dict(id='worker-state',source_id='A',thread_id=20,
        refkind='state_index',rank=2,label='IPC服务线程执行耗时',ranges=[dict(start_ms=5,end_ms=11)])]
    foreign=dict(cause,trace_event_refs=[dict(cause['trace_event_refs'][0],source_id='B')])
    assert not mark_raw_preview(chart,dict(source_id='A',thread_id=10),{},[foreign]).get('evidence_events')


def raw_context(refkind='thread_function_index'):
    return dict(schema='native-frame-preview-facts/1',context_kind='requested_window_raw_facts',
        source_id='A',refkind=refkind,start_ns=100_000_000,end_ns=120_000_000,
        main_thread_key='10',event_count=2,truncated=False,status='complete',
        tracks=[dict(source_id='A',refkind=refkind,thread_id=10,thread_key='10',kind='slice',
            thread_role='main',thread_name='app',events=[
            dict(id='function:10:9001' if refkind=='sqlite_row_id' else 'function:10:7',
                name='doFrame',source_id='A',thread_id=10,refkind=refkind,source_call_index=7,
                source_row_id=9001 if refkind=='sqlite_row_id' else None,
                start_ns=100_000_000,end_ns=120_000_000,duration_ns=30_000_000,
                original_start_ns=95_000_000,original_end_ns=125_000_000,
                depth=0,parent_event_id=None,closed=True,clipped=True,open_end=False),
            dict(id='function:10:9002' if refkind=='sqlite_row_id' else 'function:10:8',
                name='measure',source_id='A',thread_id=10,refkind=refkind,source_call_index=8,
                source_row_id=9002 if refkind=='sqlite_row_id' else None,
                start_ns=102_000_000,end_ns=110_000_000,duration_ns=8_000_000,
                depth=1,parent_event_id='function:10:9001' if refkind=='sqlite_row_id' else 'function:10:7',
                closed=True,clipped=False,open_end=False)])],relations=[])


@pytest.mark.parametrize('selected,expected',[(False,False),(True,True)])
def test_native_relation_ownership_follows_final_ids_without_pruning_threads(selected,expected):
    raw=raw_context();raw['tracks'].append(dict(raw['tracks'][0],thread_id=20,thread_key='20'))
    raw['relations']=[dict(id='wake',kind='wakeup',source_id='A',source_thread='20',target_thread='10',
        source_ns=110_000_000,target_ns=110_000_000,root_decision_ids=['sleep-a','sleep-b'])]
    raw['preview_selection']=dict(schema='native-preview-selection/1',source_id='A',authoritative=True,
        fixed_thread_ids=[10,20],causal_thread_ids=[],relation_ids=['wake'])
    chart=preview_window(raw);before=deepcopy(chart)
    cause=dict(root_cause='saved native conclusion',native_decision_id='sleep-b' if selected else 'work')
    marked=mark_raw_preview(chart,dict(source_id='A',thread_id=10),{},[cause])
    assert bool(marked['relations'])==expected
    assert marked['tracks']==before['tracks'] and chart==before


def test_native_relation_can_be_owned_by_explicit_same_source_final_reference():
    raw=raw_context();raw['relations']=[dict(id='wake',kind='wakeup',source_id='A',source_thread='10',
        target_thread='10',source_ns=110_000_000,target_ns=110_000_000,root_decision_ids=['child'])]
    chart=preview_window(raw)
    ref=dict(id='wake',kind='wakeup',source_id='A',source_thread='10',target_thread='10')
    cause=dict(root_cause='lock',trace_relation_refs=[ref])
    assert mark_raw_preview(chart,dict(source_id='A'),{},[cause])['relations']
    cause['trace_relation_refs']=[dict(ref,source_id='B')]
    assert not mark_raw_preview(chart,dict(source_id='A'),{},[cause])['relations']


def row(raw=None):
    value=dict(window=dict(row=2,start_ms=100,end_ms=120,application_name='app',source_id='A'),
        status='analyzed',conclusion='unchanged native conclusion',details=[],
        frame_decision=dict(kind='no_frame',candidate_frames=[]))
    if raw is not None:value['raw_trace_window']=raw
    return value


def test_mode_preserves_raw_and_report_uses_it_without_selecting_a_frame():
    item=row(raw_context());before=deepcopy(item)
    calculation=dict(status='completed',window_calculations=[item])
    result=mode_result(calculation,dict(window_rows=[item['window']]),'fence-gap')
    projected=next(_report_windows(result['windows']))
    view=projected['interval_trace_evidence']['target']
    assert view['title']=='所选原始 Trace 区间'
    assert view['context_kind']=='requested_window_raw_facts'
    assert view['start_ns']==100_000_000 and view['end_ns']==120_000_000
    assert view['event_count']==2 and len(view['tracks'][0]['events'])==2
    assert view['tracks'][0]['events'][1]['parent_event_id']=='function:10:7'
    assert projected['frame_decision']==item['frame_decision']
    assert projected['conclusion']==item['conclusion'] and item==before


def test_raw_keeps_requested_bounds_and_never_copies_outside_detail_calls():
    item=row(raw_context());item['frame_decision']['analysis_frame_range']=dict(start_ns=90_000_000,end_ns=130_000_000)
    view=next(_report_windows([item]))['interval_trace_evidence']['target']
    assert (view['start_ns'],view['end_ns'])==(100_000_000,120_000_000)
    assert [(e['id'],e['depth']) for e in view['tracks'][0]['events']]==[('function:10:7',0),('function:10:8',1)]
    assert view['tracks'][0]['events'][0]['clipped'] is True
    assert view['tracks'][0]['events'][0]['original_start_ns']==95_000_000


def test_sqlite_store_indices_bind_saved_rows_without_becoming_row_ids():
    chart=preview_window(raw_context('sqlite_row_id'))
    finding=dict(source_id='A',thread_id=10,result=dict(functions=[dict(name='measure',source_call_ids=[8])]))
    cause=dict(root_cause='measure高负载',primary_function='measure',rank=1)
    before=deepcopy(chart)
    marked=mark_raw_preview(chart,finding,dict(function='measure'),[cause])
    assert [m['id'] for m in marked['evidence_events']]==['function:10:9002']
    assert marked['tracks']==before['tracks'] and chart==before
    finding['source_id']='B'
    assert not mark_raw_preview(chart,finding,dict(function='measure'),[cause]).get('evidence_events')


def test_raw_report_route_does_not_invent_an_unlocated_explanation_function():
    chart=preview_window(raw_context())
    finding=dict(source_id='A',thread_id=10,start_ns=100_000_000,end_ns=120_000_000,result={},
        native_frame_work_facts={})
    target=dict(analysis_results=[dict(root_cause='missing高负载',rank=1,trace_markers=[
        dict(name='missing',thread_id=10,start_ns=100_000_000,end_ns=110_000_000)])])
    before=deepcopy(chart)
    evidence=_project_frame_trace(finding,dict(function='missing'),target,None,dict(trace_evidence=dict(target=chart)))
    assert evidence['target']['tracks']==before['tracks'] and chart==before
    assert not evidence['target'].get('evidence_events')


def test_legacy_receipt_without_raw_keeps_existing_bounded_context():
    item=row();view=preview_window(raw_context());view.pop('context_kind')
    item['interval_trace_evidence']=dict(target=view)
    projected=next(_report_windows([item]))
    assert len(projected['interval_trace_evidence']['target']['tracks'][0]['events'])==2


def test_same_store_index_on_another_thread_or_source_is_never_marked():
    chart=preview_window(raw_context())
    original=chart['tracks'][0]
    for source,tid in (('B',10),('A',20)):
        other=deepcopy(original);other.update(source_id=source,thread_id=tid,thread_key=str(tid))
        for event in other['events']:event.update(source_id=source,thread_id=tid,id=event['id']+'-other')
        chart['tracks'].append(other)
    finding=dict(source_id='A',thread_id=10,result=dict(functions=[dict(name='measure',source_call_ids=[8])]))
    marked=mark_raw_preview(chart,finding,dict(function='measure'),[dict(root_cause='measure高负载',rank=1)])
    assert [m['id'] for m in marked['evidence_events']]==['function:10:8']
    assert marked['tracks']==chart['tracks']


def test_bad_new_raw_contract_is_rejected_not_reinterpreted():
    from perfsage.native_unit import NativeUnitRejected
    item=row(raw_context());item['raw_trace_window']['schema']='unknown/2'
    with pytest.raises(NativeUnitRejected,match='unsupported native raw Trace window'):
        mode_result(dict(status='completed',window_calculations=[item]),dict(window_rows=[item['window']]),'fence-gap')


def test_raw_partial_and_open_source_gap_are_preserved_without_new_calls():
    raw=raw_context();raw.update(status='partial',truncated=True,source_open_marker_count=3,
        source_gap='unclosed_source_markers_not_localized_in_fact_store')
    item=row(raw)
    view=next(_report_windows([item]))['interval_trace_evidence']['target']
    assert view['status']=='partial' and view['truncated'] is True
    assert len(view['tracks'][0]['events'])==2
    assert view['source_open_marker_count']==3
    assert any('未闭合' in gap for gap in view['pipeline_gaps'])


def test_ftrace_proof_begin_line_marks_only_its_recorded_call():
    raw=raw_context();raw['tracks'][0]['events'][1]['source_line']=17
    item=row(raw);proof=dict(thread_id=10,source_line=17,name='role summary',
        start_ns=103_000_000,end_ns=109_000_000)
    item['frame_decision']['observed_content_paths']=[dict(producer=proof)]
    view=next(_report_windows([item]))['interval_trace_evidence']['target']
    assert [m['id'] for m in view['selection_events']]==['function:10:8']
    assert view['tracks'][0]['events'][1]['name']=='measure'
    assert len(view['tracks'][0]['events'])==2
    item['window']['source_id']='other-source'
    assert not next(_report_windows([item]))['interval_trace_evidence']['target'].get('selection_events')


@pytest.mark.parametrize('change',[
    dict(source_call_index=None,identity_status='call_position_unavailable'),
    dict(source_call_index=7),dict(source_end_line=20),dict(source_line=15),
    dict(refkind='sqlite_row_id'),dict(start_ns=102000001)])
def test_window_does_not_fall_back_to_begin_line_after_rebind_conflict(change):
    raw=raw_context()
    raw['tracks'][0]['events'][1].update(source_line=17,source_end_line=18,
        original_start_ns=102000000,original_end_ns=110000000)
    item=row(raw)
    proof=dict(thread_id=10,source_line=17,source_end_line=18,source_call_index=8,
        refkind='thread_function_index',identity_status='recorded_function',
        start_ns=102000000,end_ns=110000000)
    item['frame_decision']['observed_content_paths']=[dict(producer=proof)]
    view=next(_report_windows([item]))['interval_trace_evidence']['target']
    assert [m['id'] for m in view['selection_events']]==['function:10:8']
    proof.update(change)
    assert not next(_report_windows([item]))['interval_trace_evidence']['target'].get('selection_events')
