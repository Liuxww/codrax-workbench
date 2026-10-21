"""Nullable display annotations must not break the actual window projection."""
from copy import deepcopy
import pytest
from perfsage.vnext.native_preview_projection import (
    enforce_preview_selection,project_previews,merge_preview_marks)
from perfsage.vnext.native_result_projection import mode_result
from perfsage.vnext.window_report import build_fence_window_payload
from test_window_raw_preview_projection import raw_context,row

OPTIONAL=('evidence_events','selection_events','selection_relations','evidence_relation_marks','thread_order')


def facts():
    value=raw_context()
    value['preview_selection']=dict(schema='native-preview-selection/1',source_id='A',authoritative=True,
        fixed_thread_ids=[10],causal_thread_ids=[],relation_ids=[])
    return value


@pytest.mark.parametrize('field',OPTIONAL)
@pytest.mark.parametrize('empty',[None,[]])
def test_nullable_annotations_survive_actual_mode_window_payload(field,empty):
    raw=facts();raw[field]=empty;before=deepcopy(raw)
    projected=project_previews(dict(raw_trace_window=raw))['raw_trace_window']
    assert projected[field]==[] and raw==before
    item=row(raw)
    result=mode_result(dict(status='completed',window_calculations=[item]),dict(window_rows=[item['window']]),'fence-gap')
    payload=build_fence_window_payload(result)
    chart=payload['frame']['items'][0]['trace_evidence']['target']
    assert [e['name'] for t in chart['tracks'] for e in t['events']]==['doFrame','measure']
    assert chart['tracks'][0]['events'][1]['parent_event_id']=='function:10:7'
    assert chart['source_id']=='A' and raw==before


def test_merge_marks_normalizes_null_before_appending_and_preserves_authority():
    chart=project_previews(dict(raw_trace_window=facts()))['raw_trace_window']
    source=deepcopy(chart);source['evidence_events']=[dict(id='function:10:8',source_id='A',thread_id=10,label='saved proof')]
    for field in OPTIONAL:chart[field]=None
    chart['evidence_relations']=None
    source_before=deepcopy(source)
    merge_preview_marks(chart,source)
    assert chart['evidence_events']==source['evidence_events']
    assert chart['selection_events']==[] and chart['selection_relations']==[]
    assert chart['evidence_relation_marks']==[] and chart['thread_order']==[]
    assert chart['evidence_relations']==[] and source==source_before
    before=deepcopy(chart);merge_preview_marks(chart,source);assert chart==before


@pytest.mark.parametrize('field',OPTIONAL)
@pytest.mark.parametrize('bad',[False,{},'wrong'])
def test_non_array_optional_shapes_are_rejected(field,bad):
    chart=facts();chart[field]=bad
    with pytest.raises(ValueError,match='invalid native preview '+field):project_previews(dict(frame_trace_window=chart))


@pytest.mark.parametrize('field',['evidence_events','selection_events','evidence_relation_marks'])
def test_non_object_annotation_elements_are_rejected(field):
    chart=facts();chart[field]=[None]
    with pytest.raises(ValueError,match='invalid native preview '+field):project_previews(dict(frame_trace_window=chart))


def test_valid_marks_remain_source_scoped_and_legacy_null_is_not_reinterpreted():
    chart=facts();chart['evidence_events']=[dict(id='function:10:8',source_id='A',thread_id=10),
        dict(id='function:10:8',source_id='B',thread_id=10)]
    result=project_previews(dict(raw_trace_window=chart))['raw_trace_window']
    assert result['evidence_events']==chart['evidence_events'][:1]
    chart.pop('preview_selection');chart['evidence_events']=None
    assert enforce_preview_selection(chart) is chart and chart['evidence_events'] is None
