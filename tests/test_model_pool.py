"""Offline API pool checks. No provider or runtime configuration is read."""
import asyncio
from collections import Counter
from contextlib import ExitStack
import json
import subprocess
import sys
from types import SimpleNamespace

import httpx
import pytest

from perfsage.model_pool import dispatch, reserve
from perfsage.vnext import summary_agent, summary_llm
from perfsage.workbench.assistant import validate_model_settings
from perfsage.workbench.contracts import WorkbenchError


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR', str(tmp_path))


def pool(count=12):
    return validate_model_settings(dict(enabled=True, endpoints=[
        dict(id=f'endpoint-{i}', url='http://model.invalid/v1/chat/completions',
             model='deepseek-flash', api_key=f'synthetic-{i}') for i in range(count)]))


def test_config_identity_and_partial_invalid():
    settings = pool()
    assert summary_llm.model_settings(SimpleNamespace(summary_model=settings)) == settings
    identity = summary_llm.model_identity(settings)
    assert len(identity['endpoints']) == 12 and 'synthetic' not in json.dumps(identity)
    assert summary_llm.model_identity(pool(1)) == identity['endpoints'][0]
    settings['endpoints'][-1]['model'] = 'different'
    assert summary_llm.model_identity(settings) != identity
    settings['endpoints'][-1]['id'] = 'endpoint-0'
    with pytest.raises(WorkbenchError) as error:
        validate_model_settings(settings)
    assert 'synthetic' not in str(error.value)


def test_cross_process_uses_free_key():
    settings = pool(2)
    with reserve(settings) as first:
        code = """import json,sys
from perfsage.model_pool import reserve
with reserve(json.load(sys.stdin)) as item:
    print(item['id'])"""
        result = subprocess.run([sys.executable, '-B', '-c', code], input=json.dumps(settings),
                                capture_output=True, text=True, check=True, timeout=30)
        assert first['id'] == 'endpoint-0'
        assert result.stdout.strip() == 'endpoint-1'


def test_full_pool_waits_cancels_and_releases():
    settings = pool()
    async def run():
        entered = Counter()
        ready = asyncio.Event()
        finish = asyncio.Event()
        async def serve(endpoint):
            entered[endpoint['id']] += 1
            if entered.total() == 24:
                ready.set()
            await finish.wait()
        tasks = [asyncio.create_task(dispatch(settings, serve)) for _ in range(25)]
        await asyncio.wait_for(ready.wait(), 10)
        assert len(entered) == 12 and set(entered.values()) == {2}
        tasks[-1].cancel()
        with pytest.raises(asyncio.CancelledError):
            await tasks.pop()
        tasks[0].cancel()
        with pytest.raises(asyncio.CancelledError):
            await tasks.pop(0)
        finish.set()
        await asyncio.gather(*tasks)
        with ExitStack() as stack:
            assert all(stack.enter_context(reserve(settings, blocking=False)) for _ in range(24))
            assert stack.enter_context(reserve(settings, blocking=False)) is None
    asyncio.run(run())


def test_rejection_cools_one_endpoint_without_replaying_other_errors(tmp_path, caplog):
    settings = pool(2)
    seen = []
    async def send(endpoint):
        seen.append(endpoint['id'])
        if len(seen) == 1:
            response = httpx.Response(429, headers={'Retry-After':'60'},
                                      request=httpx.Request('POST', endpoint['url']))
            response.raise_for_status()
        return endpoint['id']
    assert asyncio.run(dispatch(settings, send, failover=True)) == 'endpoint-1'
    assert seen == ['endpoint-0','endpoint-1']
    with reserve(settings) as item:
        assert item['id'] == 'endpoint-1'
    async def invalid(endpoint):
        seen.append(endpoint['id'])
        raise ValueError('evidence rejected')
    with pytest.raises(ValueError):
        asyncio.run(dispatch(settings, invalid, failover=True))
    assert len(seen) == 3
    assert 'synthetic' not in caplog.text
    assert all(b'synthetic' not in f.read_bytes() for f in tmp_path.rglob('*') if f.is_file())


def test_real_planning_and_summary_clients_rotate_after_429(monkeypatch,tmp_path):
    pytest.importorskip('langchain_openai')
    from perfsage.workbench.agent_activity import observe_model_calls, read_model_calls
    settings = pool(3)
    seen = []
    def handle(request):
        seen.append(request.headers['authorization'])
        assert read_model_calls(tmp_path,'job',1)==dict(main=int(len(seen)<3),operation=int(len(seen)==3),version=0)
        data = json.loads(request.content)
        assert data['model'] == 'deepseek-flash'
        if len(seen) == 1:
            return httpx.Response(429, json={'error':{'message':'busy'}})
        return httpx.Response(200, json=dict(id='check', object='chat.completion', created=1,
            model=data['model'], choices=[dict(index=0, finish_reason='stop',
                message=dict(role='assistant', content='{"accepted":true}'))]))
    class LocalClient(httpx.AsyncClient):
        def __init__(self, **kwargs):
            super().__init__(**dict(kwargs, transport=httpx.MockTransport(handle)))
    monkeypatch.setattr(httpx, 'AsyncClient', LocalClient)
    def check():
        pass
    with observe_model_calls(tmp_path,'job',1,settings) as runtime:
        for evidence in [dict(scope='workbench_focus', policy='version-goal/11'), dict(scope='operation')]:
            result = asyncio.run(summary_agent.request_operation_json(
                runtime, 'return JSON', evidence, check, max_tokens=1024, request_seconds=20))
            assert result == {'accepted':True}
            assert not any(read_model_calls(tmp_path,'job',1).values())
    assert seen == ['Bearer synthetic-0', 'Bearer synthetic-1', 'Bearer synthetic-2']


def test_application_inference_uses_only_permitted_endpoint(monkeypatch):
    settings = pool(3)
    settings['endpoints'][1]['url'] = summary_agent.OPERATION_APPLICATION_ENDPOINT
    async def verify(selected, *args, **kwargs):
        return [row['id'] for row in selected['endpoints']]
    monkeypatch.setattr(summary_agent, 'request_report_json', verify)
    assert asyncio.run(summary_agent.infer_operation_application(settings, dict(test_case_name='a', operation_name='b'), lambda:None)) == ['endpoint-1']


def test_deployment_supports_independent_environment_keys(tmp_path, monkeypatch):
    from perfsage.workbench.deployment import load_deployment
    from test_workbench_deployment import config
    settings = pool()
    for i, item in enumerate(settings['endpoints']):
        item['api_key_env'] = f'SYNTHETIC_MODEL_{i}'
        monkeypatch.setenv(item['api_key_env'], item.pop('api_key'))
    deployed = load_deployment(config(tmp_path, assistant_model=settings), 8765)
    assert deployed['assistant_model'] == settings


def test_chat_releases_slot_during_tool_and_routes_next_call(monkeypatch):
    pytest.importorskip('langchain')
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage
    from perfsage.workbench import agent_chat
    seen = []
    class Model(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self
    def fake_model(**options):
        seen.append(options['api_key'])
        answer = (AIMessage(content='', tool_calls=[dict(name='list_resources', args={}, id='call1')])
                  if options['api_key'] == 'synthetic-0' else AIMessage(content='读取完成'))
        return Model(responses=[answer])
    monkeypatch.setattr('langchain_openai.ChatOpenAI', fake_model)
    settings = pool(2)
    calls = []
    async def resources():
        calls.append(1)
        return {'jobs':[]}
    async def run():
        return [event async for event in agent_chat.reply(agent_chat.validate_config({'enabled':True}),
            settings, 'synthetic question', [], 'inquiry', dict(list_resources=resources), lambda:None)]
    events = asyncio.run(run())
    assert calls == [1] and seen == ['synthetic-0','synthetic-1']
    assert events[-1]['result']['reply'] == '读取完成'


def test_direct_summary_stream_records_actual_endpoint(monkeypatch,tmp_path):
    from perfsage.workbench.agent_activity import observe_model_calls, read_model_calls
    import time
    settings = pool(2)
    def handle(request):
        assert request.headers['authorization'] == 'Bearer synthetic-1'
        assert read_model_calls(tmp_path,'job',1)==dict(main=0,operation=0,version=1)
        answer = {'choices':[dict(delta=dict(content='{"result":true}'),finish_reason='stop')]}
        return httpx.Response(200, text='data: '+json.dumps(answer)+'\n\ndata: [DONE]\n')
    class Client(httpx.AsyncClient):
        def __init__(self, **kwargs):
            super().__init__(**kwargs, transport=httpx.MockTransport(handle))
    monkeypatch.setattr(httpx, 'AsyncClient', Client)
    with reserve(settings), observe_model_calls(tmp_path,'job',1,settings) as runtime:
        value, usage = asyncio.run(summary_llm._request(None, [], time.monotonic()+5,
                                                       lambda:False, pool=runtime))
    assert value == {'result':True} and usage['endpoint_id'] == 'endpoint-1'
