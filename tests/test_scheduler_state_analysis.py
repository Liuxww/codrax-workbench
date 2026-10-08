from copy import deepcopy
import pytest

from perfsage.analysis.state_mix import select_scheduler_states
from perfsage.analysis.scheduler_patterns import scheduler_transitions
from perfsage.analysis.pipeline import analyze_observation, plan_evidence_query, scheduler_state_explanations
from perfsage.analysis.rules import analyze_observation as original_analysis

MS=1_000_000


@pytest.mark.parametrize('values,expected',[
    ([61,20,10,5,4],['running']),
    ([60,21,10,5,4],['running','runnable']),
    ([60,20,10,5,5],['running','runnable','sleep']),
    ([40,41,10,5,4],['runnable','running']),
    ([30,25,20,15,10],['running','runnable','sleep']),
    ([20,20,20,20,20],['running','runnable','sleep']),
])
def test_strict_cumulative_selection(values,expected):
    result=dict(states_ns=dict(zip(('running','runnable','sleep','d','io'),values)))
    assert select_scheduler_states(dict(start_ns=0,end_ns=100),result)['selected_states']==expected


def sample():
    facts=dict(states_ns=dict(running=40*MS,runnable=35*MS,sleep=20*MS,d=5*MS),unknown_ns=0,
        functions=[dict(id=1,parent_id=None,name='draw',start_ns=0,end_ns=100*MS,
                        states_ns=dict(running=40*MS),complete=True,marker_complete=True)])
    observation=dict(observation_id='mixed',thread_id=10,start_ns=0,end_ns=100*MS,result=facts)
    return observation,facts


def test_common_analysis_keeps_primary_and_all_facts_adds_other_supported_state():
    observation,facts=sample();before=deepcopy(facts)
    legacy=original_analysis(observation,facts)[0][0]
    roots,_,_=analyze_observation(observation,facts)
    primary=roots[0]
    assert {key:primary[key] for key in legacy}==legacy
    assert facts==before
    analysis=primary['state_analysis']
    assert analysis['selected_states']==['running','runnable','sleep']
    assert [row['state'] for row in analysis['branches']]==['runnable','sleep']
    extra=scheduler_state_explanations(dict(hypotheses=roots))
    assert extra[0]['root_cause']=='CPU调度延迟'
    assert extra[0]['impact_duration_ms']==35
    assert len(roots)==1  # Additional investigations never create statistics groups.


def test_plan_collects_secondary_families_in_one_window():
    observation,facts=sample()
    plan=plan_evidence_query(observation)
    assert plan['profile']=='all'
    assert plan['profiles']==['running','runnable','sleep']
    assert 'functions' in plan['fact_families'] and 'wakeup_sources' in plan['fact_families']
    assert 'competing_threads' in plan['fact_families']
    observation['comparison']=dict(status='paired',state_delta_ns=dict(running=-MS,runnable=-MS,sleep=MS))
    roots=analyze_observation(observation,facts)[0]
    assert all(row['status']=='insufficient' for row in roots[0]['state_analysis']['branches'])


def test_constraints_and_unknown_time_do_not_invent_supported_states():
    observation,facts=sample()
    roots=analyze_observation(observation,facts,constraints=dict(allowed_thread_ids=[]))[0]
    assert roots[0]['mechanism']=='excluded_by_constraint'
    assert 'state_analysis' not in roots[0]
    selection=select_scheduler_states(dict(start_ns=0,end_ns=100),dict(states_ns=dict(running=61),unknown_ns=39))
    assert selection['selected_states']==['running']
    assert selection['shares']['running']==.61


def test_switches_merge_same_state_and_do_not_bridge_unknown_gaps():
    rows=[[0,MS,'running'],[MS,2*MS,'running'],[3*MS,4*MS,'sleep'],[4*MS,5*MS,'running']]
    summary=scheduler_transitions(rows,0,5*MS)
    assert summary['switch_count']==1 and summary['span_count']==3
    assert summary['pairs']==[dict(from_state='sleep',to_state='running',count=1)]
    assert not summary['frequent']


def test_frequent_switching_is_an_independent_observation_even_when_top_one_dominates():
    rows=[];start=0
    for _ in range(15):
        rows.extend([[start,start+900_000,'running'],[start+900_000,start+1_000_000,'runnable']]);start+=MS
    summary=scheduler_transitions(rows,0,start)
    assert summary['frequent'] and summary['switch_count']==29
    observation,facts=sample()
    observation['end_ns']=start
    facts.update(states_ns=dict(running=13_500_000,runnable=1_500_000),scheduler_transitions=summary)
    roots=analyze_observation(observation,facts)[0]
    assert roots[0]['state_analysis']['selected_states']==['running']
    causes=scheduler_state_explanations(dict(hypotheses=roots))
    assert causes[-1]['root_cause']=='CPU调度延迟'
    assert causes[-1]['impact_duration_ms']==1.5
    assert all(cause['root_cause']!='调度状态频繁切换' for cause in causes)
    assert scheduler_transitions(rows,MS,2*MS)['switch_count']==1


def test_query_snapshot_adds_compact_switch_facts():
    from test_deterministic_explanations import fixture
    from perfsage.trace_pipeline_vnext import query_snapshot
    _,_,raw=fixture()
    raw['states']['10']=[[i*500_000,(i+1)*500_000,'running' if i%2 else 'runnable',1,2,0] for i in range(40)]
    result=query_snapshot(raw,[dict(thread_id=10,start_time_us=0,end_time_us=20_000,analysis_depth='shallow',include_scheduler_transitions=True)],'python')[0]
    assert result['scheduler_transitions']['switch_count']==39
    assert result['scheduler_transitions']['frequent']
    assert len(result['scheduler_transitions']['pairs'])==2


@pytest.mark.parametrize('runnable_ms',[2,9,10])
def test_minor_frequent_runnable_does_not_become_a_core_conclusion(runnable_ms):
    observation,facts=sample()
    facts['states_ns']=dict(running=(100-runnable_ms)*MS,runnable=runnable_ms*MS)
    facts['scheduler_transitions']=dict(frequent=True,pairs=[dict(
        from_state='running',to_state='runnable',count=100)])
    roots=analyze_observation(observation,facts)[0]
    core=runnable_ms>=10
    assert bool(roots[0]['state_analysis']['branches'])==core
    assert ('runnable' in plan_evidence_query(observation)['profiles'])==core
    causes=scheduler_state_explanations(dict(observation,hypotheses=roots))
    assert any(cause.get('scheduler_state')=='runnable' for cause in causes)==core


def test_cached_minor_switching_branch_is_not_projected_as_a_conclusion():
    finding=dict(start_ns=0,end_ns=100*MS,result=dict(states_ns=dict(running=98*MS,runnable=2*MS)),
        hypotheses=[dict(mechanism='function_load',function='draw',state_analysis=dict(
            shares=dict(running=.98,runnable=.02),branches=[dict(
                state='runnable',mechanism='cpu_scheduling_delay',status='supported',
                reason='waiting',candidate_impact_ns=2*MS,
                investigation_trigger='frequent_wait_transition')]))])
    assert scheduler_state_explanations(finding)==[]


def test_switch_explanation_requires_exact_sleep_on_lock_not_marker_or_foreign_thread():
    finding=dict(thread_id=10,start_ns=0,end_ns=3*MS,hypotheses=[dict(scheduler_transitions=dict(
        frequent=True,switch_count=40,short_span_ratio=1,pairs=[dict(from_state='running',to_state='sleep',count=20)]))],
        result=dict(states_ns=dict(sleep=2*MS,running=MS),functions=[
            dict(name='monitor contention',thread_id=10,start_ns=0,end_ns=MS,state_intervals_ns=dict(sleep=[[0,MS]])),
            dict(name='monitor contention',thread_id=10,start_ns=MS,end_ns=2*MS,state_intervals_ns=dict(sleep=[[MS,2*MS]])),
            dict(name='monitor contention',marker_type='C',thread_id=10,start_ns=0,end_ns=MS,state_intervals_ns=dict(sleep=[[0,MS]])),
            dict(name='monitor contention',thread_id=20,start_ns=2*MS,end_ns=3*MS,state_intervals_ns=dict(sleep=[[2*MS,3*MS]]))]))
    cause=scheduler_state_explanations(finding)[0]
    assert cause['root_cause']=='Java Monitor锁竞争'
    assert cause['impact_duration_ms']==2
    assert cause['lock_wait_event_count']==2
    assert scheduler_state_explanations(dict(finding,constraints=dict(allowed_thread_ids=[])))==[]
    assert scheduler_state_explanations(dict(finding,constraints=dict(exclude_mechanisms=['lock_contention'])))==[]
    assert scheduler_state_explanations(dict(finding,comparison=dict(status='paired',state_delta_ns=dict(sleep=-MS))))==[]


def test_frequent_switching_without_causal_facts_has_no_conclusion():
    finding=dict(thread_id=10,start_ns=0,end_ns=MS,result={},hypotheses=[dict(scheduler_transitions=dict(
        frequent=True,pairs=[dict(from_state='running',to_state='sleep',count=30)]))])
    assert scheduler_state_explanations(finding)==[]


def test_frequent_sleep_enables_secondary_query_despite_running_dominance():
    observation,facts=sample()
    facts['states_ns']=dict(running=80*MS,sleep=20*MS)
    facts['scheduler_transitions']=dict(frequent=True,pairs=[dict(from_state='running',to_state='sleep',count=20)])
    plan=plan_evidence_query(observation)
    assert plan['state_selection']['selected_states']==['running']
    assert plan['profiles']==['running','sleep']
    assert 'wakeup_sources' in plan['fact_families']


def test_repeated_lock_overlap_is_not_double_counted_and_runnable_is_not_lock_sleep():
    from perfsage.analysis.repeated_lock_wait import repeated_lock_wait_causes
    finding=dict(thread_id=10,start_ns=0,end_ns=3*MS,result=dict(functions=[
        dict(name='Lock contention on InternTable lock (owner tid: 42)',start_ns=0,end_ns=2*MS,state_intervals_ns=dict(sleep=[[0,2*MS]])),
        dict(name='Lock contention on InternTable lock (owner tid: 43)',start_ns=MS,end_ns=3*MS,state_intervals_ns=dict(sleep=[[MS,3*MS]]))]))
    cause=repeated_lock_wait_causes(finding,MS)[0]
    assert cause['impact_duration_ms']==3
    assert cause['root_cause']=='ART InternTable锁竞争'
    for row in finding['result']['functions']:row['state_intervals_ns']={'runnable':[[row['start_ns'],row['end_ns']]]}
    assert repeated_lock_wait_causes(finding,MS)==[]


def test_cpu_delay_does_not_hide_an_independent_kernel_lock_branch():
    branches=[dict(mechanism='cpu_scheduling_delay',state='runnable',status='supported',
                   reason='waiting',candidate_impact_ns=3*MS),
              dict(mechanism='lock_contention',state='d',status='supported',reason='kernel wait',
                   wait_detail=dict(caller='futex_wait',impact_duration_ns=4*MS))]
    finding=dict(start_ns=0,end_ns=10*MS,hypotheses=[dict(mechanism='function_load',function='draw',
        state_analysis=dict(branches=branches,shares=dict(runnable=.3,d=.4)))])
    assert [row['scheduler_state'] for row in scheduler_state_explanations(finding)]==['runnable','d']
