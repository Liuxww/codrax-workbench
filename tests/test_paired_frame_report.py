from copy import deepcopy

from perfsage.vnext.legacy_frame_matching import _reference_scope
from perfsage.vnext.legacy_report_adapter import _frame_display_name, _project_frame_trace
from perfsage.vnext.paired_frame_report import project_difference, conclusion_mode


def test_reference_uses_own_frame_identity_and_preserves_business_scope():
    target = {'scope': dict(platform='aosp', do_frame_vsync_id=154050029,
                            vsync_id=154050029, application='qq.music', operation='启动')}
    original = deepcopy(target)
    scope = _reference_scope(target, dict(_frame_platform='aosp', _vnext_vsync_id=154040121))
    assert _frame_display_name({'scope': scope}) == 'doFrame 154040121'
    assert scope['operation'] == '启动' and target == original
    assert 'vsync_id' not in scope


def _finding(frame, duration):
    return dict(start_ns=0, end_ns=duration, thread_id=7, result=dict(
        states_ns={'Running': duration}, frame_trace_window=dict(start_ns=0,
        duration_ms=duration/1e6, tracks=[dict(kind='slice', thread_key='7', events=[
            dict(id=str(frame), name='doFrame '+str(frame), start_ms=0, end_ms=duration/1e6),
            dict(id='work'+str(frame), name='work', start_ms=0, end_ms=duration/1e6)])])))


def test_unknown_root_keeps_both_charts_and_marks_their_own_events():
    target = _finding(154050029, 193_500_000)
    baseline = _finding(154040121, 2_530_000)
    target['comparison'] = dict(function_deltas=[dict(function='work', wall_delta_ns=190_970_000,
        target_wall_ns=193_500_000, baseline_wall_ns=2_530_000, target_calls=1, baseline_calls=1)])
    original = deepcopy(baseline)
    charts = _project_frame_trace(target, {'status': 'candidate', 'mechanism': 'unknown'},
                                 {'analysis_results': [{'root_cause': '原因待确认'}]}, baseline, {})
    rows = project_difference(target, baseline, charts)
    assert '190.97' in rows[0]['evidence']
    assert rows[1]['root_cause'] == 'work耗时差异'
    assert {m['id'] for m in charts['target']['evidence_events']} == {'154050029', 'work154050029'}
    assert {m['id'] for m in charts['baseline']['evidence_events']} == {'154040121', 'work154040121'}
    assert baseline == original
    assert conclusion_mode(rows) == 'target'


def test_only_confirmed_causal_difference_can_avoid_target_fallback():
    assert conclusion_mode([]) == 'target'
    assert conclusion_mode([{'status': 'supported', 'causal_claim': False}]) == 'target'
    assert conclusion_mode([{'status': 'candidate', 'causal_claim': True}]) == 'target'
    assert conclusion_mode([{'status': 'supported', 'causal_claim': True}]) == 'difference'


def test_report_falls_back_without_replacing_target_root():
    from perfsage.vnext.legacy_report_adapter import adapt
    target = _finding(10, 100_000_000)
    baseline = _finding(20, 2_000_000)
    for finding, identity, side, frame in ((target, 't', 'target', 10), (baseline, 'b', 'baseline', 20)):
        finding.update(observation_id=identity, metric_id=identity, metric_kind='jank', side=side,
                       count=1 if side == 'target' else 0,
                       scope=dict(application='test.app', platform='aosp', do_frame_vsync_id=frame))
    target['hypotheses'] = [dict(status='supported', mechanism='function_load', function='work',
        function_detail=dict(name='work', calls=1, exclusive_running_ns=90_000_000))]
    target['comparison'] = dict(baseline_observation_id='b', frame_match_status='baseline_normal')
    report = adapt(dict(findings=[target, baseline], metrics=[dict(metric_id='t', metric_kind='jank',
        side='target', count=1, scope=target['scope'])], groups=[dict(id='g', status='supported',
        mechanism='function_load', members=['t'], affected_metric_count=1)], formal_groups=[],
        ledgers=dict(overall=dict(target=1, baseline=0))))
    frame = report['frame']['items'][0]
    assert frame['conclusion_mode'] == 'target' and frame['difference_results'] == []
    assert frame['target']['analysis_results'][0]['root_cause'] == 'work高负载'
    assert frame['comparison_measurements'][0]['causal_claim'] is False
    assert frame['baseline']['frame_display_name'] == 'doFrame 20'
