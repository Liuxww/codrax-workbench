"""Saved-frame VSYNC selection, source lineage and the real bounded inquiry graph."""
import asyncio
from contextlib import asynccontextmanager,closing
import hashlib
import json
import sqlite3

import pytest

from perfsage.workbench import agent_chat
from perfsage.workbench.agent_frame_scope import requested_vsync,resolve_frame,query_frame
from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.report_index import NAME,backfill,refresh_restored_seals
from perfsage.workbench.report_query_session import ReportQuerySession
from perfsage.vnext.result_store import ResultReader,write_result
from test_agent_chat import MODEL,fake_model
from test_report_followups import reports
from test_workbench_app import service


@pytest.fixture
def frames(reports):
    app,client,headers,project,job,_,_=reports
    path=app.state.store.project_dir(project['id'])/'analysis.json'
    def frame(name,vsync,source='source-a',side='target',thread=7,cause='保存的布局结论'):
        return dict(observation_id=name,source_id=source,side=side,thread_id=thread,start_ns=20,end_ns=40,
            scope={'application':'synthetic','vsync_id':vsync},metric_kind='jank',
            hypotheses=[dict(status='supported',source='window_observation',summary=cause,
                trace_markers=[dict(thread_id=thread,start_ns=20,end_ns=40,name='布局')])],
            result={'status':'ok','functions':[{'name':'must not hydrate'}]})
    rows=[frame('unique',2651),frame('duplicate-a',77),frame('duplicate-b',77,'source-b',thread=99),
          frame('baseline',2651,side='baseline'),frame('long',88,cause='保存结论'*800),
          frame('unidentified',None,cause='H:UIVsyncTask[vsyncID:999]高负载')]
    rows[0]['scope']['do_frame_vsync_id']='2649'  # Established report identity precedence.
    sources=[dict(source_id='source-a',side='target',sha256='a'*64,path=r'C:\private\source-a.sys'),
             dict(source_id='source-a',side='baseline',sha256='c'*64,path=r'C:\private\baseline.sys'),
             dict(source_id='source-b',side='target',sha256='b'*64,path=r'C:\private\source-b.sys')]
    write_result(path,dict(sources=sources,findings=rows))
    with app.state.store.db(write=True) as db:
        db.execute('INSERT INTO artifacts(id,job_id,project_id,name,path,media_type,access,sha256) VALUES(?,?,?,?,?,?,?,?)',
            ('frame-analysis',job,project['id'],'analysis.json',str(path),'application/json','internal',hashlib.sha256(path.read_bytes()).hexdigest()))
    backfill(app.state.store,job)
    return app,client,headers,job,path


@pytest.mark.parametrize('text,value',[
    ('用 perf MCP 深度分析 vsync ID 2649',2649),('vsync ID 为 2651 的帧',2651),('ReceiveVsync 2651',2651),('VSYNC_ID=0',0),('doFrame 42',42),
    ('vsync ID 77 与 vsync ID 88',None),('vsync 77、88',None),('vsync 77 到 88',None),
    ('frame_vsync_id_2651.sys',None),('第2651帧',None),('vsync ID是什么',None),
    ('用perf mcp深入分析一下641508这一帧的视图创建的原因',641508),
    ('分析641508这一帧和641509这一帧',None),
    ('分析641508、641509这一帧',None),
])
def test_request_uses_explicit_identity_and_never_selects_first_of_a_range(text,value):
    assert requested_vsync(text)==value


def test_invalid_vsync_range():
    for value in ('-1','9223372036854775808','1'*100):
        with pytest.raises(WorkbenchError) as error:requested_vsync('vsync ID '+value)
        assert error.value.code=='invalid_agent_query'


def test_literal_refinement_queries_all_candidates_instead_of_selecting_first(frames):
    app,_,_,job,_=frames
    query=ReportQuerySession(app.state.store,lambda *a:None)
    async def read(*args,**kwargs):return query.read(*args,**kwargs)
    try:
        result=asyncio.run(query_frame(read,job,'vsync ID 77 source-b',77))
        assert result['observations'][0]['observation_id']=='duplicate-b' and len(result['observations'])==1
        result=asyncio.run(query_frame(read,job,'vsync ID 2651 baseline',2651))
        assert result['observations'][0]['side']=='baseline'
    finally:query.close()


def test_trace_directory_keeps_duplicate_vsync_and_does_not_hydrate_cards(frames,monkeypatch):
    app,_,_,job,_=frames
    monkeypatch.setattr(ResultReader,'finding_at',lambda *a,**k:pytest.fail('hydrated a frame'))
    query=ReportQuerySession(app.state.store,lambda *a:None)
    try:
        result=query.read(job,'挑一帧',filters=dict(directory=True,after=-1,vsync_id=77,app_hint='synthetic'))
        assert [c['observation_id'] for c in result['frame_candidates']]==['duplicate-a','duplicate-b']
        long=query.read(job,'长文本',filters=dict(directory=True,after=-1,vsync_id=88))
        candidate,=long['frame_candidates']
        assert (candidate['source_id'],candidate['thread_id'],candidate['vsync_id'])==('source-a',7,88)
        assert 'observations' not in result and query.bytes_read==0
    finally:query.close()


def test_immutable_source_identity_is_not_misrepresented_as_content_sha():
    frame=dict(source_identity={'kind':'immutable_file/v1','key':'a'*64},source_sha256=None,trace_name='source.sys')
    source=dict(asset_id='asset-a',path='source.sys',sha256=None,source_identity=frame['source_identity'])
    report=dict(status='ready',observations=[frame])
    assert resolve_frame(report,dict(authorized_trace_sources=[source]))['trace_source']==source
    source=dict(source,source_identity={'kind':'content_sha256','key':'a'*64},sha256='a'*64)
    assert resolve_frame(report,dict(authorized_trace_sources=[source]))['trace_source'] is None


def test_exact_vsync_preserves_source_side_scope_and_never_reads_source_artifacts(frames,monkeypatch):
    app,_,_,job,path=frames
    monkeypatch.setattr(ResultReader,'iter_findings',lambda *a,**k:pytest.fail('foreground scanned observations'))
    monkeypatch.setattr(ResultReader,'iter_source_headers',lambda *a,**k:pytest.fail('foreground scanned sources'))
    query=ReportQuerySession(app.state.store,lambda *a:None)
    try:
        result=query.read(job,'vsync 2649',filters={'vsync_id':2649})
        row=result['observations'][0]
        assert len(result['excerpts'])==1 and row['observation_id']=='unique'
        assert (row['thread_id'],row['source_id'],row['start_ns'],row['end_ns'])==(7,'source-a',20,40)
        assert row['source_sha256']=='a'*64 and row['trace_name']=='source-a.sys'
        assert row['clock']=='original_trace' and row['timestamp_unit']=='ns' and row['interval']=='half_open'
        baseline=query.read(job,'vsync 2651',filters={'vsync_id':2651})['observations'][0]
        assert baseline['side']=='baseline' and baseline['source_sha256']=='c'*64
        duplicates=query.read(job,'vsync 77',filters={'vsync_id':77})
        assert len(duplicates['observations'])==2
        assert resolve_frame(duplicates,{})['status']=='ambiguous'
        assert query.read(job,'选来源',filters={'vsync_id':77,'source_id':'source-b'})['observations'][0]['thread_id']==99
        long=query.read(job,'vsync 88',filters={'vsync_id':88})
        assert len(long['excerpts'][0]['text'])==1600 and long['observations'][0]['thread_id']==7
        assert query.read(job,'根因中数字不是帧号',filters={'vsync_id':999})['observations']==[]
        assert query.bytes_read==0
        for invalid in (True,-1,2**63,'2649',3.14):
            with pytest.raises(WorkbenchError):query.read(job,'invalid',filters={'vsync_id':invalid})
    finally:query.close()


def test_legacy_index_continues_ordinary_queries_and_requires_explicit_upgrade(frames):
    app,_,_,job,_=frames
    with app.state.store.db() as db:index=db.execute('SELECT path FROM artifacts WHERE job_id=? AND name=?',(job,NAME)).fetchone()[0]
    with closing(sqlite3.connect(index)) as db:
        db.execute('DROP INDEX entries_vsync');db.execute('ALTER TABLE entries DROP COLUMN vsync_id')
        db.execute('ALTER TABLE entries DROP COLUMN application');db.execute('DROP TABLE source_catalog')
        db.execute("DELETE FROM metadata WHERE name='frame_identity'")
        db.commit()
    from pathlib import Path
    with app.state.store.db(write=True) as db:
        db.execute('UPDATE artifacts SET sha256=? WHERE job_id=? AND name=?',(hashlib.sha256(Path(index).read_bytes()).hexdigest(),job,NAME))
    refresh_restored_seals(app.state.store)
    query=ReportQuerySession(app.state.store,lambda *a:None)
    try:
        assert query.read(job,'帧',filters={'thread_id':7})['status']=='ready'
        assert query.read(job,'帧',filters={'vsync_id':2649})['status']=='index_upgrade_required'
        backfill(app.state.store,job)
        assert query.read(job,'帧',filters={'vsync_id':2649})['observations'][0]['thread_id']==7
    finally:query.close()


@pytest.mark.parametrize('indexed',[False,True])
def test_source_headers_stream_only_identity_without_evidence_hydration(tmp_path,monkeypatch,indexed):
    path=tmp_path/'result.json'
    value=dict(sources=[dict(source_id=str(i),sha256='a'*64,path='source.sys',inventory=['large']*1000) for i in range(40)],
               findings=[dict(observation_id='frame',result={'functions':[{'name':'not read'}]})])
    if indexed:write_result(path,value)
    else:path.write_text(json.dumps(value),encoding='utf8')
    monkeypatch.setattr(ResultReader,'_hydrate',lambda *a,**k:pytest.fail('source headers hydrated evidence'))
    rows=list(ResultReader(path).iter_source_headers())
    assert len(rows)==40 and all(set(row)=={'source_id','sha256','path'} for row in rows)


@pytest.mark.parametrize('frame_token',['2649','00002649'])
def test_graph_binds_unique_frame_without_user_thread_and_only_converts_bound_source(frames,fake_model,monkeypatch,tmp_path,frame_token):
    import langchain.agents
    from langchain_core.tools import StructuredTool
    app,_,_,job,_=frames;queried=[];converted=[];captured={}
    query=ReportQuerySession(app.state.store,lambda *a:None)
    source=dict(asset_id='asset-a',path=str(tmp_path/'source-a.sys'),sha256='a'*64)
    other=dict(asset_id='asset-b',path=str(tmp_path/'source-b.sys'),sha256='b'*64)
    async def resources():return dict(jobs=[{'id':job}],selected_job_id=job,authorized_trace_sources=[other,source])
    async def read(**args):queried.append(args);return query.read(**args)
    async def convert(trace_path):converted.append(trace_path);return {'status':'ready','thread_id':7}
    @asynccontextmanager
    async def remote(*args,**kwargs):
        assert set(args[0])=={'perf'}
        yield [('perf',StructuredTool.from_function(coroutine=convert,name='convert_hitrace_to_sqlite',description='synthetic conversion'),5)]
    monkeypatch.setattr('perfsage.workbench.agent_mcp.tools_for_turn',remote)
    original=langchain.agents.create_agent
    def capture(*args,**kwargs):captured.update(kwargs);return original(*args,**kwargs)
    monkeypatch.setattr(langchain.agents,'create_agent',capture)
    install,AI=fake_model
    install([AI(content='',tool_calls=[dict(name=agent_chat.remote_tool_name('perf','convert_hitrace_to_sqlite'),args={'trace_path':source['path']},id='convert')]),
             AI(content='{"status":"insufficient","event_ids":[],"notes":[]}')])
    config=agent_chat.validate_config(dict(enabled=True,mcp_servers={
        'perf':dict(type='stdio',read_only=True,command='synthetic',args=[],allowed_tools=['convert_hitrace_to_sqlite']),
        'filesystem':dict(type='stdio',read_only=True,command='unrelated',args=[],allowed_tools=['read_text_file'])}))
    async def run():return [event async for event in agent_chat.reply(config,MODEL,'用 perf MCP 深度分析 vsync ID '+frame_token,[],'inquiry',
        dict(list_resources=resources,read_report=read,get_trace_source=lambda **k:None),lambda:None)]
    try:events=asyncio.run(run())
    finally:query.close()
    assert queried[0]['filters']=={'vsync_id':2649} and converted==[source['path']]
    assert '"thread_id": 7' in captured['system_prompt'] and '"start_ns": 20' in captured['system_prompt']
    assert json.dumps(source['path'])[1:-1] in captured['system_prompt'] and '不再要求用户填写线程' in captured['system_prompt']
    assert events[-1]['type']=='result' and len(events[-1]['result']['sources'])==1


@pytest.mark.parametrize('vsync',[77,999])
def test_ambiguous_or_missing_frame_never_starts_mcp_or_model(frames,monkeypatch,vsync):
    app,_,_,job,_=frames
    query=ReportQuerySession(app.state.store,lambda *a:None)
    async def resources():return dict(jobs=[{'id':job}],selected_job_id=job)
    async def read(**args):return query.read(**args)
    def forbidden(*a,**k):pytest.fail('unresolved frame started MCP/model')
    monkeypatch.setattr('perfsage.workbench.agent_mcp.tools_for_turn',forbidden)
    monkeypatch.setattr('langchain_openai.ChatOpenAI',forbidden)
    config=agent_chat.validate_config(dict(enabled=True,mcp_servers={'perf':dict(type='stdio',read_only=True,command='synthetic',args=[],allowed_tools=['query_metrics'])}))
    async def run():return [event async for event in agent_chat.reply(config,MODEL,'用 perf MCP 分析 vsync ID '+str(vsync),[],'inquiry',
        dict(list_resources=resources,read_report=read,get_trace_source=lambda **k:None),lambda:None)]
    try:events=asyncio.run(run())
    finally:query.close()
    reply=events[-1]['result']['reply']
    assert ('多条已保存帧' in reply and '[1]' in reply and '[2]' in reply) if vsync==77 else '未记录' in reply


def inquiry_client(app):
    from fastapi.testclient import TestClient
    from perfsage.workbench.app import create_app
    configured=create_app(app.state.store.root,hosts=('testserver',),origins=('http://testserver',),assistant_model=MODEL,
        agent_chat=dict(enabled=True,mcp_servers={'perf':dict(type='stdio',read_only=True,command='nonexistent-perf',args=[],allowed_tools=['query_metrics'])}))
    browser=TestClient(configured);headers={'Origin':'http://testserver'}
    login=browser.post('/api/workbench/v1/login',headers=headers,json=dict(username='analyst',password='synthetic-password-1234'))
    headers['X-CSRF-Token']=login.json()['csrf']
    return browser,headers


def test_http_ordinary_vsync_question_keeps_lightweight_path(frames,fake_model,monkeypatch):
    app,_,_,job,_=frames;browser,headers=inquiry_client(app)
    def forbidden(*a,**k):pytest.fail('ordinary frame report question started raw-source preparation/child')
    monkeypatch.setattr('perfsage.workbench.agent_trace_sources.trace_grants',forbidden)
    monkeypatch.setattr('perfsage.workbench.agent_process.reply',forbidden)
    install,AI=fake_model;install([AI(content='该帧保存的布局结论见[1]。')])
    response=browser.post('/api/workbench/v1/agent/chat?stream=false',headers=headers,
        json=dict(message='解释 vsync ID 00002649',mode='inquiry',selected_job_id=job))
    assert response.status_code==200,response.text
    assert '"vsync_id":2649' in response.json()['sources'][0]['text']


@pytest.mark.parametrize('stream',[False,True])
def test_http_ambiguous_frame_does_not_prepare_any_raw_source_or_child(frames,monkeypatch,stream):
    app,_,_,job,_=frames;browser,headers=inquiry_client(app)
    def forbidden(*a,**k):pytest.fail('ambiguous frame prepared raw Trace, model or child')
    monkeypatch.setattr('perfsage.workbench.agent_trace_sources.trace_grants',forbidden)
    monkeypatch.setattr('perfsage.workbench.agent_process.reply',forbidden)
    monkeypatch.setattr('langchain_openai.ChatOpenAI',forbidden)
    response=browser.post('/api/workbench/v1/agent/chat?stream='+str(stream).lower(),headers=headers,
        json=dict(message='用 perf MCP 分析 vsync ID 77',mode='inquiry',selected_job_id=job))
    assert response.status_code==200,response.text
    result=next(event['result'] for event in map(json.loads,response.text.splitlines()) if event['type']=='result') if stream else response.json()
    assert '多条已保存帧' in result['reply'] and len(result['sources'])==2


def test_http_large_batch_only_prepares_the_frame_source(frames,service,monkeypatch):
    from test_agent_trace_sources import admitted_trace
    app,_,_,job,path=frames;store,accepted,source_path,_=admitted_trace(service)
    with store.db() as db:asset=dict(db.execute('SELECT * FROM assets WHERE id=?',(accepted['asset_id'],)).fetchone())
    value=ResultReader(path).read();value['sources'][0].update(sha256=asset['sha256'],path=str(source_path))
    write_result(path,value)
    with store.db(write=True) as db:
        db.execute('UPDATE artifacts SET sha256=? WHERE job_id=? AND name=?',(hashlib.sha256(path.read_bytes()).hexdigest(),job,'analysis.json'))
        db.execute('UPDATE jobs SET dataset_id=? WHERE id=?',(accepted['id'],job))
        for i in range(40):
            db.execute('INSERT INTO assets(id,dataset_id,project_id,name,storage_path,sha256,size,side) VALUES(?,?,?,?,?,?,?,?)',
                ('asset-unrelated-'+str(i),accepted['id'],asset['project_id'],'unrelated-'+str(i)+'.sys','must-not-open','b'*64,1,'target'))
    backfill(store,job)
    browser,headers=inquiry_client(app);observed=[]
    async def isolated(config,model,message,history,mode,handlers,check,**kwargs):
        observed.extend(kwargs['trace_paths'])
        context=await handlers['list_resources']()
        assert [row['asset_id'] for row in context['authorized_trace_sources']]==[accepted['asset_id']]
        result=await handlers['read_report'](job,message,filters={'vsync_id':2649})
        assert result['observations'][0]['thread_id']==7
        yield dict(type='result',result=dict(provider='langchain',reply='synthetic isolated scope dispatch'))
    monkeypatch.setattr('perfsage.workbench.agent_process.reply',isolated)
    response=browser.post('/api/workbench/v1/agent/chat?stream=false',headers=headers,
        json=dict(message='用 perf MCP 分析 vsync ID 2649',mode='inquiry',selected_job_id=job))
    assert response.status_code==200,response.text
    assert len(observed)==1 and observed[0]['path']==str(source_path.absolute())
