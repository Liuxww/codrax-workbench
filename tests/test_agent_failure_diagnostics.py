"""Exercise SDK failures without sending requests to a configured model or MCP."""
import asyncio
from contextlib import asynccontextmanager

import httpx
import pytest

from perfsage.workbench import agent_chat, agent_mcp
from perfsage.workbench.contracts import WorkbenchError
from test_agent_chat import MODEL


def collect(config=None):
    async def run():
        return [event async for event in agent_chat.reply(
            config or {'enabled': True, 'mcp_servers': {}}, MODEL, 'synthetic question', [],
            'inquiry', {}, lambda: None)]
    return asyncio.run(run())


@pytest.mark.parametrize('status', [400, 401, 403, 404, 429, 500])
def test_sdk_http_failure_reports_step_and_status_without_provider_secrets(monkeypatch, caplog, status):
    def respond(request):
        return httpx.Response(status, json={'error': {'message': 'private-provider-body-secret'}})
    class Client(httpx.AsyncClient):
        def __init__(self, **kwargs):
            super().__init__(**kwargs, transport=httpx.MockTransport(respond))
    monkeypatch.setattr(httpx, 'AsyncClient', Client)
    with pytest.raises(WorkbenchError) as caught:
        collect()
    error = caught.value
    assert error.code == 'agent_unavailable' and error.status == 503
    assert '模型调用' in error.message and 'HTTP %s' % status in error.message
    assert '没有提交分析任务' in error.message
    assert error.__cause__.status_code == status
    assert 'http_status=%s' % status in caplog.text
    assert 'elapsed_seconds=' in caplog.text
    assert 'private-provider-body-secret' not in error.message + caplog.text


def test_sdk_timeout_reports_model_step_and_does_not_retry(monkeypatch, caplog):
    calls = []
    def respond(request):
        calls.append(request)
        raise httpx.ReadTimeout('private-endpoint-secret', request=request)
    class Client(httpx.AsyncClient):
        def __init__(self, **kwargs):
            super().__init__(**kwargs, transport=httpx.MockTransport(respond))
    monkeypatch.setattr(httpx, 'AsyncClient', Client)
    with pytest.raises(WorkbenchError) as caught:
        collect()
    assert '模型调用' in caught.value.message and '超时' in caught.value.message
    assert len(calls) == 1
    assert 'private-endpoint-secret' not in caught.value.message + caplog.text


@pytest.mark.parametrize('seconds', [30, 90, 120])
def test_sdk_request_honors_configured_slow_model_timeout(monkeypatch, seconds):
    seen = []
    def respond(request):
        seen.append(request.extensions['timeout'])
        return httpx.Response(500, json={'error': {'message': 'synthetic failure'}})
    class Client(httpx.AsyncClient):
        def __init__(self, **kwargs):
            super().__init__(**kwargs, transport=httpx.MockTransport(respond))
    monkeypatch.setattr(httpx, 'AsyncClient', Client)
    async def run():
        return [event async for event in agent_chat.reply(
            {'enabled': True, 'mcp_servers': {}}, dict(MODEL, timeout_seconds=seconds),
            'synthetic question', [], 'inquiry', {}, lambda: None)]
    with pytest.raises(WorkbenchError):
        asyncio.run(run())
    assert len(seen) == 1
    assert seen[0]['read'] == seconds


def test_mcp_discovery_failure_never_calls_model(monkeypatch, caplog):
    @asynccontextmanager
    async def failed(servers):
        raise RuntimeError('private-mcp-secret')
        yield []
    monkeypatch.setattr(agent_mcp, 'tools_for_turn', failed)
    def forbidden(**kwargs):
        pytest.fail('MCP failure must not fall back to a model-only answer')
    monkeypatch.setattr('langchain_openai.ChatOpenAI', forbidden)
    with pytest.raises(WorkbenchError) as caught:
        collect()
    assert 'MCP 初始化' in caught.value.message
    assert isinstance(caught.value.__cause__, RuntimeError)
    assert 'private-mcp-secret' not in caught.value.message + caplog.text


def test_dependency_failure_retains_original_cause(monkeypatch, caplog):
    def failed():
        raise ImportError('private-installation-secret')
    monkeypatch.setattr(agent_chat, 'load_dependencies', failed)
    with pytest.raises(WorkbenchError) as caught:
        collect()
    assert '组件加载' in caught.value.message
    assert isinstance(caught.value.__cause__, ImportError)
    assert 'private-installation-secret' not in caught.value.message + caplog.text


def test_real_stdio_missing_command_reports_underlying_failure(tmp_path, caplog):
    with pytest.raises(WorkbenchError) as caught:
        collect({'enabled': True, 'mcp_servers': {'missing': {
            'command': str(tmp_path / 'missing-mcp-executable'), 'args': [], 'read_only': True}}})
    assert 'MCP 初始化' in caught.value.message
    assert 'FileNotFoundError' in caught.value.message
    assert str(tmp_path) not in caught.value.message + caplog.text


def test_isolated_stdio_failure_reaches_caller_and_reaps_worker(tmp_path):
    import multiprocessing
    from perfsage.workbench import agent_process
    original = {child.pid for child in multiprocessing.active_children()}
    async def run():
        return [event async for event in agent_process.reply(
            {'enabled': True, 'mcp_servers': {'missing': {
                'command': str(tmp_path / 'missing-mcp-executable'), 'args': [], 'read_only': True}}},
            MODEL, 'synthetic question', [], 'inquiry', {}, lambda: None)]
    with pytest.raises(WorkbenchError) as caught:
        asyncio.run(run())
    assert 'MCP 初始化' in caught.value.message and 'FileNotFoundError' in caught.value.message
    assert {child.pid for child in multiprocessing.active_children()} == original
