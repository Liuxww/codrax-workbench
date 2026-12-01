"""Synthetic operation inputs. No raw Trace, resource evidence or model is required."""
from copy import deepcopy

import pytest

from perfsage.vnext.operation_behavior_report import render_behavior
from perfsage.vnext.operation_execution_flow import (
    limit_to_comparable_flow, resolve_operation_reference, review_execution_flow,
)
from perfsage.vnext.operation_ledger import render_sections

from test_operation_behavior import _app_capture
from test_operation_execution_flow import aligned_events, make_plan


@pytest.mark.parametrize('outside', [False, True])
def test_operation_time_coverage_ignores_asymmetric_applications(outside):
    plan = make_plan()
    plan.operation['app_name'] = 'app.A'
    target = next(row for row in plan.operation_scopes if row['source_id']=='shared-target')
    baseline = next(row for row in plan.operation_scopes if row['source_id']=='shared-baseline')
    baseline['application_name'] = 'app.A'
    # The A-labelled interval is outside this capture. B identifies the active
    # interval of the same named operation in the same execution.
    target['application_name'] = 'app.B'
    plan.operation_scopes.append(dict(target,application_name='app.A',
                                      start_us=target['start_us']+1000,end_us=target['end_us']+1000))
    if outside:
        target['start_us'] += 2000
        target['end_us'] += 2000
    flow = review_execution_flow(plan, None, high_level_behavior=True)
    execution = next(item for item in flow['executions'] if item['execution_id']=='shared')
    gaps = execution['coverage_gaps'].get('target', {})
    summary, details = render_sections(operation=plan.operation, execution_flow=flow)
    assert ('操作窗口在 Trace 覆盖范围之外' in summary + details) == outside
    if outside:
        assert gaps['shared-target']=='operation_outside_trace'
    else:
        assert execution['observed_windows']['shared-target']==(
            target['start_us']*1000,target['end_us']*1000)
        assert 'operation_outside_trace' not in gaps.values()


@pytest.mark.parametrize('platform', ['aosp', 'harmony', 'guest'])
@pytest.mark.parametrize('coverage', ['complete', 'partial', 'outside'])
def test_losing_reference_coverage_changes_only_the_affected_execution(platform, coverage):
    plan = make_plan()
    for source in plan.sources.values():
        source['platform'] = platform
    baseline = plan.sources['shared-baseline']
    if coverage == 'partial':
        baseline['trace_end_ns'] -= 1000
    elif coverage == 'outside':
        baseline['trace_start_ns'] += 100000
        baseline['trace_end_ns'] += 100000

    flow = review_execution_flow(plan, aligned_events)
    shared, target_only = flow['executions']
    assert target_only['execution_id'] == 'target-only'
    assert shared['counts']['target'] == 1
    if coverage == 'outside':
        assert not flow['windows']
        assert shared['coverage_gaps']['baseline']['shared-baseline'] == 'operation_outside_trace'
    else:
        assert shared['comparable_counts'] == {'target': 1, 'baseline': 1}
        scoped = limit_to_comparable_flow(plan, flow)
        assert scoped.candidates == {'shared-target': 'shared-baseline'}
        assert bool(shared['coverage_gaps'].get('baseline')) == (coverage == 'partial')
    summary, details = render_sections(operation=plan.operation, execution_flow=flow)
    assert '2 比 1' in summary
    assert 'shared' in details and 'target-only' in details


@pytest.mark.parametrize('layer', ['android', 'harmony', 'guest'])
@pytest.mark.parametrize('separation', ['none', 'occurrence', 'execution', 'range', 'layer'])
def test_complementary_application_observations_merge_only_in_the_same_scope(layer, separation):
    scope = dict(execution_id='159.1', occurrence=1,
                 paired_sources={'target': 'T', 'baseline': 'B'},
                 operation_windows={'T': (0, 10), 'B': (20, 30)},
                 observed_windows={'T': (0, 10), 'B': (20, 30)})
    rows = []
    for side_observed in ('target', 'baseline'):
        captures = []
        for side in ('target', 'baseline'):
            apps = [dict(application='app.A', layer=layer, role='foreground_candidate')] if side == side_observed else []
            captures.append(dict(side=side, applications=apps))
        rows.append(dict(deepcopy(scope), behavior=dict(captures=captures, application_difference=False,
                                                      order_difference=False, event_differences=[])))
    if separation == 'occurrence':
        rows[1]['occurrence'] = 2
    elif separation == 'execution':
        rows[1]['execution_id'] = '150.1'
    elif separation == 'range':
        rows[1]['observed_windows']['B'] = (25, 30)
    elif separation == 'layer':
        rows[1]['behavior']['captures'][1]['applications'][0]['layer'] = 'host'

    checks = []
    assert not render_behavior(rows, application_checks=checks, comparison_details=[])
    if separation == 'none':
        assert len(checks) == 1 and '目标 app.A，基线 app.A' in checks[0]
    else:
        assert len(checks) == 2
        assert all('待核实' in note and '目标 app.A，基线 app.A' not in note for note in checks)


@pytest.mark.parametrize('layer', ['android', 'harmony', 'guest'])
def test_two_apps_on_both_sides_preserve_observed_switches_without_claiming_mismatch(layer):
    opening = ('app.A', 1, [(1, 'resume', 'First', 'lifecycle')])
    ending = ('app.B', 2, [(3, 'resume', 'Next', 'lifecycle')])
    captures = [_app_capture(side, start, layer, opening, ending)
                for side, start in [('target', 0), ('baseline', 100000)]]
    rows = [dict(execution_id='159.1', behavior=dict(captures=captures, application_difference=False,
                 order_difference=False, event_differences=[]))]
    checks = []
    notes = render_behavior(rows, application_checks=checks, comparison_details=[])
    assert not notes
    assert len(checks) == 1
    assert '目标 app.A、app.B，基线 app.A、app.B' in checks[0]
    assert '目标观测到应用切换' in checks[0] and '基线观测到应用切换' in checks[0]


@pytest.mark.parametrize('baseline,available', [(0, True), (None, False)])
def test_no_aligned_windows_distinguishes_known_zero_from_missing_count(baseline, available):
    plan = make_plan()
    flow = review_execution_flow(plan, lambda *args: None)
    operation = dict(plan.operation, target_count=2, baseline_count=baseline,
                     count_comparison_available=available)
    summary, _ = render_sections(operation=operation, execution_flow=flow)
    assert not flow['windows']
    assert ('2 比 0' in summary) == available
    assert ('比基线多 2 帧' in summary) == available
    if not available:
        assert '目标 2 帧' in summary


def test_one_to_many_reference_survives_missing_behavior_anchors_without_becoming_strict():
    plan = make_plan()
    target = 'shared-target'
    baseline = 'shared-baseline'
    first = dict(source_id=baseline, execution_id='shared', frame_id=12, state=0,
                 thread_id=7, start_ns=103000, end_ns=105000)
    second = dict(first, frame_id=13, state=1, start_ns=106000, end_ns=108000)
    outside = dict(first, frame_id=14, start_ns=150000, end_ns=152000)
    another_run = dict(first, frame_id=15, execution_id='another-run')
    plan.saved_operation_references = {target: [first, second, dict(first), outside, another_run]}
    flow = review_execution_flow(plan, None, high_level_behavior=True)
    scoped = limit_to_comparable_flow(plan, flow, allow_reference_work=True)
    assert not flow['windows'] and not scoped.candidates
    assert set(scoped.reference_frames) == set(plan.targets)

    scope, controls, receipt = resolve_operation_reference(scoped, target, plan.rows[target], None, 'shared')
    assert scope['windows'][baseline] == (101000, 131000)
    assert controls == [first, second]
    assert receipt['level'] == 'saved_operation_frames'
    assert {row['frame_id']: row['reason'] for row in receipt['unused_candidates']} == {
        14: 'outside_covered_operation_occurrence', 15: 'different_execution_or_side',
    }
