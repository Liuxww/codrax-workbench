"""Native policies are substitutes, not new root-cause rules."""
import random
from dataclasses import asdict
import pytest
from perfsage.analysis import decision_kernel as kernel, rules
from perfsage.analysis.decision_models import FunctionLoadCandidates, StateDecision
from perfsage.analysis.state_mix import select_scheduler_states


def require_native():
    if kernel.select_states([1, 0, 0, 0, 0], 1) is None:
        pytest.skip('decision kernel not installed')


def test_state_policy_strict_thresholds_and_stable_ties(monkeypatch):
    require_native()
    rng = random.Random(812)
    native = kernel.select_states
    for values in ([60, 20, 20, 0, 0], [61, 20, 19, 0, 0], [40, 40, 20, 0, 0],
                   [40, 41, 19, 0, 0], [0]*5) + tuple([rng.randrange(100) for _ in range(5)] for _ in range(150)):
        states = dict(zip(('running','runnable','sleep','d','io'), values))
        observation = dict(start_ns=0, end_ns=sum(values))
        result = dict(states_ns=states, unknown_ns=0)
        monkeypatch.setattr(kernel, 'select_states', lambda *args: None)
        expected = select_scheduler_states(observation, result)
        monkeypatch.setattr(kernel, 'select_states', native)
        assert select_scheduler_states(observation, result) == expected
    assert native([10**18, 0, 0, 0, 0], 10**18) is None


def test_function_decision_matches_reference_including_initial_values(monkeypatch):
    require_native()
    native = kernel.select_function
    rng = random.Random(591)
    for paired in (False, True):
        for _ in range(150):
            leaves = [dict(name='函数'+str(i), calls=rng.randrange(1,20),
                running_ns=rng.randrange(20)*1_000_000, wall_ns=rng.randrange(30)*1_000_000,
                running_delta_ns=rng.randrange(-3,12)*1_000_000, call_delta=rng.randrange(-2,5))
                for i in range(rng.randrange(12))]
            leaves.sort(key=lambda r:(-r['running_ns'], -r['wall_ns'], r['name']))
            candidates = sorted((r for r in leaves if r['running_delta_ns']>0 or r['call_delta']>0),
                key=lambda r:(-r['running_delta_ns'], -r['running_ns'], r['name'])) if paired else leaves
            loads = FunctionLoadCandidates(leaves, candidates)
            initial = StateDecision('unknown','candidate','initial', candidate_impact_ns=21,
                                    supply={'coverage_ratio':1})
            comparison = dict(status='paired' if paired else 'single')
            duration = rng.randrange(1,50)*1_000_000
            monkeypatch.setattr(kernel, 'select_function', lambda *args:None)
            expected = rules._select_running_function(loads,comparison,duration,{},initial)
            monkeypatch.setattr(kernel, 'select_function', native)
            assert asdict(rules._select_running_function(loads,comparison,duration,{},initial)) == asdict(expected)


def test_projection_identity_counts_and_overflow():
    require_native()
    rows = [(0,1,10,20,30,40,1), (0,1,10,20,30,40,0), (1,1,3,4,5,6,1), (0,2,1,2,3,4,1)]
    assert list(kernel.project_loads(rows,2)) == [2,21,42,63,84,2,1,3,4,5,6,1]
    assert kernel.project_loads([(0,1,2**63-1,0,0,0,0),(0,2,1,0,0,0,0)],1) is None


def test_running_precedence():
    require_native()
    for supplied in (True,False):
        for paired in (True,False):
            for duration in (0, 2_000_000, 10_000_000):
                for interrupt in (0,1_000_000,5_000_000,6_000_000):
                    for delta in (0,1):
                        expected = 1 if supplied else 2 if interrupt>max(duration//2,1_000_000) and (not paired or delta>0) else 3
                        assert kernel.running_branch(supplied,paired,duration,interrupt,delta) == expected


def test_io_allocation_exact_residue_order_and_unmapped_budget(monkeypatch):
    from copy import deepcopy
    require_native()
    native = kernel.allocate_io
    rng = random.Random(997)
    for _ in range(100):
        files = {'x':dict(impact_duration_ns=0, intervals=[]), 'y':dict(impact_duration_ns=0, intervals=[])}
        members = {(i*100, i*100+93):[dict(index=j, weight=rng.randrange(1,20), file=rng.choice(['x','y',None]))
                    for j in rng.sample(range(20),rng.randrange(1,12))] for i in range(6)}
        expected = deepcopy(files)
        monkeypatch.setattr(kernel,'allocate_io',lambda *args:None)
        rules._allocate_io_impact(expected,members)
        monkeypatch.setattr(kernel,'allocate_io',native)
        rules._allocate_io_impact(files,members)
        assert files == expected
    assert native([(0,0,2**62,100)]) is None


def test_projection_global_and_group_identity_first_owner(monkeypatch):
    from perfsage.analysis.statistical_projection import project_integer_groups
    require_native()
    native = kernel.project_counts
    # Adapter imports the function directly: patch the narrow combination point.
    from perfsage.analysis import statistical_projection as projection
    rng = random.Random(382)
    for scope in (0,1,2):
        records = [(rng.randrange(8), rng.randrange(16), tuple(rng.randrange(-5,10) for _ in range(3))) for _ in range(200)]
        monkeypatch.setattr(projection,'project_counts',lambda *args:None)
        expected = project_integer_groups(records,dedup_scope=scope)
        monkeypatch.setattr(projection,'project_counts',native)
        assert project_integer_groups(records,dedup_scope=scope) == expected


def test_conclusion_policy_preserves_primary_and_unknown_impact(monkeypatch):
    from perfsage.analysis.impact import prioritize_conclusions
    require_native()
    native = kernel.prioritize_impacts
    rows = [dict(title='primary',impact_duration_ms=.2), dict(title='small',impact_duration_ns=999999),
            dict(title='large',impact_duration_ms=25), dict(title='tie',impact_duration_ms=25),
            dict(title='unknown'),dict(title='lock',lock_group=True,trace_markers=[dict(start_ns=0,end_ns=900000)]),
            dict(title='bound',lock_group=True,trace_markers=[dict(start_ns=0,end_ns=1500000)])]
    for preserve in (False,True):
        monkeypatch.setattr(kernel,'prioritize_impacts',lambda *args:None)
        expected = prioritize_conclusions(rows,preserve_primary=preserve)
        monkeypatch.setattr(kernel,'prioritize_impacts',native)
        assert prioritize_conclusions(rows,preserve_primary=preserve) == expected


def test_wait_and_runnable_priority_rules():
    require_native()
    for java in (False,True):
        for nested in (False,True):
            for segments in (False,True):
                assert kernel.wait_branch(java,nested,segments) == (1 if java else 2 if nested else 3 if segments else 4)
    for priority in (None,120,130):
        for threshold in (None,120):
            for duration in (999999,1000000):
                for limit in (None,-1,1):
                    for frequency in (None,-1,1):
                        expected = 1 if priority is not None and threshold is not None and priority>threshold and duration>=1000000 else 2 if limit is not None and limit<0 else 3 if frequency is not None and frequency<0 else 4
                        assert kernel.runnable_branch(duration,1000000,priority,threshold,limit,frequency) == expected


def test_scheduler_transition_projection_clipping_gaps_and_overlap():
    from perfsage.analysis.scheduler_patterns import scheduler_transitions, _scheduler_transitions_reference
    require_native()
    rng = random.Random(701)
    for _ in range(150):
        rows = []
        cursor = 0
        for i in range(200):
            begin = cursor+rng.choice([-10,0,0,0,10])
            end = begin+rng.randrange(1,50)
            rows.append((max(0,begin),end,rng.choice(['Running','Runnable','Sleep','D','IO','Unknown','X'])))
            cursor=end
        assert scheduler_transitions(rows,20,cursor-20) == _scheduler_transitions_reference(rows,20,cursor-20)


def test_integer_ranking_stable_and_large_timestamp():
    require_native()
    rows = [(-10**18,-2,0),(-10**18,-2,0),(-10**18,-1,2),(0,0,0)]
    assert list(kernel.rank_integer_rows(rows)) == sorted(range(len(rows)),key=lambda i:rows[i])
    assert kernel.rank_integer_rows([(2**80,)]) is None


def test_primary_state_positive_delta_order_override_and_no_positive_pair():
    require_native()
    rng = random.Random(442)
    for paired in (False,True):
        for _ in range(150):
            names = ['running','sleep','runnable','d','io']
            rng.shuffle(names)
            states = {s:rng.randrange(1,5) for s in names}
            rng.shuffle(names)
            deltas = {s:rng.randrange(-3,3) for s in names} if paired else {}
            positive = {s:v for s,v in deltas.items() if v>0}
            for forced in (None,'sleep'):
                basis = paired or bool(positive)
                dominant = max(positive,key=positive.get) if positive else max(states,key=states.get)
                duration = positive[dominant] if positive else 0 if paired else states[dominant]
                if forced is not None:
                    dominant = forced
                    duration = max(0,deltas.get(forced,0)) if basis else states[forced]
                assert kernel.choose_state(states,deltas,paired,forced) == (dominant,duration,basis,paired and not positive)


def test_paired_raw_delta_plan_and_conservative_witness():
    require_native()
    rng = random.Random(962)
    for _ in range(300):
        increases = [rng.randrange(-3,15)*1000000 for _ in range(5)]
        threshold = rng.randrange(1,8)*1000000
        plan = kernel.pair_state_plan(increases,threshold)
        order = sorted(range(5),key=lambda i:-increases[i])
        assert list(plan[:5]) == order
        selected = [i for i in order if increases[i]>=threshold]
        assert list(plan[6:6+int(plan[5])]) == selected
        amounts = [rng.randrange(20)*1000000 for _ in range(rng.randrange(1,10))]
        increase,remaining = rng.randrange(15)*1000000,rng.randrange(15)*1000000
        result = kernel.pair_witness(amounts,threshold,increase,remaining)
        candidates = [i for i in range(len(amounts)) if amounts[i]>=threshold]
        index = max(candidates,key=lambda i:amounts[i]) if candidates else -1
        amount = min(amounts[index],increase,max(0,remaining)) if index>=0 else 0
        assert list(result) == [index,amount,int(index>=0 and amount>=threshold)]
    assert kernel.pair_state_plan([1]*5,2**80) is None
