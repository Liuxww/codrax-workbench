"""Numerical reuse is local; policies, deltas and mutable callers stay independent."""
from copy import deepcopy
import pickle
import pytest
from perfsage.analysis import core,paired_facts,mechanism_kernel,pipeline,frame_kernel
from perfsage.analysis.columns import InvocationFunctions
from perfsage.analysis.decision_kernel import supports


def fact():
    return dict(functions=[dict(id=0,parent_id=None,name='parent',thread_id=1,start_ns=0,end_ns=10000000,
        complete=True,states_ns={'running':10000000}),
        dict(id=1,parent_id=0,name='work',thread_id=1,start_ns=1000000,end_ns=9000000,
            complete=True,states_ns={'running':8000000})],
        resource_context={'target_running_intervals':[dict(thread_id=1,start_ns=0,end_ns=10000000)]})


def test_relative_absolute_share_columns_without_changing_mutable_source():
    original=fact();before=deepcopy(original)
    relative=mechanism_kernel.MechanismFacts(original);absolute=mechanism_kernel.MechanismFacts(relative)
    assert relative['functions'] is absolute['functions'] and relative['functions'] is not original['functions']
    values=[];references=[]
    for result,comparison,policy in ((relative,{},{}),(absolute,{'status':'paired','function_deltas':[
            {'function':'work','exclusive_running_delta_ns':1000000,'call_delta':1}]},
            {'function_load_min_duration_ms':4})):
        packet=core.prepare_function_scope(result['functions'],result['resource_context']['target_running_intervals'],
            comparison,10000000,policy)
        reference=core.prepare_function_scope(original['functions'],original['resource_context']['target_running_intervals'],
            comparison,10000000,policy)
        assert packet.calls.tolist()==reference.calls.tolist() and packet.deltas.tolist()==reference.deltas.tolist()
        assert packet.minimum_ms==reference.minimum_ms
        values.append(packet);references.append(reference)
    assert values[0].calls is values[1].calls and values[0].scheduler is values[1].scheduler
    assert original==before and type(original['functions']) is list
    restored=pickle.loads(pickle.dumps(relative))
    assert restored==original and type(restored['functions']) is list
    assert not hasattr(restored['functions'],'_native_scope')


def test_changed_scheduler_reference_reencodes_and_matches_fresh_scope():
    value=fact();local=mechanism_kernel.MechanismFacts(value)
    rows=local['functions'];first=core.prepare_function_scope(rows,value['resource_context']['target_running_intervals'],{},0,{})
    changed=[dict(thread_id=1,start_ns=2000000,end_ns=4000000)]
    second=core.prepare_function_scope(rows,changed,{},0,{})
    reference=core.prepare_function_scope(value['functions'],changed,{},0,{})
    assert first.calls is not second.calls and second.scheduler.tolist()==reference.scheduler.tolist()


def test_local_measurements_reuse_native_groups_and_fresh_caller_changes_are_observed(monkeypatch):
    if not supports('perfsage_measure_analysis_scopes'):pytest.skip('measurement kernel unavailable')
    from perfsage.analysis import decision_kernel
    value=fact();local=mechanism_kernel.MechanismFacts(value)
    expected=paired_facts._reference_function_summary(value)
    assert paired_facts.function_summaries([local])==[expected]
    encoded=local['functions']._native_scope;assert encoded.measurements is not None
    original=decision_kernel._bound
    def forbidden(library,name,args):
        if name=='perfsage_measure_analysis_scopes':raise AssertionError('repeated numerical measurement')
        return original(library,name,args)
    monkeypatch.setattr(decision_kernel,'_bound',forbidden)
    assert paired_facts.function_summaries([local])==[expected]
    monkeypatch.setattr(decision_kernel,'_bound',original)
    value['functions'][1]['states_ns']['running']=2000000
    newer=mechanism_kernel.MechanismFacts(value)
    assert paired_facts.function_summaries([newer])==[paired_facts._reference_function_summary(value)]


def test_pipeline_relative_absolute_are_independent_but_share_numeric_input(monkeypatch):
    if not supports('perfsage_analyze_frames'):pytest.skip('frame kernel unavailable')
    value=fact();value['states_ns']={'running':10000000}
    observation=dict(observation_id='one',thread_id=1,start_ns=0,end_ns=10000000,result=value,
        comparison={'status':'paired','state_delta_ns':{'running':1000000}},metric_kind='jank',count=1)
    original=frame_kernel.analyze_many;batches=[]
    def tracked(requests,*args,**kwargs):
        requests=list(requests);batches.append(requests)
        return original(requests,*args,**kwargs)
    monkeypatch.setattr(frame_kernel,'analyze_many',tracked)
    actual=pipeline.observation_hypotheses_many([(observation,[],{})])[0]
    seen=batches[0]
    assert len(seen)==2 and seen[0][0]['result'] is not seen[1][0]['result']
    assert seen[0][0]['result']['functions'] is seen[1][0]['result']['functions']
    assert actual==pipeline.observation_hypotheses(observation,[],{})
    assert type(observation['result']['functions']) is list


def test_flat_scalar_observation_matches_independent_existing_paths():
    value=dict(fact(),observation_id='flat',thread_id=1,start_ns=0,end_ns=10000000,
        states_ns={'running':10000000},comparison={'status':'paired','state_delta_ns':{'running':1000000}},
        metric_kind='jank',count=1)
    hypotheses,records,candidate=pipeline.analyze_observation(value,value,[],{})
    absolute=dict(value,comparison={})
    validation=pipeline.analyze_observation(absolute,absolute,[],{})[0]
    assert pipeline.observation_hypotheses(value,[],{})==dict(hypotheses=hypotheses,records=records,
        candidate=candidate,validation_hypotheses=validation)
