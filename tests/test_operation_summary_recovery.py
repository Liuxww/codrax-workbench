"""Offline operation summary recovery at the provider and publication boundaries."""
import asyncio
import json

import httpx
import pytest

from perfsage.vnext import operation_summary, summary_agent, summary_llm


@pytest.fixture
def models(tmp_path, monkeypatch):
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR', str(tmp_path))
    return dict(endpoints=[dict(id=f'ep{i}', url='https://offline.invalid/v1/chat/completions',
                                model=name, api_key='synthetic-secret')
                           for i,name in enumerate(('alpha','alpha','beta'))])


def provider(monkeypatch, errors):
    calls = []
    def handle(request):
        data = json.loads(request.content)
        calls.append((data['model'],json.loads(data['messages'][1]['content'])))
        if errors:
            status, message = errors.pop(0)
            return httpx.Response(status, headers={'x-request-id':'req-fixture'},
                                  json={'error':dict(message=message,code='bad_input')})
        answer = dict(overview='已记录目标侧丢帧。', overview_refs=['F1'], items=[])
        return httpx.Response(200,json=dict(id='test',object='chat.completion',created=1,
            model=data['model'],choices=[dict(index=0,finish_reason='stop',
            message=dict(role='assistant',content=json.dumps(answer)))]))
    class Client(httpx.AsyncClient):
        def __init__(self, **kwargs):
            super().__init__(transport=httpx.MockTransport(handle), **kwargs)
    monkeypatch.setattr(httpx, 'AsyncClient', Client)
    return calls


def test_context_rebuild_and_diagnostic(monkeypatch, models, caplog):
    models['endpoints']=models['endpoints'][:1]
    calls=provider(monkeypatch,[(400,'maximum context length exceeded')])
    row=dict(target_count=4,baseline_count=2,operation_evidence=dict(
        summary_html=''.join(f'<p>第{i}项已保存观测</p>' for i in range(100))))
    result=operation_summary.compose_operation_summary(row,models,lambda:None,has_baseline=True)
    revision=result['operation_evidence']['operation_summary']
    assert len(calls)==2
    original, smaller=[packet for _,packet in calls]
    assert 0<len(smaller['facts'])<len(original['facts'])
    assert smaller['omitted_facts']==len(original['facts'])-len(smaller['facts'])
    assert revision['last_attempt']['status']=='succeeded'
    assert 'ep0' in caplog.text and 'req-fixture' in caplog.text


@pytest.mark.parametrize('scope,status,different,expected',[
    ('operation_comparison',400,True,['alpha','beta']),
    ('single_operation',400,True,['alpha','beta']),
    ('operation_comparison',400,False,['alpha']),
    ('operation_comparison',403,True,['alpha']),
    ('version',400,True,['alpha']),
    ('frame_decision',400,True,['alpha'])])
def test_only_operation_400_may_switch_model(monkeypatch,models,scope,status,different,expected):
    from openai import APIStatusError
    if not different:
        models['endpoints'].pop()
    calls=provider(monkeypatch,[(status,'unsupported parameter')])
    request=summary_agent.request_operation_json(models,'JSON',dict(scope=scope,facts={}),
                                                  lambda:None,max_tokens=128)
    if len(expected)==1:
        with pytest.raises(APIStatusError):
            asyncio.run(request)
    else:
        assert asyncio.run(request)['overview']
    assert [model for model,_ in calls]==expected


def test_rejection_is_safe_and_actionable(monkeypatch,models,caplog):
    models['endpoints']=models['endpoints'][:1]
    calls=provider(monkeypatch,[(400,'unsupported parameter. Authorization: Bearer synthetic-secret')])
    result=operation_summary.compose_operation_summary(dict(target_count=6,baseline_count=1),
        models,lambda:None,has_baseline=True)
    attempt=result['operation_evidence']['operation_summary']['last_attempt']
    assert len(calls)==1 and attempt['status']=='unavailable'
    assert attempt['status_code']==400 and attempt['endpoint_id']=='ep0'
    assert attempt['request_id']=='req-fixture' and 'unsupported parameter' in attempt['reason']
    assert 'synthetic-secret' not in caplog.text+str(attempt)


def test_total_input_budget_includes_prompt_guide_and_prior_draft(models):
    first=dict(phase='first',overview=dict(text='首稿内容。'*12000),items=[])
    row=dict(target_count=1,baseline_count=0,operation_evidence=dict(operation_summary=first,
        summary_html='<p>行为</p>'*1200))
    prepared=operation_summary.inspect_operation_summary(row,models,lambda:None,has_baseline=True,
                                                        investigation=dict(frame_comparisons=[]))
    packet=prepared['payload']
    assert len((prepared['prompt']+summary_llm._json(packet)).encode())<=summary_llm.INPUT_BYTES
    assert packet['facts'] and len(prepared['omissions'])==packet['omitted_facts']
    assert first['overview']['text']=='首稿内容。'*12000


def test_reduction_preserves_live_tool_references():
    facts={f'F{i}':dict(kind='measurement',value=i) for i in range(12)}
    receipt=facts['T1']=dict(kind='measurement',value=20)
    packet=dict(facts=facts,omitted_facts=5)
    summary_llm.fit_operation_input('JSON',packet,reduce=True)
    assert packet['facts'] is facts and facts['T1'] is receipt
    assert 1<len(facts)<13 and packet['omitted_facts']==5+13-len(facts)


def test_high_volume_required_context_does_not_abort_batch(monkeypatch,models):
    calls=provider(monkeypatch,[])
    row=dict(target_count=7,baseline_count=1,frame_count_delta=6,
             operation_evidence=dict(focus_questions=[dict(question='问题'*40000)]))
    result=operation_summary.compose_operation_summary(row,models,lambda:None,has_baseline=True)
    summary=result['operation_evidence']['operation_summary']
    assert not calls and summary['last_attempt']['reason_code']=='summary_input_limit'
    assert summary['generation_mode']=='statistics_only' and '+6 帧' in summary['overview']['text']


def test_operation_copy_repair_only_retries_fields(monkeypatch,models):
    from openai import BadRequestError
    models['endpoints']=models['endpoints'][:1]
    calls=[]
    facts={f'F{i}':dict(kind='measurement',value=f'{i} ms',note='已保存的证据'*50) for i in range(8)}
    answer=dict(overview='耗时 80 ms。',overview_refs=list(facts),items=[])
    def validate(value):
        if value==answer:
            raise operation_summary.OperationCopyRepair(value,facts,False,'unsupported',
                copy_issues=dict(overview={('80','ms')}))
        return value
    async def invoke(endpoint,settings,prompt,evidence,check,*args):
        calls.append(json.loads(json.dumps(evidence)))
        if len(calls)==1:
            return answer
        if len(calls)==2:
            response=httpx.Response(400,request=httpx.Request('POST',endpoint['url']))
            raise BadRequestError('bad request',response=response,body={'message':'context too long'})
        return dict(overview='已保存量测。')
    monkeypatch.setattr(summary_agent,'_operation_json',invoke)
    result=asyncio.run(summary_agent.request_report_json(models,'JSON',
        dict(scope='operation_comparison',facts=facts),lambda:None,max_tokens=256,validate=validate))
    assert result['overview']=='已保存量测。'
    assert len(calls)==3 and set(calls[1])==set(calls[2])=={'overview'}
    assert 0<len(calls[2]['overview']['facts'])<len(calls[1]['overview']['facts'])==len(facts)


def test_top_five_display_counts_when_models_fail(tmp_path,monkeypatch,models):
    from test_operation_agent_summary import setup
    from perfsage.vnext import operation_agent_summary as ops
    context,result=setup(tmp_path,[9,8,7,6,5,1,-20],executables=0)
    context.manifest['config'].update(summary_architecture='langchain-framewise-codrax/1')
    monkeypatch.setattr(ops,'model_settings',lambda *_:models)
    async def refused(*args,**kwargs):
        raise TimeoutError('unavailable')
    monkeypatch.setattr(summary_agent,'request_report_json',refused)
    monkeypatch.setattr(ops.version_summary,'_version_scope',lambda *_:False)
    output=ops.add_summaries(context,result)
    rows=output['overview']['operation_comparison']['rows']
    for row in rows[:5]:
        revision=row['operation_evidence']['operation_summary']
        assert revision['generation_mode']=='statistics_only'
        assert f"目标 {row['target_count']} 帧" in revision['overview']['text']
        assert not revision['items'] and 'phase' not in revision
        assert revision['last_attempt']['status']=='unavailable'
    assert all('operation_summary' not in row.get('operation_evidence',{}) for row in rows[5:])


def test_empty_frame_selection_revises_single_version(monkeypatch):
    from types import SimpleNamespace
    from perfsage.vnext import single_version_summary as single
    row=dict(app_name='a',test_scene_name='s',atom_scene_operation='op',target_count=4)
    analysis=dict(frame_decisions=dict(selected=[]),frame_comparisons=[])
    result=dict(overview=dict(operation_comparison=dict(rows=[row]),agent_version_summary=dict(html=''),
        trace_frame_analysis=dict(groups=[dict(row,agent_analysis=analysis)])))
    monkeypatch.setattr(single,'_operation_settings',lambda *_:None)
    updated=single.refresh_investigation_summaries(SimpleNamespace(manifest={}),result,lambda:None)
    summary=updated['overview']['operation_comparison']['rows'][0]['operation_evidence']['operation_summary']
    assert summary['last_attempt']['phase']=='revised'
    assert '本版' in summary['overview']['text'] and '基线' not in summary['overview']['text']


def test_empty_frame_selection_revises_comparison_on_resume(tmp_path,monkeypatch):
    from test_operation_agent_summary import setup
    from perfsage.vnext import operation_agent_summary as ops
    context,result=setup(tmp_path,[2])
    context.manifest['config'].update(summary_architecture='langchain-framewise-codrax/1')
    result['overview']['operation_summary_completed_stages']=[1,2,6]
    row=result['overview']['operation_comparison']['rows'][0]
    row['operation_evidence']=dict(summary_html='<p>已有测量。</p>',
        execution_flow=dict(windows={'pair':[0,1]},executions=[]),
        operation_summary=dict(phase='first',overview=dict(text='初稿',refs=[]),items=[]))
    monkeypatch.setattr(ops,'model_settings',lambda *_:None)
    monkeypatch.setattr(ops.version_summary,'_version_scope',lambda *_:False)
    monkeypatch.setattr(ops,'_run',lambda *args,**kw:dict(status='succeeded',
        frame_decisions=dict(selected=[],schema='frame-decisions/2',decisions={}),frame_comparisons=[]))
    output=ops.add_summaries(context,result,resume_investigation=True)
    revision=output['overview']['operation_comparison']['rows'][0]['operation_evidence']['operation_summary']
    assert revision['last_attempt']['phase']=='revised'
    assert revision['overview']['text']=='初稿'


@pytest.mark.parametrize('message,expected',[
    ('maximum context length exceeded',['alpha','alpha']),
    ('unsupported parameter',['alpha','beta'])])
def test_graph_copy_recovery_does_not_replay_graph(models,monkeypatch,message,expected):
    from openai import BadRequestError
    answer=dict(overview='耗时 80 ms。',overview_refs=['F1','F2'],items=[])
    facts=dict(F1=dict(kind='measurement',value='1 ms'),F2=dict(kind='measurement',value='2 ms'))
    calls=[]
    def validate(value):
        if value is answer:
            raise operation_summary.OperationCopyRepair(value,facts,False,'unsupported',
                copy_issues=dict(overview={('80','ms')}))
        return value
    async def invoke(endpoint,settings,prompt,evidence,check,*args):
        calls.append(endpoint['model'])
        if len(calls)==1:
            assert settings['operation_harness']=='langgraph'
            try:
                validate(answer)
            except operation_summary.OperationCopyRepair as repair:
                response=httpx.Response(400,request=httpx.Request('POST',endpoint['url']))
                raise repair from BadRequestError(message,response=response,body={'message':message})
        assert settings['operation_harness'] is None and set(evidence)=={'overview'}
        return dict(overview='已核对耗时。')
    monkeypatch.setattr(summary_agent,'_operation_json',invoke)
    result=asyncio.run(summary_agent.request_report_json(dict(models,operation_harness='langgraph'),'JSON',
        dict(scope='operation_comparison',facts=facts),lambda:None,max_tokens=512,validate=validate))
    assert result['overview']=='已核对耗时。' and calls==expected


@pytest.mark.parametrize('patch,accepted',[('测量负载较高。',True),('相比基线变慢。',False)])
def test_first_single_version_copy_gets_one_local_correction(monkeypatch,models,patch,accepted):
    from perfsage.vnext.single_version_summary import SCHEMA
    row=dict(target_count=4,operation_evidence=dict(schema=SCHEMA,summary_html='<p>已记录测量负载。</p>'))
    calls=[]
    async def respond(settings,prompt,evidence,check,**kwargs):
        calls.append(evidence)
        if len(calls)==1:
            return kwargs['agent_validator'](dict(overview='比基线变慢。',overview_refs=['F1'],
                outline=dict(angle='测量负载',lead_ref='F1',lead_scope='single_side',findings=[]),items=[]))
        assert set(evidence)=={'overview'} and set(evidence['overview']['facts'])=={'F1'}
        return dict(overview=patch)
    monkeypatch.setattr(summary_agent,'request_operation_json',respond)
    result=operation_summary.compose_operation_summary(row,models,lambda:None,has_baseline=False)
    revision=result['operation_evidence']['operation_summary']
    assert len(calls)==2 and '基线' not in revision['overview']['text']
    assert revision['last_attempt']['copy_repair']['status']==('succeeded' if accepted else 'failed')
    if accepted:
        assert revision['phase']=='first' and revision['overview']['text']==patch
    else:
        assert revision['generation_mode']=='statistics_only'
