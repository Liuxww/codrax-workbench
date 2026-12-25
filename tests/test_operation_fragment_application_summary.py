import pytest

from perfsage.vnext.operation_behavior_report import application_mismatch_evidence, render_behavior


def capture(side, source, start, applications, layer='guest'):
    return dict(side=side, source_id=source, start_ns=start, end_ns=start+5,
                applications=[dict(application=app, layer=layer, role='foreground_candidate')
                              for app in applications])


@pytest.mark.parametrize('legacy', [False, True])
def test_complementary_fragments_are_one_observation_per_execution_instance(legacy):
    first = [capture('target','target-1',10,['A']), capture('baseline','base-1',100,[])]
    second = [capture('target','target-2',20,[]), capture('baseline','base-2',120,['A'])]
    separate = [capture('target','target-3',30,['B']), capture('baseline','base-3',150,[])]
    executions = []
    for occurrence,parts in [(1,[first, second]), (2,[separate])]:
        item = dict(execution_id='E1', occurrence=occurrence)
        if legacy:
            item['fragment_comparisons'] = [dict(execution_id='E1', behavior=dict(captures=part))
                                            for part in parts]
        else:
            item['operation_captures'] = [row for part in parts for row in part]
        executions.append(item)
    checks, details = [], []
    assert not render_behavior(executions, application_checks=checks, comparison_details=details)
    assert not details
    assert len(checks)==2
    assert '目标 A，基线 A' in checks[0] and '待核实' not in checks[0]
    assert all(name in checks[0] for name in ('target-1','target-2','base-1','base-2'))
    assert '目标 B，基线 待核实' in checks[1] and 'target-1' not in checks[1]


@pytest.mark.parametrize('layer', ['harmony', 'guest', 'android'])
def test_capture_only_fragment_preserves_observations_and_peer_comparison(layer):
    old = dict(execution_id='E1', behavior=dict(captures=[
        capture('target', 't1', 10, ['A'], layer), capture('baseline', 'b1', 20, ['A'], layer)]))
    compared = dict(execution_id='E1', behavior=dict(captures=[], application_difference=False,
                                                   order_difference=True, event_differences=[]))
    executions = [dict(execution_id='E1', fragment_comparisons=[old, compared])]
    checks, details = [], []
    assert not render_behavior(executions, application_checks=checks, comparison_details=details)
    assert len(checks) == 1 and f'目标 A，基线 A（{layer}）' in checks[0]
    assert len(details) == 1 and '共同事件发生顺序不同' in details[0]
    assert not list(application_mismatch_evidence(executions))
    assert list(application_mismatch_evidence(executions, check_shared=True)) == [compared]


def test_multisegment_multiple_apps_stay_observed_without_inferred_switch():
    item = dict(execution_id='E1', operation_captures=[
        capture('target','t1',1,['A']),capture('target','t2',9,['B']),
        capture('baseline','b1',11,['A']),capture('baseline','b2',19,['B'])])
    checks = []
    assert not render_behavior([item], application_checks=checks, comparison_details=[])
    assert len(checks)==1 and '目标 A、B，基线 A、B' in checks[0]
    assert '待核实' not in checks[0] and '应用切换' not in checks[0]
