"""Artifact authorization/publication boundary, independent of engine tests."""
import hashlib
import json
import time
import pytest
from test_workbench_app import service
from perfsage.workbench.storage import encode
from perfsage.workbench.artifacts import publish_job,_scopes


def test_scope_index_matches_per_trace_scan_at_4000_observations():
    from perfsage.workbench.artifacts import _scope_index
    paths={'trace-%s'%index for index in range(4000)}
    payload=[dict(trace_path='trace-%s'%index,start_ms=index,end_ms=index+1,thread_id=index)
             for index in range(4000)]
    payload.append(dict(evidence_refs=['trace-0','trace-3999'],start_ns=1,end_ns=2))
    indexed=_scope_index(payload,paths)
    assert len(indexed)==4000
    for path in ('trace-0','trace-2000','trace-3999'):
        assert indexed[path]==list({encode(scope):scope for scope in _scopes(payload,{'path':path})}.values())


def test_streamed_result_retains_format_and_atomic_failure(tmp_path):
    from perfsage.report_recovery import atomic_json
    path=tmp_path/'result.json'
    payload={'status':'completed','windows':[{'name':'测试','value':1}]}
    atomic_json(path,payload,ensure_ascii=False,indent=2)
    expected=json.dumps(payload,ensure_ascii=False,indent=2)
    assert path.read_text(encoding='utf-8')==expected
    import pytest
    with pytest.raises(TypeError):atomic_json(path,{'invalid':object()},ensure_ascii=False,indent=2)
    assert path.read_text(encoding='utf-8')==expected
    assert not list(tmp_path.glob('*.tmp'))


def test_artifact_hashing_does_not_hold_writer_and_cancel_is_revalidated(service,monkeypatch):
    from perfsage.workbench import artifacts
    store,result=registered(service)
    original=artifacts._digest
    def digest(path):
        with store.db(write=True) as db:db.execute('UPDATE jobs SET cancel_requested=1 WHERE id=?',('job',))
        return original(path)
    monkeypatch.setattr(artifacts,'_digest',digest)
    publish_job(store,'job',result,attempt=1)
    with store.db() as db:assert db.execute('SELECT COUNT(*) FROM artifacts').fetchone()[0]==0


@pytest.mark.parametrize('projected',[False,True])
def test_concurrent_preparation_publishes_one_index_with_valid_file_seal(service,monkeypatch,projected):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from pathlib import Path
    from perfsage.workbench import report_index
    store,result=registered(service)
    if projected:
        monkeypatch.setattr('perfsage.workbench.trace_links.report_projection',lambda *args:('https://viewer/',lambda value:value))
        monkeypatch.setattr('perfsage.workbench.artifacts._report_chunks',lambda *args:iter(['<html>published</html>']))
    original=report_index.build;ready=Barrier(2)
    def build(*args,**kwargs):
        candidate=original(*args,**kwargs)
        ready.wait(timeout=10)
        return candidate
    monkeypatch.setattr(report_index,'build',build)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(publish_job,store,'job',result,attempt=1,outcome_status='completed') for _ in range(2)]
        assert sum(future.result(timeout=15) is True for future in futures)==1
    with store.db() as db:
        paths={row['name']:Path(row['path']) for row in db.execute("SELECT name,path FROM artifacts WHERE job_id='job'")}
        receipt=json.loads(db.execute('SELECT identities FROM report_indexes').fetchone()[0])
    assert report_index.seal(paths)==receipt
    assert not list(paths[report_index.NAME].parent.glob('publication-*'))
    assert not list(paths['report.html'].parent.glob('publication-html-*'))


def registered(service):
    app,client,headers,project,_=service
    store=app.state.store
    with store.db() as db:creator=db.execute("SELECT id FROM users WHERE username='analyst'").fetchone()[0]
    root=store.project_dir(project['id'])/'safe';root.mkdir()
    report=root/'report.html';report.write_text('<script>untrusted()</script>',encoding='utf-8')
    analysis=root/'analysis.json';analysis.write_text(encode({'findings':[],'groups':[],'ledgers':{},'limitations':['<img src=x onerror=alert(1)>']}),encoding='utf-8')
    with store.db(write=True) as db:
        db.execute('INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,engine_run_id,attempt,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                   ('job',project['id'],creator,'analysis','r','d',encode({'kind':'trace'}),'running','run',1,time.time(),time.time()))
    result={'status':'completed','run_id':'run','artifacts':{'report.html':str(report),'analysis.json':str(analysis)}}
    return store,result


@pytest.mark.parametrize('platform,baseline,expected',[
    ('harmony',None,'6.0.0.105.html'),
    ('guest','6.0.0.100','6.0.0.105vs6.0.0.100.html'),
    ('aosp','中文/100:正式','6.0.0.105vs中文_100_正式.html'),
])
def test_version_html_name_follows_task_roles_in_listing_and_download(service,platform,baseline,expected):
    from email.message import Message
    from pathlib import Path
    _,client,_,project,_=service
    store,result=registered(service)
    roles={'old':'baseline','new':'target'} if baseline else {'new':'target'}
    request=dict(kind='trace',frame_platform=platform,dataset_ids=list(roles),dataset_roles=roles)
    with store.db(write=True) as db:
        for identity in roles:
            group=(dict(side='baseline',version_name='6.0.0.105',version_id='opaque')
                   if identity=='new' else dict(side='target',version_id=baseline))
            db.execute("""INSERT INTO datasets(id,project_id,creator,status,request,created)
                          SELECT ?,?,creator,'ready',?,0 FROM jobs WHERE id='job'""",
                       (identity,project['id'],encode(dict(version_groups=[group]))))
        db.execute("UPDATE jobs SET request=? WHERE id='job'",(encode(request),))
    assert publish_job(store,'job',result,attempt=1)
    report,=client.get('/api/workbench/v1/jobs/job/artifacts').json()['items']
    assert report['name']==expected
    response=client.get('/api/workbench/v1/artifacts/'+report['id']+'/download')
    assert response.status_code==200
    headers=Message()
    headers['Content-Disposition']=response.headers['content-disposition']
    assert headers.get_filename()==expected
    assert response.content==Path(result['artifacts']['report.html']).read_bytes()


def test_only_confirmed_current_authorized_attempt_publishes(service):
    store,result=registered(service)
    publish_job(store,'job',dict(result,status='running'),attempt=1)
    publish_job(store,'job',result,attempt=0)
    with store.db() as db:assert db.execute('SELECT COUNT(*) FROM artifacts').fetchone()[0]==0
    with store.db(write=True) as db:db.execute('UPDATE jobs SET cancel_requested=1')
    publish_job(store,'job',result,attempt=1)
    with store.db() as db:assert db.execute('SELECT COUNT(*) FROM artifacts').fetchone()[0]==0
    with store.db(write=True) as db:db.execute('UPDATE jobs SET cancel_requested=0')
    publish_job(store,'job',result,attempt=1);publish_job(store,'job',result,attempt=1)
    with store.db() as db:
        assert db.execute('SELECT COUNT(*) FROM artifacts').fetchone()[0]==3
        assert db.execute('SELECT COUNT(*) FROM report_indexes').fetchone()[0]==1


def test_online_startup_agent_uses_published_report_without_local_report_files(service,monkeypatch):
    from pathlib import Path
    from html import escape
    store,result=registered(service)
    inner='<h1>问题</h1><pre class="user-request">PRIVATE_HANDOFF_JSON</pre><h1>回答</h1><h2>实际问题</h2><p>AGENT_RESULT</p>'
    html='<!doctype html><h1>启动分析</h1><iframe sandbox="allow-scripts" srcdoc="'+escape(inner,quote=True)+'"></iframe>'
    Path(result['artifacts']['report.html']).write_text(html,encoding='utf-8')
    Path(result['artifacts']['analysis.json']).write_text(encode(dict(
        schema_version='startup-agent-report/1',startups=[],agent_reports=[dict(
            html_path='G:/removed-agent-workspace/report.html',html_sha256='unused')]
    )),encoding='utf-8')
    with store.db(write=True) as db:
        db.execute('UPDATE jobs SET request=? WHERE id=?',(encode(dict(kind='startup')),'job'))
    publish_job(store,'job',result,attempt=1)
    _,client,_,_,_=service
    items=client.get('/api/workbench/v1/jobs/job/artifacts').json()['items']
    artifact=next(row for row in items if row['media_type']=='text/html')
    response=client.get('/api/workbench/v1/artifacts/'+artifact['id']+'/online')
    assert response.status_code==200
    assert 'PRIVATE_HANDOFF_JSON' not in response.text
    assert 'AGENT_RESULT' in response.text and '实际问题' in response.text
    from perfsage.vnext import result_store
    def unexpected(*args,**kwargs):raise AssertionError('download must not read saved JSON')
    with monkeypatch.context() as download_patch:
        download_patch.setattr(result_store,'read_result',unexpected)
        download=client.get('/api/workbench/v1/artifacts/'+artifact['id']+'/download')
    assert download.status_code==200 and 'PRIVATE_HANDOFF_JSON' not in download.text
    assert 'AGENT_RESULT' in download.text
    assert 'frame-src about:' in response.headers['content-security-policy']
    assert 'allow-same-origin' not in response.headers['content-security-policy']
    Path(result['artifacts']['report.html']).write_text('tampered',encoding='utf-8')
    assert client.get('/api/workbench/v1/artifacts/'+artifact['id']+'/online').status_code==409


def test_online_reuses_sealed_projection_and_caches_refresh_after_viewer_change(service,monkeypatch):
    from perfsage.workbench import artifacts
    store,result=registered(service)
    _,client,_,_,_=service
    calls=[]
    def render(path,source,kind,projection,gap_status,reads,**kwargs):
        url=projection({'trace_url':'https://saved.example/trace'})['trace_url']
        calls.append(url)
        yield '<html><p>'+url
        yield '</p></html>'
    monkeypatch.setattr(artifacts,'_report_chunks',render)
    with store.db(write=True) as db:
        db.execute("INSERT OR REPLACE INTO settings VALUES('trace-open-url-prefix',?)",(encode('https://one/'),))
    publish_job(store,'job',result,attempt=1)
    with store.db() as db:
        artifact=db.execute("SELECT id FROM artifacts WHERE job_id='job' AND name='report.html'").fetchone()[0]
    route='/api/workbench/v1/artifacts/'+artifact+'/online'
    first=client.get(route)
    assert first.status_code==200 and 'https://one/https://saved.example/trace' in first.text
    assert len(calls)==1
    with store.db(write=True) as db:
        db.execute("UPDATE settings SET value=? WHERE key='trace-open-url-prefix'",(encode('https://two/'),))
    refreshed=client.get(route)
    assert 'https://two/https://saved.example/trace' in refreshed.text
    assert client.get(route).content==refreshed.content
    assert int(refreshed.headers['content-length'])==len(refreshed.content)
    assert len(calls)==2


@pytest.mark.parametrize('platform',['harmony','guest','aosp'])
def test_final_online_projection_survives_restart_and_preserves_download(service,monkeypatch,platform):
    from pathlib import Path
    from perfsage.workbench import artifacts
    from perfsage.workbench.artifact_reads import ArtifactReadCache
    store,result=registered(service)
    client=service[1]
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET request=? WHERE id='job'",(encode(dict(kind='trace',frame_platform=platform)),))
    calls=[]
    def render(path,source,kind,projection,gap_status,reads,**kwargs):
        calls.append(source)
        data=projection(dict(trace_url='https://example.org/target',baseline_trace_url='https://example.org/base',
                             trace_path='file:///local.ftrace'))
        yield '<html>'+encode(data)+'</html>'
    monkeypatch.setattr(artifacts,'_report_chunks',render)
    assert publish_job(store,'job',result,attempt=1,outcome_status='completed',progressive=True)
    with store.db() as db:
        artifact=db.execute("SELECT * FROM artifacts WHERE name='report.html'").fetchone()
    url='/api/workbench/v1/artifacts/'+artifact['id']
    assert len(calls)==1
    store.online_report_reads=ArtifactReadCache()
    online=client.get(url+'/online')
    assert online.status_code==200 and len(calls)==1
    assert 'file:' not in online.text and 'untrusted' not in online.text
    assert 'https://example.org/target' in online.text and 'https://example.org/base' in online.text
    assert client.get(url+'/download').content==Path(result['artifacts']['report.html']).read_bytes()
    cache,=Path(artifact['path']).parent.glob('*-query/online-*.html')
    cache.write_text('corrupt',encoding='utf-8')
    assert client.get(url+'/online').content==online.content and len(calls)==2
    cache.unlink()
    assert client.get(url+'/online').content==online.content and len(calls)==3
    store.online_report_reads=ArtifactReadCache()
    assert client.get(url+'/online').content==online.content and len(calls)==3
    with store.db(write=True) as db:
        db.execute("INSERT OR REPLACE INTO settings VALUES('trace-open-url-prefix',?)",(encode('https://viewer/'),))
    refreshed=client.get(url+'/online')
    assert 'https://viewer/https://example.org/target' in refreshed.text
    assert 'https://viewer/https://example.org/base' in refreshed.text and len(calls)==4
    store.online_report_reads=ArtifactReadCache()
    assert client.get(url+'/online').content==refreshed.content and len(calls)==4


@pytest.mark.parametrize('failure',['render','index','cancel'])
def test_projected_publication_failure_keeps_generated_html_and_cleans_scratch(service,monkeypatch,failure):
    from pathlib import Path
    from perfsage.workbench import artifacts,report_index
    store,result=registered(service)
    path=Path(result['artifacts']['report.html']);original=path.read_bytes()
    monkeypatch.setattr('perfsage.workbench.trace_links.report_projection',lambda *args:('https://viewer/',lambda value:value))
    def chunks(*args):
        yield '<html>projected'
        if failure=='render':raise RuntimeError('render failed')
        if failure=='cancel':
            with store.db(write=True) as db:db.execute("UPDATE jobs SET cancel_requested=1 WHERE id='job'")
        yield '</html>'
    monkeypatch.setattr(artifacts,'_report_chunks',chunks)
    if failure=='index':
        def failed(*args,**kwargs):raise RuntimeError('index failed')
        monkeypatch.setattr(report_index,'build',failed)
    if failure=='cancel':publish_job(store,'job',result,attempt=1)
    else:
        with pytest.raises(RuntimeError,match=failure+' failed'):publish_job(store,'job',result,attempt=1)
    assert path.read_bytes()==original
    assert not list(path.parent.glob('publication-html-*'))
    with store.db() as db:assert db.execute("SELECT COUNT(*) FROM artifacts WHERE job_id='job'").fetchone()[0]==0


@pytest.mark.parametrize('kind',['trace','fence-gap','startup'])
def test_download_reuses_publication_with_no_source_or_renderer(service,monkeypatch,kind):
    from pathlib import Path
    from perfsage.workbench import artifacts,report_index
    store,result=registered(service)
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET request=? WHERE id='job'",(encode(dict(kind=kind)),))
        db.execute("INSERT OR REPLACE INTO settings VALUES('trace-open-url-prefix',?)",(encode('https://viewer/'),))
    calls=[]
    def chunks(*args):
        calls.append(kind)
        yield '<!doctype html><p>saved '+kind+'</p>'
    monkeypatch.setattr(artifacts,'_report_chunks',chunks)
    publish_job(store,'job',result,attempt=1)
    publish_job(store,'job',result,attempt=1)
    assert calls==[kind]
    with store.db() as db:
        rows=db.execute("SELECT * FROM artifacts WHERE job_id='job'").fetchall()
        receipt=json.loads(db.execute('SELECT identities FROM report_indexes').fetchone()[0])
    paths=report_index.source_paths(rows)
    assert report_index.seal(paths)==receipt
    path=Path(result['artifacts']['report.html']);expected=path.read_bytes()
    Path(result['artifacts']['analysis.json']).unlink()
    def unexpected(*args,**kwargs):raise AssertionError('download invoked report processing')
    monkeypatch.setattr(artifacts,'_report_chunks',unexpected)
    monkeypatch.setattr('perfsage.workbench.trace_links.report_projection',unexpected)
    row=next(row for row in rows if row['media_type']=='text/html')
    response=service[1].get('/api/workbench/v1/artifacts/'+row['id']+'/download')
    assert response.status_code==200 and response.content==expected
    assert int(response.headers['content-length'])==len(expected)
    assert not list(path.parent.glob('publication-html-*'))


def test_large_generated_html_download_keeps_exact_bytes(service,monkeypatch):
    from pathlib import Path
    from perfsage.workbench import artifacts
    store,result=registered(service)
    payload=b'<!doctype html><script>'+b'x'*(8*1024*1024)+b'</script>'
    Path(result['artifacts']['report.html']).write_bytes(payload)
    def unexpected(*args,**kwargs):raise AssertionError('unchanged HTML must not be rendered')
    monkeypatch.setattr(artifacts,'_report_chunks',unexpected)
    publish_job(store,'job',result,attempt=1)
    Path(result['artifacts']['analysis.json']).unlink()
    with store.db() as db:artifact=db.execute("SELECT id FROM artifacts WHERE name='report.html'").fetchone()[0]
    response=service[1].get('/api/workbench/v1/artifacts/'+artifact+'/download')
    assert response.status_code==200 and response.content==payload
    assert int(response.headers['content-length'])==len(payload)


def test_direct_online_sandbox_and_download_is_attachment(service,monkeypatch):
    from os import utime
    from pathlib import Path
    from perfsage.workbench import artifacts

    from perfsage.vnext import frame_explanation_assets
    from perfsage.vnext.result_store import write_result

    store,result=registered(service)
    source=Path(result['artifacts']['analysis.json'])
    write_result(source,json.loads(source.read_text(encoding='utf-8')))
    frame_explanation_assets.prepare(source)
    stamp=source.stat()
    # A restored source has a different local identity but the same verified digest.
    utime(source, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 2_000_000_000))
    publish_job(store,'job',result,attempt=1)

    digest=artifacts._digest
    def unexpected_hash(path,**kwargs):
        pytest.fail(f'published artifact was hashed on read: {path}')
    monkeypatch.setattr('perfsage.workbench.artifacts._digest',unexpected_hash)

    original_snapshot_hash=frame_explanation_assets._digest
    def snapshot_hash(reader):
        if reader.path==source:unexpected_hash(source)
        return original_snapshot_hash(reader)
    monkeypatch.setattr(frame_explanation_assets,'_digest',snapshot_hash)
    app,client,headers,project,_=service
    items=client.get('/api/workbench/v1/jobs/job/artifacts').json()['items']
    artifact=next(row for row in items if row['name']=='codrax-report.html')
    url='/api/workbench/v1/artifacts/'+artifact['id']
    with store.db(write=True) as db:
        db.execute('INSERT INTO evidence(id,job_id,project_id,scope,label) VALUES(?,?,?,?,?)',
                   ('source-section-test','job',project['id'],encode({'side':'target'}),'Trace'))
    viewer=client.get('/reports/'+artifact['id'])
    assert viewer.status_code==200
    assert f'data-artifact="{artifact["id"]}" data-job="job" data-project="{project["id"]}"' in viewer.text
    script='/web/report.js?v='+viewer.headers['x-workbench-release']
    assert script in viewer.text and client.get(script).headers['content-type'].startswith('text/javascript')
    assert client.get('/web/report.html').status_code==404
    online=client.get(url+'/online?load_id=not-a-script')
    assert online.status_code==200
    assert 'sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox;' in online.headers['content-security-policy']
    assert 'allow-same-origin' not in online.headers['content-security-policy']
    assert 'no-store' in online.headers['cache-control']
    assert 'untrusted()' not in online.text and 'file://' not in online.text
    assert '本任务 Trace 来源' not in online.text
    assert 'data-workbench-evidence' not in online.text
    assert 'attachment' in client.get(url+'/download').headers['content-disposition']
    assert 'codrax-report.html' in client.get(url+'/download').headers['content-disposition']
    assert client.get(url+'/../../service.sqlite').status_code==404
    error=client.get('/api/workbench/v1/artifacts/missing/online',headers={'Sec-Fetch-Dest':'iframe'})
    assert error.status_code==404 and '报告加载失败' in error.text and 'sandbox' in error.headers['content-security-policy']
    assert client.get('/api/workbench/v1/jobs/job/evidence/unregistered').status_code==404
    path=Path(result['artifacts']['report.html'])
    stamp=path.stat()
    utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 2_000_000_000))
    monkeypatch.setattr(artifacts,'_digest',digest)
    assert client.get(url+'/download').status_code==200
    with path.open('r+b') as stream:stream.write(b'X')
    utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 4_000_000_000))
    assert client.get(url+'/download').status_code==409
    client.cookies.clear()
    assert client.get(url+'/download').status_code==409


@pytest.mark.parametrize('platform',['harmony','guest','aosp'])
def test_published_html_links_only(service,platform):
    from pathlib import Path
    store,result=registered(service)
    client=service[1]
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET request=? WHERE id='job'",(encode(dict(kind='trace',frame_platform=platform)),))
    assert publish_job(store,'job',result,attempt=1)
    with store.db() as db:
        ids=dict(db.execute("SELECT name,id FROM artifacts"))
    report=ids['report.html']
    page='/reports/'+report
    base='/api/workbench/v1/artifacts/'
    url=base+report
    client.cookies.clear()
    assert client.get(page).status_code==200
    assert client.get(url+'/online?viewer=compact&load_id=123').status_code==200
    download=client.get(url+'/download')
    assert download.status_code==200 and 'attachment' in download.headers['content-disposition']
    assert download.content==Path(result['artifacts']['report.html']).read_bytes()
    with store.db() as db:
        assert db.execute("SELECT count(*) FROM audit WHERE actor IS NULL AND object_id=? AND action IN ('artifact.online','artifact.download')",(report,)).fetchone()[0]==2
    for path in (base+ids['analysis.json']+'/download',url+'/other','/api/workbench/v1/jobs/job',
                 '/api/workbench/v1/jobs/job/artifacts','/api/workbench/v1/jobs/job/evidence/example'):
        assert client.get(path).status_code==401
    assert client.post(url+'/issues',json={}).status_code==401
    client.cookies.set('perfsage_session','expired')
    assert client.get(url+'/download').status_code==200
    client.cookies.clear()
    for change in ("access='raw'","access='internal'","access='report',state='deleted'"):
        with store.db(write=True) as db:
            db.execute("UPDATE artifacts SET "+change+" WHERE id=?",(report,))
        for path in (page,url+'/online',url+'/download'):
            assert client.get(path).status_code==401


def test_single_branded_report_publishes_and_downloads(service):
    from pathlib import Path
    store,result=registered(service)
    legacy=Path(result['artifacts']['report.html'])
    branded=legacy.with_name('codrax-report.html')
    legacy.rename(branded)
    result['artifacts']['report.html']=str(branded)
    publish_job(store,'job',result,attempt=1,outcome_status='completed')
    _,client,_,_,_=service
    items=client.get('/api/workbench/v1/jobs/job/artifacts').json()['items']
    reports=[row for row in items if row['media_type']=='text/html']
    assert len(reports)==1 and reports[0]['name']=='codrax-report.html'
    assert client.get('/api/workbench/v1/artifacts/'+reports[0]['id']+'/download').status_code==200
    assert not legacy.exists()


def test_saved_scope_requires_matching_registered_observation():
    entry={'path':'one.ftrace'}
    row={'evidence_refs':['one.ftrace'],'source_id':'source','thread_id':42,'start_ns':100,'end_ns':200}
    scope=list(_scopes(row,entry))
    assert scope==[{'source_id':'source','thread_id':42,'start_ns':100,'end_ns':200,'range_status':'registered','interval':'half_open'}]
    assert list(_scopes(row,{'path':'two.ftrace'}))==[]


@pytest.mark.parametrize('kind',['trace','fence-gap','startup'])
def test_analysis_json_is_internal_even_for_direct_download(service,kind):
    store,result=registered(service)
    if kind=='startup':
        from pathlib import Path
        Path(result['artifacts']['analysis.json']).write_text(encode(dict(schema_version='startup-agent-report/1',startups=[])),encoding='utf-8')
    with store.db(write=True) as db:db.execute('UPDATE jobs SET request=? WHERE id=?',(encode({'kind':kind}),'job'))
    publish_job(store,'job',result,attempt=1)
    _,client,_,_,_=service
    assert [row['name'] for row in client.get('/api/workbench/v1/jobs/job/artifacts').json()['items']]==['codrax-report.html']
    with store.db() as db:internal=db.execute("SELECT id FROM artifacts WHERE name='analysis.json'").fetchone()[0]
    assert client.get('/api/workbench/v1/artifacts/'+internal+'/download').status_code==404
    assert client.get('/api/workbench/v1/artifacts/'+internal+'/online').status_code==404
    with store.db() as db:index=db.execute("SELECT id FROM artifacts WHERE name='report-query.sqlite3'").fetchone()[0]
    assert client.get('/api/workbench/v1/artifacts/'+index+'/download').status_code==404


def test_job_progress_is_shared_by_list_and_detail(service):
    store,_=registered(service)
    progress=dict(stage='parse',finished=2,total=5,unit='traces')
    with store.db(write=True) as db:
        db.execute('UPDATE jobs SET projection=? WHERE id=?',(encode(dict(phase='analysis',execution_progress=progress)),'job'))
    _,client,_,_,_=service
    listed=client.get('/api/workbench/v1/jobs').json()['items'][0]
    detail=client.get('/api/workbench/v1/jobs/job').json()
    # The task step position is derived on read, so both views must agree on it.
    from perfsage.workbench.task_steps import step_projection
    steps=step_projection('analysis','trace',progress)
    assert steps==dict(step_index=3,step_total=6,step_label='逐用例/逐帧分析')
    assert listed['progress']['execution_progress']==detail['progress']['execution_progress']==dict(progress,**steps)


def test_internal_report_projection_preserves_path_like_root_labels_and_order(service):
    store,result=registered(service)
    from pathlib import Path
    import json
    roots=[{'name':'/system/example#work 高负载','function_name':'C:/literal/function','duration_ns':100},
           {'name':'second cause','duration_ns':50}]
    payload={'root_causes':roots,'root_cause_names':['/first/name','second'],
             'trace_path':'C:/controlled/private.trace','evidence_refs':['C:/controlled/private.trace']}
    Path(result['artifacts']['analysis.json']).write_text(json.dumps(payload),encoding='utf-8')
    publish_job(store,'job',result,attempt=1)
    from perfsage.workbench.artifacts import _project
    projected=_project(payload)
    assert projected['root_causes']==roots and projected['root_cause_names']==payload['root_cause_names']
    assert projected['trace_path']=='' and projected['evidence_refs']==[]
    assert json.loads(Path(result['artifacts']['analysis.json']).read_text(encoding='utf-8'))==payload




def test_publication_registers_internal_frame_snapshot_without_download(service):
    from pathlib import Path
    from perfsage.vnext.frame_explanation_assets import prepare
    from perfsage.workbench.result_artifact_names import FRAME_EXPLANATIONS
    store,result=registered(service)
    snapshot=prepare(Path(result['artifacts']['analysis.json']))
    result['artifacts'][FRAME_EXPLANATIONS]=str(snapshot)
    publish_job(store,'job',result,attempt=1)
    with store.db() as db:
        row=dict(db.execute('SELECT * FROM artifacts WHERE name=?',(FRAME_EXPLANATIONS,)).fetchone())
        assert row['access']=='internal'
    _,client,_,_,_=service
    items=client.get('/api/workbench/v1/jobs/job/artifacts').json()['items']
    assert not any(item['name']==FRAME_EXPLANATIONS for item in items)
    for operation in ('download','online'):
        assert client.get('/api/workbench/v1/artifacts/'+row['id']+'/'+operation).status_code==404


def test_report_projection_keeps_http_trace_viewers_only():
    from perfsage.workbench.artifacts import _project
    url='https://example.invalid/view/trace?one=1&two=2'
    value=dict(trace_url=url,baseline_trace_url=url,base_trace_url='javascript:alert(1)',
               trace_path='C:/private/file.sys',evidence_refs=[url,'C:/private/file.sys','file:///private','javascript:bad'])
    projected=_project(value)
    assert projected['trace_url']==projected['baseline_trace_url']==url
    assert projected['base_trace_url']==projected['trace_path']==''
    assert projected['evidence_refs']==[url]


def test_online_window_report_retains_excel_viewer_url(service):
    from pathlib import Path
    import re
    store,result=registered(service)
    url='https://example.invalid/view/trace?one=1&two=2'
    window=dict(row=2,local_trace='C:/private/file.sys',trace_url=url,application_name='com.example.demo',
                start_ms=1,end_ms=30,test_case_name='',operation_name='')
    payload=dict(kind='fence-gap',trace_count=1,windows=[dict(window=window,status='analyzed',
        frame_count=2,frame_ids=['17','18'],frame_decision=dict(representative=None),details=[])])
    Path(result['artifacts']['analysis.json']).write_text(json.dumps(payload),encoding='utf-8')
    with store.db(write=True) as db:db.execute('UPDATE jobs SET request=? WHERE id=?',(encode({'kind':'fence-gap'}),'job'))
    publish_job(store,'job',result,attempt=1)
    _,client,_,_,_=service
    item=client.get('/api/workbench/v1/jobs/job/artifacts').json()['items'][0]
    response=client.get('/api/workbench/v1/artifacts/'+item['id']+'/online')
    assert response.status_code==200
    # Frame cards are rendered by the shared JS from REPORT_DATA, not static anchors.
    data=json.loads(re.search(r'const REPORT_DATA = (.*?);</script>',response.text,re.S).group(1))
    assert data['frame']['items'][0]['target']['trace_url']==url
    assert 'C:/private/file.sys' not in response.text
