from copy import deepcopy
from perfsage.vnext.window_report import build_fence_window_payload, render_fence_window_report
from perfsage.vnext.legacy_report_adapter import adapt
from test_vnext_single_dataset_report import _result


def window(number):
    return dict(status='analyzed',window=dict(row=number,start_ms=10,end_ms=20,
        application_name='app',test_case_name='saved case',operation_name='saved tap'),
        frame_decision={'kind':'no_frame','candidate_frames':[]},frame_count=0,
        conclusion='未找到应用帧',details=[])


def test_explicit_window_hides_pages_but_keeps_saved_context_and_common_roots():
    result=dict(kind='fence-gap',schema='native-analysis-unit-analysis/1',trace_count=1,
        windows=[window(2),window(3),window(4)])
    before=deepcopy(result)
    view=build_fence_window_payload(result)
    assert view['report_layout']['report_kind']=='fence_window'
    assert not {'test-case','operation'} & set(view['report_layout']['pages'])
    assert 'root-cause' in view['report_layout']['pages']
    assert [x['frame_key'] for x in view['frame']['items']]==['window-2','window-3','window-4']
    assert all(x['test_scene_name']=='saved case' and x['atom_scene_operation']=='saved tap' for x in view['frame']['items'])
    assert view['root_cause_evidence']['schema']=='root-cause-evidence/1'
    assert view['saved_core_evidence']['schema']=='saved-core-evidence/1'
    assert view['root_cause_evidence']['summary']['analyzed']==1
    assert view['root_cause_evidence']['summary']['analyzed_window_count']==3
    assert view['frame']['overview']['target_frame_count']==3
    assert all('doFrame' not in x['target']['function_name'] for x in view['frame']['items'])
    assert result==before
    html=render_fence_window_report(result)
    assert 'data-page-target="test-case"' not in html and 'id="page-test-case"' not in html
    assert 'data-page-target="operation"' not in html and 'id="page-operation"' not in html
    assert 'id="rootEvidenceCases"' in html


def test_ordinary_frame_and_version_report_keep_case_operation_pages():
    for mode in ('single_dataset','version_comparison'):
        result=_result();result['analysis_mode']=mode
        for f in result['findings']:f['scope'].update(test_case='case',operation='tap',do_frame_vsync_id=1)
        view=adapt(result)
        assert {'test-case','operation'} <= set(view['report_layout']['pages'])
        assert view['report_layout'].get('report_kind')!='fence_window'


def test_missing_trace_count_is_not_reported_as_zero_traces():
    view=build_fence_window_payload(dict(kind='fence-gap',windows=[window(2)]))
    assert view['root_cause_evidence']['summary']['analyzed'] is None
    assert view['root_cause_evidence']['summary']['analyzed_window_count']==1
