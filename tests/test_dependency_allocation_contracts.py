"""Compatibility and conservation at attributed-blocker and IO boundaries."""
import ast
from copy import deepcopy
import hashlib
import json
from pathlib import Path

from perfsage.analysis import rules





def input_cases():
    cases = {}
    for semantics, main, worker in [('linux_sched_lower_number_is_higher', 110, 120),
                                    ('higher_number_is_higher', 80, 60),
                                    ('higher_number_is_higher', 60, 80),
                                    (None, 80, 60), ('unknown', 80, 60),
                                    ('higher_number_is_higher', None, 60),
                                    ('higher_number_is_higher', 80, None)]:
        for rows in ([], [dict(scheduler_priority=worker, duration_ns=2_000_000),
                          dict(scheduler_priority=None, duration_ns=40_000_000)]):
            identity='sleep/%s/%s/%s/%s' % (semantics, main, worker, len(rows))
            blocker = dict(thread_id=20, thread_name='binder:100_2', contribution_ns=20_000_000,
                representative_segment={'blocked_function': 'postAndWait'},
                segment_contributions=[{}], intervals=[dict(start_ns=0, end_ns=20_000_000)],
                result=dict(states_ns={'runnable': 15_000_000, 'sleep': 5_000_000},
                    resource_context=dict(priority_semantics=semantics, target_scheduler_priority=worker,
                                          target_runnable_priority_durations=rows)))
            result = dict(states_ns={'sleep': 20_000_000}, resource_context=dict(
                priority_semantics=semantics, target_scheduler_priority=main),
                sleep_investigation={'top_blocker': blocker})
            observation = dict(observation_id=identity, thread_id=10, start_ns=0, end_ns=20_000_000)
            cases[identity]=(observation, result, {'allowed_thread_ids': [10]}, None)
    for weights in ((None, None, None), (2, 1, 1), (True, 0, '3')):
        name='io/weights/'+str(weights)
        intervals=[dict(start_ns=0, end_ns=7), dict(start_ns=0, end_ns=7), dict(start_ns=20, end_ns=25)]
        requests=[dict(dev='123:456', ino='0x123', page_count=weights[0], io_state_intervals=intervals),
                  dict(conversion=dict(status='mapped', mapped={'path': 'b.jpg'}),
                       page_count=weights[1], io_state_intervals=intervals[:1]),
                  dict(page_count=weights[2], io_state_intervals=intervals[:1])]
        observation=dict(observation_id=name, thread_id=10, start_ns=0, end_ns=30)
        result=dict(states_ns={'io': 12}, kernel_wait_context={'io_requests': requests})
        cases[name]=(observation, result, None, None)
    return cases


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(',', ':')).encode('utf-8')).hexdigest()


def test_complete_dependency_outputs_match_pre_refactor_baseline():
    expected=json.loads(Path(__file__).with_name('fixtures').joinpath(
        'dependency_allocation_refactor_golden.json').read_text(encoding='utf-8'))
    cases=input_cases()
    assert cases.keys()==expected.keys()
    for name,args in cases.items():
        assert digest(rules.analyze_observation(*args))==expected[name], name









def test_detail_projection_does_not_decide_roots_or_query_facts():
    tree=ast.parse(Path(rules.__file__).read_text(encoding='utf-8'))
    forbidden={'analyze_observation','runnable_dependency_cause','query_snapshot','_parse_source'}
    for name in ('_build_sleep_detail','_prepare_io_allocation'):
        function=next(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name==name)
        calls={node.func.id for node in ast.walk(function)
               if isinstance(node,ast.Call) and isinstance(node.func,ast.Name)}
        assert not calls.intersection(forbidden), name
