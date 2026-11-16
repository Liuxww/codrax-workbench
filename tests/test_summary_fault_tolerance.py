"""Provider failures preserve work without loosening evidence or query budgets."""
import asyncio
import copy
import json
from time import monotonic

import httpx
import pytest
from openai import APIConnectionError, APIStatusError

from perfsage.vnext import summary_llm as runtime


def api_error(status):
    response=httpx.Response(status,request=httpx.Request('POST','https://model.invalid/chat/completions'))
    return APIStatusError('injected provider failure',response=response,body=None)


@pytest.fixture
def no_backoff(monkeypatch):
    import tenacity
    monkeypatch.setattr(tenacity,'wait_exponential',lambda **kwargs:tenacity.wait_none())


@pytest.mark.parametrize('status',[408,429,500,502,503])
def test_retry_only_failed_request_then_succeed(no_backoff,status):
    calls=[];receipt={};budget=[4]
    async def invoke():
        calls.append(1)
        if len(calls)==1:raise api_error(status)
        return 'valid response'
    assert asyncio.run(runtime.retry_model_call(invoke,lambda:None,monotonic()+10,receipt,budget))=='valid response'
    assert len(calls)==2 and budget==[3]
    assert receipt['attempts']==2 and receipt['retries'][0]['status_code']==status


def test_transport_retries_and_shared_operation_allowance_is_not_reset(no_backoff):
    calls=[];budget=[1]
    async def invoke():
        calls.append(1)
        raise APIConnectionError(request=httpx.Request('POST','https://model.invalid'))
    for _ in range(2):
        with pytest.raises(APIConnectionError):
            asyncio.run(runtime.retry_model_call(invoke,lambda:None,monotonic()+10,{},budget))
    assert len(calls)==3 and budget==[0]


@pytest.mark.parametrize('status',[400,401,403,422])
def test_auth_and_invalid_requests_are_not_retried(no_backoff,status):
    receipt={};budget=[4]
    async def invoke():raise api_error(status)
    with pytest.raises(APIStatusError):
        asyncio.run(runtime.retry_model_call(invoke,lambda:None,monotonic()+10,receipt,budget))
    assert receipt['attempts']==1 and budget==[4]


def test_retry_exhaustion_is_bounded(no_backoff):
    receipt={};budget=[4]
    async def invoke():raise api_error(502)
    with pytest.raises(APIStatusError):
        asyncio.run(runtime.retry_model_call(invoke,lambda:None,monotonic()+10,receipt,budget))
    assert receipt['attempts']==3 and budget==[2]


def test_deadline_and_cancellation_never_receive_fresh_budget(no_backoff):
    from perfsage.native_unit import NativeUnitCancelled
    calls=[]
    async def invoke():calls.append(1)
    with pytest.raises(TimeoutError):
        asyncio.run(runtime.retry_model_call(invoke,lambda:None,monotonic()-1,{},[4]))
    def cancelled():raise NativeUnitCancelled('cancelled')
    with pytest.raises(NativeUnitCancelled):
        asyncio.run(runtime.retry_model_call(invoke,cancelled,monotonic()+10,{},[4]))
    assert not calls


def test_failed_final_model_request_retains_validated_draft(tmp_path,monkeypatch):
    from perfsage.vnext import summary_agent as agent
    from test_summary_investigation import facts,answer
    rows,packet=facts(tmp_path);valid=answer(rows)
    async def failed(settings,evidence,packet,check,deadline,directory,investigations):
        for ref in ('f0','f1','f2'):evidence.read(ref)
        checked=agent.validate_answer(valid,evidence)
        (directory/'validated-answer.json').write_text(json.dumps(dict(answer=checked,model_calls=2)),encoding='utf8')
        raise api_error(502)
    monkeypatch.setattr(agent,'run_agent',failed)
    monkeypatch.setattr(agent,'render_saved_summary',lambda *a,**k:dict(html_path='saved.html'))
    settings=dict(endpoints=[dict(id='test',url='https://model.invalid/chat/completions',model='test')])
    report=agent.invoke_summary(settings,tmp_path,packet,10,lambda:False,task_name='fault test')
    assert report['synthesis_status']=='partial'
    response=json.loads((tmp_path/'response.json').read_text('utf8'))
    assert response['final_evidence_review'] is False
    assert response['failure']['status_code']==502
    assert report['answer']['issues']==valid['issues']


def test_saved_operation_rollup_preserves_available_and_discloses_missing():
    from perfsage.vnext.version_summary import saved_operation_rollup
    result=dict(overview=dict(operation_comparison=dict(rows=[
        dict(app_name='<app>',test_scene_name='scene',atom_scene_operation='one',
            agent_analysis=dict(status='succeeded',synthesis=dict(summary='saved finding'))),
        dict(app_name='app',test_scene_name='scene',atom_scene_operation='two',agent_analysis=dict(status='failed'))])))
    before=copy.deepcopy(result)
    summary=saved_operation_rollup(result,api_error(502))
    assert summary['status']=='succeeded' and summary['synthesis_status']=='partial'
    assert summary['available_operations']==1 and summary['unavailable_operations']==1
    assert 'saved finding' in summary['html'] and '&lt;app&gt;' in summary['html']
    assert '未形成新的版本级根因判断' in summary['html'] and result==before


def test_no_saved_conclusions_cannot_be_promoted_to_success():
    from perfsage.vnext.version_summary import saved_operation_rollup
    assert saved_operation_rollup(dict(overview={}),api_error(502))['synthesis_status']=='unavailable'


def test_budget_values_cover_minute_calls_without_increasing_query_limits():
    assert runtime.OPERATION_TIMEOUT_SECONDS is None
    assert runtime.REPORT_TIMEOUT_SECONDS is None
    assert runtime.OPERATION_DEEP_SECONDS==2700
    assert runtime.FINAL_REVIEW_SECONDS==360
