from copy import deepcopy
import pytest

from perfsage.vnext.legacy_report_adapter import _frame_display_name, _project_frame_trace
from perfsage.vnext.paired_frame_report import conclusion_mode


@pytest.mark.parametrize('valid',[True,False])
def test_measurement_locator_accepts_verified_completed_frame_results(valid):
    from perfsage.vnext.paired_frame_report import project_comparison_measurements
    reference=dict(schema='completed-frame-result-reference/1',path='completed-frames.sqlite',
        unit_identity='unit',request_identity='a'*64,header_sha256='b'*64 if valid else 'invalid')
    value=project_comparison_measurements(dict(comparison_contract=dict(comparison_measurements=dict(
        schema='comparison-measurements/1',causal_claim=False,unit_refs=[dict(unit_ref='unit',
        status='measured',asset_ref=reference,section='/analysis/comparison_contract/comparison_measurements')]))))
    assert value['unit_refs'][0]['status']==('measured' if valid else 'unavailable')
    assert value['unit_refs'][0]['asset_ref']==(reference if valid else None)




def _finding(frame, duration):
    return dict(start_ns=0, end_ns=duration, thread_id=7, result=dict(
        states_ns={'Running': duration}, frame_trace_window=dict(start_ns=0,
        duration_ms=duration/1e6, tracks=[dict(kind='slice', thread_key='7', events=[
            dict(id=str(frame), name='doFrame '+str(frame), start_ms=0, end_ms=duration/1e6),
            dict(id='work'+str(frame), name='work', start_ms=0, end_ms=duration/1e6)])])))


def test_unknown_root_keeps_both_charts_without_observational_delta_marks():
    from perfsage.vnext.paired_frame_report import project_causes
    target = _finding(154050029, 193_500_000)
    baseline = _finding(154040121, 2_530_000)
    target['comparison'] = dict(function_deltas=[dict(function='work', wall_delta_ns=190_970_000,
        target_wall_ns=193_500_000, baseline_wall_ns=2_530_000, target_calls=1, baseline_calls=1)])
    original = deepcopy(baseline)
    charts = _project_frame_trace(target, {'status': 'candidate', 'mechanism': 'unknown'},
                                 {'analysis_results': [{'root_cause': '原因待确认'}]}, baseline, {})
    before = deepcopy(charts)
    rows = project_causes(target, charts)
    assert rows == []
    assert charts == before
    for side in ('target', 'baseline'):
        assert charts[side]['tracks']
        assert not any('两帧差异' in mark.get('label', '') or '耗时差异' in mark.get('label', '')
                       for mark in charts[side].get('evidence_events', []))
    assert baseline == original
    assert conclusion_mode(rows) == 'target'


def test_only_confirmed_causal_difference_can_avoid_target_fallback():
    assert conclusion_mode([]) == 'target'
    assert conclusion_mode([{'status': 'supported', 'causal_claim': False}]) == 'target'
    assert conclusion_mode([{'status': 'candidate', 'causal_claim': True}]) == 'target'
    assert conclusion_mode([{'status': 'supported', 'causal_claim': True}]) == 'difference'


@pytest.mark.parametrize('baseline_jank', [False, True])
def test_report_falls_back_without_replacing_target_root(baseline_jank):
    from perfsage.vnext.legacy_report_adapter import adapt
    target = _finding(10, 100_000_000)
    baseline = _finding(20, 2_000_000)
    for finding, identity, side, frame in ((target, 't', 'target', 10), (baseline, 'b', 'baseline', 20)):
        finding.update(observation_id=identity, metric_id=identity, metric_kind='jank', side=side,
                       count=1 if side == 'target' else 0,
                       scope=dict(application='test.app', platform='aosp', do_frame_vsync_id=frame))
    target['hypotheses'] = [dict(status='supported', mechanism='function_load', function='work',
        function_detail=dict(name='work', calls=1, exclusive_running_ns=90_000_000))]
    baseline['count'] = int(baseline_jank)
    target['comparison'] = dict(baseline_observation_id='b',
                               frame_match_status='baseline_jank' if baseline_jank else 'baseline_normal')
    baseline['hypotheses'] = [dict(status='supported', mechanism='function_load', function='baseline_work',
        function_detail=dict(name='baseline_work', calls=1, exclusive_running_ns=1_000_000))]
    original = deepcopy((target, baseline))
    report = adapt(dict(findings=[target, baseline], metrics=[dict(metric_id='t', metric_kind='jank',
        side='target', count=1, scope=target['scope'])], groups=[dict(id='g', status='supported',
        mechanism='function_load', members=['t'], affected_metric_count=1)], formal_groups=[],
        ledgers=dict(overall=dict(target=1, baseline=0))))
    frame = report['frame']['items'][0]
    assert frame['conclusion_mode'] == 'target' and frame['difference_results'] == []
    assert frame['target']['analysis_results'][0]['root_cause'] == 'work高负载'
    assert 'comparison_measurements' not in frame
    assert frame['baseline']['frame_display_name'] == 'doFrame 20'
    assert frame['baseline']['analysis_results'][0]['root_cause'] == 'baseline_work高负载'
    assert (target, baseline) == original


def test_baseline_display_keeps_saved_primary_without_mutating_facts():
    from perfsage.vnext.legacy_report_adapter import _saved_frame_conclusions
    finding = dict(observation_id='baseline', thread_id=7, start_ns=0, end_ns=100_000_000,
        hypotheses=[dict(status='supported', mechanism='function_load', function='baseline_work',
            function_detail=dict(name='baseline_work', calls=1, exclusive_running_ns=50_000_000))])
    original = deepcopy(finding)
    rows = _saved_frame_conclusions(finding)
    assert rows[0]['root_cause'] == 'baseline_work高负载'
    assert rows[0]['rank'] == 1 and '50.00' in rows[0]['evidence']
    assert finding == original
    assert _saved_frame_conclusions(dict(observation_id='empty', hypotheses=[])) == []


def test_native_difference_keeps_state_order_and_formats_saved_competitor():
    from perfsage.vnext.paired_frame_report import project_causes
    from perfsage.vnext.legacy_report_adapter import _ordered_difference_causes
    causes = [dict(mechanism='cpu_scheduling_delay', root_cause_id='cpu_scheduling_delay',
                   status='supported', causal_claim=True, state='runnable',
                   impact_duration_ns=100, target_contribution_ns=200,
                   baseline_contribution_ns=100, contribution_delta_ns=100,
                   priority_detail=dict(competitors=[dict(thread_name='Worker', running_ns=200,
                       baseline_running_ns=100, running_delta_ns=100)])),
              dict(mechanism='function_load', root_cause_id='function_load', function='Added',
                   status='supported', causal_claim=True, state='running',
                   impact_duration_ns=200, target_contribution_ns=200,
                   baseline_contribution_ns=0, contribution_delta_ns=200)]
    finding = dict(comparison=dict(investigation=dict(schema='native-frame-difference/1', causes=causes)))
    original = deepcopy(finding)
    assert _ordered_difference_causes(finding, dict(problem_overview_enabled=True)) == causes
    projected = project_causes(finding, {})
    assert [row['mechanism'] for row in projected] == ['cpu_scheduling_delay', 'function_load']
    assert '竞争线程 Worker' in projected[0]['evidence']
    assert projected[1]['root_cause'] == 'Added高负载'
    assert finding == original
