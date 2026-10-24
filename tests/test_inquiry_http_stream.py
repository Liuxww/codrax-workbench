"""Actual HTTP delivery timing; no internal model or analysis jobs are contacted."""
import asyncio
import json
import socket
import threading
import time

import httpx
import uvicorn

from perfsage.workbench.app import create_app
from test_workbench_app import service


def test_inquiry_delivers_text_before_final_result_over_real_http(service, monkeypatch):
    from perfsage.workbench import agent_process
    original, _, _, _, _ = service
    release = threading.Event()
    async def reply(*args, **kwargs):
        yield dict(type='text', text='first fragment', provisional=True)
        await asyncio.to_thread(release.wait)
        yield dict(type='text', text='first fragment and second', provisional=True)
        yield dict(type='result', result=dict(provider='langchain', reply='verified answer'))
    monkeypatch.setattr(agent_process, 'reply', reply)
    app = create_app(original.state.store.root, hosts=('testserver',), origins=('http://testserver',),
                     agent_chat={'enabled': True})
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    server = uvicorn.Server(uvicorn.Config(app, log_level='error', lifespan='on'))
    thread = threading.Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(.01)
        assert server.started
        with httpx.Client(base_url='http://127.0.0.1:%s' % sock.getsockname()[1],
                          headers={'Host':'testserver','Origin':'http://testserver'}, timeout=10, trust_env=False) as client:
            login = client.post('/api/workbench/v1/login', json={'username':'analyst','password':'synthetic-password-1234'})
            assert login.status_code == 200
            headers = {'X-CSRF-Token':login.json()['csrf']}
            with client.stream('POST', '/api/workbench/v1/agent/chat', json={'message':'synthetic question'}, headers=headers) as response:
                assert response.status_code == 200
                assert response.headers['X-Accel-Buffering'] == 'no'
                lines = (json.loads(line) for line in response.iter_lines() if line)
                assert next(lines)['phase'] == 'received'
                assert next(lines)['phase'] == 'processing'
                assert next(lines)['text'] == 'first fragment'
                assert not release.is_set(), 'first fragment must arrive while completion is still blocked'
                release.set()
                tail = list(lines)
                assert tail[0]['text'] == 'first fragment and second'
                assert tail[-1]['result']['reply'] == 'verified answer'
    finally:
        release.set()
        server.should_exit = True
        thread.join(timeout=10)
        sock.close()
        assert not thread.is_alive()
