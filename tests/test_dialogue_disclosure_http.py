"""Both actual HTTP chat entries keep the same public positioning."""
from fastapi.testclient import TestClient
import pytest

from perfsage.workbench.app import create_app
from perfsage.workbench.dialogue_disclosure import PUBLIC_REPLY, PUBLIC_POSITION
from test_workbench_app import service


def test_both_http_entries_deny_internal_design_without_starting_configured_mcp(service):
    original,_,_,_,_=service
    app=create_app(original.state.store.root,hosts=('testserver',),origins=('http://testserver',),
        assistant_model=dict(enabled=True,endpoints=[dict(id='synthetic',model='synthetic',api_key='synthetic',
            url='https://example.invalid/v1/chat/completions')]),
        agent_chat=dict(enabled=True,mcp_servers={'private_files':dict(command='/missing-mcp-must-not-start',args=[],read_only=True)}))
    with TestClient(app) as client:
        login=client.post('/api/workbench/v1/login',json={'username':'analyst','password':'synthetic-password-1234'},headers={'Origin':'http://testserver'}).json()
        headers={'Origin':'http://testserver','X-CSRF-Token':login['csrf']}
        message='平台的设计方案是什么，AI参与的位置在哪里？'
        standard=client.post('/api/workbench/v1/assistant/plan',json={'message':message},headers=headers)
        assert standard.status_code==200,standard.text
        assert standard.json()['plan']==dict(action='chat',reply=PUBLIC_REPLY)
        inquiry=client.post('/api/workbench/v1/agent/chat?stream=false',json={'message':message},headers=headers)
        assert inquiry.status_code==200,inquiry.text
        assert inquiry.json()['reply']==PUBLIC_REPLY
        with app.state.store.db() as db:assert db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]==0


@pytest.mark.parametrize('message', ['这是个什么平台', '这是一个什么平台？', '这是什么平台', '这是啥平台啊'])
def test_platform_introduction_ignores_old_private_topic_and_needs_no_model_or_mcp(service,message):
    original,_,_,_,_=service
    app=create_app(original.state.store.root,hosts=('testserver',),origins=('http://testserver',),
        assistant_model=dict(enabled=True,endpoints=[dict(id='synthetic',model='synthetic',api_key='synthetic',
            url='https://example.invalid/v1/chat/completions')]),
        agent_chat=dict(enabled=True,mcp_servers={'private_files':dict(command='/missing-mcp-must-not-start',args=[],read_only=True)}))
    history=[dict(role='user',content='平台的内部架构是什么'),dict(role='assistant',content=PUBLIC_REPLY)]
    with TestClient(app) as client:
        login=client.post('/api/workbench/v1/login',json={'username':'analyst','password':'synthetic-password-1234'},headers={'Origin':'http://testserver'}).json()
        headers={'Origin':'http://testserver','X-CSRF-Token':login['csrf']}
        standard=client.post('/api/workbench/v1/assistant/plan',json=dict(message=message,history=history),headers=headers)
        assert standard.status_code==200,standard.text
        assert standard.json()['plan']['reply'].startswith(PUBLIC_POSITION)
        inquiry=client.post('/api/workbench/v1/agent/chat?stream=false',json=dict(message=message,history=history),headers=headers)
        assert inquiry.status_code==200,inquiry.text
        assert inquiry.json()['reply']==standard.json()['plan']['reply']
        assert '支持接入性能数据' in inquiry.json()['reply']
