from copy import deepcopy
import random
import pytest
from perfsage.analysis import explanations,scenario_kernel,mechanism_kernel,rules
from perfsage.analysis.decision_kernel import supports


@pytest.fixture(autouse=True)
def native_required():
    if not supports('perfsage_analyze_scenarios'):pytest.skip('scenario kernel not installed')


def record(family,**kwargs):
    identity='task' if family=='task' else 'request'
    return dict(family=family,id=identity,evidence_refs=['trace:1'],
        relationship=dict(kind='await_result',waiting_thread_id=10,identity=identity,
            intervals=[dict(start_ns=0,end_ns=100_000_000)]),**kwargs)


def test_random_full_outputs_match_oracle(monkeypatch):
    rng=random.Random(547);ms=1_000_000;entry=scenario_kernel.analyze
    for _ in range(150):
        times=[rng.randrange(100)*ms for _ in range(5)]
        if rng.randrange(2):times.sort()
        family=rng.choice(('task','ipc'))
        fields=dict(submitted_ns=times[0],ready_ns=times[1],start_ns=times[2],end_ns=times[3]) if family=='task' else dict(
            sent_ns=times[0],received_ns=times[1],start_ns=times[2],end_ns=times[3],reply_received_ns=times[4],reply_to=rng.choice(('request','wrong')))
        worker=dict(unknown_ns=rng.choice((0,0,1)),thread_identity={'status':'resolved'},start_time_us=0,end_time_us=100_000,
            resource_context={'target_scheduler_priority':rng.choice((100,120,130)),'priority_semantics':'linux_sched_lower_number_is_higher'})
        row=record(family,worker_tid=20,worker_results=[worker] if rng.randrange(4) else [],
            worker_states=[dict(state=state,start_ns=i*15*ms,end_ns=(i+1)*15*ms) for i,state in enumerate(scenario_kernel.STATES)],
            waiting_context={'target_scheduler_priority':120,'priority_semantics':'linux_sched_lower_number_is_higher'},**fields)
        finding=dict(thread_id=10,start_ns=0,end_ns=100*ms,result=dict(scenario_evidence={'records':[row]}))
        before=deepcopy(finding);packet=scenario_kernel.prepare(finding,finding['result'],{})
        assert packet is not None and scenario_kernel.execute(packet) is not None
        actual=explanations.investigate(finding,include_existing=False)
        monkeypatch.setattr(scenario_kernel,'analyze',lambda *args:None)
        expected=explanations.investigate(finding,include_existing=False)
        monkeypatch.setattr(scenario_kernel,'analyze',entry)
        assert actual==expected
        assert finding==before


@pytest.mark.parametrize('mutation',[{'ready_ns':None},{'evidence_refs':[]},{'worker_results':[]},
    {'worker_results':[{'unknown_ns':1}]},{'submitted_ns':True},{'ready_ns':120_000_000}])
def test_missing_invalid_and_budgeted_facts_keep_exact_diagnostics(monkeypatch,mutation):
    row=record('task',submitted_ns=0,ready_ns=10_000_000,start_ns=20_000_000,end_ns=90_000_000,worker_tid=20)
    row.update(mutation)
    finding=dict(thread_id=10,start_ns=0,end_ns=100_000_000,result={'scenario_evidence':{'records':[row]}})
    actual=explanations.investigate(finding,include_existing=False)
    monkeypatch.setattr(scenario_kernel,'analyze',lambda *args:None)
    assert actual==explanations.investigate(finding,include_existing=False)


@pytest.mark.parametrize('fields',[
    dict(ready_ns=120_000_000,worker_results=[{'unknown_ns':'bad'}]),
    dict(worker_results=[],worker_states=[{}]),
    dict(worker_results=[{'unknown_ns':1}],worker_states=[{}]),
    dict(worker_results=[{'unknown_ns':'bad'}]),
    dict(ready_ns=120_000_000,reply_to='wrong')])
def test_invalid_lifecycle_precedes_worker_decoding(monkeypatch,fields):
    row=record('task',submitted_ns=0,ready_ns=10_000_000,start_ns=20_000_000,end_ns=90_000_000,worker_tid=20)
    row.update(fields)
    finding=dict(thread_id=10,start_ns=0,end_ns=100_000_000,result={'scenario_evidence':{'records':[row]}})
    actual=explanations.investigate(finding,include_existing=False)
    monkeypatch.setattr(scenario_kernel,'analyze',lambda *args:None)
    assert actual==explanations.investigate(finding,include_existing=False)


def test_task_scenario_computed_in_whole_frame_call(monkeypatch):
    row=record('task',submitted_ns=0,ready_ns=10_000_000,start_ns=20_000_000,end_ns=90_000_000)
    finding=dict(thread_id=10,start_ns=0,end_ns=100_000_000,observation_id='frame')
    facts=mechanism_kernel.MechanismFacts(dict(states_ns={'sleep':100_000_000},scenario_evidence={'records':[row]}))
    rules.analyze_observation(finding,dict(result=facts))
    def unexpected(*args,**kwargs):raise AssertionError('separate scenario computation')
    monkeypatch.setattr(scenario_kernel,'execute',unexpected)
    result=scenario_kernel.analyze(finding,facts,{})
    assert result[0]['causes'][0]['root_cause_id']=='task_dependency_wait'
    assert result[0]['causes'][0]['impact_duration_ms']==10
