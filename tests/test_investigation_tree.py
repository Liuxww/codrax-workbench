"""Native dependency traversal preserves the public investigation contract."""
from copy import deepcopy
import pytest
from perfsage.analysis import explanations, investigation_tree, mechanism_kernel, supplementary_kernel, scenario_kernel
from perfsage.analysis.decision_kernel import supports

MS = 1_000_000


@pytest.fixture(autouse=True)
def native_required():
    if not supports('perfsage_analyze_investigation_tree'):
        pytest.skip('investigation tree kernel not installed')


def finding():
    worker = dict(start_time_us=0, end_time_us=100_000,
                  states_ns={'running': 100*MS})
    row = dict(family='task', id='task', evidence_refs=['trace:1'],
               relationship=dict(kind='await_result', waiting_thread_id=10,
                                 identity='task', intervals=[dict(start_ns=0, end_ns=100*MS)]),
               submitted_ns=0, ready_ns=10*MS, start_ns=20*MS, end_ns=90*MS,
               worker_tid=20, worker_results=[worker], worker_states=[])
    return dict(thread_id=10, start_ns=0, end_ns=100*MS,
                result=dict(scenario_evidence={'records': [row]}))


@pytest.mark.parametrize('depth', [0, 1, 3])
@pytest.mark.parametrize('contribution', [0, MS//2, 50*MS])
def test_dependency_outputs_match_oracle(monkeypatch, depth, contribution):
    current = finding()
    child = finding()['result']
    current['result']['sleep_investigation'] = dict(blocker_ranking=[
        dict(thread_id=30, contribution_ns=contribution, result=child)])
    before = deepcopy(current)
    policy = {'explanation_max_depth': depth}
    actual = explanations.investigate(current, policy, include_existing=False)
    monkeypatch.setattr(investigation_tree, 'analyze', lambda *a, **k: None)
    assert actual == explanations.investigate(current, policy, include_existing=False)
    assert current == before


def test_projection_is_nonrecursive(monkeypatch):
    current = finding()
    original = explanations._investigate_scope
    level = [0]
    visited = []
    def project(*args, **kwargs):
        level[0] += 1
        assert level[0] == 1
        visited.append(args[0]['thread_id'])
        try:
            return original(*args, **kwargs)
        finally:
            level[0] -= 1
    monkeypatch.setattr(explanations, '_investigate_scope', project)
    value = investigation_tree.analyze(current, {}, False, 0, project)
    assert value is not None
    assert visited == [20, 10]


def test_precomputed_modules_are_not_reexecuted(monkeypatch):
    def unexpected(*args, **kwargs):
        raise AssertionError('projection repeated a prepared numeric investigation')
    for module in (mechanism_kernel, supplementary_kernel, scenario_kernel):
        monkeypatch.setattr(module, 'execute', unexpected)
    assert investigation_tree.analyze(finding(), {}, False, 0, explanations._investigate_scope) is not None


@pytest.mark.parametrize('mutation', [
    {'end_ns': 0},
    {'result': {'thread_identity': {'status': 'multiple_incarnations'}}},
])
def test_early_guards_match_oracle(monkeypatch, mutation):
    current = finding()
    current.update(mutation)
    actual = explanations.investigate(current, include_existing=False)
    monkeypatch.setattr(investigation_tree, 'analyze', lambda *a, **k: None)
    assert actual == explanations.investigate(current, include_existing=False)
