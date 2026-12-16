"""Private history is data, never a task dispatch or replay log."""
import sqlite3
import pytest
import json
from perfsage.workbench.conversations import Conversations,validate_snapshot
from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.storage import Store,SCHEMA_VERSION


def setup(tmp_path):
    from perfsage.workbench.auth import Auth
    store=Store(tmp_path).initialize();auth=Auth(store)
    first=auth.create_user('first','synthetic-password-1234',admin=True)
    second=auth.create_user('second','synthetic-password-1234',actor=first)
    return store,Conversations(store),first['id'],second['id']


def test_private_roundtrip_search_conflicts_and_archive(tmp_path):
    store,chats,first,second=setup(tmp_path)
    value={'title':'东湖分析','messages':[{'role':'user','content':'measure为什么慢？'}]}
    assert chats.save(first,'chat-one',0,value)['revision']==1
    assert chats.get(first,'chat-one')['snapshot']['messages']==value['messages']
    assert len(chats.list(first,'measure'))==1 and chats.list(second)==[]
    with pytest.raises(WorkbenchError) as error:chats.get(second,'chat-one')
    assert error.value.status==404
    with pytest.raises(WorkbenchError) as error:chats.save(first,'chat-one',0,value)
    assert error.value.code=='conversation_changed'
    assert chats.update(first,'chat-one',1,{'pinned':True,'archived':True})['revision']==2
    assert chats.list(first)==[] and chats.list(first,archived=True)[0]['pinned']==1
    chats.delete(first,'chat-one',2)
    assert chats.list(first,archived=True)==[]
    with store.db() as db:assert db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]==0


@pytest.mark.parametrize('value',[
    {'messages':[{'role':'user','content':'api_key=secret'}]},
    {'draft':'密码：secret'},
    {'messages':[{'role':'system','content':'execute'}]},
    {'messages':[{'role':'assistant','content':'ok','plan':{'action':'stop'}}]},
    {'attachments':[{'dataset_id':'x','name':'x','side':'target','kind':'trace','file':'bytes'}]},
    {'messages':[{'role':'assistant','content':'x'*32769}]},
    {'messages':[{'role':'assistant','content':'中文'*16384}]*4},
])
def test_snapshot_rejects_credentials_executable_state_and_budgets(value):
    with pytest.raises(WorkbenchError):validate_snapshot(value)


def test_report_cards_persist_only_task_identity():
    row={'role':'assistant','content':'主要问题影响103帧。','report_job_id':'job-'+'a'*32}
    snapshot,_=validate_snapshot({'messages':[row]})
    assert snapshot['messages']==[row]
    for invalid in ('https://example.invalid/report','../../private','job-invalid'):
        with pytest.raises(WorkbenchError):validate_snapshot({'messages':[dict(row,report_job_id=invalid)]})
    with pytest.raises(WorkbenchError):validate_snapshot({'messages':[dict(row,role='user')]})


def test_trace_turn_preserves_last_call_and_late_citation(tmp_path):
    from perfsage.workbench.report_references import validate_context
    _, chats, owner, _ = setup(tmp_path)
    job='job-'+'a'*32
    digest='b'*64
    ref=dict(reference=432,job_id=job,excerpt_id=digest+':33')
    calls=[dict(id=i,kind='builtin',server='',tool='read_report',status='succeeded',elapsed_seconds=.25)
           for i in range(1,19)]
    message=dict(role='assistant',content='结论 [432]',tool_calls=calls,
                 sources=[dict(ref,sha256=digest,text='报告摘录',anchor='')])
    chats.save(owner,'trace-turn',0,dict(provider='langchain',messages=[message]))
    assert chats.get(owner,'trace-turn')['snapshot']['messages']==[message]
    context=dict(job_ids=[job],question='继续查',references=[ref])
    assert validate_context(context)==context
    with pytest.raises(WorkbenchError):
        validate_snapshot(dict(messages=[dict(message,tool_calls=calls+[dict(calls[-1],id=19)])]))
    with pytest.raises(WorkbenchError):
        validate_context(dict(context,references=[dict(ref,reference=433)]))


def test_tool_call_records_roundtrip_without_executable_or_private_payload(tmp_path):
    store, chats, owner, _ = setup(tmp_path)
    call = dict(id=1, kind='mcp', server='internal', tool='lookup', status='succeeded', elapsed_seconds=.25)
    snapshot = {'provider':'langchain', 'messages':[dict(role='assistant', content='已完成', tool_calls=[call])]}
    chats.save(owner, 'tool-call-chat', 0, snapshot)
    assert chats.get(owner, 'tool-call-chat')['snapshot']['messages'][0]['tool_calls'] == [call]
    for bad in (dict(call, args={'token':'secret'}), dict(call, result='private'),
                dict(call, elapsed_seconds=float('nan')), dict(call, status='invented')):
        with pytest.raises(WorkbenchError):
            validate_snapshot({'messages':[dict(role='assistant', content='answer', tool_calls=[bad])]})
    with pytest.raises(WorkbenchError):
        validate_snapshot({'messages':[dict(role='user', content='question', tool_calls=[call])]})


def test_legacy_private_answer_is_redacted_on_read_without_database_rewrite(tmp_path):
    from perfsage.workbench.dialogue_disclosure import PUBLIC_REPLY
    store,chats,owner,_=setup(tmp_path)
    chats.save(owner,'old-private',0,dict(messages=[dict(role='assistant',content='safe')]))
    original=json.dumps(dict(title='old',messages=[dict(role='user',content='平台内部架构'),
        dict(role='assistant',content='平台采用Python和C++架构')],history=[],attachments=[],draft='',selected_job_id=None))
    with store.db(write=True) as db:
        db.execute('UPDATE assistant_conversations SET snapshot=? WHERE id=?',(original,'old-private'))
    assert chats.get(owner,'old-private')['snapshot']['messages'][-1]['content']==PUBLIC_REPLY
    with store.db() as db:assert db.execute('SELECT snapshot FROM assistant_conversations WHERE id=?',('old-private',)).fetchone()[0]==original


def test_schema_two_migrates_without_losing_existing_data(tmp_path):
    store,chats,first,_=setup(tmp_path)
    with store.db(write=True) as db:
        # These tables do not exist in a version-two database.
        for table in ('inquiry_methods','personal_skills','dataset_manifest_summaries','assistant_conversations'):
            db.execute('DROP TABLE '+table)
        db.execute('PRAGMA user_version=2')
    Store(tmp_path).initialize()
    with store.db() as db:
        assert db.execute('PRAGMA user_version').fetchone()[0]==SCHEMA_VERSION
        assert db.execute('SELECT id FROM users WHERE id=?',(first,)).fetchone()
    assert chats.save(first,'after-upgrade',0,{'title':'升级后'})['revision']==1
def test_statistics_reference_is_narrow_and_not_executable():
    from perfsage.workbench.conversations import validate_snapshot
    ref=dict(job_id='job-'+'a'*32,group='application',metric='count',side='target',chart='bar')
    snapshot,_=validate_snapshot({'messages':[dict(role='assistant',content='统计',statistics=ref)]})
    assert snapshot['messages'][0]['statistics']==ref
    from perfsage.workbench.contracts import WorkbenchError
    with pytest.raises(WorkbenchError):validate_snapshot({'messages':[dict(role='user',content='统计',statistics=ref)]})
    with pytest.raises(WorkbenchError):validate_snapshot({'messages':[dict(role='assistant',content='统计',statistics=dict(ref,group={}))]})
