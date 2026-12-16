"""Published roots retain original call and state identities through the real ABI."""
from copy import deepcopy
import hashlib
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext.frame_card_records import prepare
from test_native_oh_frame_diagnosis import pipeline_request


def test_main_and_render_slices_keep_explicit_store_identity(tmp_path):
    from test_native_frame_joint_analysis import execute,joint_supply_trace,selected
    path=joint_supply_trace(tmp_path/'same-name.ftrace',same_function=True,short_wait=True)
    analysis,_,_=execute(tmp_path,path)
    frame=selected(analysis)
    chart=frame['result']['frame_trace_window']
    slices={track['thread_id']:track['events'] for track in chart['tracks'] if track['kind']=='slice'}
    for tid in (100,101):
        assert slices[tid]
        for event in slices[tid]:
            assert event['refkind']=='thread_function_index'
            assert event['id']==f"function:{'' if tid==100 else '101:'}{event['source_call_index']}"


@pytest.mark.parametrize('work_name,work_id', [
    ('CustomNode:BuildItem Example', 'harmony_custom_build'), ('JSON.parse', 'json_parse'),
    ('concurrent copying GC', 'gc_execution'), ('HttpExec::RequestCallback', 'network_processing')])
def test_oh_function_roots_bind_original_events_in_final_card(tmp_path,work_name,work_id):
    request = pipeline_request(tmp_path)
    path=Path(request['input_assets'][0]['path'])
    text=path.read_text(encoding='utf8').replace('CustomNode:BuildItem Example',work_name)
    if work_id=='gc_execution':
        # Use the existing producer vocabulary; do not expand GC root rules.
        text=text.replace('H:'+work_name,work_name)
    path.write_text(text,encoding='utf8')
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    for source in (request['input_assets'][0],request['manifest']['sources'][0]):
        source['sha256']=digest
    request.update(output_profile='report', final_frame_results=True, frame_cards_only=True)
    outcome = native_unit.execute(request)
    result = prepare(outcome, request['manifest'])
    card, = [row['frame_card'] for row in result['analysis']['findings'] if row['thread_id']==100]
    chart = card['trace_evidence']['target']
    expected = {work_id, 'oh_ui_layout_execution', 'oh_ui_render_task_execution'}
    roots = [cause for cause in card['target']['analysis_results']
             if cause.get('root_cause_id') in expected]
    assert {root['root_cause_id'] for root in roots} == expected
    for root in roots:
        assert root['trace_markers']
        assert all(marker.get('source_function_ref', {}).get('schema') == 'native-work-function-ref/1'
                   for marker in root['trace_markers'])
        marks = [mark for mark in chart['evidence_events'] if mark['rank'] == root['rank']]
        assert marks
        events = {(str(track['thread_id']), event['id']): event
                  for track in chart['tracks'] for event in track['events']}
        refs = {marker['source_function_ref']['id'] for marker in root['trace_markers']}
        for mark in marks:
            event = events[str(mark['thread_id']), mark['id']]
            assert event['source_call_index'] in refs
        assert not next(cause for cause in chart['evidence_causes']
                        if cause['rank'] == root['rank']).get('unlocated')


def test_saved_function_reference_reuses_marks_without_changing_timeline():
    from perfsage.vnext.native_preview_projection import mark_raw_preview, preview_window
    from test_window_raw_preview_projection import raw_context
    chart = preview_window(raw_context())
    root = dict(root_cause='saved OH function', rank=2, trace_markers=[dict(
        name='measure', thread_id=10, source_id='A', start_ns=105_000_000, end_ns=115_000_000,
        source_function_ref=dict(schema='native-work-function-ref/1', source_id='A',
            thread_id=10, field='native_frame_work_facts.functions', id=8))])
    before = deepcopy((chart, root))
    marked = mark_raw_preview(chart, dict(source_id='A', thread_id=10), {}, [root])
    assert marked['evidence_events'][0]['id'] == 'function:10:8'
    assert (chart, root) == before
    assert marked['tracks'] == chart['tracks']


@pytest.mark.parametrize('field,value', [('source_id','B'),('thread_id',20),
                                      ('field','other.functions'),('id',999)])
def test_foreign_or_missing_saved_call_stays_unlocated(field,value):
    from perfsage.vnext.native_preview_projection import mark_raw_preview, preview_window
    from test_window_raw_preview_projection import raw_context
    chart=preview_window(raw_context())
    reference=dict(schema='native-work-function-ref/1',source_id='A',thread_id=10,
                   field='native_frame_work_facts.functions',id=8)
    reference[field]=value
    root=dict(root_cause='saved OH function',rank=2,trace_markers=[dict(
        name='measure',source_id='A',thread_id=10,start_ns=105_000_000,end_ns=115_000_000,
        source_function_ref=reference)])
    marked=mark_raw_preview(chart,dict(source_id='A',thread_id=10),{},[root])
    assert not marked.get('evidence_events')
    assert marked['evidence_causes'][0]['unlocated']
    assert marked['tracks']==chart['tracks']


@pytest.mark.parametrize('namespace',['thread_function_index','sqlite_row_id'])
def test_grouped_load_uses_participant_call_ids_and_per_call_ranges(namespace):
    from perfsage.vnext.native_preview_projection import mark_raw_preview,preview_window
    from test_window_raw_preview_projection import raw_context
    chart=preview_window(raw_context(namespace))
    # The frame owner and the renderer use different Store index spaces.
    finding=dict(source_id='A',thread_id=20,result=dict(functions=[
        dict(name='aggregate',thread_id=10,source_call_ids=[7])]))
    ref=dict(source_id='A',thread_id=10,source_call_id=8,start_ns=106_000_000,end_ns=115_000_000)
    root=dict(rank=2,root_cause='grouped',primary_function='aggregate',primary_function_markers=[
        ref,dict(ref,source_call_id=7,start_ns=101_000_000,end_ns=103_000_000)])
    marked=mark_raw_preview(chart,finding,{},[root])
    first,second=chart['tracks'][0]['events']
    assert {m['id']:m['ranges'] for m in marked['evidence_events']}=={
        first['id']:[dict(start_ms=1,end_ms=3)],second['id']:[dict(start_ms=6,end_ms=10)]}
    for change in [dict(source_id='B'),dict(thread_id=20),dict(source_call_id=9002),dict(start_ns=110_000_000)]:
        absent=dict(root,primary_function_markers=[dict(ref,**change)])
        assert mark_raw_preview(chart,finding,{},[absent])['evidence_causes'][0]['unlocated']


def test_state_markers_bind_only_saved_state_clips_and_respect_explicit_identity():
    from perfsage.vnext.native_preview_projection import mark_raw_preview,preview_window
    from test_window_raw_preview_projection import raw_context
    chart=preview_window(raw_context())
    chart['tracks'].append(dict(kind='state',thread_id=10,events=[
        dict(id='r1',name='Running',start_ms=0,end_ms=4),
        dict(id='s',name='Sleep',start_ms=4,end_ms=8),
        dict(id='r2',name='Running',start_ms=8,end_ms=15)]))
    marker=dict(marker_type='state',name='Running',thread_id=10,start_ns=104_000_000,end_ns=111_000_000)
    root=dict(root_cause='saved',trace_markers=[marker,dict(marker,source_id='B',start_ns=101_000_000)])
    finding=dict(source_id='A',thread_id=10)
    marked=mark_raw_preview(chart,finding,{},[root])
    mark,=marked['evidence_events']
    assert mark['id']=='r2' and mark['ranges']==[dict(start_ms=8,end_ms=11)]
    absent=dict(root,trace_event_refs=[dict(source_id='A',thread_id=10,refkind='state_index',id='missing')])
    assert mark_raw_preview(chart,finding,{},[absent])['evidence_causes'][0]['unlocated']


def test_single_lock_call_uses_saved_wait_interval():
    from perfsage.vnext.native_preview_projection import mark_raw_preview,preview_window
    from test_window_raw_preview_projection import raw_context
    chart=preview_window(raw_context())
    detail=dict(caller='Java',source_call=dict(thread_id=10,source_call_id=8),
                intervals=[dict(start_ns=105_000_000,end_ns=106_000_000)])
    root=dict(root_cause='lock',state_hypothesis=dict(mechanism='lock_contention',
              scheduler_state='sleep',thread_id=10,wait_detail=detail))
    finding=dict(source_id='A',thread_id=10)
    mark,=mark_raw_preview(chart,finding,{},[root])['evidence_events']
    assert mark['id']=='function:10:8' and mark['ranges']==[dict(start_ms=5,end_ms=6)]
    detail['source_call']['thread_id']=20
    assert mark_raw_preview(chart,finding,{},[root])['evidence_causes'][0]['unlocated']


def test_blocker_supply_cannot_claim_waiters_band():
    from perfsage.vnext.supply_preview_projection import project_supply_bands
    chart=dict(source_id='A',start_ns=0,duration_ms=10,tracks=[dict(thread_id=10)],
               evidence_causes=[dict(rank=i,unlocated=True) for i in (1,2)])
    supply=dict(schema='cpu-frequency-supply/1',intervals=[dict(start_ns=0,end_ns=8_000_000,
        cpu=0,frequency=1000,reference_frequency=2000,compute_scale=1,compute_ratio=.5)])
    finding=dict(source_id='A',thread_id=10,native_frame_work_facts=dict(resource_context=dict(frequency_supply=supply)))
    blocker=dict(rank=1,thread_id=10,root_cause_scope='blocking_dependency',root_cause_thread_id=20,
                 root_cause_id='cpu_supply',impact_duration_ns=8_000_000)
    own=dict(rank=2,thread_id=10,root_cause_scope='frame_thread',root_cause_id='cpu_supply',impact_duration_ns=4_000_000)
    assert project_supply_bands(chart,finding,[blocker]) is chart
    result=project_supply_bands(chart,finding,[blocker,own])
    band,=result['supply_bands']
    assert (band['rank'],band['thread_id'],band['total_impact_ms'])==(2,10,4)
    assert result['evidence_causes']==[dict(rank=1,unlocated=True),dict(rank=2)]
