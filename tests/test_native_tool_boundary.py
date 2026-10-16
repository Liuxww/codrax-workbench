"""Actual C++ admission/application: transports cannot rewrite deterministic roots."""
from copy import deepcopy
import math
import pytest

from perfsage import native_unit
from test_native_unit_sources_production import execute,TRACE


def unresolved(tmp_path):
    def configure(config):config['codrax']['enabled']=True
    return execute(tmp_path,TRACE.replace('sched_switch:','unused_event:'),configure=configure)


def call(action,outcome,**fields):
    return native_unit.tools(dict(schema='native-analysis-tools-request/1',action=action,outcome=outcome,**fields))


def reply(plan):
    identity=plan['codrax'][0]['id']
    return dict(plan_identity=plan['plan_identity'],io=[],codrax=[dict(observation_id=identity,status='succeeded',
        result=dict(status='explained',conclusions=[dict(mechanism='shader_compilation',cause='shader compile',
            evidence=['valid reference is not causal proof'],impact_ms=10,impact_caliber='effective_attribution',
            causal_qualifier='proven')]))])


def test_native_model_candidates_keep_root_order_and_cannot_become_supported(tmp_path,monkeypatch):
    outcome=unresolved(tmp_path);original=deepcopy(outcome['analysis']['findings'][0])
    def forbidden(*a,**k):raise AssertionError('tool metadata operation reentered Trace analysis')
    monkeypatch.setattr(native_unit,'execute',forbidden)
    planned=call('plan',outcome,state={});plan=planned['plan']
    assert len(plan['codrax'])==1
    compact=planned['state']['units'][outcome['unit_identity']]
    assert set(compact)=={'parent_binding','admitted_ids'}
    replay=call('plan',outcome,state=planned['state'])
    assert replay==planned
    updated=call('apply',outcome,plan=plan,replies=reply(plan))
    finding=updated['analysis']['findings'][0]
    assert finding['primary_conclusion']==original['primary_conclusion']
    assert finding['hypotheses'][:-1]==original['hypotheses']
    candidate=finding['hypotheses'][-1]
    assert candidate['status']=='candidate' and candidate['causal_claim'] is False
    assert candidate['model_claimed_causal_qualifier']=='proven'
    assert candidate['causal_qualifier']=='frame_unproven'
    assert updated['analysis']['impact_attribution']==outcome['analysis']['impact_attribution']
    again=call('apply',updated,plan=plan,replies=reply(plan))
    assert again['analysis']['findings'][0]['hypotheses']==finding['hypotheses']


def test_native_tools_reject_foreign_plan_and_unknown_results(tmp_path):
    outcome=unresolved(tmp_path);plan=call('plan',outcome,state={})['plan']
    wrong=deepcopy(plan);wrong['codrax'][0]['id']='foreign'
    with pytest.raises(native_unit.NativeUnitRejected,match='plan differs'):
        call('apply',outcome,plan=wrong,replies=reply(plan))
    wrong_reply=reply(plan);wrong_reply['codrax'][0]['observation_id']='foreign'
    with pytest.raises(native_unit.NativeUnitRejected,match='unknown/duplicate'):
        call('apply',outcome,plan=plan,replies=wrong_reply)


def test_native_quota_is_shared_and_replay_never_spends_twice(tmp_path):
    base=unresolved(tmp_path);state={};admitted=0
    for index in range(12):
        outcome=deepcopy(base)
        outcome['receipt']['unit_identity']='unit-'+str(index)
        for metric in outcome['analysis']['metrics']:metric['metric_id']='metric-'+str(index)
        planned=call('plan',outcome,state=state)
        admitted+=len(planned['plan']['codrax']);state=planned['state']
        assert admitted<=math.ceil((index+1)*.1)
        assert call('plan',outcome,state=state)['state']==state
    assert admitted==2 and state['admitted']==2


def test_tool_operations_are_cancelled_before_reservation(tmp_path):
    with pytest.raises(native_unit.NativeUnitCancelled):
        native_unit.tools(dict(schema='native-analysis-tools-request/1',action='plan',outcome={},state={}),
                          cancelled=lambda:True)
