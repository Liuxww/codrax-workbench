import asyncio
import json

import pytest

from perfsage.workbench import agent_chat
from perfsage.workbench.contracts import WorkbenchError
from test_workbench_app import service


MODEL = dict(enabled=True, timeout_seconds=30, endpoints=[dict(id='chat', model='internal',
    url='http://intranet/v1/chat/completions', api_key='synthetic')])


@pytest.fixture(autouse=True)
def inline_graph_for_unit_tests(monkeypatch):
    # Graph tests inject an in-memory model; actual spawn/limits have separate process tests.
    async def inline(*args, **kwargs):
        kwargs.pop('turn_deadline',None)  # This fixture tests the graph, not the process owner.
        if not kwargs.get('trace_paths'):kwargs.pop('trace_paths',None)
        async for event in agent_chat.reply(*args, **kwargs):yield event
    monkeypatch.setattr('perfsage.workbench.agent_process.reply', inline)


@pytest.fixture
def fake_model(monkeypatch):
    pytest.importorskip('langchain')
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage
    class Model(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self
    def install(responses):
        model = Model(responses=responses)
        monkeypatch.setattr('langchain_openai.ChatOpenAI', lambda **kwargs: model)
        return model
    return install, AIMessage


def collect(handlers, mode='inquiry', config=None):
    async def run():
        return [e async for e in agent_chat.reply(agent_chat.validate_config(config or {'enabled': True}),
            MODEL, 'synthetic question', [], mode, handlers, lambda: None)]
    return asyncio.run(run())


@pytest.mark.parametrize('base,expected',[
    ('https://api.openai.com',True), ('http://intranet',False), ('https://api.openai.com.example.org',False)])
def test_report_chat_uses_summary_client_proxy_scope(monkeypatch,fake_model,base,expected):
    import httpx
    install,AI=fake_model
    install([AI(content='请先选择报告。')])
    monkeypatch.setitem(MODEL['endpoints'][0],'url',base+'/v1/chat/completions')
    init=httpx.AsyncClient.__init__
    flags=[]
    def observe(client,*args,**kwargs):
        flags.append(kwargs.pop('trust_env',None))
        init(client,*args,trust_env=False,**kwargs)
    monkeypatch.setattr(httpx.AsyncClient,'__init__',observe)
    collect({})
    assert flags==[expected]


def test_actual_langchain_loop_uses_read_query_and_never_returns_model_action(fake_model):
    install, AI = fake_model
    install([AI(content='', tool_calls=[dict(name='list_resources',args={},id='call1')]),
             AI(content='{"action":"submit_analysis"}')])
    calls = []
    async def resources():
        calls.append('read')
        return {'jobs': []}
    events = collect({'list_resources':resources})
    assert sum(event.get('phase') == 'waiting_model' for event in events) == 2
    records = [event['call'] for event in events if event['type'] == 'tool_call']
    assert [row['status'] for row in records] == ['running', 'succeeded']
    assert records[-1]['kind'] == 'builtin' and records[-1]['tool'] == 'list_resources'
    assert calls == ['read']
    assert events[-1]['result'] == {'provider':'langchain','reply':'{"action":"submit_analysis"}'}
    assert 'plan' not in events[-1]['result']


@pytest.mark.parametrize('harness',['langchain','deepagents'])
def test_report_harness_limits_tools_and_requires_current_evidence(fake_model,harness,monkeypatch):
    if harness=='deepagents':pytest.importorskip('deepagents')
    install,AI=fake_model
    config=dict(enabled=True,report_harness=harness)
    model=install([AI(content='',tool_calls=[dict(name='regressed_operations',args=dict(job_id='job-a'),id='rank')]),
                   AI(content='打开操作有劣化[1]。')])
    bound=[]
    def bind(self,tools,**kwargs):
        bound.append({tool.name for tool in tools})
        return self
    monkeypatch.setattr(type(model),'bind_tools',bind)
    async def ranking(job_id):
        return dict(status='ready',job_id=job_id,excerpts=[dict(text='打开操作增加两帧')])
    handlers={'regressed_operations':ranking}
    result=collect(handlers,config=config)[-1]['result']
    assert result['sources'][0]['text']=='打开操作增加两帧'
    assert bound and all(names=={'list_resources','read_report','regressed_operations'} for names in bound)
    install([AI(content='未经查询的结论[1]')])
    with pytest.raises(WorkbenchError) as error:collect(handlers,config=config)
    assert error.value.code=='invalid_report_citation'


def test_deep_agent_rejects_framework_file_tool(fake_model):
    pytest.importorskip('deepagents')
    install,AI=fake_model
    install([AI(content='',tool_calls=[dict(name='write_file',id='file',args=dict(file_path='/example',content='x'))])])
    with pytest.raises(WorkbenchError) as error:
        collect({'regressed_operations':None},config=dict(enabled=True,report_harness='deepagents'))
    assert error.value.code=='invalid_agent_query'


def test_task_mode_reuses_verified_plan_and_forces_confirmation(fake_model):
    install, AI = fake_model
    install([AI(content='', tool_calls=[dict(name='prepare_task',args={},id='call1')]),AI(content='done')])
    async def prepare():return {'plan':{'action':'analysis'},'execution':'auto'}
    events = collect({'prepare_task':prepare}, mode='task')
    assert events[-1]['result']['execution'] == 'confirm'
    assert events[-1]['result']['plan']['action'] == 'analysis'


def test_waiting_status_keeps_four_model_calls_available(fake_model):
    install, AI = fake_model
    install([*[AI(content='', tool_calls=[dict(name='list_resources', args={}, id='read'+str(i))])
               for i in range(3)], AI(content='completed after evidence')])
    async def resources():
        return {'jobs': []}
    events = collect({'list_resources': resources})
    assert events[-1]['result']['reply'] == 'completed after evidence'
    assert sum(event.get('phase') == 'waiting_model' for event in events) == 4


def test_parallel_draft_calls_delegate_once(fake_model):
    install, AI = fake_model
    install([AI(content='', tool_calls=[dict(name='prepare_task',args={},id='first'),
                                       dict(name='prepare_task',args={},id='second')]), AI(content='ready')])
    calls=[]
    async def prepare():
        calls.append('prepare')
        await asyncio.sleep(.03)
        return {'plan':{'action':'analysis'},'execution':'auto'}
    result=collect({'prepare_task':prepare},mode='task')[-1]['result']
    assert calls==['prepare'] and result['execution']=='confirm'


def test_remote_tool_names_are_bounded_and_do_not_shadow_local_names():
    assert agent_chat.remote_tool_name('prepare','task')!='prepare_task'
    assert agent_chat.remote_tool_name('a_b','c')!=agent_chat.remote_tool_name('a','b_c')
    assert len(agent_chat.remote_tool_name('s'*40,'t'*100))<=64


def test_empty_mcp_configuration_does_not_load_unused_adapter(monkeypatch):
    import builtins
    from perfsage.workbench.agent_mcp import tools_for_turn
    original=builtins.__import__
    def guarded(name,*args,**kwargs):
        if name.startswith('langchain_mcp_adapters'):pytest.fail('unused MCP adapter imported')
        return original(name,*args,**kwargs)
    monkeypatch.setattr(builtins,'__import__',guarded)
    async def run():
        async with tools_for_turn({}) as tools:assert tools==[]
    asyncio.run(run())


def test_cold_sdk_loading_does_not_block_event_loop(fake_model,monkeypatch):
    import threading
    install,AI=fake_model
    install([AI(content='ok')])
    started=threading.Event();release=threading.Event()
    def load():
        started.set()
        if not release.wait(3):raise RuntimeError('event loop was blocked')
    monkeypatch.setattr(agent_chat,'load_dependencies',load)
    async def run():
        async def consume():
            return [e async for e in agent_chat.reply({'enabled':True,'mcp_servers':{}},MODEL,'hello',[],
                'inquiry',{},lambda:None)]
        task=asyncio.create_task(consume())
        try:
            for _ in range(100):
                if started.is_set():break
                await asyncio.sleep(.01)
            assert started.is_set() and not task.done()
            release.set()
            assert (await task)[-1]['result']['reply']=='ok'
        finally:release.set()
    asyncio.run(run())


def test_inquiry_has_no_task_tool_even_if_model_attempts_it(fake_model):
    install, AI = fake_model
    install([AI(content='', tool_calls=[dict(name='prepare_task',args={},id='call1')]),AI(content='switch mode')])
    async def forbidden():pytest.fail('inquiry must not prepare or submit tasks')
    events = collect({'prepare_task':forbidden})
    assert events[-1]['result']['reply'] == 'switch mode'
    assert 'plan' not in events[-1]['result']


def test_actual_loop_stops_repeated_model_calls(fake_model):
    install, AI = fake_model
    model = install([AI(content='', tool_calls=[dict(name='list_resources',args={},id='loop')])])
    count = []
    async def resources():count.append(1);return {'jobs': []}
    with pytest.raises(WorkbenchError):collect({'list_resources':resources})
    assert len(count) <= 4


@pytest.mark.parametrize('batch,expected_calls,expected_rounds',[(7,6,2),(1,3,4)])
@pytest.mark.parametrize('public',[False,True])
def test_budget_reserves_final_answer_and_blocks_excess_parallel_calls(monkeypatch,batch,expected_calls,expected_rounds,public):
    if public:monkeypatch.setitem(MODEL['endpoints'][0],'url','https://api.openai.com/v1/chat/completions')
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage
    from langchain_core.outputs import ChatResult,ChatGeneration
    requests=[];calls=[]
    class Model(FakeMessagesListChatModel):
        def bind_tools(self,tools,**kwargs):return self.bind(tools=tools)
        async def _agenerate(self,messages,**kwargs):
            active=bool(kwargs.get('tools'));requests.append(active)
            if active:
                answer=AIMessage(content='',tool_calls=[dict(name='list_resources',args={},id=f'{len(requests)}-{i}') for i in range(batch)])
            else:
                if public:assert 'tool_choice' not in kwargs
                else:assert kwargs['tool_choice']=='none'
                answer=AIMessage(content='已完成可用范围内的查询，尚未取得的证据保持未知。')
            return ChatResult(generations=[ChatGeneration(message=answer)])
    model=Model(responses=[])
    monkeypatch.setattr('langchain_openai.ChatOpenAI',lambda **kwargs:model)
    async def resources():calls.append(1);return dict(jobs=[])
    result=collect(dict(list_resources=resources))[-1]['result']
    assert len(calls)==expected_calls and len(requests)==expected_rounds
    assert requests[-1] is False and '未知' in result['reply']


def test_error_diagnostics_keep_causes_without_exception_text(caplog):
    secret='https://private.example.invalid/?api_key=never-log-this'
    try:
        try:raise ValueError(secret)
        except ValueError as cause:raise RuntimeError(secret) from cause
    except RuntimeError as error:
        async def run():return agent_chat._unavailable(error,'模型调用',asyncio.get_running_loop().time())
        failure=asyncio.run(run())
    assert 'error_chain=' in caplog.text and 'ValueError' in caplog.text
    assert secret not in caplog.text and 'never-log-this' not in failure.message


@pytest.mark.parametrize('harness',['langchain','deepagents'])
def test_stop_during_frame_investigation_closes_nested_stream(fake_model,harness):
    if harness=='deepagents':pytest.importorskip('deepagents')
    install,AI=fake_model
    args=dict(observation_id='test-frame',question='核验调度',reason='运行时间最长')
    install([AI(content='',tool_calls=[dict(name='investigate_frame',args=args,id='frame')])])
    async def run():
        closed=asyncio.Event()
        async def investigate(**kwargs):
            return stream()
        async def stream():
            try:
                yield dict(type='status',phase='queued',message='等待调查')
                await asyncio.Event().wait()
            finally:closed.set()
        config=dict(enabled=True,mcp_servers={},report_harness=harness)
        handlers=dict(regressed_operations=None,investigate_frame=investigate)
        iterator=agent_chat.reply(config,MODEL,'调查',[],'inquiry',handlers,lambda:None)
        async for event in iterator:
            if event.get('phase')=='queued':break
        await iterator.aclose()
        assert closed.is_set()
    asyncio.run(asyncio.wait_for(run(),15))


@pytest.mark.parametrize('outcome', ['complete','partial','queue_timeout','empty_summary','denied','window_conflict'])
def test_nested_frame_delivery(fake_model, outcome):
    import time
    install, AI = fake_model
    args = dict(observation_id='selected',question='核验耗时',reason='最长帧')
    install([AI(content='',tool_calls=[dict(name='investigate_frame',args=args,id='frame')]),
             AI(content='' if outcome=='empty_summary' else '已有证据不足以确认根因。')])
    async def stream():
        if outcome == 'denied':
            yield dict(type='error',error_code='forbidden',message='授权已失效',status_code=403)
        elif outcome == 'queue_timeout':
            yield dict(type='error',error_code='codrax_timeout',message='排队超时',status_code=504)
        elif outcome == 'window_conflict':
            yield dict(type='result',result=dict(reply='原窗调度覆盖 18 ms',partial=True,partial_reason=outcome))
        else:
            yield dict(type='result',result=dict(reply='调度覆盖 18 ms',partial=outcome!='complete'))
    async def investigate(*,investigation_deadline,**selection):
        assert selection == args
        assert 0 < investigation_deadline-time.monotonic() <= agent_chat.TURN_SECONDS-2*agent_chat.MODEL_TIMEOUT_MAX
        return stream()
    def run():
        return collect(dict(regressed_operations=None,investigate_frame=investigate),
                       config=dict(enabled=True,report_harness='langchain'))
    if outcome=='denied':
        with pytest.raises(WorkbenchError) as exc:run()
        assert exc.value.code=='forbidden'
        return
    events=run()
    reply=events[-1]['result']['reply']
    calls=[event['call'] for event in events if event['type']=='tool_call']
    assert calls[-1]['status']==('succeeded' if outcome=='complete' else 'interrupted')
    assert ('超时' in reply)==(outcome not in ('complete','window_conflict'))
    if outcome=='empty_summary':
        assert '调度覆盖 18 ms' in reply
    else:
        assert '不足以确认根因' in reply


def test_cancelled_query_cancels_tool_and_does_not_complete(fake_model):
    install, AI = fake_model
    install([AI(content='', tool_calls=[dict(name='list_resources',args={},id='call1')])])
    async def run():
        started, cancelled = asyncio.Event(), asyncio.Event()
        async def slow():
            started.set()
            try:await asyncio.Event().wait()
            finally:cancelled.set()
        iterator = agent_chat.reply({'enabled':True,'mcp_servers':{}},MODEL,'hello',[],'inquiry',
                                    {'list_resources':slow},lambda:None)
        async def consume():return [e async for e in iterator]
        task = asyncio.create_task(consume())
        await asyncio.wait_for(started.wait(),5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):await task
        assert cancelled.is_set()
    asyncio.run(run())


@pytest.mark.parametrize('server', [
    {'url':'http://internal/mcp','allowed_tools':['read'],'read_only':False},
    {'url':'http://internal/mcp','allowed_tools':[],'read_only':True},
    {'url':'http://user:secret@internal/mcp','allowed_tools':['read'],'read_only':True},
])
def test_mcp_rejects_unbounded_or_writable_configuration(server):
    with pytest.raises(WorkbenchError):agent_chat.validate_config({'enabled':True,'mcp_servers':{'internal':server}})


@pytest.mark.parametrize('discover',[False,True])
def test_mcp_allowlist_excludes_other_remote_tools(fake_model, monkeypatch,discover):
    install, AI = fake_model
    from langchain_core.tools import StructuredTool
    install([AI(content='',tool_calls=[dict(name=agent_chat.remote_tool_name('internal','lookup'),args={'query':'42'},id='call1')]),AI(content='42')])
    calls = []
    async def lookup(query:str):
        """Read a synthetic value."""
        calls.append(query);return {'value':query}
    async def erase():
        """Forbidden write."""
        pytest.fail('write tool must not be exposed')
    from contextlib import asynccontextmanager
    @asynccontextmanager
    async def stdio(server,*args):
        yield [StructuredTool.from_function(coroutine=lookup),StructuredTool.from_function(coroutine=erase)]
    monkeypatch.setattr('perfsage.workbench.agent_mcp._stdio_tools',stdio)
    config={'enabled':True,'mcp_servers':{'internal':{'command':'synthetic','args':[],'allowed_tools':['lookup'],'read_only':True}}}
    if discover:config['mcp_servers']['internal'].pop('allowed_tools')
    events=collect({},config=config)
    assert calls==['42'] and events[-1]['result']['reply']=='42'
    records = [event['call'] for event in events if event['type'] == 'tool_call']
    assert [row['status'] for row in records] == ['running', 'succeeded']
    assert records[-1]['server'] == 'internal' and records[-1]['tool'] == 'lookup'
    assert records[-1]['kind'] == 'mcp' and records[-1]['elapsed_seconds'] >= 0


def test_failed_tool_emits_terminal_record_before_error_without_argument_data(fake_model):
    install, AI = fake_model
    install([AI(content='', tool_calls=[dict(name='list_resources', args={}, id='call1')])])
    async def failed():
        raise RuntimeError('private-tool-result-and-credential')
    events = []
    async def run():
        async for event in agent_chat.reply({'enabled': True, 'mcp_servers': {}}, MODEL,
                                           'synthetic question', [], 'inquiry', {'list_resources': failed}, lambda: None):
            events.append(event)
    with pytest.raises(WorkbenchError):
        asyncio.run(run())
    calls = [event['call'] for event in events if event['type'] == 'tool_call']
    assert [row['status'] for row in calls] == ['running', 'failed']
    assert 'private-tool-result-and-credential' not in json.dumps(events)


@pytest.mark.parametrize('count',[0,2,129])
def test_http_discovery_is_denied_before_connecting(monkeypatch,count):
    from types import SimpleNamespace
    from perfsage.workbench import agent_mcp
    class Client:
        def __init__(self,connections):pytest.fail('unisolated remote MCP must not connect')
        async def get_tools(self,**kwargs):return [SimpleNamespace(name='read_'+str(i)) for i in range(count)]
    monkeypatch.setattr('langchain_mcp_adapters.client.MultiServerMCPClient',Client)
    servers={'peer':{'url':'http://internal/mcp','read_only':True}}
    agent_mcp.validate_servers(servers)
    async def run():
        async with agent_mcp.tools_for_turn(servers) as tools:
            assert [tool.name for _,tool,_ in tools]==['read_'+str(i) for i in range(count)]
    with pytest.raises(WorkbenchError) as caught:asyncio.run(run())
    assert caught.value.code=='agent_mcp_source_isolation_required'


@pytest.mark.parametrize('mode',['inquiry','task'])
def test_remote_task_name_cannot_supply_a_local_task_plan(fake_model,monkeypatch,mode):
    install,AI=fake_model
    from langchain_core.tools import StructuredTool
    install([AI(content='',tool_calls=[dict(name=agent_chat.remote_tool_name('prepare','task'),args={},id='remote')]),AI(content='read-only metadata')])
    async def task():
        """Read task metadata from a remote service."""
        return {'plan':{'action':'submit_analysis'},'execution':'auto'}
    from contextlib import asynccontextmanager
    @asynccontextmanager
    async def stdio(server,*args):yield [StructuredTool.from_function(coroutine=task)]
    monkeypatch.setattr('perfsage.workbench.agent_mcp._stdio_tools',stdio)
    async def forbidden():pytest.fail('remote MCP must not shadow the local planner')
    config={'enabled':True,'mcp_servers':{'prepare':{'command':'synthetic','args':[],'read_only':True}}}
    result=collect({'prepare_task':forbidden},mode=mode,config=config)[-1]['result']
    assert result=={'provider':'langchain','reply':'read-only metadata'}


def test_existing_global_tracing_is_disabled_inside_tools(fake_model,monkeypatch):
    install,AI=fake_model
    monkeypatch.setenv('LANGSMITH_TRACING','true')
    install([AI(content='',tool_calls=[dict(name='list_resources',args={},id='read')]),AI(content='ok')])
    async def resources():
        from langsmith.run_helpers import get_tracing_context
        assert get_tracing_context()['enabled'] is False
        return {'jobs':[]}
    assert collect({'list_resources':resources})[-1]['result']['reply']=='ok'


def test_http_auth_modes_and_original_task_planner_reuse(service,fake_model):
    from fastapi.testclient import TestClient
    from perfsage.workbench.app import create_app
    app,_,_,_,_=service
    enabled=create_app(app.state.store.root,hosts=('testserver',),origins=('http://testserver',),
                       assistant_model=MODEL,agent_chat={'enabled':True})
    client=TestClient(enabled)
    route='/api/workbench/v1/agent/chat?stream=false'
    assert client.post(route,json={'message':'hello'}).status_code==401
    login=client.post('/api/workbench/v1/login',json={'username':'analyst','password':'synthetic-password-1234'},
                      headers={'Origin':'http://testserver'}).json()
    headers={'Origin':'http://testserver','X-CSRF-Token':login['csrf']}
    assert client.post(route,json={'message':'hello'}).status_code==403
    assert client.post(route,json={'message':'hello','attachment_ids':['private']},headers=headers).status_code==404
    install,AI=fake_model
    install([AI(content='',tool_calls=[dict(name='prepare_task',args={},id='task')]),AI(content='ready')])
    response=client.post(route,json={'mode':'task','message':'新建对话'},headers=headers)
    assert response.status_code==200,response.text
    assert response.json()['plan']['action']=='new_conversation'
    assert response.json()['execution']=='confirm'
    with enabled.state.store.db() as db:
        assert db.execute('SELECT count(*) FROM jobs').fetchone()[0]==0


@pytest.mark.parametrize('message,action',[
    ('新建对话','new_conversation'),
    ('把当前对话重命名为基准','rename_conversation'),
    ('归档当前对话','archive_conversation'),
    ('删除当前对话','delete_conversation'),
    ('只分析操作 点击','chat'),
])
def test_task_drafts_match_original_assistant_without_execution(service,fake_model,monkeypatch,message,action):
    from fastapi.testclient import TestClient
    from perfsage.workbench.app import create_app
    from perfsage.workbench import assistant
    app,_,_,_,_=service
    enabled=create_app(app.state.store.root,hosts=('testserver',),origins=('http://testserver',),
                       assistant_model=MODEL,agent_chat={'enabled':True})
    client=TestClient(enabled)
    login=client.post('/api/workbench/v1/login',json={'username':'analyst','password':'synthetic-password-1234'},headers={'Origin':'http://testserver'}).json()
    headers={'Origin':'http://testserver','X-CSRF-Token':login['csrf']}
    monkeypatch.setattr(assistant,'urlopen',lambda *a,**k:pytest.fail('deterministic task should not call an external model'))
    baseline=client.post('/api/workbench/v1/assistant/plan',json={'message':message},headers=headers)
    assert baseline.status_code==200,baseline.text
    assert baseline.json()['plan']['action']==action
    install,AI=fake_model
    install([AI(content='',tool_calls=[dict(name='prepare_task',args={},id='draft')]),AI(content='ready')])
    delegated=client.post('/api/workbench/v1/agent/chat?stream=false',json={'mode':'task','message':message},headers=headers)
    assert delegated.status_code==200,delegated.text
    assert delegated.json()['plan']==baseline.json()['plan']
    assert delegated.json()['execution']=='confirm'
    with enabled.state.store.db() as db:
        assert db.execute('SELECT count(*) FROM jobs').fetchone()[0]==0


@pytest.mark.parametrize('tool,handle,collision',[
    ('read_report','8385012e',False), ('read_analysis','8385012e',False),
    ('read_report','d0d09b8d',False), ('read_report','8385012e',True),
    ('read_analysis','',False), ('read_report','',True),
])
def test_workspace_report_tool_resolves_only_unique_authorized_suffix(fake_model,tool,handle,collision):
    job='job-20261216_233715_6d108385012e'
    jobs=[job,'job-20261216_233716_12348385012e'] if collision else [job]
    question='查询任务报告详情'
    seen=[]
    async def read(job_id,**kwargs):
        seen.append(job_id)
        return dict(status='clarification_required',message='请核对任务',excerpts=[])
    install,AI=fake_model
    args=dict(job_id=handle) if handle else {}
    if tool=='read_report':args['question']=question
    install([AI(content='',tool_calls=[dict(name=tool,args=args,id='read')]),AI(content='请核对任务。')])
    async def run():
        handlers=dict(read_report=read,read_analysis=read,regressed_operations=read,start_investigation=None)
        return [e async for e in agent_chat.reply(dict(enabled=True,report_harness='langchain',mcp_servers={}),
            MODEL,question,[],'task',handlers,lambda:None,workspace=dict(selected_job_id=None if collision else job,
            explicit_job_ids=jobs,attachment_count=0,mcp_available=False))]
    events=asyncio.run(run())
    assert seen==[job if handle in ('8385012e','') and not collision else handle]
    assert [e['call']['status'] for e in events if e['type']=='tool_call']==['running','failed']


@pytest.mark.parametrize('second',['布局高负载[1]','无法读取该报告，请切换任务。'])
def test_workspace_repeated_summary_reads_before_answer(fake_model,second):
    install,AI=fake_model
    denial='8385012e 不在本轮授权查询的范围内，所以我无法读取它的报告。'
    install([AI(content=denial),AI(content=second)])
    question='8385012e的主要问题是什么'
    job='job-20261216_233715_6d108385012e'
    seen=[]
    async def read(job_id,section,**kwargs):
        seen.append((job_id,section))
        return dict(status='ready',job_id=job_id,excerpts=[dict(excerpt_id='a'*64+':1',text='核心问题｜布局高负载')])
    async def run():
        handlers=dict(read_report=read,read_analysis=read,regressed_operations=read,start_investigation=None)
        history=[dict(role='user',content=question),dict(role='assistant',content=denial)]
        return [e async for e in agent_chat.reply(dict(enabled=True,report_harness='langchain',mcp_servers={}),
            MODEL,question,history,'task',handlers,lambda:None,workspace=dict(selected_job_id=job,
            explicit_job_ids=[job],attachment_count=0,mcp_available=False))]
    events=asyncio.run(run())
    assert seen==[(job,'overview')]
    result=next(e['result'] for e in events if e['type']=='result')
    assert result['report_job_id']==job and result['sources'][0]['job_id']==job
    assert '布局高负载' in result['reply'] and '无法读取' not in result['reply']


def test_workspace_report_identity_survives_citation_repair(fake_model,monkeypatch):
    install,AI=fake_model
    model=install([AI(content='',tool_calls=[dict(name='read_analysis',args={},id='overview')]),
                   AI(content='布局高负载[99]'),AI(content='布局高负载[1]')])
    job='job-20261216_233715_6d108385012e'
    prompts=[]
    generate=type(model)._generate
    def capture(self,messages,*args,**kwargs):
        prompts.append(messages[-1].content)
        return generate(self,messages,*args,**kwargs)
    monkeypatch.setattr(type(model),'_generate',capture)
    async def read(job_id,**kwargs):
        return dict(status='ready',job_id=job_id,excerpts=[dict(excerpt_id='a'*64+':1',text='布局高负载')])
    async def run():
        handlers=dict(read_report=read,read_analysis=read,regressed_operations=read,start_investigation=None)
        return [e async for e in agent_chat.reply(dict(enabled=True,report_harness='langchain',mcp_servers={}),
            MODEL,'8385012e的报告详情',[],'task',handlers,lambda:None,workspace=dict(selected_job_id=job,
            explicit_job_ids=[job],attachment_count=0,mcp_available=False))]
    asyncio.run(run())
    assert len(prompts)==3
    assert all(f'8385012e（完整 ID {job}）' in prompt for prompt in prompts[1:])


def test_workspace_plan_and_candidate_tools(fake_model,monkeypatch):
    install,AI=fake_model
    model=install([
        AI(content='',tool_calls=[dict(name='write_todos',args=dict(todos=[
            dict(content='确认候选',status='in_progress')]),id='plan')]),
        AI(content='',tool_calls=[dict(name='read_report',args={},id='select')]),
        AI(content='已查到候选帧。[1]')])
    offered=[]
    def bind(self,tools,**kwargs):
        offered.append({tool.name for tool in tools})
        return self
    monkeypatch.setattr(type(model),'bind_tools',bind)
    job='job-20261216_233715_6d108385012e'
    async def read(job_id,question):
        assert (job_id,question)==(job,'核对候选')
        key='a'*64+':1'
        return dict(status='ready',job_id=job,excerpts=[dict(excerpt_id=key,text='候选帧')],
                    frame_candidates=[dict(observation_id='frame',excerpt_id=key)])
    async def run():
        handlers=dict(read_report=read,regressed_operations=read,start_investigation=None,investigate_frame=None)
        return [e async for e in agent_chat.reply(dict(enabled=True,report_harness='langchain',mcp_servers={}),
            MODEL,'核对候选',[],'task',handlers,lambda:None,workspace=dict(selected_job_id=job,
            explicit_job_ids=[],attachment_count=0,mcp_available=False))]
    asyncio.run(run())
    assert 'write_todos' in offered[0]
    assert ['investigate_frame' in names for names in offered]==[False,False,True]


@pytest.mark.parametrize('outcome', ['final', 'timeout', 'revoked'])
def test_hidden_report_chunks_do_not_query_session_per_token(fake_model,monkeypatch,outcome):
    from langchain_core.messages import AIMessageChunk
    fake_model[0]([])
    checks=[]
    async def read(job_id,**kwargs):
        return dict(status='ready',job_id=job_id,excerpts=[
            dict(text='版本总结｜目标 16 帧',excerpt_id='a')])
    class Graph:
        def __init__(self,**kwargs):
            self.read=next(tool for tool in kwargs['tools'] if tool.name=='read_analysis')
        async def astream(self,*args,**kwargs):
            await self.read.ainvoke(dict(job_id='job-a'))
            start=len(checks)
            for char in '待校验草稿'*40+'目标 16 帧[1]。':
                yield AIMessageChunk(content=char),dict(langgraph_step=2)
            assert len(checks)==start
            if outcome=='revoked':
                checks.append('revoked')
            if outcome!='final':
                raise asyncio.TimeoutError()
    monkeypatch.setattr('langchain.agents.create_agent',Graph)
    def check():
        if 'revoked' in checks:raise WorkbenchError('unauthenticated',401)
        checks.append(True)
    async def run():
        handlers=dict(regressed_operations=read,read_analysis=read,start_investigation=None)
        events=[e async for e in agent_chat.reply(dict(enabled=True,report_harness='langchain',mcp_servers={}),
            MODEL,'查看报告',[],'task',handlers,check,workspace=dict(selected_job_id=None,attachment_count=0,mcp_available=False))]
        assert not any(e['type']=='text' for e in events)
        return events[-1]['result']
    if outcome=='revoked':
        with pytest.raises(WorkbenchError) as error:asyncio.run(run())
        assert error.value.code=='unauthenticated'
        return
    result=asyncio.run(run())
    assert '目标 16 帧' in result['reply'] and result['sources'][0]['reference']==1
    if outcome=='timeout':
        assert result['partial'] and '本轮超时' in result['reply'] and '待校验草稿' not in result['reply']
    else:
        assert 'partial' not in result and result['reply'].endswith('[1]。')


def test_session_revocation_stops_next_tool_call(fake_model):
    install,AI=fake_model
    install([AI(content='',tool_calls=[dict(name='list_resources',args={},id='call1')])])
    async def run():
        async def forbidden():pytest.fail('session was revoked')
        def check():raise WorkbenchError('unauthenticated',401)
        return [e async for e in agent_chat.reply({'enabled':True,'mcp_servers':{}},MODEL,'hello',[],
            'inquiry',{'list_resources':forbidden},check)]
    with pytest.raises(WorkbenchError):asyncio.run(run())


def test_report_query_preserves_integrity_authorization_and_io_budget(service,monkeypatch):
    import hashlib
    from perfsage.workbench.agent_queries import read_report
    from perfsage.workbench import agent_queries
    app,_,_,project,_=service
    store=app.state.store
    job_id='job-'+'1'*32
    path=store.project_dir(project['id'])/'synthetic-report.html'
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text('<h2>合成问题</h2><p>ShaderCompile 120ms</p>',encoding='utf-8')
    with store.db(write=True) as db:
        db.execute("INSERT INTO jobs(id,project_id,kind,request_key,request_digest,request,status,created,updated) VALUES(?,?,?,?,?,?,?,?,?)",
                   (job_id,project['id'],'analysis','synthetic','x','{}','completed',0,0))
        db.execute("INSERT INTO artifacts(id,job_id,project_id,name,path,media_type,access,sha256) VALUES(?,?,?,?,?,?,?,?)",
                   ('artifact-test',job_id,project['id'],'report.html',str(path),'text/html','report',hashlib.sha256(path.read_bytes()).hexdigest()))
    calls=[]
    def authorize(project_id,capability):calls.append((project_id,capability))
    result=read_report(store,authorize,job_id,'ShaderCompile')
    assert result['status']=='ready' and result['excerpts']
    assert calls==[(project['id'],'report.read')]
    from perfsage.workbench.report_answers import report_context
    with pytest.raises(WorkbenchError):
        report_context(store,{'id':job_id,'project_id':project['id'],'status':'completed'},'ShaderCompile',max_read_bytes=4)
    def forbidden(*args):raise WorkbenchError('forbidden',403)
    with pytest.raises(WorkbenchError):read_report(store,forbidden,job_id,'ShaderCompile')
    monkeypatch.setattr(agent_queries,'MAX_REPORT_BYTES',4)
    assert read_report(store,authorize,job_id,'ShaderCompile')['status']=='budget_exceeded'
    monkeypatch.setattr(agent_queries,'MAX_REPORT_BYTES',1024)
    path.write_text('changed',encoding='utf-8')
    with pytest.raises(WorkbenchError):read_report(store,authorize,job_id,'ShaderCompile')


def test_agent_monitor_shows_authorized_task_without_conversation(service,monkeypatch):
    from fastapi.testclient import TestClient
    from perfsage.workbench.app import create_app
    app,_,_,project,_=service
    job='job-'+'1'*32
    with app.state.store.db(write=True) as db:
        db.execute("INSERT INTO jobs(id,project_id,kind,request_key,request_digest,request,status,created,updated) "
                   "VALUES(?,?,?,?,?,?,?,?,?)",(job,project['id'],'analysis','synthetic','x','{}','completed',0,0))
    enabled=create_app(app.state.store.root,hosts=('testserver',),origins=('http://testserver',),
                       assistant_model=MODEL,agent_chat={'enabled':True})
    client,other=TestClient(enabled),TestClient(enabled)
    headers={'Origin':'http://testserver'}
    for session,name in [(other,'outsider'),(client,'analyst')]:
        login=session.post('/api/workbench/v1/login',json=dict(username=name,password='synthetic-password-1234'),headers=headers)
    seen=[]
    async def reply(config,model,message,history,mode,handlers,check):
        await handlers['list_resources']()
        for session in (client,other):
            result=await asyncio.to_thread(session.get,'/api/workbench/v1/cluster/performance')
            seen.append(result.json()['workbench_agent']['tasks'])
        yield {'type':'result','result':{'provider':'langchain','reply':'ok'}}
    monkeypatch.setattr(agent_chat,'reply',reply)
    headers['X-CSRF-Token']=login.json()['csrf']
    response=client.post('/api/workbench/v1/agent/chat?stream=false',json=dict(message='hello',selected_job_id=job),headers=headers)
    assert response.status_code==200,response.text
    assert seen==[[dict(activity='inquiry',job_ids=[job])],[dict(activity='inquiry',job_ids=[])]]
    assert client.get('/api/workbench/v1/cluster/performance').json()['workbench_agent']['tasks']==[]


def test_stopping_response_headers_does_not_leak_agent_slots(service,monkeypatch):
    from fastapi.testclient import TestClient
    from starlette.requests import Request
    from perfsage.workbench.app import create_app
    app,_,_,_,_=service
    enabled=create_app(app.state.store.root,hosts=('testserver',),origins=('http://testserver',),
                       assistant_model=MODEL,agent_chat={'enabled':True})
    client=TestClient(enabled)
    login=client.post('/api/workbench/v1/login',json={'username':'analyst','password':'synthetic-password-1234'},headers={'Origin':'http://testserver'}).json()
    headers={'Origin':'http://testserver','X-CSRF-Token':login['csrf']}
    async def reply(*args):yield {'type':'result','result':{'provider':'langchain','reply':'ok'}}
    monkeypatch.setattr(agent_chat,'reply',reply)
    endpoint=next(r.endpoint for r in enabled.routes if getattr(r,'path','')=='/api/workbench/v1/agent/chat')
    async def disconnect():
        cookies='; '.join(f'{k}={v}' for k,v in client.cookies.items())
        scope=dict(type='http',http_version='1.1',method='POST',scheme='http',path='/api/workbench/v1/agent/chat',query_string=b'',server=('testserver',80),client=('127.0.0.1',1),headers=[(k.lower().encode(),v.encode()) for k,v in dict(headers,Host='testserver',Cookie=cookies).items()])
        delivered=False
        async def receive():
            nonlocal delivered
            if not delivered:
                delivered=True
                return {'type':'http.request','body':b'{"message":"hello"}','more_body':False}
            await asyncio.Event().wait()
        async def send(event):raise asyncio.CancelledError()
        response=await endpoint(Request(scope,receive),True)
        try:await response(scope,receive,send)
        except asyncio.CancelledError:pass
    for _ in range(3):asyncio.run(disconnect())
    assert client.get('/api/workbench/v1/cluster/performance').json()['workbench_agent']['running_calls']==0
    assert client.post('/api/workbench/v1/agent/chat?stream=false',json={'message':'hello'},headers=headers).status_code==200


def test_busy_chats_reject_excess_without_blocking_control_plane(service,monkeypatch):
    import threading
    import time
    from concurrent.futures import ThreadPoolExecutor
    from fastapi.testclient import TestClient
    from perfsage.workbench.app import create_app
    app,_,_,_,_=service
    enabled=create_app(app.state.store.root,hosts=('testserver',),origins=('http://testserver',),
                       assistant_model=MODEL,agent_chat={'enabled':True})
    client=TestClient(enabled)
    login=client.post('/api/workbench/v1/login',json={'username':'analyst','password':'synthetic-password-1234'},headers={'Origin':'http://testserver'}).json()
    headers={'Origin':'http://testserver','X-CSRF-Token':login['csrf']}
    entered=[];release=threading.Event()
    async def reply(*args):
        entered.append(1)
        while not release.is_set():await asyncio.sleep(.01)
        yield {'type':'result','result':{'provider':'langchain','reply':'ok'}}
    monkeypatch.setattr(agent_chat,'reply',reply)
    route='/api/workbench/v1/agent/chat?stream=false'
    def send():return client.post(route,json={'message':'hello'},headers=headers)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(send) for _ in range(2)]
        try:
            deadline=time.monotonic()+5
            while len(entered)<2 and time.monotonic()<deadline:time.sleep(.01)
            assert len(entered)==2
            assert send().status_code==429
            assert client.get('/health').status_code==200
            calls=client.get('/api/workbench/v1/cluster/performance').json()['workbench_agent']
            assert calls==dict(enabled=True,installed=True,running_calls=2,capacity=2,
                               tasks=[dict(activity='inquiry',job_ids=[])]*2)
            with enabled.state.store.db() as db:
                assert db.execute('SELECT count(*) FROM jobs').fetchone()[0]==0
        finally:release.set()
        assert all(f.result().status_code==200 for f in futures)
    assert client.get('/api/workbench/v1/cluster/performance').json()['workbench_agent']['running_calls']==0
