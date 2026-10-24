"""Authorized HTTP -> source gate -> actual stdio file read, with a fake model."""
import hashlib
import json
import sys
import pytest
from test_agent_mcp_stdio import records

pytestmark=pytest.mark.skipif(sys.platform!='linux',reason='Actual stdio file access requires the Linux filesystem sandbox')

from fastapi.testclient import TestClient

from perfsage.workbench import agent_chat
from perfsage.workbench.app import create_app
from test_agent_chat import fake_model, inline_graph_for_unit_tests, MODEL
from test_agent_mcp_stdio import stdio_server, assert_stopped
from test_agent_trace_sources import admitted_trace
from test_workbench_app import service


def test_inquiry_hands_original_file_to_mcp_without_codrax_jobs(service, fake_model, stdio_server):
    store, accepted, path, content = admitted_trace(service)
    settings, record = stdio_server
    install, AI = fake_model
    alias = agent_chat.remote_tool_name('analyzer', 'lookup')
    install([AI(content='',tool_calls=[dict(name='get_trace_source',args={'asset_id':accepted['asset_id']},id='source')]),
             AI(content='',tool_calls=[dict(name=alias,args={'query':str(path)},id='mcp')]),
             AI(content='MCP 已读取源文件；没有提交 codrax 分析任务。')])
    app = create_app(store.root, hosts=('testserver',), origins=('http://testserver',), assistant_model=MODEL,
                     agent_chat={'enabled':True,'mcp_servers':{'analyzer':settings('read_trace')}})
    with TestClient(app) as client:
        login=client.post('/api/workbench/v1/login',json={'username':'analyst','password':'synthetic-password-1234'},headers={'Origin':'http://testserver'}).json()
        response=client.post('/api/workbench/v1/agent/chat',json={
            'message':'用 MCP 分析这份 Trace 源文件','attachment_ids':[accepted['id']]},
            headers={'Origin':'http://testserver','X-CSRF-Token':login['csrf']})
        assert response.status_code==200,response.text
        events=[json.loads(line) for line in response.text.splitlines() if line]
        answer=events[-1]['result']
        assert answer['reply']=='MCP 已读取源文件；没有提交 codrax 分析任务。'
        with store.db() as db:assert db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]==0
    # Actual stdio server start proves the call was executed, rather than only proposed by the model.
    assert record.exists()
    calls=[row for row in records(record) if row.get('event')=='call']
    assert len(calls)==1
    assert calls[0]['source_size']==len(content)
    assert calls[0]['source_sha256']==hashlib.sha256(content).hexdigest()
    finished=[event['call'] for event in events if event['type']=='tool_call' and event['call']['status']!='running']
    assert [(row['kind'],row['tool'],row['status']) for row in finished]==[
        ('builtin','get_trace_source','succeeded'),('mcp','lookup','succeeded')]
    assert_stopped(record)
