"""Offline large-report index and saved frame/thread queries, without Trace data."""
import hashlib
import json
import threading
import time

import pytest

from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.report_index import NAME, backfill, build, file_identity
from perfsage.workbench.report_query_session import ReportQuerySession
from perfsage.vnext.result_store import write_result, ResultReader
from test_report_followups import reports, publish
from test_workbench_app import service
from test_agent_chat import fake_model, inline_graph_for_unit_tests, MODEL


def test_main_problem_reads_saved_overview_after_large_frame_payload(reports,monkeypatch):
    app,_,_,project,_,_,_=reports
    layout=dict(root_cause='布局高负载',affected_frames=71,evidence_summary='UI Running 23.34 ms')
    frame=dict(items=[dict(detail='x'*11000) for _ in range(394)])
    payload=json.dumps(dict(frame=frame,overview=dict(core_issues=[layout])),ensure_ascii=False,sort_keys=True)
    assert payload.index('"overview"')>4*1024*1024
    body='<article class="metric-card">可展示 UI 目标帧 394</article><script>const REPORT_DATA = '+payload+';</script>'
    job,path=publish(app.state.store,project,'d',body)
    backfill(app.state.store,job)
    question='这个任务的主要性能问题是什么'
    query=ReportQuerySession(app.state.store,lambda *args:None,job)
    try:
        main=query.read(job,question)['excerpts'][0]
        assert '布局高负载' in main['text'] and '71' in main['text'] and '23.34 ms' in main['text']
        assert query.bytes_read==0
    finally:query.close()

    import perfsage.workbench.report_index as index
    sealed=index.query_published
    def legacy(*args):
        result=sealed(*args)
        result['overview_index_legacy']=True
        result['excerpts']=[row for row in result['excerpts'] if ':-' not in row['excerpt_id']]
        return result
    monkeypatch.setattr(index,'query_published',legacy)
    query=ReportQuerySession(app.state.store,lambda *args:None,job)
    try:
        recovered=query.read(job,question)['excerpts'][0]
        assert recovered['text']==main['text']
        assert query.read(job,question,recovered['excerpt_id'])['excerpts']==[recovered]
        assert query.bytes_read==path.stat().st_size
        assert path.read_text(encoding='utf-8')==body
    finally:query.close()


def test_legacy_main_application_projection_reads_only_bounded_saved_overview(reports,monkeypatch):
    import perfsage.workbench.report_index as index
    app,_,_,project,_,_,_=reports
    row=dict(root_cause='布局',main_app_name='photos',affected_frames=4,total_frame_ratio=57.1,
        main_atom_operations=[dict(app_name='photos',affected_frames=3),dict(app_name='amap',affected_frames=1)])
    body='<script>const REPORT_DATA = '+json.dumps(dict(overview=dict(core_issues=[row])))+';</script>'
    job,path=publish(app.state.store,project,'d',body)
    original=path.read_bytes()
    def sealed(*args):
        return dict(status='ready',excerpts=[dict(reference=1,excerpt_id='a'*64+':-2',
            text='概览核心问题：根因：布局；应用：photos；影响帧数：4；占比（%）：57.1')])
    monkeypatch.setattr(index,'query_published',sealed)
    query=ReportQuerySession(app.state.store,lambda *args:None)
    try:
        first=query.read(job,'这4帧都是photos吗，分别涉及哪些应用？')
        text=first['excerpts'][0]['text'];assert '主要应用：photos' in text and '非报告原文' in text
        assert '应用=photos，影响帧数=3' in text and '应用=amap，影响帧数=1' in text
        read=query.bytes_read;assert 0<read<=query.MAX_INDEX_BYTES
        assert query.read(job,'继续解释各应用归属')['excerpts']==first['excerpts']
        assert query.bytes_read==read and path.read_bytes()==original
    finally:query.close()


def test_saved_overview_prefix_budget_exhaustion_does_not_claim_full_attribution(reports,monkeypatch):
    import perfsage.workbench.report_index as index
    app,_,_,project,_,_,_=reports
    job,path=publish(app.state.store,project,'d','x'*70000)
    monkeypatch.setattr(index,'query_published',lambda *args:dict(status='ready',excerpts=[dict(
        reference=1,excerpt_id='a'*64+':-2',text='概览核心问题：根因：布局；应用：photos；影响帧数：4')]))
    query=ReportQuerySession(app.state.store,lambda *args:None);query.MAX_INDEX_BYTES=4096
    try:
        result=query.read(job,'这些都是photos应用吗')
        assert query.bytes_read==4096
        assert '完整应用归属尚未取得' in result['excerpts'][0]['text']
    finally:query.close()


def saved_findings(store, project, job):
    path=store.project_dir(project['id'])/'analysis.json'
    rows=[dict(observation_id='frame-'+str(i),source_id='source-a',thread_id=7,side='target' if i%2==0 else 'baseline',
        metric_kind='jank',start_ns=i*10,end_ns=i*10+10,scope={'application':'synthetic'},
        hypotheses=[dict(status='supported',source='codrax',cause='保存的布局结论')],
        result={'status':'ok','thread_name':'UI','states_ns':{'running':6,'runnable':4},'unknown_ns':0,
                'functions':[{'name':'must not hydrate','states':[[0,1,'running']]}]}) for i in range(60)]
    rows[2]['hypotheses']=[dict(source='window_execution',mechanism='function_load',status='supported',
        function='layout',root_cause_display=dict(schema='native-root-cause-display/1',mechanism='function_load',
                                                  title='保存的布局结论'))]
    rows.append(dict(observation_id='unknown-thread',side='target',start_ns=600,end_ns=610,result={}))
    write_result(path,{'findings':rows})
    with store.db(write=True) as db:
        db.execute('INSERT INTO artifacts(id,job_id,project_id,name,path,media_type,access,sha256) VALUES(?,?,?,?,?,?,?,?)',
            ('analysis-'+job,job,project['id'],'analysis.json',str(path),'application/json','internal',hashlib.sha256(path.read_bytes()).hexdigest()))
    return path


def test_large_report_tail_uses_published_index_without_foreground_source_reads(reports,monkeypatch):
    import psutil
    app,_,_,_,job,_,path=reports
    # 96MiB script before searchable text: neither the old 64MiB scan nor its
    # 4MiB text budget could retrieve this last paragraph.
    with path.open('wb') as stream:
        stream.write(b'<html><head><meta charset="utf-8"></head><body><script>')
        for _ in range(96):stream.write(b'x'*(1024*1024))
        stream.write(b'</script>')
        for _ in range(10000):stream.write(b'<p>'+b'bulk '*240+b'</p>')
        stream.write('<h2 id="tail">尾部证据</h2><p>LateFrameMarker 耗时23ms</p></body></html>'.encode())
    with app.state.store.db(write=True) as db:
        from perfsage.workbench.artifacts import _digest
        db.execute('UPDATE artifacts SET sha256=? WHERE job_id=?',(_digest(path),job))
    baseline=psutil.Process().memory_info().rss;peak=[baseline];stop=threading.Event()
    def sample():
        while not stop.wait(.01):peak[0]=max(peak[0],psutil.Process().memory_info().rss)
    monitor=threading.Thread(target=sample);monitor.start()
    try:backfill(app.state.store,job)
    finally:stop.set();monitor.join()
    assert peak[0]-baseline<48*1024*1024, 'streaming index retained a huge script/DOM'
    import perfsage.workbench.report_query_session as queries
    monkeypatch.setattr(queries,'report_context',lambda *a,**k:pytest.fail('foreground scanned source HTML'))
    original=type(path).open
    def bounded_open(self,*args,**kwargs):
        if self==path:pytest.fail('foreground opened huge report')
        return original(self,*args,**kwargs)
    monkeypatch.setattr(type(path),'open',bounded_open)
    query=ReportQuerySession(app.state.store,lambda *args:None)
    try:
        result=query.read(job,'LateFrameMarker')
        assert '23ms' in result['excerpts'][0]['text'] and result['excerpts'][0]['anchor']=='tail'
        assert query.bytes_read==0
        assert query.read(job,'再解释',result['excerpts'][0]['excerpt_id'])['excerpts']==result['excerpts']
    finally:query.close()


def test_saved_frame_thread_windows_pagination_and_missing_facts(reports,monkeypatch):
    app,_,_,project,job,_,_=reports
    source=saved_findings(app.state.store,project,job)
    original=ResultReader._hydrate
    def narrow(self,value,paths):
        assert not any('functions' in path for path in paths)
        return original(self,value,paths)
    monkeypatch.setattr(ResultReader,'_hydrate',narrow)
    backfill(app.state.store,job)
    monkeypatch.setattr(ResultReader,'iter_findings',lambda *args,**kwargs:pytest.fail('foreground traversed findings'))
    query=ReportQuerySession(app.state.store,lambda *args:None)
    try:
        first=query.read(job,'线程7的帧',filters={'thread_id':7,'side':'target'})
        assert len(first['excerpts'])==24 and first['truncated'] and first['next_after']==46
        rest=query.read(job,'继续',filters={'thread_id':7,'side':'target','after':first['next_after']})
        assert len(rest['excerpts'])==6 and not rest['truncated']
        exact=query.read(job,'这个帧',filters={'observation_id':'frame-2'})
        assert len(exact['excerpts'])==1 and '保存的布局结论' in exact['excerpts'][0]['text']
        assert '"running":6' in exact['excerpts'][0]['text'] and '"thread_name":"UI"' in exact['excerpts'][0]['text']
        model_only=query.read(job,'模型候选',filters={'observation_id':'frame-4'})
        assert json.loads(model_only['excerpts'][0]['text'])['primary_cause']=='原因待确认'
        assert query.read(job,'其他来源',filters={'source_id':'source-b','thread_id':7})['excerpts']==[]
        assert query.read(job,'原引用',exact['excerpts'][0]['excerpt_id'])['excerpts']==exact['excerpts']
        window=query.read(job,'时间窗',filters={'thread_id':7,'side':'target','start_ns':20,'end_ns':40})
        assert window['excerpts']==exact['excerpts']
        assert query.read(job,'边界不相交',filters={'side':'target','start_ns':30,'end_ns':40})['excerpts']==[]
        assert query.read(job,'未知线程',filters={'thread_id':999})['excerpts']==[]
        unknown=query.read(job,'缺线程',filters={'observation_id':'unknown-thread'})
        assert '"thread_id":null' in unknown['excerpts'][0]['text']
        with pytest.raises(WorkbenchError):query.read(job,'倒置',filters={'start_ns':40,'end_ns':20})
        with pytest.raises(WorkbenchError):query.read(job,'类型',filters={'thread_id':True})
        with pytest.raises(WorkbenchError):query.read(job,'未知字段',filters={'sql':'drop table entries'})
        source.write_text('changed',encoding='utf8')
        with pytest.raises(WorkbenchError,match='artifact_changed'):query.read(job,'变化',filters={'thread_id':7})
    finally:query.close()


def test_index_identity_authorization_cancel_and_explicit_legacy_upgrade(reports):
    app,_,_,_,job,_,path=reports
    allowed=[True]
    def authorize(*args):
        if not allowed[0]:raise WorkbenchError('forbidden',403)
    query=ReportQuerySession(app.state.store,authorize)
    try:
        assert query.read(job,'帧',filters={'thread_id':7})['status']=='index_required'
        legacy=query.read(job,'布局')['excerpts'][0]
        index=backfill(app.state.store,job)
        assert query.read(job,'原引用',legacy['excerpt_id'])['excerpts'][0]==legacy
        result=query.read(job,'布局')
        assert result['excerpts']
        allowed[0]=False
        with pytest.raises(WorkbenchError,match='forbidden'):query.read(job,'布局')
        allowed[0]=True
        with index.open('ab') as stream:stream.write(b'changed')
        with pytest.raises(WorkbenchError,match='artifact_changed'):query.read(job,'布局')
    finally:query.close()
    with pytest.raises(WorkbenchError,match='cancelled'):query.read(job,'布局')
    calls=[0]
    def cancel():
        calls[0]+=1
        if calls[0]>1:raise WorkbenchError('cancelled',409)
    before=file_identity(index)
    with pytest.raises(WorkbenchError,match='cancelled'):
        build({'report.html':path},{'report.html':hashlib.sha256(path.read_bytes()).hexdigest()},check=cancel)
    assert file_identity(index)==before and not list(path.parent.glob('report-query-*.tmp*'))
    with app.state.store.db(write=True) as db:
        db.execute('DELETE FROM artifacts WHERE job_id=? AND name=?',(job,NAME))
        assert db.execute('SELECT count(*) FROM report_indexes').fetchone()[0]==0


def test_completed_run_retention_cannot_enter_during_backfill(reports,monkeypatch):
    from perfsage.vnext.task_publication import PublicationGate
    from perfsage.workbench.worker import execution_workspace
    import perfsage.workbench.report_index as index
    app,_,_,_,job,_,_=reports;store=app.state.store
    with store.db(write=True) as db:
        db.execute('UPDATE jobs SET engine_run_id=? WHERE id=?',('run-index-retention',job))
        row=db.execute('SELECT * FROM jobs WHERE id=?',(job,)).fetchone()
    original=index.build;checked=[]
    def build(*args,**kwargs):
        with pytest.raises(TimeoutError):
            with PublicationGate(execution_workspace(store,row),row['engine_run_id']).hold(timeout_seconds=.01):
                pytest.fail('retention entered while an unregistered index was being built')
        checked.append(True)
        return original(*args,**kwargs)
    monkeypatch.setattr(index,'build',build)
    path=index.backfill(store,job)
    assert checked and path.is_file()


def test_http_multiple_turn_frame_then_thread_then_exact_reference(reports,fake_model):
    from fastapi.testclient import TestClient
    from perfsage.workbench.app import create_app
    app,_,_,project,job,_,_=reports
    saved_findings(app.state.store,project,job);backfill(app.state.store,job)
    app=create_app(app.state.store.root,hosts=('testserver',),origins=('http://testserver',),assistant_model=MODEL,agent_chat={'enabled':True})
    install,AI=fake_model
    with TestClient(app) as client:
        login=client.post('/api/workbench/v1/login',json={'username':'analyst','password':'synthetic-password-1234'},headers={'Origin':'http://testserver'}).json()
        headers={'Origin':'http://testserver','X-CSRF-Token':login['csrf']};context=None;locator=''
        for message,filters in [('frame-2有什么结论',{'observation_id':'frame-2'}),('线程7在20到40ns呢',{'thread_id':7,'side':'target','start_ns':20,'end_ns':40}),('再解释[1]',None)]:
            arguments=dict(job_id=job,question=message)
            if filters is not None:arguments['filters']=filters
            else:arguments['excerpt_id']=locator
            install([AI(content='',tool_calls=[dict(name='read_report',args=arguments,id='query')]),AI(content='已保存帧的布局结论[1]')])
            body=dict(message=message,mode='inquiry',selected_job_id=job)
            if context:body['inquiry_context']=context
            response=client.post('/api/workbench/v1/agent/chat?stream=false',json=body,headers=headers)
            assert response.status_code==200,response.text
            result=response.json();context=result['inquiry_context'];locator=result['sources'][0]['excerpt_id']
            assert 'frame-2' in result['sources'][0]['text']


@pytest.mark.parametrize('end',['</script>','</SCriPt >','</script\n>','</script data-x="value">'])
def test_streamed_raw_text_end_tag_at_every_chunk_boundary(end):
    from perfsage.workbench.report_answers import ReportExcerpts
    for split in range(len(end)+1):
        rows=[];parser=ReportExcerpts('needle',lambda *row:rows.append(row))
        parser.feed('<script>const notMarkup="<p>ignore</p>";'+end[:split])
        assert len(parser.rawdata)<4096
        parser.feed(end[split:]+'<h2 id="ok">标题</h2><p>needle 内容</p>')
        parser.excerpts()
        assert rows==[(2,'标题 · needle 内容','ok')]
