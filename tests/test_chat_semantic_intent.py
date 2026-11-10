"""Structured model interpretation is authoritative; rules cannot reclassify it."""
import asyncio
import json

import httpx
import pytest

from perfsage.workbench import chat_intent
from perfsage.workbench.chat_intent import Decision, classify as real_classify
from perfsage.workbench.contracts import WorkbenchError
from test_codrax_inquiry import investigation
from test_inquiry_lightweight import client
from test_workbench_app import service

MODEL = dict(enabled=True, timeout_seconds=2,
    endpoints=[dict(url='https://model.invalid/v1/chat/completions', model='test', api_key='synthetic')])


def response(intent='report', focus='解释依据', target=None, question=''):
    return dict(intent=intent, focus=focus, target_job_id=target, clarification=question, create_analysis=False,application_name=None)


def install_model(monkeypatch, value, *, status=200, delay=0):
    original = httpx.AsyncClient
    seen = []
    async def handle(request):
        seen.append(json.loads(request.content))
        if delay:
            await asyncio.sleep(delay)
        return httpx.Response(status, json=dict(choices=[dict(finish_reason='stop', message=dict(content=json.dumps(value, ensure_ascii=False)))]))
    def client(**kwargs):
        assert kwargs['trust_env'] is False
        return original(transport=httpx.MockTransport(handle), **kwargs)
    monkeypatch.setattr(chat_intent.httpx, 'AsyncClient', client)
    return seen


def test_real_protocol_uses_current_turn_history_and_only_selected_metadata(monkeypatch):
    job = 'job-' + 'a' * 32
    seen = install_model(monkeypatch, response(target=job))
    context = dict(selected_job_id=job, jobs=[dict(id=job, status='completed', kind='analysis'),
        dict(id='job-'+'b'*32, status='completed', private='hidden')], attachments=[], roots=['private'], profiles=['private'])
    result = asyncio.run(real_classify(MODEL, '不是重跑，解释依据', [dict(role='user', content='刚才的报告')], context))
    assert result == Decision('report', '解释依据', job)
    packet = json.loads(seen[0]['messages'][1]['content'])
    assert packet['history'][0]['content'] == '刚才的报告'
    assert packet['jobs'] == [dict(id=job, status='completed', kind='analysis')]
    assert 'roots' not in packet and 'profiles' not in packet and 'private' not in json.dumps(packet)
    assert 'tools' not in seen[0] and seen[0]['response_format'] == dict(type='json_object')


@pytest.mark.parametrize('value', [
    response(intent='invented'), response(focus='不是用户说的话'),
    response(target='job-'+'f'*32), dict(response(), extra='execute'),
    response(intent='clarify', focus='', question=''),
    response(intent='mcp'), dict(response(),create_analysis=True),
    dict(response(),application_name='虚构的应用'),
])
def test_invalid_intents_clarify_and_never_fall_back_to_keyword_dispatch(monkeypatch, value):
    install_model(monkeypatch, value)
    result = asyncio.run(real_classify(MODEL, '解释依据', [], {}))
    assert result.intent == 'clarify' and not result.target_job_id


@pytest.mark.parametrize('status,delay,timeout', [(500, 0, 2), (200, .2, .01)])
def test_model_failure_and_total_timeout_are_fail_closed(monkeypatch, status, delay, timeout):
    install_model(monkeypatch, response(), status=status, delay=delay)
    with pytest.raises(WorkbenchError) as error:
        asyncio.run(real_classify(dict(MODEL, timeout_seconds=timeout), '解释依据', [], {}))
    assert error.value.code == 'intent_unavailable'


def test_missing_model_never_uses_legacy_router():
    with pytest.raises(WorkbenchError):
        asyncio.run(real_classify(None, '分析性能问题', [], {}))


def test_one_model_correction_repairs_negated_scope_without_rule_rewriting(monkeypatch):
    message='不要采用内核绝对时间，按相对Trace起点后1000-2000ms查微信的性能异常。'
    positive='按相对Trace起点后1000-2000ms查微信的性能异常。'
    original=httpx.AsyncClient;calls=[]
    async def handle(request):
        calls.append(json.loads(request.content))
        focus=message if len(calls)==1 else positive
        value=dict(response(intent='performance',focus=focus),application_name='微信')
        return httpx.Response(200,json=dict(choices=[dict(finish_reason='stop',message=dict(content=json.dumps(value,ensure_ascii=False)))]))
    monkeypatch.setattr(chat_intent.httpx,'AsyncClient',lambda **kwargs:original(transport=httpx.MockTransport(handle),**kwargs))
    result=asyncio.run(real_classify(MODEL,message,[],{}))
    assert result.intent=='performance' and result.focus==positive and len(calls)==2
    assert len(calls[1]['messages'])==4


@pytest.mark.parametrize('stream', [False, True])
def test_report_intent_cannot_be_overridden_by_trace_keywords(service, monkeypatch, stream):
    from test_report_followups import publish
    app, browser, headers, project = client(service)
    job, _ = publish(app.state.store, project, 'b', '<p>已有判定证据。</p>')
    message = '别再去深挖原始Trace，也不用MCP。我要知道这份结果为何如此判定。'
    async def classify(*args):
        return Decision('report', '我要知道这份结果为何如此判定。', job)
    def forbidden(*args, **kwargs):pytest.fail('model report intent was overridden downstream')
    async def report(config, model, current, history, mode, handlers, check, **kwargs):
        assert kwargs['report_only'] and config['mcp_servers'] == {}
        assert set(handlers) == {'list_resources', 'read_report'}
        assert current == message
        yield dict(type='result', result=dict(provider='langchain', reply='只解释已保存依据。'))
    monkeypatch.setattr(chat_intent, 'classify', classify)
    monkeypatch.setattr('perfsage.workbench.codrax_inquiry.response', forbidden)
    monkeypatch.setattr('perfsage.workbench.agent_trace_sources.trace_grants', forbidden)
    monkeypatch.setattr('perfsage.workbench.agent_process.reply', forbidden)
    monkeypatch.setattr('perfsage.workbench.agent_chat.reply', report)
    result = browser.post('/api/workbench/v1/chat?stream='+str(stream).lower(), headers=headers,
        json=dict(message=message, selected_job_id=job, history=[dict(role='user', content='深入取证')]))
    assert result.status_code == 200, result.text
    answer = next(x['result'] for x in map(json.loads, result.text.splitlines()) if x['type']=='result') if stream else result.json()
    assert answer['reply'] == '只解释已保存依据。'


@pytest.mark.parametrize('focus,application', [
    ('1000-1040ms区间内微信应用性能不对劲，看看轨迹能说明什么。', '微信'),
    ('1000-1040ms内com.example.demo有CPU异常，看看轨迹能说明什么。', 'com.example.demo'),
])
@pytest.mark.parametrize('bind_target',[True,False])
def test_semantic_performance_dispatch_preserves_literal_scope_and_original_question(investigation, monkeypatch, focus, application, bind_target):
    case = investigation
    message = '不用给我开新任务。'+focus
    async def classify(*args):return Decision('performance', focus, case['job'] if bind_target else None, application_name=application)
    monkeypatch.setattr(chat_intent, 'classify', classify)
    result = case['client'].post('/api/workbench/v1/chat?stream=false', headers=case['headers'],
        json=dict(message=message, selected_job_id=case['job'], profile_id=case['profile']))
    assert result.status_code == 200, result.text
    assert result.json()['provider'] == 'codrax'
    call = json.loads(case['record'].read_text('utf-8').splitlines()[0])
    handoff = json.loads(call['prompt'].split('\n', 1)[1])
    assert handoff['question'] == message and handoff['scope']['application_name'] == application
    assert handoff['scope']['time_range']['start_ns'] == '1000000000'
    assert handoff['scope']['time_range']['end_ns'] == '1040000000'


def test_semantic_operation_uses_positive_focus_and_reviewed_context_target(service, monkeypatch):
    from test_report_followups import publish
    app, browser, headers, project = client(service)
    job, _ = publish(app.state.store, project, 'c', '<p>已有报告。</p>')
    async def classify(*args):return Decision('operation', '重跑它', job)
    monkeypatch.setattr(chat_intent, 'classify', classify)
    monkeypatch.setattr('perfsage.workbench.codrax_inquiry.response', lambda *a, **k: pytest.fail('operation reached codrax'))
    result = browser.post('/api/workbench/v1/chat?stream=false', headers=headers,
        json=dict(message='报告解释到此为止，现在重跑它', selected_job_id=job))
    assert result.status_code == 200, result.text
    assert result.json()['plan']['action'] == 'rerun' and result.json()['plan']['job_id'] == job
    assert result.json()['execution'] == 'review'


def test_clarification_and_model_errors_never_dispatch(service, monkeypatch):
    _, browser, headers, _ = client(service)
    def forbidden(*args, **kwargs):pytest.fail('unclear intent reached a handler')
    monkeypatch.setattr('perfsage.workbench.assistant.plan', forbidden)
    monkeypatch.setattr('perfsage.workbench.codrax_inquiry.response', forbidden)
    async def classify(*args):return Decision('clarify', '', clarification='请明确先创建任务还是解释报告？')
    monkeypatch.setattr(chat_intent, 'classify', classify)
    answer = browser.post('/api/workbench/v1/chat?stream=false', headers=headers, json=dict(message='两个都做一下吧'))
    assert answer.status_code == 200 and '明确' in answer.json()['plan']['reply']
    async def fail(*args):raise WorkbenchError('intent_unavailable', 503)
    monkeypatch.setattr(chat_intent, 'classify', fail)
    assert browser.post('/api/workbench/v1/chat?stream=false', headers=headers, json=dict(message='分析性能问题')).status_code == 503
    assert browser.post('/api/workbench/v1/chat?stream=false', headers=headers,
        json=dict(message='分析性能问题', intent='performance')).status_code == 422


def test_semantic_creation_does_not_need_creation_keywords(investigation, monkeypatch):
    case = investigation
    focus = '给当前附件起个启动分析作业'
    async def classify(*args):return Decision('operation', focus, create_analysis=True)
    monkeypatch.setattr(chat_intent, 'classify', classify)
    monkeypatch.setattr('perfsage.workbench.assistant.ask_action', lambda *a, **k: pytest.fail('clear semantic creation reached model planning'))
    with case['store'].db() as db:
        dataset = db.execute('SELECT dataset_id FROM jobs WHERE id=?', (case['job'],)).fetchone()[0]
    result = case['client'].post('/api/workbench/v1/chat?stream=false', headers=case['headers'],
        json=dict(message='别再解读旧报告了，'+focus, profile_id=case['profile'], attachment_ids=[dataset]))
    assert result.status_code == 200, result.text
    assert result.json()['source'] == 'builtin' and result.json()['execution'] == 'review'
    assert result.json()['plan']['parameters']['analysis_kind'] == 'startup'
    assert not case['record'].exists()


def test_semantic_report_pair_preserves_only_explicit_read_targets(service, monkeypatch):
    from test_report_followups import publish
    app, browser, headers, project = client(service)
    first, _ = publish(app.state.store, project, 'a', '<p>第一份报告。</p>')
    second, _ = publish(app.state.store, project, 'b', '<p>第二份报告。</p>')
    other, _ = publish(app.state.store, project, 'c', '<p>未选择报告。</p>')
    focus = f'比较报告{first}和{second}的结论依据'
    async def classify(*args):return Decision('report', focus)
    async def report(config, model, current, history, mode, handlers, check, **kwargs):
        assert kwargs['report_only']
        resources = await handlers['list_resources']()
        assert {row['id'] for row in resources['jobs']} == {first, second}
        assert (await handlers['read_report'](other, '依据'))['status'] == 'clarification_required'
        for job in (first, second):
            assert (await handlers['read_report'](job, '报告'))['status'] != 'clarification_required'
        yield dict(type='result', result=dict(provider='langchain', reply='按两份已保存报告比较。'))
    monkeypatch.setattr(chat_intent, 'classify', classify)
    monkeypatch.setattr('perfsage.workbench.agent_chat.reply', report)
    result = browser.post('/api/workbench/v1/chat?stream=false', headers=headers, json=dict(message=focus))
    assert result.status_code == 200, result.text
    assert result.json()['reply'] == '按两份已保存报告比较。'


@pytest.mark.parametrize('action',['jobs','reports'])
def test_semantic_operations_project_actions_without_model_execution_claims(action):
    from perfsage.workbench.assistant import validate_plan
    job='job-'+'a'*32
    context=dict(semantic_intent=dict(intent='operation',target_job_id=job if action=='reports' else None))
    value=dict(action=action,reply='已为你执行完成。')
    if action=='reports':value['job_id']=job
    result=validate_plan(value,'打开当前报告' if action=='reports' else '列出已完成的任务',context)
    assert result['action']==action and 'reply' not in result
    with pytest.raises(ValueError):validate_plan(value,'操作',{})
    with pytest.raises(ValueError):validate_plan(dict(value,execute=True),'操作',context)
    if action=='reports':
        with pytest.raises(ValueError):validate_plan(dict(value,job_id='job-'+'b'*32),'操作',context)


def test_saved_trace_semantic_target_cannot_ignore_conflicting_new_attachment(investigation, monkeypatch):
    from perfsage.workbench.inputs import UploadSink
    case=investigation
    with case['store'].db() as db:
        actor=db.execute("SELECT id FROM users WHERE username='analyst'").fetchone()[0]
        before=[tuple(row) for row in db.execute('SELECT * FROM jobs')]
    sink=UploadSink(case['store'],case['project']['id'],actor,'conflicting.ftrace')
    sink.write(b'a different synthetic trace\n');new=sink.finish()
    async def classify(*args):return Decision('saved_trace','查清这帧在等谁',case['job'])
    monkeypatch.setattr(chat_intent,'classify',classify)
    result=case['client'].post('/api/workbench/v1/chat?stream=false',headers=case['headers'],
        json=dict(message='查清这帧在等谁',selected_job_id=case['job'],attachment_ids=[new['id']]))
    assert result.status_code==200 and '附件与所选任务不同' in result.json()['reply'],result.text
    assert not case['record'].exists()
    with case['store'].db() as db:assert before==[tuple(row) for row in db.execute('SELECT * FROM jobs')]
