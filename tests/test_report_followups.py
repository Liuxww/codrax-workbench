"""Multi-turn report follow-ups through real retrieval and the LangChain graph."""
import hashlib
import json
import asyncio

import pytest

from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.report_query_session import ReportQuerySession
from perfsage.workbench.report_references import ReportReferences
from test_workbench_app import service
from test_agent_chat import fake_model, inline_graph_for_unit_tests, MODEL


def publish(store,project,digit,body):
    job='job-'+digit*32
    path=store.project_dir(project['id'])/(digit+'-report.html')
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(body,encoding='utf-8')
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    with store.db(write=True) as db:
        db.execute("INSERT INTO jobs(id,project_id,kind,request_key,request_digest,request,status,created,updated) VALUES(?,?,?,?,?,?,?,?,?)",
                   (job,project['id'],'analysis',digit,'x','{}','completed',0,0))
        db.execute('INSERT INTO artifacts(id,job_id,project_id,name,path,media_type,access,sha256) VALUES(?,?,?,?,?,?,?,?)',
                   ('artifact-'+digit,job,project['id'],'report.html',str(path),'text/html','report',digest))
    return job,path


@pytest.fixture
def reports(service):
    app,client,headers,project,_=service
    a,path=publish(app.state.store,project,'a','<h2 id="layout">布局问题</h2><p>RV OnLayout 23.34ms，影响12帧</p><h2 id="io">磁盘等待</h2><p>readAsset 9ms</p>')
    b,_=publish(app.state.store,project,'b','<h2 id="shader">绘制问题</h2><p>ShaderCompile 35ms，影响8帧</p>')
    return app,client,headers,project,a,b,path


def test_repeated_queries_read_once_rank_chinese_and_keep_stable_locator(reports,monkeypatch):
    app,_,_,_,a,b,_=reports
    import perfsage.workbench.report_query_session as module
    original=module.report_context
    reads=[];auth=[]
    def read(*args,**kwargs):reads.append(args[1]['id']);return original(*args,**kwargs)
    monkeypatch.setattr(module,'report_context',read)
    query=ReportQuerySession(app.state.store,lambda *args:auth.append(args),a,'RV OnLayout')
    try:
        first=query.read(a,'布局')
        second=query.read(a,'RV OnLayout')
        third=query.read(a,'磁盘等待')
        other=query.read(b,'ShaderCompile')
        assert reads==[a,b] and len(auth)==4
        assert '23.34ms' in first['excerpts'][0]['text']
        assert first['excerpts'][0]['excerpt_id']==second['excerpts'][0]['excerpt_id']
        assert first['excerpts'][0]['anchor']=='layout'
        assert '磁盘等待' in third['excerpts'][0]['text']
        assert '35ms' in other['excerpts'][0]['text']
        assert query.bytes_read==sum(item.stat().st_size for item in app.state.store.project_dir(reports[3]['id']).glob('*-report.html'))
    finally:query.close()
    fresh=ReportQuerySession(app.state.store,lambda *args:None)
    try:
        exact=fresh.read(a,'详细解释第二条证据',second['excerpts'][0]['excerpt_id'])
        assert len(exact['excerpts'])==1 and exact['excerpts'][0]['excerpt_id']==second['excerpts'][0]['excerpt_id']
        assert fresh.read(a,'旧引用','0'*64+':2')['status']=='stale_reference'
    finally:fresh.close()


def test_cached_queries_recheck_authorization_and_artifact_identity(reports):
    app,_,_,_,a,_,path=reports
    allowed=True
    def authorize(*args):
        if not allowed:raise WorkbenchError('forbidden',403)
    query=ReportQuerySession(app.state.store,authorize)
    try:
        query.read(a,'布局')
        allowed=False
        with pytest.raises(WorkbenchError,match='forbidden'):query.read(a,'布局')
        allowed=True
        path.write_text('changed',encoding='utf-8')
        with pytest.raises(WorkbenchError,match='artifact_changed'):query.read(a,'布局')
    finally:query.close()


def test_index_and_aggregate_read_limits_are_explicit(reports,monkeypatch):
    app,_,_,_,a,b,_=reports
    import perfsage.workbench.report_query_session as module
    query=ReportQuerySession(app.state.store,lambda *args:None)
    query.MAX_INDEX_BYTES=1
    try:
        assert query.read(a,'布局')['truncated']
        monkeypatch.setattr(module,'MAX_REPORT_BYTES',query.bytes_read)
        assert query.read(b,'ShaderCompile')['status']=='budget_exceeded'
        assert query.read(a,'布局')['status']=='ready'
    finally:query.close()


def test_hash_failure_never_exposes_unverified_text(reports,monkeypatch):
    app,_,_,_,a,_,path=reports
    path.write_text('<p>unverified</p>',encoding='utf-8')
    query=ReportQuerySession(app.state.store,lambda *args:None)
    try:
        with pytest.raises(WorkbenchError,match='artifact_changed'):query.read(a,'unverified')
        assert not query.reports
        assert not query.db.execute('SELECT text FROM excerpts').fetchall()
    finally:query.close()
    # A publication record changing during a read must not relabel verified text
    # with the hash from a different revision.
    import perfsage.workbench.report_query_session as module
    import hashlib
    with app.state.store.db(write=True) as db:
        db.execute('UPDATE artifacts SET sha256=? WHERE job_id=?',(hashlib.sha256(path.read_bytes()).hexdigest(),a))
    original=module.report_context
    def changed(*args,**kwargs):
        result=original(*args,**kwargs)
        with app.state.store.db(write=True) as db:db.execute("UPDATE artifacts SET state='archived' WHERE job_id=?",(a,))
        return result
    monkeypatch.setattr(module,'report_context',changed)
    query=ReportQuerySession(app.state.store,lambda *args:None)
    try:
        with pytest.raises(WorkbenchError,match='artifact_changed'):query.read(a,'unverified')
        assert not query.reports and not query.db.execute('SELECT text FROM excerpts').fetchall()
    finally:query.close()


def test_reference_numbers_do_not_collide_across_queries_or_reports(reports):
    app,_,_,_,a,b,_=reports
    query=ReportQuerySession(app.state.store,lambda *args:None)
    refs=ReportReferences()
    try:
        first=refs.register(query.read(a,'RV OnLayout'),'RV OnLayout')
        again=refs.register(query.read(a,'RV OnLayout'),'RV OnLayout')
        second=refs.register(query.read(b,'ShaderCompile'),'ShaderCompile')
        one=first['excerpts'][0]['reference'];two=second['excerpts'][0]['reference']
        assert one==again['excerpts'][0]['reference'] and one!=two
        result=refs.finish('布局23.34ms[%s]；绘制35ms[%s]'%(one,two))
        assert len(result['sources'])==2 and result['inquiry_context']['job_ids']==[a,b]
        assert 'report_job_id' not in result
        with pytest.raises(WorkbenchError) as error:refs.finish('35ms[999]')
        assert error.value.code=='invalid_report_citation'
        with pytest.raises(WorkbenchError) as error:refs.finish('布局23.34ms')
        assert error.value.code=='invalid_report_citation'
        assert refs.finish('报告未提供进一步证据')['sources']==[]
    finally:query.close()


def test_http_multiturn_correction_comparison_ambiguity_and_restore(reports,fake_model,monkeypatch):
    app,client,headers,_,a,b,_=reports
    # Reuse the production app and its normal auth/CSRF; only replace model transport.
    # Settings are captured by create_app, so use the existing service's config hooks.
    from perfsage.workbench.app import create_app
    from fastapi.testclient import TestClient
    import perfsage.workbench.report_query_session as queries
    sessions=[]
    class RecordingSession(queries.ReportQuerySession):
        def __init__(self,*args,**kwargs):
            super().__init__(*args,**kwargs);self.closed=False;sessions.append(self)
        def close(self):
            super().close();self.closed=True
    monkeypatch.setattr(queries,'ReportQuerySession',RecordingSession)
    test_app=create_app(app.state.store.root,hosts=('testserver',),origins=('http://testserver',),
                        assistant_model=MODEL,agent_chat={'enabled':True})
    install,AI=fake_model
    with TestClient(test_app) as browser:
        login=browser.post('/api/workbench/v1/login',json={'username':'analyst','password':'synthetic-password-1234'},headers={'Origin':'http://testserver'})
        assert login.status_code==200,login.text
        csrf={'Origin':'http://testserver','X-CSRF-Token':login.json()['csrf']}
        history=[];context=None;selected=None
        def turn(message,job,question,answer,expect_sources=True,locator=None):
            nonlocal history,context,selected
            install([AI(content='',tool_calls=[dict(name='list_resources',args={},id='resources')]),
                     AI(content='',tool_calls=[dict(name='read_report',args=dict(job_id=job,question=question,**({'excerpt_id':locator} if locator else {})),id='report')]),
                     AI(content=answer)])
            body=dict(message=message,history=history[-40:],mode='inquiry')
            if selected:body['selected_job_id']=selected
            if context:body['inquiry_context']=context
            response=browser.post('/api/workbench/v1/agent/chat?stream=false',headers=csrf,json=body)
            assert response.status_code==200,response.text
            result=response.json()
            if expect_sources:assert result['sources']
            context=result.get('inquiry_context',context);selected=result.get('report_job_id',selected)
            history.extend([dict(role='user',content=message),dict(role='assistant',content=result['reply'])])
            return result
        first=turn(a+' 布局为什么慢',a,'RV OnLayout','布局23.34ms[1]')
        second=turn('再解释这个问题',a,'这个问题','布局影响12帧[1]',locator=first['sources'][0]['excerpt_id'])
        assert second['report_job_id']==a and 'RV OnLayout' in second['inquiry_context']['question']
        # Forget transcript text, preserving the verified report focus beyond the 40-message window.
        history=[dict(role='user' if i%2==0 else 'assistant',content='其他话题') for i in range(40)]
        result=turn('它有什么证据',a,'它的证据','RV OnLayout 23.34ms[1]')
        assert result['sources'][0]['job_id']==a
        result=turn('不对，改看 '+b,b,'ShaderCompile','ShaderCompile 35ms[1]')
        assert result['report_job_id']==b and result['sources'][0]['job_id']==b
        # A different model-selected task cannot override the explicit correction.
        result=turn('不对，改看 '+b,a,'RV OnLayout','请明确要查看的报告。',False)
        assert not result.get('sources')
        install([AI(content='',tool_calls=[dict(name='list_resources',args={},id='resources')]),
                 AI(content='',tool_calls=[dict(name='read_report',args=dict(job_id=a,question='RV OnLayout'),id='a')]),
                 AI(content='',tool_calls=[dict(name='read_report',args=dict(job_id=b,question='ShaderCompile'),id='b')]),
                 AI(content='布局23.34ms[1]；绘制35ms[2]')])
        comparison=browser.post('/api/workbench/v1/agent/chat?stream=false',headers=csrf,
            json=dict(message='比较 '+a+' 与 '+b,history=history[-40:],mode='inquiry',selected_job_id=selected,inquiry_context=context))
        assert comparison.status_code==200,comparison.text
        assert {row['job_id'] for row in comparison.json()['sources']}=={a,b}
        context=comparison.json()['inquiry_context'];selected=None
        locator=comparison.json()['sources'][1]['excerpt_id']
        exact=turn('展开上一轮[2]',b,'解释这个细节','ShaderCompile 35ms[1]',locator=locator)
        assert exact['sources'][0]['job_id']==b
        context=comparison.json()['inquiry_context'];selected=None
        ambiguous=turn('它为什么这样',a,'它为什么慢','请明确要追问哪份报告。',False)
        assert not ambiguous.get('sources') and selected is None
        snapshot=dict(provider='langchain',title='多轮',history=history[-40:],messages=[dict(role='assistant',content=first['reply'],sources=first['sources'])],
                      attachments=[],selected_job_id=selected,draft='',inquiry_context=context)
        saved=browser.put('/api/workbench/v1/conversations/followups',json=dict(revision=0,snapshot=snapshot),headers=csrf)
        assert saved.status_code==200,saved.text
        restored=browser.get('/api/workbench/v1/conversations/followups').json()['snapshot']
        assert restored['inquiry_context']==context and restored['messages'][0]['sources']==first['sources']
        install([AI(content='',tool_calls=[dict(name='read_report',args=dict(job_id=a,question='RV OnLayout'),id='bad')]),AI(content='布局23.34ms[999]')])
        invalid=browser.post('/api/workbench/v1/agent/chat?stream=false',headers=csrf,json=dict(message=a+' 的证据',mode='inquiry'))
        assert invalid.status_code==503 and invalid.json()['error_code']=='invalid_report_citation'
        assert len(sessions)==7 and all(session.closed for session in sessions)


@pytest.mark.parametrize('context',[{},dict(job_ids=['bad'],question='x'),dict(job_ids=[],question='x'),dict(job_ids=['job-'+'a'*32],question='x'*2049)])
def test_invalid_focus_is_rejected(context):
    from perfsage.workbench.agent_chat import validate_message
    with pytest.raises(WorkbenchError):validate_message(dict(message='追问',inquiry_context=context))


@pytest.mark.parametrize('answer',['无效引用[999]','布局耗时23ms'])
def test_actual_graph_rejects_unregistered_or_missing_report_citation(fake_model,answer):
    import asyncio
    from perfsage.workbench import agent_chat
    install,AI=fake_model
    job='job-'+'a'*32;sha='b'*64
    install([AI(content='',tool_calls=[dict(name='read_report',args=dict(job_id=job,question='布局'),id='read')]),AI(content=answer)])
    async def report(**kwargs):
        return dict(status='ready',job_id=job,sha256=sha,excerpts=[dict(reference=1,text='布局23ms',excerpt_id=sha+':2',anchor='layout')])
    async def run():
        return [event async for event in agent_chat.reply(dict(enabled=True,mcp_servers={}),MODEL,'布局',[],'inquiry',dict(read_report=report),lambda:None)]
    with pytest.raises(WorkbenchError) as error:asyncio.run(run())
    assert error.value.code=='invalid_report_citation'


def test_actual_graph_multiple_report_queries_keep_provenance(fake_model):
    import asyncio
    from perfsage.workbench import agent_chat
    install,AI=fake_model
    a='job-'+'a'*32;b='job-'+'b'*32;sha='c'*64
    install([AI(content='',tool_calls=[dict(name='read_report',args=dict(job_id=a,question='布局'),id='a')]),
             AI(content='',tool_calls=[dict(name='read_report',args=dict(job_id=b,question='绘制'),id='b')]),
             AI(content='布局23ms[1]，绘制35ms[2]')])
    async def report(job_id,question):
        return dict(status='ready',job_id=job_id,sha256=sha,excerpts=[dict(reference=1,text=question,excerpt_id=sha+':2',anchor='layout')])
    async def run():
        return [event async for event in agent_chat.reply(dict(enabled=True,mcp_servers={}),MODEL,'比较',[],'inquiry',dict(read_report=report),lambda:None)]
    result=asyncio.run(run())[-1]['result']
    assert [source['job_id'] for source in result['sources']]==[a,b]
    assert result['inquiry_context']['job_ids']==[a,b] and 'report_job_id' not in result


@pytest.mark.parametrize('marker',['[n=1]','[ref:1]','[reference=1]'])
def test_explicit_citation_syntax_normalizes_without_guessing_identity(marker):
    refs=ReportReferences();job='job-'+'a'*32;sha='b'*64
    refs.register(dict(status='ready',job_id=job,sha256=sha,excerpts=[dict(text='布局23ms',excerpt_id=sha+':2')]),'布局')
    result=refs.finish('布局23ms'+marker)
    assert result['reply']=='布局23ms[1]' and result['sources'][0]['excerpt_id']==sha+':2'
    with pytest.raises(WorkbenchError):refs.finish('未经核实的断言[n=999]')


@pytest.mark.parametrize('question',[
    '用 perf MCP 进一步取证','进一步分析','继续取证','深入取证',
])
def test_generic_investigation_keeps_prior_report_topic(question):
    from perfsage.workbench.report_answers import report_followup_query
    topic='脏节点刷新及布局涉及哪些帧和线程'
    assert report_followup_query(question,[dict(role='user',content=topic)])==topic+'\n'+question
    explicit='不对，改看 job-'+'c'*32+' '+question
    assert report_followup_query(explicit,[dict(role='user',content=topic)])==explicit


def test_citation_correction_reuses_verified_facts_and_drops_prior_drafts(fake_model):
    from perfsage.workbench import agent_chat
    install,AI=fake_model;job='job-'+'a'*32;sha='b'*64;calls=[]
    install([AI(content='先核对历史说明[13]。',tool_calls=[dict(name='read_report',args=dict(job_id=job,question='布局'),id='read')]),
             AI(content='布局23ms[13]'),AI(content='布局23ms[1]')])
    async def report(**kwargs):
        calls.append(1)
        return dict(status='ready',job_id=job,sha256=sha,excerpts=[dict(text='布局23ms',excerpt_id=sha+':2')])
    async def run():
        return [event async for event in agent_chat.reply(dict(enabled=True,mcp_servers={}),MODEL,'布局',[],'inquiry',dict(read_report=report),lambda:None)]
    events=asyncio.run(run());result=events[-1]['result']
    assert calls==[1] and result['reply']=='布局23ms[1]'
    assert result['sources'][0]['excerpt_id']==sha+':2'
    assert sum(event.get('phase')=='waiting_model' for event in events)==3
    assert any(event.get('message')=='正在核对并纠正本轮引用…' for event in events)


def test_empty_final_answer_does_not_publish_planning_text_or_retry_citations(fake_model):
    from perfsage.workbench import agent_chat
    install,AI=fake_model;job='job-'+'a'*32;sha='b'*64;events=[];reads=[]
    install([AI(content='先查询报告。',tool_calls=[dict(name='read_report',args=dict(job_id=job,question='布局'),id='read')]),AI(content='')])
    async def report(**kwargs):
        reads.append(1)
        return dict(status='ready',job_id=job,sha256=sha,excerpts=[dict(text='布局23ms',excerpt_id=sha+':2')])
    async def run():
        async for event in agent_chat.reply(dict(enabled=True,mcp_servers={}),MODEL,'布局',[],'inquiry',dict(read_report=report),lambda:None):events.append(event)
    with pytest.raises(WorkbenchError) as error:asyncio.run(run())
    assert error.value.code=='agent_incomplete' and reads==[1]
    assert sum(event.get('phase')=='waiting_model' for event in events)==2


@pytest.mark.parametrize('drafts',[
    ['bad','bad'],
    ['resources','resources','read','bad'],
])
def test_citation_correction_is_single_and_never_exceeds_model_budget(fake_model,drafts):
    from perfsage.workbench import agent_chat
    install,AI=fake_model;job='job-'+'a'*32;sha='b'*64;events=[];calls=[]
    def response(kind,index):
        if kind=='resources':return AI(content='',tool_calls=[dict(name='list_resources',args={},id='r'+str(index))])
        if kind=='read':return AI(content='',tool_calls=[dict(name='read_report',args=dict(job_id=job,question='布局'),id='read')])
        return AI(content='错误引用[999]')
    if drafts[0]=='bad':drafts=['read',*drafts]
    install([response(kind,index) for index,kind in enumerate(drafts)])
    async def report(**kwargs):
        calls.append('read')
        return dict(status='ready',job_id=job,sha256=sha,excerpts=[dict(text='布局23ms',excerpt_id=sha+':2')])
    async def resources():calls.append('resources');return dict(jobs=[dict(id=job)])
    async def run():
        async for event in agent_chat.reply(dict(enabled=True,mcp_servers={}),MODEL,'布局',[],'inquiry',dict(read_report=report,list_resources=resources),lambda:None):events.append(event)
    with pytest.raises(WorkbenchError) as error:asyncio.run(run())
    assert error.value.code=='invalid_report_citation'
    assert sum(event.get('phase')=='waiting_model' for event in events)==len(drafts)<=4
    assert calls.count('read')==1
