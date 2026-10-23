"""Public chat modes and non-destructive retirement compatibility."""
import json
from pathlib import Path

import pytest

from perfsage.workbench.chat_input import validate_history
from perfsage.workbench.conversations import Conversations, migrate_snapshot, validate_snapshot
from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.deployment import load_deployment
from test_workbench_app import service


def test_public_selector_has_only_product_modes():
    from html.parser import HTMLParser
    class Selector(HTMLParser):
        active=False
        options=[]
        def handle_starttag(self, tag, attrs):
            if tag=='select' and dict(attrs).get('id')=='assistant-provider':self.active=True
        def handle_endtag(self, tag):
            if tag=='select':self.active=False
        def handle_data(self, data):
            if self.active and data.strip():self.options.append(data.strip())
    parser=Selector()
    parser.feed((Path(__file__).parents[1]/'src/perfsage/workbench/web/index.html').read_text('utf-8'))
    assert parser.options==['平台助手','追问模式']


def test_retired_private_config_is_ignored_without_activating_service(tmp_path):
    path=tmp_path/'deployment.json'
    path.write_text(json.dumps(dict(schema='workbench-deployment/1', allowed_hosts=['perf.internal'],
        allowed_origins=['https://perf.internal'], secure_cookies=True,
        librechat={'enabled':True,'key_file':'must-not-be-read'})),encoding='utf-8')
    assert 'librechat' not in load_deployment(path,8765)


def test_retired_http_routes_are_removed(service):
    app,client,headers,_,_=service
    assert not any('/librechat/' in getattr(route,'path','') for route in app.routes)
    assert client.get('/api/workbench/v1/librechat/status').status_code==404
    assert client.post('/api/workbench/v1/librechat/chat',json={'message':'hello'},headers=headers).status_code==404


def test_retired_chat_opens_as_inquiry_without_rewriting_saved_text(service):
    app,_,_,_,_=service
    store=app.state.store
    with store.db() as db:owner=db.execute("SELECT id FROM users WHERE username='analyst'").fetchone()[0]
    value=dict(provider='librechat',title='旧对话',messages=[dict(role='assistant',content='saved answer')],
               history=[dict(role='user',content='saved question')])
    chats=Conversations(store)
    chats.save(owner,'old-chat',0,dict(value,provider='langchain'))
    with store.db(write=True) as db:
        db.execute('UPDATE assistant_conversations SET snapshot=? WHERE id=?',(json.dumps(value),'old-chat'))
    loaded=chats.get(owner,'old-chat')['snapshot']
    assert loaded['provider']=='langchain' and loaded['messages']==value['messages']
    with store.db() as db:
        assert json.loads(db.execute('SELECT snapshot FROM assistant_conversations WHERE id=?',('old-chat',)).fetchone()[0])==value
    assert validate_snapshot(value)[0]['provider']=='langchain'


def test_old_agent_task_becomes_platform_assistant_and_keeps_transcript():
    history=[dict(role='user',content='x'*5000)]*8
    original=dict(provider='langchain-task',messages=[dict(role='assistant',content='full text')],history=history)
    migrated=migrate_snapshot(original)
    assert migrated['provider']=='task' and migrated['messages']==original['messages']
    assert len(migrated['history'])==6 and len(migrated['history'][0]['content'])==4096
    assert original['provider']=='langchain-task' and len(original['history'])==8
    validate_snapshot(migrated)


@pytest.mark.parametrize('value',[None,{},[{'role':'tool','content':'x'}],[{'role':'user','content':''}],
    [dict(role='user',content='x')]*41,[dict(role='assistant',content='x'*32768)]*5])
def test_chat_history_limits_remain_enforced(value):
    with pytest.raises(WorkbenchError) as error:validate_history(value)
    assert error.value.code=='invalid_chat_history'
