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


def test_blocker_recursion_borrows_functions_and_preserves_parent_constraints():
    args=next(iter(input_cases().values()))
    observation,result,_,_=args
    top=result['sleep_investigation']['top_blocker']
    top['result']['functions']=[{'name': 'work'}]
    original=deepcopy(top)
    constraints={'allowed_thread_ids': [10], 'exclude_mechanisms': ['function_load'], 'extra': 7}
    policy={'sleep_supply_ratio_threshold': .6}
    seen=[]

    class Analyzer:
        def __bool__(self):
            return False

        def __call__(self, child, facts, supplied_constraints=None, supplied_policy=None):
            seen.append((child,facts,supplied_constraints,supplied_policy))
            return [dict(status='candidate', mechanism='unknown', reason='first'),
                    dict(status='supported', mechanism='cpu_scheduling_delay', reason='second')], [], None

    blocker=rules._analyze_sleep_blocker(observation,top,constraints,policy,Analyzer())
    child,facts,received,received_policy=seen[0]
    assert child is facts
    assert child['thread_id']==20 and child['end_ns']==top['contribution_ns']
    assert child['supply_judgment_scope']=='sleep_blocker'
    assert received=={'exclude_mechanisms': ['function_load'], 'extra': 7}
    assert received_policy is policy
    assert blocker.result['functions'] is top['result']['functions']
    assert blocker.states['sleep']==5_000_000 and blocker.cause['reason']=='second'
    assert top==original and constraints['allowed_thread_ids']==[10]


def test_io_budget_counts_missing_identity_and_deduplicates_request_intervals():
    args=input_cases()['io/weights/(2, 1, 1)']
    requests=args[1]['kernel_wait_context']['io_requests']
    original=deepcopy(requests)
    allocation=rules._prepare_io_allocation(requests)
    assert len(allocation.interval_members[(0,7)])==3
    assert len(allocation.interval_members[(20,25)])==1
    rules._allocate_io_impact(allocation.by_file, allocation.interval_members)
    rows=rules._rank_io_files(allocation.by_file)
    by_file={row['file']: row for row in rows}
    # Seven units split as 3 + 2 + 2; the missing file retains its share.
    assert by_file['dev 123:456 ino 0x123']['impact_duration_ns']==3+5
    assert by_file['b.jpg']['impact_duration_ns']==2
    assert sum(row['impact_duration_ns'] for row in rows)==10
    assert all(row['count']==1 for row in rows)
    assert requests==original


def test_io_integer_rounding_conserves_all_identified_interval_budgets():
    for duration in (1,2,3,7,101):
        for weights in ((1,1,1),(3,1,2),(11,5,1)):
            requests=[dict(dev='123:456',ino=str(index),page_count=weight,
                io_state_intervals=[dict(start_ns=0,end_ns=duration)])
                for index,weight in enumerate(weights)]
            allocation=rules._prepare_io_allocation(requests)
            rules._allocate_io_impact(allocation.by_file, allocation.interval_members)
            rows=rules._rank_io_files(allocation.by_file)
            assert sum(row['impact_duration_ns'] for row in rows)==duration
            assert all(row['impact_duration_ns']>=0 for row in rows)


def test_file_metadata_retains_first_identity_and_any_page_marker():
    interval=[dict(start_ns=0,end_ns=7)]
    raw=dict(dev='123:456',ino='0x123',io_state_intervals=interval)
    mapped=dict(conversion=dict(status='mapped',mapped={'display_name': 'dev 123:456 ino 0x123'}),
                page_count=True,io_state_intervals=interval)
    for requests,identity in (([raw,mapped],'raw_dev_ino'),([mapped,raw],'converted_path')):
        allocation=rules._prepare_io_allocation(requests)
        rules._allocate_io_impact(allocation.by_file,allocation.interval_members)
        row=rules._rank_io_files(allocation.by_file)[0]
        assert row['file_identity_kind']==identity
        assert row['count']==2 and row['impact_duration_ns']==7
        assert row['estimation_method']=='io_interval_weighted_by_folio_pages'


def test_detail_projection_does_not_decide_roots_or_query_facts():
    tree=ast.parse(Path(rules.__file__).read_text(encoding='utf-8'))
    forbidden={'analyze_observation','runnable_dependency_cause','query_snapshot','_parse_source'}
    for name in ('_build_sleep_detail','_prepare_io_allocation','_allocate_io_impact','_rank_io_files'):
        function=next(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name==name)
        calls={node.func.id for node in ast.walk(function)
               if isinstance(node,ast.Call) and isinstance(node.func,ast.Name)}
        assert not calls.intersection(forbidden), name
