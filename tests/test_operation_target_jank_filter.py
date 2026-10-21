"""Operation pages admit saved target-side faults, not baseline-only faults."""
from copy import deepcopy
import json
import re

import pytest

from perfsage.vnext.operation_report import previews


def saved_result():
    return dict(sources=[dict(source_id=side, side=side, path=side+'.ftrace')
                         for side in ('target', 'baseline')], findings=[],
        operation_frame_observations=dict(schema='operation-frame-observations/1',
            rows=[], coverage=[], behavior_findings=[], unscoped=0, omitted=0,
            mode='frame_duration'))


def append_execution(result, *, app='app-A', case='case-A', ordinal=1,
                     operation='scroll', execution='01', target=None, baseline=None,
                     anomaly_frames=0, omitted=0):
    scope=dict(application=app, test_case_name=case, operation_index=ordinal,
        operation_name=operation, test_case_execution_id=execution,
        operation_start_us=900000, operation_end_us=1200000)
    payload=result['operation_frame_observations']
    for side, jank in (('target', target), ('baseline', baseline)):
        if jank is None:
            continue
        payload['rows'].append(dict(source_id=side, side=side, thread_id=10,
            frame_identity=len(payload['rows'])+1, start_ns=1000000000,
            end_ns=1020000000, name='doFrame '+side, is_jank=jank,
            operation_id=app+case+str(ordinal)+execution, scope=deepcopy(scope)))
    payload['coverage'].append(dict(source_id='target', side='target',
        scope=deepcopy(scope), status='truncated' if omitted else 'observed',
        matched=int(target is not None)+omitted, omitted=omitted,
        anomaly_frames=anomaly_frames))


@pytest.fixture(autouse=True)
def no_native_reanalysis(monkeypatch):
    from perfsage import native_unit
    def forbidden(*args, **kwargs):
        raise AssertionError('saved report projection must not execute native analysis')
    monkeypatch.setattr(native_unit, 'execute', forbidden)
    monkeypatch.setattr(native_unit, 'reduce', forbidden)


def test_normal_target_hides_operation_even_with_baseline_jank():
    result=saved_result()
    append_execution(result, target=False, baseline=True)
    before=deepcopy(result)
    assert previews(result) is None
    assert result==before


def test_zero_zero_coverage_hides_operation():
    result=saved_result()
    append_execution(result)
    assert previews(result) is None


def test_all_hidden_returns_none_without_empty_application_filters():
    result=saved_result()
    append_execution(result, app='normal', target=False, baseline=True)
    append_execution(result, app='empty')
    assert previews(result) is None


def test_target_jank_keeps_operation_and_its_baseline():
    result=saved_result()
    append_execution(result, target=True, baseline=False)
    before=deepcopy(result)
    output=previews(result)
    page=output['pages']['operation']
    assert 'data-app="app-A"' in page
    assert '目标 展示 1 帧' in page and '基线 展示 1 帧' in page
    assert 'timeline-overview' in page
    assert result==before and previews(result)==output


def test_omitted_target_fault_is_admitted_by_saved_anomaly_count():
    result=saved_result()
    append_execution(result, target=False, baseline=False, anomaly_frames=2, omitted=3)
    before=deepcopy(result)
    page=previews(result)['pages']['operation']
    assert 'data-operation-capture="01"' in page
    assert '已保存匹配 4 帧，展示 1 帧，省略 3 帧' in page
    assert result==before


def test_same_operation_keeps_only_target_fault_execution():
    result=saved_result()
    append_execution(result, execution='normal-run', target=False, baseline=True)
    append_execution(result, execution='fault-run', target=True, baseline=False)
    append_execution(result, execution='empty-run')
    page=previews(result)['pages']['operation']
    assert 'data-operation-capture="fault-run"' in page
    assert 'normal-run' not in page and 'empty-run' not in page
    assert page.count('class="timeline-trial operation-execution"')==1
    assert '目标 展示 1 帧' in page and '基线 展示 1 帧' in page


@pytest.mark.parametrize('difference', [dict(app='other-app'),
    dict(case='other-case'), dict(ordinal=2)])
def test_fault_admission_does_not_leak_between_application_case_or_step(difference):
    result=saved_result()
    append_execution(result, execution='shared', target=False, baseline=True)
    append_execution(result, execution='shared', target=True, **difference)
    before=deepcopy(result)
    page=previews(result)['pages']['operation']
    assert page.count('<article data-app=')==1
    assert '基线 展示 1 帧' not in page
    if 'app' in difference:
        assert 'data-app="app-A"' not in page and 'value="app-A"' not in page
    elif 'case' in difference:
        assert 'data-case="case-A"' not in page
    else:
        assert '第1步 scroll' not in page and '第2步 scroll' in page
    assert result==before and previews(result)['pages']['operation']==page


@pytest.mark.parametrize('target', [False, None])
def test_full_report_does_not_fall_back_to_hidden_operation(target, tmp_path):
    from perfsage.vnext.report import _render_projected
    result=saved_result()
    append_execution(result, target=target, baseline=True, operation='HIDDEN_BASELINE_ONLY')
    data=dict(overview={}, frame=dict(items=[]),
        report_layout=dict(pages=['operation']),
        operation_mining=dict(operation_pair_summaries=[dict(
            target=dict(app_name='app-A',test_scene_name='case-A',operation_ordinal=1,
                operation_name='HIDDEN_BASELINE_ONLY',trial_id='01',jank_count=0),
            baseline=dict(jank_count=1))]))
    before=deepcopy(result)
    html=''.join(_render_projected(data,result,None,scratch_dir=tmp_path))
    saved=json.loads(re.search(r'const REPORT_DATA = (.*?);</script>',html,re.S).group(1))
    # The explicit empty authoritative page must prevent client fallbacks from
    # resurrecting baseline-only/empty operations. Keeping the page shell also
    # preserves the existing application/case renderer's required DOM anchors.
    body=saved['unified_scope_previews']['pages']['operation']
    assert body and '<article' not in body and 'application-filter' not in body
    assert 'HIDDEN_BASELINE_ONLY' not in body and 'data-operation-capture' not in body
    assert 'operation' in saved['report_layout']['pages']
    assert 'id="page-operation"' in html
    assert result==before


def test_saved_integer_and_canonical_string_step_share_one_display_operation():
    result=saved_result()
    append_execution(result, ordinal=1, target=True)
    append_execution(result, ordinal='1', target=True)
    before=deepcopy(result)
    page=previews(result)['pages']['operation']
    assert page.count('<article data-app=')==1
    assert page.count('data-operation-capture="01"')==1
    assert '目标 展示 2 帧' in page
    assert result==before


def test_noncanonical_leading_zero_step_keeps_its_distinct_saved_identity():
    result=saved_result()
    append_execution(result, ordinal=1, target=True)
    append_execution(result, ordinal='01', target=True)
    page=previews(result)['pages']['operation']
    assert page.count('<article data-app=')==2
    assert '第1步 scroll' in page and '第01步 scroll' in page


def test_canonical_step_joins_saved_focus_and_behavior_without_changing_input():
    result=saved_result()
    append_execution(result, ordinal=1, target=True)
    scope=result['operation_frame_observations']['coverage'][0]['scope']
    result['findings']=[dict(observation_id='frame-A',
        scope=dict(scope), physical_execution_identity='physical-01',
        hypotheses=[dict(mechanism='function_load',status='supported')])]
    result['operation_frame_observations']['behavior_findings']=[dict(
        scope=dict(scope, operation_index='1'),title='SAVED_BEHAVIOR',
        target_frame_count=1,baseline_frame_count=0,target_risk_count=1,baseline_risk_count=0)]
    frames=[dict(frame_key='frame-A',app_name='app-A',test_scene_name='case-A',
        operation_ordinal='1',atom_scene_operation='scroll',
        target=dict(analysis_results=[dict(root_cause='SAVED_FUNCTION_LOAD',
            root_cause_id='function_load')]))]
    before=deepcopy((result,frames))
    page=previews(result,frame_items=frames)['pages']['operation']
    assert 'SAVED_FUNCTION_LOAD' in page and '已取证问题' in page
    assert 'SAVED_BEHAVIOR' in page
    assert page.count('<article data-app=')==1
    assert (result,frames)==before
