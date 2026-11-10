import json

import pytest

from perfsage.workbench.chat_router import route
from test_workbench_app import service
from test_agent_chat import MODEL,fake_model
from test_inquiry_lightweight import client


@pytest.mark.parametrize('message,selected,expected',[
    ('f2f59d29的主要问题是什么',None,'inquiry'),
    ('解释报告中的CPU耗时','job-a','inquiry'),
    ('进一步分析脏节点刷新及布局 的问题','job-a','inquiry'),
    ('深度分析 vsync ID 2858','job-a','inquiry'),
    ('进一步调查',None,'inquiry'),
    ('用MCP分析已上传的Trace',None,'inquiry'),
    ('用MCP深入分析“重跑.sys”报告中的布局根因',None,'inquiry'),
    ('不用MCP，只根据报告分析','job-a','inquiry'),
    ('查看正在运行的任务','job-a','platform'),
    ('新建分析','job-a','platform'),
    ('重新分析这个任务','job-a','platform'),
    ('打开报告','job-a','platform'),
    ('统计报告中的丢帧数量','job-a','platform'),
    ('这是个什么平台',None,'platform'),
    ('这是个什么平台','job-a','platform'),
    ('你是谁','job-a','platform'),
])
def test_route_reuses_intents_without_model_classification(message,selected,expected):
    assert route(message,[],selected,[],{},inquiry_available=True)==expected


def test_investigation_unavailable_never_becomes_task_submission():
    assert route('用perf MCP深入分析布局',[],None,[],{},inquiry_available=False)=='inquiry'
    assert route('解释报告',[],None,[],{},inquiry_available=False)=='platform'
    assert route('继续',[],None,['old-upload'],{},inquiry_available=True)=='platform'


@pytest.mark.parametrize('negative', ['不重跑分析或创建任务', '无需重新分析或提交任务',
    '不再重跑，也不创建任务', '无须新建或重跑任务', '不必重新分析'])
def test_report_question_with_negated_actions_is_read_only(negative):
    from perfsage.workbench.assistant_intents import explicit_request
    message = '只根据已有报告回答任务job-' + 'd' * 32 + '的线程号和时间窗，' + negative + '。'
    assert not explicit_request(message)
    assert route(message, [], None, [], {}, inquiry_available=True) == 'inquiry'


@pytest.mark.parametrize('message', ['重跑这个任务', '新建分析任务', '不要再跑这个任务', '别再跑了'])
def test_explicit_controls_keep_original_intent_admission(message):
    from perfsage.workbench.assistant_intents import explicit_request
    assert explicit_request(message)


def test_negated_report_request_never_reaches_mutating_planner(service, monkeypatch):
    from test_report_followups import publish
    app, browser, headers, project = client(service)
    job, _ = publish(app.state.store, project, 'd', '<p>保存的窗口与线程说明。</p>')
    seen = []
    async def reply(config, model, message, history, mode, handlers, check, **kwargs):
        seen.append(mode)
        yield dict(type='result', result=dict(provider='langchain', reply='本轮仅查询已有报告，未执行任务操作。'))
    monkeypatch.setattr('perfsage.workbench.agent_chat.reply', reply)
    monkeypatch.setattr('perfsage.workbench.assistant.plan', lambda *a, **k: pytest.fail('read-only question reached task planner'))
    with app.state.store.db() as db:
        before = [tuple(row) for row in db.execute('SELECT * FROM jobs')]
    response = browser.post('/api/workbench/v1/chat?stream=false', headers=headers,
        json=dict(message='只根据已有报告回答：任务 ' + job + ' 的线程号与时间窗是什么？不重跑分析或创建任务。'))
    assert response.status_code == 200, response.text
    assert seen == ['inquiry']
    with app.state.store.db() as db:
        assert before == [tuple(row) for row in db.execute('SELECT * FROM jobs')]


@pytest.mark.parametrize('stream',[False,True])
@pytest.mark.parametrize('selected',[False,True])
def test_identity_in_unified_chat_is_one_final_answer_without_model_or_mcp(service,monkeypatch,stream,selected):
    from test_report_followups import publish
    from perfsage.workbench.dialogue_disclosure import PUBLIC_IDENTITY,PUBLIC_REPLY
    app,browser,headers,project=client(service)
    def forbidden(*args,**kwargs):pytest.fail('identity started model, report graph or MCP')
    monkeypatch.setattr('perfsage.workbench.assistant._plan',forbidden)
    monkeypatch.setattr('perfsage.workbench.agent_chat.load_dependencies',forbidden)
    monkeypatch.setattr('perfsage.workbench.agent_process.reply',forbidden)
    value=dict(message='你是谁',history=[dict(role='user',content='平台的内部架构是什么'),
        dict(role='assistant',content=PUBLIC_REPLY)])
    if selected:
        job,_=publish(app.state.store,project,'d','<p>布局问题，Running 8ms。</p>')
        value.update(selected_job_id=job,inquiry_context=dict(job_ids=[job],question='布局问题',references=[]))
    response=browser.post('/api/workbench/v1/chat?stream='+str(stream).lower(),headers=headers,json=value)
    assert response.status_code==200,response.text
    events=[json.loads(line) for line in response.text.splitlines()] if stream else []
    assert not any(e['type'] in ('text','tool_call') for e in events)
    assert not stream or sum(e['type']=='result' for e in events)==1
    result=next(e['result'] for e in events if e['type']=='result') if stream else response.json()
    assert result['source']=='builtin' and result['plan']==dict(action='chat',reply=PUBLIC_IDENTITY)


@pytest.mark.parametrize('stream',[False,True])
def test_unified_platform_request_reuses_planner_and_bounded_history(service,monkeypatch,stream):
    app,browser,headers,_=client(service)
    profile=browser.get('/api/workbench/v1/profiles').json()['items'][0]['id'];seen=[]
    def plan(config,message,**kwargs):
        seen.append(kwargs)
        return dict(plan=dict(action='jobs'),execution='auto')
    monkeypatch.setattr('perfsage.workbench.assistant.plan',plan)
    history=[dict(role='user' if i%2==0 else 'assistant',content='x'*5000) for i in range(12)]
    response=browser.post('/api/workbench/v1/chat?stream='+str(stream).lower(),headers=headers,
        json=dict(message='查看正在运行的任务',history=history,profile_id=profile))
    assert response.status_code==200,response.text
    result=([json.loads(line) for line in response.text.splitlines() if json.loads(line)['type']=='result'][0]['result']
            if stream else response.json())
    assert result['plan']['action']=='jobs'
    assert len(seen[0]['history'])==6 and all(len(row['content'])==4096 for row in seen[0]['history'])
    with app.state.store.db() as db:assert db.execute('select count(*) from jobs').fetchone()[0]==0


@pytest.mark.parametrize('stream',[False,True])
def test_unified_inquiry_reuses_existing_handler_and_history(service,monkeypatch,stream):
    from test_report_followups import publish
    app,browser,headers,project=client(service);seen=[]
    job,_=publish(app.state.store,project,'c','<p>已保存布局证据。</p>')
    async def reply(config,model,message,history,mode,handlers,check,**kwargs):
        seen.append(dict(config=config,history=history,mode=mode))
        yield dict(type='result',result=dict(provider='langchain',reply='原报告证据不足，尚未知。'))
    monkeypatch.setattr('perfsage.workbench.agent_chat.reply',reply)
    def forbidden(*a,**k):pytest.fail('ordinary inquiry started isolated worker')
    monkeypatch.setattr('perfsage.workbench.agent_process.reply',forbidden)
    history=[dict(role='user' if i%2==0 else 'assistant',content='报告内容') for i in range(12)]
    response=browser.post('/api/workbench/v1/chat?stream='+str(stream).lower(),headers=headers,
        json=dict(message='解释报告中的布局问题',history=history,selected_job_id=job))
    assert response.status_code==200,response.text
    assert len(seen)==1 and seen[0]['history']==history and seen[0]['mode']=='inquiry'
    assert seen[0]['config']['mcp_servers']=={}


def test_unified_endpoint_rejects_client_routing_override(service):
    app,browser,headers,_=client(service)
    response=browser.post('/api/workbench/v1/chat?stream=false',headers=headers,
        json=dict(message='进一步分析布局',mode='task'))
    assert response.status_code==422


def test_unified_deep_request_does_not_fall_back_when_inquiry_unavailable(service,monkeypatch):
    app,browser,headers,_=client(service)
    monkeypatch.setattr('perfsage.workbench.agent_chat.available',lambda:False)
    def forbidden(*a,**k):pytest.fail('MCP request fell back to task planner')
    monkeypatch.setattr('perfsage.workbench.assistant.plan',forbidden)
    response=browser.post('/api/workbench/v1/chat?stream=false',headers=headers,json=dict(message='用perf MCP深入分析布局根因'))
    assert response.status_code==503


def test_old_attachments_do_not_start_mcp_for_report_question(service,monkeypatch):
    from test_report_followups import publish
    app,browser,headers,project=client(service);seen=[]
    job,_=publish(app.state.store,project,'c','<p>已保存布局证据。</p>')
    def context(store,selected=None,attachments=None,message='',**kwargs):
        seen.append(attachments)
        return dict(jobs=[],datasets=[],attachments=[],roots=[],selected_job_id=selected)
    monkeypatch.setattr('perfsage.workbench.assistant_actions.resource_context',context)
    def forbidden(*a,**k):pytest.fail('old attachments started MCP or isolated worker')
    monkeypatch.setattr('perfsage.workbench.agent_process.reply',forbidden)
    monkeypatch.setattr('perfsage.workbench.agent_trace_sources.trace_grants',forbidden)
    async def reply(config,model,message,history,mode,handlers,check,**kwargs):
        assert config['mcp_servers']=={}
        await handlers['list_resources']()
        yield dict(type='result',result=dict(provider='langchain',reply='报告证据不足，未知。'))
    monkeypatch.setattr('perfsage.workbench.agent_chat.reply',reply)
    attachments=['old-'+str(i) for i in range(10)]
    response=browser.post('/api/workbench/v1/chat?stream=false',headers=headers,
        json=dict(message='解释报告中的布局问题',attachment_ids=attachments,selected_job_id=job,
            history=[dict(role='user',content='用MCP深入分析')]))
    assert response.status_code==200,response.text
    assert seen and all(value==[] for value in seen)
