"""Real spawn and local-only model tests; no production model or Trace data."""
import asyncio
import json
import multiprocessing
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from perfsage.workbench import agent_process
from perfsage.workbench.contracts import WorkbenchError
from test_workbench_app import service


@pytest.fixture
def model_server():
    entered = threading.Event()
    release = threading.Event()
    requests = []
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):pass
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            requests.append(body)
            entered.set()
            if body['messages'][-1]['content'] == 'hold':release.wait(15)
            if any(row['role'] == 'tool' for row in body['messages']):
                report=any(row['role']=='tool' and 'excerpt_id' in row.get('content','') for row in body['messages'])
                delta, finish = {'content': 'synthetic completed[1]' if report else 'synthetic completed'}, 'stop'
            elif body['messages'][-1]['content'] == 'trace-source':
                delta,finish={'tool_calls':[dict(index=0,id='source-call',type='function',function=dict(
                    name='get_trace_source',arguments=json.dumps({'asset_id':'asset-synthetic'})))]},'tool_calls'
            elif body['messages'][-1]['content'] in ('report-followup','frame-followup'):
                arguments=dict(job_id='job-'+'a'*32,question='布局',excerpt_id='b'*64+':2')
                if body['messages'][-1]['content']=='frame-followup':arguments['filters']=dict(thread_id=7,side='target',start_ns=20,end_ns=40)
                delta,finish={'tool_calls':[dict(index=0,id='report-call',type='function',function=dict(name='read_report',arguments=json.dumps(arguments)))]},'tool_calls'
            else:
                mcp = [t['function']['name'] for t in body['tools'] if t['function']['name'].startswith('mcp_')]
                name = mcp[0] if mcp else 'prepare_task' if any(t['function']['name'] == 'prepare_task' for t in body['tools']) else 'list_resources'
                delta, finish = {'tool_calls': [dict(index=0, id='synthetic-call', type='function',
                    function=dict(name=name, arguments=json.dumps({'query':'synthetic'}) if mcp else '{}'))]}, 'tool_calls'
            payload = dict(id='synthetic', object='chat.completion.chunk', model='synthetic',
                choices=[dict(index=0, delta=dict(role='assistant', **delta), finish_reason=None)])
            end = dict(id='synthetic', object='chat.completion.chunk', model='synthetic',
                choices=[dict(index=0, delta={}, finish_reason=finish)])
            data = ('data: '+json.dumps(payload)+'\n\ndata: '+json.dumps(end)+'\n\ndata: [DONE]\n\n').encode()
            try:
                self.send_response(200);self.send_header('Content-Type', 'text/event-stream')
                self.send_header('Content-Length', str(len(data)));self.end_headers();self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True);thread.start()
    model = dict(enabled=True, timeout_seconds=20, endpoints=[dict(id='synthetic', model='synthetic', api_key='synthetic',
        url='http://127.0.0.1:%d/v1/chat/completions' % server.server_port)])
    yield model, entered, release, requests
    release.set();server.shutdown();server.server_close();thread.join()


@pytest.mark.parametrize('mode', ['inquiry', 'task'])
def test_spawned_agent_uses_parent_tools_and_reaps_child(model_server, mode):
    model, _, _, requests = model_server
    original = {p.pid for p in multiprocessing.active_children()}
    calls = []
    async def resources():calls.append('read');return {'jobs': []}
    async def prepare():calls.append('draft');return dict(plan={'action': 'new_conversation'}, execution='auto')
    async def run():
        return [event async for event in agent_process.reply({'enabled': True, 'mcp_servers': {}}, model,
            'synthetic question', [], mode, dict(list_resources=resources, prepare_task=prepare), lambda: None)]
    result = asyncio.run(run())[-1]['result']
    if mode == 'inquiry':
        assert result['provider'] == 'langchain' and result['reply'] == 'synthetic completed'
        assert len(result['tool_calls']) == 1
        assert result['tool_calls'][0]['tool'] == 'list_resources'
        assert result['tool_calls'][0]['status'] == 'succeeded'
        assert calls == ['read']
        assert all(t['function']['name'] != 'prepare_task' for t in requests[0]['tools'])
    else:
        assert result['plan'] == {'action': 'new_conversation'}
        assert result['execution'] == 'confirm' and calls == ['draft']
    assert {p.pid for p in multiprocessing.active_children()} == original


@pytest.mark.parametrize('filtered',[False,True])
def test_spawned_report_sources_are_reconstructed_from_parent_query(model_server,filtered):
    model,_,_,_=model_server
    job='job-'+'a'*32;sha='b'*64
    original={p.pid for p in multiprocessing.active_children()}
    async def report(job_id,question,excerpt_id='',filters=None):
        assert job_id==job and question=='布局' and excerpt_id==sha+':2'
        assert filters==(dict(thread_id=7,side='target',start_ns=20,end_ns=40) if filtered else None)
        return dict(status='ready',job_id=job,sha256=sha,excerpts=[dict(reference=1,text='合成布局23ms',excerpt_id=sha+':2',anchor='layout')])
    async def run():
        return [event async for event in agent_process.reply(dict(enabled=True,mcp_servers={}),model,'frame-followup' if filtered else 'report-followup',[],
                'inquiry',dict(read_report=report),lambda:None)]
    result=asyncio.run(run())[-1]['result']
    assert result['report_job_id']==job
    assert result['sources']==[dict(reference=1,job_id=job,sha256=sha,text='合成布局23ms',excerpt_id=sha+':2',anchor='layout')]
    assert result['inquiry_context']==dict(job_ids=[job],question='布局',references=[dict(reference=1,job_id=job,excerpt_id=sha+':2')])
    assert {p.pid for p in multiprocessing.active_children()}==original


def test_cancellation_reaps_worker_with_cpu_limits_and_fair_priority(model_server):
    import psutil
    model, entered, release, _ = model_server
    original = {p.pid for p in multiprocessing.active_children()}
    async def run():
        async def consume():
            return [e async for e in agent_process.reply({'enabled': True, 'mcp_servers': {}}, model,
                'hold', [], 'inquiry', {}, lambda: None)]
        task = asyncio.create_task(consume())
        try:
            for _ in range(6000):
                if entered.is_set():break
                if task.done():await task
                await asyncio.sleep(.02)
            assert entered.is_set()
            children = [p for p in multiprocessing.active_children() if p.pid not in original]
            assert len(children) == 1
            worker = psutil.Process(children[0].pid)
            if os.name == 'nt':
                worker = next((p for p in worker.children(recursive=True) if len(p.cpu_affinity()) == 1), worker)
            assert len(worker.cpu_affinity()) == 1
            if os.name == 'nt':assert worker.nice() == psutil.NORMAL_PRIORITY_CLASS
            else:assert worker.nice() == psutil.Process().nice()
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):await task
            release.set()
    asyncio.run(run())
    assert {p.pid for p in multiprocessing.active_children()} == original


def test_timeout_reaps_worker_before_model_request(model_server, monkeypatch):
    model, _, _, _ = model_server
    monkeypatch.setattr(agent_process, 'WALL_SECONDS', .001)
    original = {p.pid for p in multiprocessing.active_children()}
    async def run():
        return [e async for e in agent_process.reply({'enabled': True, 'mcp_servers': {}}, model,
            'synthetic', [], 'inquiry', {}, lambda: None)]
    with pytest.raises(WorkbenchError, match='0.001秒'):asyncio.run(run())
    assert {p.pid for p in multiprocessing.active_children()} == original


def test_cancelled_packet_wait_does_not_steal_the_next_rpc_reply():
    async def run():
        sender,receiver=multiprocessing.Pipe()
        try:
            waiting=asyncio.create_task(agent_process._receive_async(receiver))
            await asyncio.sleep(.02)
            waiting.cancel()
            with pytest.raises(asyncio.CancelledError):await waiting
            agent_process._send(sender,{'packet':1})
            assert await asyncio.wait_for(agent_process._receive_async(receiver),1)=={'packet':1}
            agent_process._send(sender,{'packet':2})
            assert await asyncio.wait_for(agent_process._receive_async(receiver),1)=={'packet':2}
        finally:sender.close();receiver.close()
    asyncio.run(run())


def test_spawned_inquiry_uses_only_parent_authorized_source_reference(model_server):
    model, _, _, requests = model_server
    called = []
    async def source(asset_id):
        called.append(asset_id)
        return dict(asset_id=asset_id,path='/authorized/source.trace',size=31)
    async def files(dataset_id,after=''):return dict(files=[])
    # Isolated inquiries prefetch bounded resource metadata before the model.
    # Keep that parent-authorized callback available without selecting a report.
    async def resources():return dict(jobs=[])
    async def run():
        return [event async for event in agent_process.reply({'enabled':True,'mcp_servers':{}},model,
            'trace-source',[],'inquiry',dict(list_resources=resources,list_trace_files=files,get_trace_source=source),lambda:None)]
    result=asyncio.run(run())[-1]['result']
    assert called==['asset-synthetic']
    source_calls=[row for row in result['tool_calls'] if row['tool']=='get_trace_source']
    assert len(source_calls)==1 and source_calls[0]['status']=='succeeded'
    assert '/authorized/source.trace' not in json.dumps(result['tool_calls'])
    assert all(tool['function']['name']!='prepare_task' for tool in requests[0]['tools'])


def _memory_probe(connection):
    connection.send(os.getpid())
    connection.recv()
    try:
        allocation = bytearray(256 * 1024 * 1024)
        connection.send(False)
    except MemoryError:
        connection.send(True)
    finally:connection.close()


@pytest.mark.skipif(os.name != 'nt', reason='Windows kernel Job enforcement')
def test_windows_job_enforces_memory_limit():
    from types import SimpleNamespace
    from perfsage.workbench.processes import WindowsJob
    context = multiprocessing.get_context('spawn')
    parent, child = context.Pipe()
    process = context.Process(target=_memory_probe, args=(child,))
    job = WindowsJob(memory_bytes=128 * 1024 * 1024, cpu_seconds=5)
    try:
        process.start();child.close()
        job.assign(SimpleNamespace(_handle=process.sentinel))
        assert parent.poll(20), 'interpreter did not identify itself'
        job.assign_pid(parent.recv())
        parent.send('start')
        assert parent.poll(20), 'memory probe did not return'
        assert parent.recv() is True
        process.join(5)
        assert process.exitcode == 0
    finally:
        job.terminate();job.close()
        if process.is_alive():process.terminate()
        process.join(5);process.close();parent.close();child.close()


@pytest.mark.parametrize('mode', ['inquiry', 'task'])
def test_http_route_uses_real_isolated_runtime(service, model_server, mode):
    from fastapi.testclient import TestClient
    from perfsage.workbench.app import create_app
    original, _, _, _, _ = service
    model, _, _, _ = model_server
    app = create_app(original.state.store.root, hosts=('testserver',), origins=('http://testserver',),
                     assistant_model=model, agent_chat={'enabled': True})
    client = TestClient(app)
    login = client.post('/api/workbench/v1/login', json={'username': 'analyst',
        'password': 'synthetic-password-1234'}, headers={'Origin': 'http://testserver'}).json()
    response = client.post('/api/workbench/v1/agent/chat?stream=false', json={'message': '新建对话', 'mode': mode},
        headers={'Origin': 'http://testserver', 'X-CSRF-Token': login['csrf']})
    assert response.status_code == 200, response.text
    result = response.json()
    if mode == 'task':
        assert result['plan']['action'] == 'new_conversation'
        assert result['execution'] == 'confirm'
    else:assert 'plan' not in result
    with app.state.store.db() as db:
        assert db.execute('SELECT count(*) FROM jobs').fetchone()[0] == 0
