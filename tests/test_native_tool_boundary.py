"""Actual C++ admission/application: transports cannot rewrite deterministic roots."""
from copy import deepcopy
import math
import pytest

from perfsage import native_unit
from test_native_unit_sources_production import execute,TRACE

FRAME_PREFIX='''com.demo.app-10 (10) [000] .... 0.990000000: tracing_mark_write: B|10|Choreographer#doFrame 41
com.demo.app-10 (10) [000] .... 1.000000000: tracing_mark_write: E
'''


def unresolved(tmp_path):
    def configure(config):config['codrax']['enabled']=True
    return execute(tmp_path,FRAME_PREFIX+TRACE.replace('sched_switch:','unused_event:'),configure=configure)


def call(action,outcome,**fields):
    return native_unit.tools(dict(schema='native-analysis-tools-request/1',action=action,outcome=outcome,**fields))


def reply(plan):
    identity=plan['codrax'][0]['id']
    return dict(plan_identity=plan['plan_identity'],io=[],codrax=[dict(observation_id=identity,status='succeeded',
        result=dict(status='explained',conclusions=[dict(mechanism='shader_compilation',cause='shader compile',
            evidence=['valid reference is not causal proof'],impact_ms=10,impact_caliber='effective_attribution',
            causal_qualifier='proven')]))])


def test_native_agent_conclusions_keep_original_root_and_join_normal_hypotheses(tmp_path,monkeypatch):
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
    assert candidate['status']=='supported' and candidate['causal_claim'] is True
    assert candidate['source']=='codrax_agent'
    assert candidate['causal_qualifier']=='proven'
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
        outcome['unit_identity']='unit-'+str(index)
        outcome['receipt']['unit_identity']='unit-'+str(index)
        for metric in outcome['analysis']['metrics']:metric['metric_id']='metric-'+str(index)
        for finding in outcome['analysis']['findings']:
            finding.update(metric_id='metric-'+str(index),observation_id='obs-'+str(index))
        for row in outcome['receipt']['payload']['candidate_facts']['records']:
            row.update(metric_id='metric-'+str(index),observation_id='obs-'+str(index))
        planned=call('plan',outcome,state=state)
        admitted+=len(planned['plan']['codrax']);state=planned['state']
        assert admitted<=math.ceil((index+1)*.1)
        assert call('plan',outcome,state=state)['state']==state
    assert admitted==2 and state['admitted']==2


def test_tool_operations_are_cancelled_before_reservation(tmp_path):
    with pytest.raises(native_unit.NativeUnitCancelled):
        native_unit.tools(dict(schema='native-analysis-tools-request/1',action='plan',outcome={},state={}),
                          cancelled=lambda:True)


def test_transport_resume_retries_failed_reply_and_reuses_success(tmp_path,monkeypatch):
    from perfsage.vnext.native_tools import ToolSession
    from perfsage.vnext import codrax_runner
    outcome=unresolved(tmp_path)
    config=dict(codrax=dict(enabled=True,executables=[dict(id='fake',path='unused')],timeout_seconds=1))
    calls=[]
    assets=[dict(source_id='s',path=str(tmp_path/'official.db'),format='openharmony_sys_export',
        source_supplement=dict(path=str(tmp_path/'original.sys'),format='openharmony_sys'))]
    def execute_tool(*args,**kwargs):
        request=args[2]
        assert request['trace']['path']==str(tmp_path/'original.sys')
        assert request['trace']['binary'] is True
        calls.append(1)
        if len(calls)==1:raise OSError('temporary failure')
        return dict(result=dict(status='unknown',conclusions=[]))
    monkeypatch.setattr(codrax_runner,'_execute',execute_tool)
    run=tmp_path/'transport'
    first=ToolSession(run,codrax=config['codrax'],io_conversion={},cancelled=lambda:False).run(0,outcome,assets)
    assert first['analysis']['codrax']['failed']==1
    second=ToolSession(run,codrax=config['codrax'],io_conversion={},cancelled=lambda:False).run(0,outcome,assets)
    assert second['analysis']['codrax']['succeeded']==1
    third=ToolSession(run,codrax=config['codrax'],io_conversion={},cancelled=lambda:False).run(0,outcome,assets)
    assert third['analysis']['codrax']['succeeded']==1
    assert len(calls)==2
    assert first['analysis']['findings'][0]['primary_conclusion']==third['analysis']['findings'][0]['primary_conclusion']


def test_transport_cancelled_reply_is_not_published(tmp_path,monkeypatch):
    from perfsage.vnext.native_tools import ToolSession
    from perfsage.vnext import codrax_runner
    outcome=unresolved(tmp_path);cancelled=[False]
    config=dict(codrax=dict(enabled=True,executables=[dict(id='fake',path='unused')],timeout_seconds=1))
    def late(*args,**kwargs):
        cancelled[0]=True
        return dict(result=dict(status='unknown',conclusions=[]))
    monkeypatch.setattr(codrax_runner,'_execute',late)
    run=tmp_path/'cancelled-transport'
    with pytest.raises(native_unit.NativeUnitCancelled):
        ToolSession(run,codrax=config['codrax'],io_conversion={},cancelled=lambda:cancelled[0]).run(0,outcome,[])
    assert not list(run.rglob('codrax-0.json'))
    assert (run/'native-tool-admission.json').is_file()
