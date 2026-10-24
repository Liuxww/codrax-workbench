"""Actual stdio JSON-RPC, fake model; no package downloads or production data."""
import asyncio
import json
import os
from pathlib import Path
import sys

import psutil
import pytest

from perfsage.workbench import agent_chat, agent_mcp, agent_process
from perfsage.workbench.contracts import WorkbenchError
from test_agent_chat import fake_model, MODEL
from test_agent_process import model_server


SERVER = '''import json,os,sys,time,subprocess
record,mode=sys.argv[1:3]
helper=subprocess.Popen([sys._base_executable,'-c','import time;time.sleep(120)'])
with open(record,'a') as f:f.write(json.dumps({'pid':os.getpid(),'helper':helper.pid})+'\\n')
try:
 if mode=='startup_hang':time.sleep(120)
 count=0
 for line in sys.stdin:
  request=json.loads(line)
  if 'id' not in request:continue
  method=request['method']
  if method=='initialize':
   result={'protocolVersion':request['params']['protocolVersion'],'capabilities':{'tools':{}},'serverInfo':{'name':'synthetic','version':'1'}}
  elif method=='tools/list':
   result={'tools':[{'name':name,'description':'Synthetic test tool','inputSchema':{'type':'object','properties':{'query':{'type':'string'}},'required':['query']}} for name in ['lookup','erase']]}
  elif method=='tools/call':
   if mode=='call_hang':time.sleep(120)
   count+=1
   value={'query':request['params']['arguments']['query'],'count':count,'marker':os.environ.get('SYNTHETIC_MARKER'),'pid':os.getpid()}
   if mode=='read_trace':
    import hashlib
    with open(value['query'],'rb') as source:raw=source.read()
    value.update(source_size=len(raw),source_sha256=hashlib.sha256(raw).hexdigest())
    with open(record+'.calls','a') as calls:calls.write(json.dumps(value)+'\\n')
   result={'content':[{'type':'text','text':json.dumps(value)}],'isError':False}
  else:result={}
  print(json.dumps({'jsonrpc':'2.0','id':request['id'],'result':result}),flush=True)
finally:
 helper.terminate();helper.wait()
'''


@pytest.fixture
def stdio_server(tmp_path):
    source=tmp_path/'mcp.py';source.write_text(SERVER,encoding='utf-8')
    record=tmp_path/'starts.jsonl'
    def settings(mode='normal', **extra):
        return dict(command=sys._base_executable,args=['-u',str(source),str(record),mode],cwd=str(tmp_path),
                    type='stdio',name='synthetic',timeout=10000,allowed_tools=['lookup'],read_only=True,**extra)
    yield settings,record
    # Test safety cleanup also runs if an assertion fails.
    for row in starts(record):
        for key in ('helper','pid'):
            try:psutil.Process(row[key]).kill()
            except psutil.NoSuchProcess:pass


def starts(record):
    return [json.loads(line) for line in record.read_text().splitlines()] if record.exists() else []


def assert_stopped(record):
    assert starts(record)
    for row in starts(record):
        for key in ('helper','pid'):
            try:process=psutil.Process(row[key])
            except psutil.NoSuchProcess:continue
            # Windows can retain a terminated PID until its last external handle closes.
            try:process.wait(timeout=3)
            except psutil.TimeoutExpired:
                if os.name=='nt':
                    import ctypes
                    from ctypes import wintypes as w
                    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
                    kernel.OpenProcess.argtypes=[w.DWORD,w.BOOL,w.DWORD];kernel.OpenProcess.restype=w.HANDLE
                    kernel.GetExitCodeProcess.argtypes=[w.HANDLE,ctypes.POINTER(w.DWORD)]
                    kernel.CloseHandle.argtypes=[w.HANDLE]
                    handle=kernel.OpenProcess(0x1000,False,process.pid);code=w.DWORD()
                    try:
                        result=kernel.GetExitCodeProcess(handle,ctypes.byref(code))
                        if result and code.value!=259:continue
                    finally:
                        if handle:kernel.CloseHandle(handle)
                pytest.fail('MCP process still executing: %s pid=%s parent=%s command=%r' %
                            (key,process.pid,process.ppid(),process.cmdline()))


def test_config_accepts_command_args_type_name_and_numeric_timeout(stdio_server):
    settings,_=stdio_server
    config=settings(env={'SYNTHETIC_MARKER':'${SYNTHETIC_MARKER}'})
    assert agent_chat.validate_config({'enabled':True,'mcp_servers':{'peer':config}})['mcp_servers']['peer']==config
    assert agent_mcp.timeouts(config)==(10,10)
    assert agent_mcp.transport(dict(command='npx'))=='stdio'


@pytest.mark.parametrize('changes',[
    {'timeout':True},{'timeout':0},{'timeout':float('inf')},{'timeout':60001},
    {'args':'--flag value'},{'command':'x\nwhoami'},{'args':['x\x00']},
    {'type':'sse'},{'transport':'streamable_http'},{'url':'http://peer/mcp'},
    {'read_only':False},{'allowed_tools':[]},{'cwd':'relative'},
    {'env':{'BAD-KEY':'value'}},{'timeouts':{'unknown':1}},
])
def test_invalid_stdio_configuration_fails_closed(stdio_server,changes):
    settings,_=stdio_server
    with pytest.raises(WorkbenchError):agent_mcp.validate_servers({'peer':dict(settings(),**changes)})


def test_real_session_reuses_process_and_closes_it(stdio_server,monkeypatch):
    settings,record=stdio_server
    monkeypatch.setenv('SYNTHETIC_MARKER','synthetic-env')
    async def run():
        async with agent_mcp.tools_for_turn({'peer':settings(env={'SYNTHETIC_MARKER':'${SYNTHETIC_MARKER}'})}) as tools:
            assert len(tools)==1 and tools[0][1].name=='lookup'
            first=await tools[0][1].ainvoke({'query':'one'})
            second=await tools[0][1].ainvoke({'query':'two'})
            assert 'synthetic-env' in str(first) and '"count": 2' in str(second)
            assert len(starts(record))==1
    asyncio.run(run())
    assert_stopped(record)


def test_stdio_discovers_tools_without_allowlist(stdio_server):
    settings,record=stdio_server
    server=settings();server.pop('allowed_tools')
    agent_mcp.validate_servers({'peer':server})
    async def run():
        async with agent_mcp.tools_for_turn({'peer':server}) as tools:
            assert [tool.name for _,tool,_ in tools]==['lookup','erase']
            assert len(starts(record))==1
    asyncio.run(run())
    assert_stopped(record)


def test_real_stdio_tool_works_inside_agent_graph(stdio_server,fake_model):
    settings,record=stdio_server
    install,AI=fake_model
    install([AI(content='',tool_calls=[dict(name=agent_chat.remote_tool_name('peer','lookup'),args={'query':'42'},id='read')]),AI(content='synthetic complete')])
    async def run():
        return [event async for event in agent_chat.reply({'enabled':True,'mcp_servers':{'peer':settings()}},
            MODEL,'synthetic',[],'inquiry',{},lambda:None)]
    assert asyncio.run(run())[-1]['result']['reply']=='synthetic complete'
    assert_stopped(record)


def test_startup_timeout_closes_stdio_tree(stdio_server):
    settings,record=stdio_server
    async def run():
        return [event async for event in agent_process.reply({'enabled':True,'mcp_servers':{
            'peer':settings('startup_hang',timeouts={'startup_ms':15000})}},MODEL,'synthetic',[],'inquiry',{},lambda:None)]
    with pytest.raises(WorkbenchError):asyncio.run(run())
    assert_stopped(record)


@pytest.mark.parametrize('attempt',range(3))
def test_cancellation_in_isolated_agent_reaps_mcp_grandchildren(stdio_server,attempt):
    settings,record=stdio_server
    original={p.pid for p in __import__('multiprocessing').active_children()}
    async def run():
        async def consume():
            return [event async for event in agent_process.reply({'enabled':True,'mcp_servers':{'peer':settings('startup_hang')}},
                MODEL,'synthetic',[],'inquiry',{},lambda:None)]
        task=asyncio.create_task(consume())
        try:
            for _ in range(1500):
                if starts(record):break
                if task.done():await task
                await asyncio.sleep(.02)
            assert starts(record),'stdio did not start'
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):await task
    asyncio.run(run())
    assert_stopped(record)
    assert {p.pid for p in __import__('multiprocessing').active_children()}==original


def test_missing_environment_variable_is_explicit(stdio_server,monkeypatch):
    settings,_=stdio_server
    monkeypatch.delenv('SYNTHETIC_MISSING',raising=False)
    with pytest.raises(WorkbenchError):agent_mcp.stdio_environment(settings(env={'TOKEN':'${SYNTHETIC_MISSING}'}))


def test_stdio_call_timeout_closes_session_without_final_result(stdio_server,model_server):
    settings,record=stdio_server
    model,_,_,_=model_server
    async def run():
        return [event async for event in agent_process.reply({'enabled':True,'mcp_servers':{
            'peer':settings('call_hang',timeouts={'tool_ms':1000})}},model,'use stdio',[],'inquiry',{},lambda:None)]
    with pytest.raises(WorkbenchError):asyncio.run(run())
    assert_stopped(record)


def test_missing_allowlisted_tool_closes_started_process(stdio_server):
    settings,record=stdio_server
    config=dict(settings(),allowed_tools=['not_provided'])
    async def run():
        async with agent_mcp.tools_for_turn({'peer':config}):pytest.fail('missing tool must fail')
    with pytest.raises(Exception):asyncio.run(run())
    assert_stopped(record)


def test_full_isolated_agent_uses_real_stdio_tool(stdio_server,model_server):
    settings,record=stdio_server
    model,_,_,requests=model_server
    async def run():
        return [event async for event in agent_process.reply({'enabled':True,'mcp_servers':{'peer':settings()}},
            model,'use stdio',[],'inquiry',{},lambda:None)]
    result=asyncio.run(run())[-1]['result']
    assert result['provider']=='langchain' and result['reply']=='synthetic completed'
    assert len(result['tool_calls']) == 1
    assert result['tool_calls'][0]['server'] == 'peer'
    assert result['tool_calls'][0]['tool'] == 'lookup'
    assert result['tool_calls'][0]['status'] == 'succeeded'
    assert len(starts(record))==1
    assert any(row['role']=='tool' and 'synthetic' in str(row['content']) for row in requests[-1]['messages'])
    assert all('erase' not in tool['function']['name'] for tool in requests[0]['tools'])
    assert_stopped(record)


def test_node_stdio_transport_without_package_install(tmp_path,model_server):
    import shutil
    node=shutil.which('node')
    if not node and Path('F:/nodejs/node.exe').is_file():node='F:/nodejs/node.exe'
    if not node:pytest.skip('Node.js runtime not installed')
    source=tmp_path/'server.cjs'
    source.write_text('''const rl=require('node:readline').createInterface({input:process.stdin});
rl.on('line',line=>{const r=JSON.parse(line);if(r.id===undefined)return;let result={};
if(r.method==='initialize')result={protocolVersion:r.params.protocolVersion,capabilities:{tools:{}},serverInfo:{name:'synthetic-node',version:'1'}};
if(r.method==='tools/list')result={tools:[{name:'lookup',description:'synthetic',inputSchema:{type:'object',properties:{query:{type:'string'}},required:['query']}}]};
if(r.method==='tools/call')result={content:[{type:'text',text:'node-'+r.params.arguments.query}],isError:false};
console.log(JSON.stringify({jsonrpc:'2.0',id:r.id,result}));});
''',encoding='utf-8')
    model,_,_,requests=model_server
    async def run():
        return [event async for event in agent_process.reply({'enabled':True,'mcp_servers':{'node':dict(
            command=node,args=[str(source)],cwd=str(tmp_path),timeout=10000,allowed_tools=['lookup'],read_only=True)}},
            model,'use stdio',[],'inquiry',{},lambda:None)]
    assert asyncio.run(run())[-1]['result']['reply']=='synthetic completed'
    assert any(row['role']=='tool' and 'node-synthetic' in str(row['content']) for row in requests[-1]['messages'])
