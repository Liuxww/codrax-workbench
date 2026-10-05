"""State policy characterization captured from the saved pre-refactor rules."""
import ast
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

from perfsage.analysis import rules, decision_models
from perfsage.analysis.decision_models import StateEvidence, StateDecision


def input_cases():
    cases = {}

    def add(name, result, *, comparison=None, constraints=None, policy=None):
        observation = dict(observation_id=name, thread_id=10, start_ns=0, end_ns=20_000_000,
                           comparison=comparison or {}, evidence_refs=['trace'])
        cases[name] = (observation, result, constraints, policy)

    running = dict(states_ns={'running': 20_000_000}, functions=[dict(name='decodeImage',
        complete=True, start_ns=0, end_ns=20_000_000, states_ns={'running': 20_000_000})])
    add('running/load', deepcopy(running))
    add('running/no_leaf', dict(states_ns={'running': 20_000_000}))
    add('running/small_leaf', deepcopy(running), policy={'function_load_min_duration_ms': 30})
    supply = deepcopy(running)
    supply['resource_context'] = dict(
        target_running_intervals=[dict(cpu=0, start_ns=0, end_ns=20_000_000)],
        cpu_frequency_intervals=[dict(cpu=0, start_ns=0, end_ns=20_000_000, frequency=500)],
        max_observed_cpu_frequency=1000, interrupt_totals_ns={'irq': 15_000_000})
    add('running/supply_before_irq', supply, policy={'supply_threshold_ms': 15})
    add('running/irq_before_leaf', deepcopy(supply))
    add('running/paired_no_irq_increment', deepcopy(supply), comparison=dict(status='paired',
        state_delta_ns={'running': 10_000_000}, function_deltas=[dict(function='decodeImage',
        exclusive_running_delta_ns=10_000_000, call_delta=1)]))
    for name, delta in [('limit', {'median_cpu_max_limit_delta': -100}),
                        ('frequency', {'median_cpu_frequency_delta': -200}), ('missing', {})]:
        add('runnable/' + name, dict(states_ns={'runnable': 20_000_000}),
            comparison=dict(status='paired', state_delta_ns={'runnable': 10_000_000},
                            resource_delta=delta))
    add('runnable/low_priority', dict(states_ns={'runnable': 20_000_000}, resource_context=dict(
        target_runnable_priority_durations=[dict(scheduler_priority=125, duration_ns=20_000_000)])),
        policy={'low_priority_threshold': 120})
    for name, result in [('no_segments', dict(states_ns={'sleep': 20_000_000})),
                         ('no_owner', dict(states_ns={'sleep': 20_000_000},
                                           sleep_investigation={'segments': [{'start_ns': 0}]}))]:
        add('sleep/' + name, result)
    blocker = dict(thread_id=20, thread_name='binder:100_2', contribution_ns=20_000_000,
        result=dict(states_ns={'running': 20_000_000}, functions=deepcopy(running['functions'])))
    sleeping = dict(states_ns={'sleep': 20_000_000}, sleep_investigation=dict(top_blocker=blocker,
                    segments=[dict(start_ns=0, end_ns=20_000_000)]))
    add('sleep/function_dependency', deepcopy(sleeping))
    add('sleep/exclude_nested_load', deepcopy(sleeping), constraints={'exclude_mechanisms': ['function_load']})
    java = deepcopy(sleeping)
    java['functions'] = [dict(name='monitor contention at Reader.java:42', start_ns=0, end_ns=20_000_000)]
    add('sleep/java_before_dependency', java)
    add('d/merged_caller', dict(states_ns={'d': 20_000_000}, kernel_wait_context=dict(blocked_reasons=[
        dict(caller='wait+0x10', wait_start_ns=0, wait_end_ns=10_000_000),
        dict(caller='wait+0x20', wait_start_ns=5_000_000, wait_end_ns=20_000_000),
        dict(caller='excluded', io_wait=1, duration_ns=30_000_000)])))
    add('d/no_caller', dict(states_ns={'d': 20_000_000}))
    requests = [dict(dev='123:456', ino='0x123', page_count=3,
                     io_state_intervals=[dict(start_ns=0, end_ns=20_000_000)]),
                dict(conversion=dict(status='mapped', mapped={'display_name': 'reader.jpg'}),
                     page_count=1, io_state_intervals=[dict(start_ns=0, end_ns=20_000_000)])]
    add('io/weighted_shared_interval', dict(states_ns={'io': 20_000_000},
                                          kernel_wait_context={'io_requests': requests}))
    add('io/no_identity', dict(states_ns={'io': 20_000_000}, kernel_wait_context={'io_requests': [
        dict(io_state_intervals=[dict(start_ns=0, end_ns=20_000_000)])]}))
    add('guard/thread', deepcopy(running), constraints={'allowed_thread_ids': [20]})
    add('guard/identity', dict(running, thread_identity={'status': 'multiple_incarnations'}))
    add('guard/scheduler', {})
    add('guard/no_positive_pair', deepcopy(running), comparison=dict(status='paired', state_delta_ns={'running': 0}))
    add('guard/mechanism', deepcopy(running), constraints={'exclude_mechanisms': ['function_load']})
    return cases


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(',', ':')).encode('utf-8')).hexdigest()


@pytest.mark.parametrize('status', ['paired', 'cohort'])
@pytest.mark.parametrize('delta', [0, -1_000_000])
def test_runnable_without_positive_comparison_delta_remains_insufficient(status, delta):
    observation = dict(observation_id='same-runnable-frame', thread_id=10,
                       start_ns=0, end_ns=20_000_000, evidence_refs=['trace'],
                       comparison=dict(status=status, state_delta_ns={'runnable': delta}))
    hypotheses, _, _ = rules.analyze_observation(
        observation, dict(states_ns={'runnable': 20_000_000}))
    primary = hypotheses[0]
    assert primary['mechanism'] == 'unknown'
    assert primary['status'] == 'insufficient'
    assert primary['observed_ns'] == 0
    assert primary['priority_detail'] is None


def test_complete_outputs_match_pre_refactor_rules():
    expected = json.loads(Path(__file__).with_name('fixtures').joinpath(
        'state_decision_refactor_golden.json').read_text(encoding='utf-8'))
    cases = input_cases()
    assert cases.keys() == expected.keys()
    for name, args in cases.items():
        assert digest(rules.analyze_observation(*args)) == expected[name], name


def test_analysis_preserves_input_evidence():
    for name, args in input_cases().items():
        before = deepcopy(args)
        rules.analyze_observation(*args)
        assert args == before, name


@pytest.mark.parametrize('name', ['guard/thread', 'guard/identity', 'guard/scheduler', 'guard/no_positive_pair'])
def test_guards_stop_before_state_strategy(monkeypatch, name):
    def forbidden(*args):
        pytest.fail('guarded observation reached a state strategy')
    monkeypatch.setattr(rules, '_analyze_state', forbidden)
    hypotheses, records, optimization = rules.analyze_observation(*input_cases()[name])
    assert hypotheses[0]['status'] == 'insufficient'
    assert optimization is None
    assert records


def test_non_inheriting_falsey_strategy_can_replace_running_policy():
    observation, result, _, _ = input_cases()['running/load']
    evidence = StateEvidence(observation, result, result['states_ns'], {}, {}, 20_000_000, 0, {}, {})
    initial = StateDecision('function_load', 'candidate', 'running')
    expected = rules._analyze_state('running', evidence, initial)
    seen = []

    class Strategy:
        def __bool__(self):
            return False

        def __call__(self, supplied, candidate):
            seen.append(supplied)
            return rules._analyze_running(supplied, candidate)

    actual = rules._analyze_state('running', evidence, initial, [('running', Strategy())])
    assert actual == expected
    assert seen == [evidence]
    assert seen[0].result is result
    with pytest.raises(KeyError):
        rules._analyze_state('running', evidence, initial, [])


def test_state_models_and_strategies_have_no_query_backend_or_report_dependency():
    tree = ast.parse(Path(decision_models.__file__).read_text(encoding='utf-8'))
    assert {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)} <= {'dataclasses', 'typing'}
    tree = ast.parse(Path(rules.__file__).read_text(encoding='utf-8'))
    forbidden = {'query_snapshot', '_parse_source', 'snapshot', 'adapt', 'render', 'Catalog'}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name.startswith('_analyze_'):
            calls = {call.func.id for call in ast.walk(node)
                     if isinstance(call, ast.Call) and isinstance(call.func, ast.Name)}
            assert not calls.intersection(forbidden), node.name
