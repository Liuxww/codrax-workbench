"""Published OH roots retain original call identities through the real ABI."""
from copy import deepcopy
import hashlib
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext.frame_card_records import prepare
from test_native_oh_frame_diagnosis import pipeline_request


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
    card, = [row['frame_card'] for row in result['analysis']['findings']]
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
