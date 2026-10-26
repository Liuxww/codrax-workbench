"""Real SDK stdio transport without a bubblewrap binary or knowledge provider."""
import asyncio
import json
import sys
import pytest

from perfsage.workbench import agent_mcp


def test_teardown_resource_error_does_not_replace_body_error(monkeypatch,caplog):
    import anyio
    from contextlib import asynccontextmanager
    from perfsage.workbench.contracts import WorkbenchError
    closed=[]
    @asynccontextmanager
    async def stdio(server,*args):
        try:yield []
        finally:
            closed.append(server['command'])
            if server['command']=='second':raise anyio.BrokenResourceError('private stderr must not be logged')
    monkeypatch.setattr(agent_mcp,'_stdio_tools',stdio)
    original=WorkbenchError('agent_budget_exceeded',429)
    async def run():
        async with agent_mcp.tools_for_turn({name:dict(command=name,args=[],read_only=True) for name in ('first','second')}):
            raise original
    with pytest.raises(WorkbenchError) as caught:asyncio.run(run())
    assert caught.value is original and isinstance(caught.value.__cause__,anyio.BrokenResourceError)
    assert closed==['second','first']
    assert 'BrokenResourceError' in caplog.text and 'private stderr' not in caplog.text


def test_background_failure_is_not_mistaken_for_cancelled_body(monkeypatch):
    import anyio
    from contextlib import asynccontextmanager
    @asynccontextmanager
    async def stdio(*args):
        async def broken():
            await asyncio.sleep(.01)
            raise anyio.BrokenResourceError()
        async with anyio.create_task_group() as group:
            group.start_soon(broken)
            yield []
    monkeypatch.setattr(agent_mcp,'_stdio_tools',stdio)
    async def run():
        async with agent_mcp.tools_for_turn({'server':dict(command='synthetic',args=[],read_only=True)}):
            await asyncio.Event().wait()
    with pytest.raises(ExceptionGroup) as caught:asyncio.run(run())
    assert any(isinstance(error,anyio.BrokenResourceError) for error in caught.value.exceptions)


def test_configured_stdio_command_cwd_env_discovery_call_and_cleanup(tmp_path,monkeypatch):
    import shutil
    original=shutil.which
    monkeypatch.setattr(shutil,'which',lambda name,*args,**kwargs:None if name in ('bwrap','codrax-mcp-bwrap') else original(name,*args,**kwargs))
    program='''import os
from mcp.server.fastmcp import FastMCP
server=FastMCP('direct-stdio')
@server.tool()
def inspect_runtime() -> str:
    return os.getcwd()+'|'+os.environ['MCP_TEST_VALUE']
server.run(transport='stdio')
'''
    server={'command':sys.executable,'args':['-B','-c',program],'cwd':str(tmp_path),
            'env':{'MCP_TEST_VALUE':'explicit-env'},'read_only':True,'allowed_tools':['inspect_runtime']}
    original_config=json.dumps(server)
    async def run():
        async with agent_mcp.tools_for_turn({'custom':server}) as tools:
            assert len(tools)==1 and tools[0][0]=='custom'
            result=await tools[0][1].ainvoke({})
            assert str(tmp_path).replace('\\','\\\\') in json.dumps(result,default=str)
            assert 'explicit-env' in str(result)
    asyncio.run(run())
    assert json.dumps(server)==original_config


def test_cancelled_slow_stdio_tool_reaps_its_process(tmp_path):
    import anyio
    import psutil
    program='''import asyncio,os
from pathlib import Path
from mcp.server.fastmcp import FastMCP
server=FastMCP('slow-stdio')
Path('mcp.pid').write_text(str(os.getpid()))
@server.tool()
async def slow_tool() -> str:
    Path('started').write_text('running')
    await asyncio.sleep(60)
    return 'finished'
server.run(transport='stdio')
'''
    async def run():
        async def call():
            async with agent_mcp.tools_for_turn({'slow':{'command':sys.executable,'args':['-B','-c',program],
                    'cwd':str(tmp_path),'read_only':True}}) as tools:
                await tools[0][1].ainvoke({})
        task=asyncio.create_task(call())
        try:
            with anyio.fail_after(25):
                while not (tmp_path/'started').exists():
                    if task.done():await task
                    await asyncio.sleep(.05)
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):await task
        pid=int((tmp_path/'mcp.pid').read_text())
        assert not psutil.pid_exists(pid)
    asyncio.run(run())
