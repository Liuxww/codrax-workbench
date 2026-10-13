"""Whole-scope C++ execution is a substitute for the shared domain pipeline."""
import random
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace

import pytest
from perfsage.analysis import core, rules
from perfsage.analysis.decision_kernel import supports
from perfsage.analysis.decision_models import StateDecision, StateEvidence


def require_core():
    if not supports('perfsage_analyze_function_scope'):
        pytest.skip('whole-scope core not installed')


def test_whole_scope_matches_existing_accounting_and_decision(monkeypatch):
    require_core()
    rng = random.Random(304)
    entry = core.analyze_function_scope
    for paired in (False, True):
        for _ in range(100):
            rows = [dict(id=[i//2], parent_id=[rng.randrange(45)], name='函数'+str(i%7),
                start_ns=rng.randrange(100)*1_000_000, end_ns=rng.randrange(100,200)*1_000_000,
                states_ns={'running':rng.randrange(60)*1_000_000}, complete=i%7!=0,
                scheduler_coverage_complete=i%11!=0) for i in range(rng.randrange(1,80))]
            rows.extend([
                dict(id='marker',parent_id=[2],name='C|counter',start_ns=0,end_ns=200_000_000,complete=True),
                dict(id='marker2',parent_id='marker',name='S|animation',start_ns=0,end_ns=200_000_000,complete=True),
                dict(id=None,parent_id='marker2',name='匿名',start_ns=0,end_ns=30_000_000,
                     complete=True,states_ns={'running':20_000_000})])
            running = [dict(start_ns=i*1_000_000,end_ns=(i+2)*1_000_000) for i in range(0,200,3)]
            comparison = dict(status='paired' if paired else 'single', function_deltas=[
                dict(function='函数'+str(i),exclusive_running_delta_ns=rng.randrange(-5,70)*1_000_000,
                     call_delta=rng.randrange(-3,5)) for i in range(7)])
            duration = rng.randrange(1,200)*1_000_000
            policy = dict(function_load_min_running_ratio=.13)
            monkeypatch.setattr(core,'analyze_function_scope',lambda *args:None)
            expected = rules._rank_running_functions(rows,running,comparison,duration,policy)
            monkeypatch.setattr(core,'analyze_function_scope',entry)
            actual = rules._rank_running_functions(rows,running,comparison,duration,policy)
            assert actual.leaves == expected.leaves
            initial = StateDecision('function_load','candidate','original')
            assert asdict(rules._select_running_function(actual,comparison,duration,policy,initial)) == asdict(
                rules._select_running_function(expected,comparison,duration,policy,initial))


def test_packet_is_read_only_and_concurrent_results_are_independent():
    require_core()
    rows = [dict(id=1,parent_id=None,name='函数',start_ns=0,end_ns=30_000_000,
                 states_ns={'running':25_000_000},complete=True)]
    packet = core.prepare_function_scope(rows,[],{},30_000_000,{})
    assert all(not column.flags.writeable for column in (packet.calls,packet.scheduler,packet.ranks,packet.deltas))
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(core.execute_function_scope,[packet]*32))
    assert all(result.leaves == results[0].leaves for result in results)
    assert results[0].leaves[0]['running_ns'] == 25_000_000
    assert rows[0]['states_ns']['running'] == 25_000_000
    with pytest.raises(ValueError, match='packet column'):
        core.execute_function_scope(replace(packet,calls=packet.calls[:,:-1].copy()))


def test_empty_scope_and_unsupported_facts():
    require_core()
    assert core.analyze_function_scope([],[],{},1,{}).leaves == []
    assert core.analyze_function_scope([dict(id=1,name='missing',complete=True)],[],{},1,{}) is None
    row = dict(id=1,name='large',start_ns=0,end_ns=10**18,complete=True,states_ns={'running':10**18})
    assert core.analyze_function_scope([row],[],{},10**18,{}) is None


def test_complete_running_scope_matches_shared_rules(monkeypatch):
    if not supports('perfsage_analyze_running_scope'):
        pytest.skip('running scope not installed')
    rng = random.Random(828)
    entry = core.analyze_running_scope
    for paired in (False, True):
        for blocker in (False, True):
            for _ in range(75):
                observation = dict(start_ns=0,end_ns=60_000_000)
                if blocker:
                    observation['supply_judgment_scope'] = 'sleep_blocker'
                functions = [dict(id=i,parent_id=None,name='函数'+str(i),start_ns=0,end_ns=60_000_000,
                    complete=True,states_ns={'running':rng.randrange(2,20)*1_000_000}) for i in range(3)]
                resources = dict(target_running_intervals=[dict(start_ns=i*1_000_000,end_ns=(i+5)*1_000_000,cpu=i%2)
                    for i in range(0,60,10)],max_observed_cpu_frequency=rng.choice([None,0,2000]),
                    cpu_frequency_intervals=[dict(start_ns=0,end_ns=60_000_000,cpu=cpu,frequency=rng.choice([None,0,500,1500,3000])) for cpu in (0,1)],
                    interrupt_totals_ns={'irq':rng.randrange(20)*1_000_000,'softirq':rng.randrange(20)*1_000_000})
                result = dict(states_ns={'running':30_000_000},functions=functions,resource_context=resources)
                comparison = dict(status='paired' if paired else 'single',
                    resource_delta={'interrupt_delta_ns':{'irq':rng.randrange(-1,3)*1_000_000}},
                    function_deltas=[dict(function='函数'+str(i),exclusive_running_delta_ns=rng.randrange(-2,20)*1_000_000,
                                         call_delta=1) for i in range(3)])
                policy = dict(supply_threshold_ms=rng.choice([None,33.3,40]),sleep_supply_ratio_threshold=.6)
                evidence = StateEvidence(observation,result,result['states_ns'],comparison,comparison['resource_delta'],
                                         30_000_000,0,{},policy)
                initial = StateDecision('function_load','candidate','initial',candidate_impact_ns=12)
                monkeypatch.setattr(core,'analyze_running_scope',lambda *args:None)
                expected = rules._analyze_running(evidence,initial)
                monkeypatch.setattr(core,'analyze_running_scope',entry)
                actual = rules._analyze_running(evidence,initial)
                assert asdict(actual) == asdict(expected)


def test_running_counterfactual_rounding_and_overlapping_frequency_order():
    if not supports('perfsage_analyze_running_scope'):
        pytest.skip('running scope not installed')
    for duration, running_ns in ((10,7),(9,7),(12,9),(11,9)):
        for frequencies in ([dict(start_ns=0,end_ns=running_ns,cpu=0,frequency=1)],
                            [dict(start_ns=0,end_ns=running_ns,cpu=0,frequency=1),
                             dict(start_ns=2,end_ns=running_ns,cpu=0,frequency=1.5)]):
            resources=dict(target_running_intervals=[dict(start_ns=0,end_ns=running_ns,cpu=0)],
                cpu_frequency_intervals=frequencies,max_observed_cpu_frequency=2)
            result=dict(states_ns={'running':running_ns},resource_context=resources,functions=[])
            actual=core.analyze_running_scope(dict(start_ns=0,end_ns=duration),result,{},running_ns,{})
            assert actual.supply == rules._running_supply(resources,duration,running_ns)
