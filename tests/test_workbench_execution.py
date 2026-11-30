"""Real synthetic engines: prepared service inputs versus direct task facade.

No engine execution is mocked. Lightweight metadata fixtures do not assert
online publication; those checks belong to the artifact/service integration.
"""
import json
import hashlib
from pathlib import Path
import time
import pytest
pytest.importorskip('fastapi',reason='workbench optional dependencies are not installed')
from perfsage.workbench.storage import Store,encode
from perfsage.workbench.inputs import UploadSink,prepare_dataset
from perfsage.workbench import worker
from perfsage.vnext import tasks,configuration


def explicit_configuration():
    config=json.loads(Path(configuration.__file__).with_name('default_config.json').read_text(encoding='utf-8'))
    config.update(workers=1,backend='python',codrax={'enabled':False},llm={'enabled':False})
    config['jank_detection']['mode']='frame_duration'
    config['history_runs']=[]
    return config


@pytest.mark.parametrize('kind',['trace','fence-gap','startup'])
@pytest.mark.parametrize('platform',['aosp','harmony'])
def test_platform_selection_reaches_task_facade(service,monkeypatch,kind,platform):
    request,_=prepared_request(service,kind);request['frame_platform']=platform
    job=create_job(service,'platform-'+kind,request)
    captured=[]
    def submit(*args,**kwargs):
        captured.append(kwargs['configuration']['frame_platform']);return dict(run_id='synthetic')
    monkeypatch.setattr(tasks,'submit_trace_task' if kind=='trace' else 'submit_window_task',submit)
    assert worker.submit_analysis(service,job,request)['run_id']=='synthetic'
    assert captured==[platform]


def test_deployment_model_reaches_native_fence_summary_without_snapshot_secrets(service,monkeypatch):
    from perfsage.vnext import summary_llm
    request,_=prepared_request(service,'fence-gap')
    job=create_job(service,'direct-summary-runtime',request);calls=[]
    model=dict(enabled=True,endpoints=[dict(id='console',url='https://model.invalid/chat/completions',
        model='console-model',api_key='RUNTIME_ONLY_SECRET')])
    async def respond(endpoint,messages,*args):
        calls.append(endpoint)
        return dict(summary='本次窗口总结。',highlights=['关键问题'],issues=[],other_issues='',limitations=''),{}
    monkeypatch.setattr(summary_llm,'_request',respond)
    worker.execute_job(service,job['id'],1,summary_model=model)
    with service.db() as db:saved=dict(db.execute('SELECT * FROM jobs WHERE id=?',(job['id'],)).fetchone())
    assert saved['status']=='completed',saved
    assert len(calls)==1 and calls[0]['model']=='console-model'
    assert 'RUNTIME_ONLY_SECRET' not in saved['request']
    for path in service.root.rglob('import.json'):
        assert 'RUNTIME_ONLY_SECRET' not in path.read_text('utf-8')
    status=tasks.task_status(worker.execution_workspace(service,saved),saved['engine_run_id'])
    summary=result_payload(status,'fence-gap')['overview']['agent_version_summary']
    assert summary['transport']=='direct_llm' and summary['status']=='succeeded'


def synthetic_trace(kind='trace'):
    events=[]
    def marker(tid,pid,name,stamp,tag,payload):
        # Ordinary AOSP frame roots require an application comm; retain the
        # existing worker/system exclusion instead of bypassing it in a test.
        if tid==42:name='com.example.app'
        events.append((stamp,'%s-%d ( %d) [000] .... %.6f: print: %s|%d|%s\n' %
                       (name,tid,pid,stamp,tag,pid,payload)))
    if kind=='startup':
        marker(20,20,'launcher',1.0,'B','publishMotionEvent(inputChannel=launcher, action=1)')
        marker(20,20,'launcher',1.001,'E','')
        marker(30,30,'system_server',1.03,'B','startActivityInner')
        marker(30,30,'system_server',1.04,'E','')
        marker(42,42,'app',1.10,'B','bindApplication')
        marker(42,42,'app',1.11,'B','measure')
        marker(42,42,'app',1.24,'E','')
        marker(42,42,'app',1.25,'E','')
        marker(42,42,'app',1.30,'B','activityResume')
        marker(42,42,'app',1.31,'E','')
        marker(44,42,'RenderThread',1.39,'B','eglSwapBuffers')
        marker(44,42,'RenderThread',1.4,'E','')
        marker(44,42,'RenderThread',1.4,'C','QueuedBuffer - com.example.app/Main#0|1')
        marker(42,42,'app',1.45,'B','contentDone')
        marker(42,42,'app',1.50,'E','')
        begin,end=.99,1.51
    else:
        marker(42,42,'app',1.,'B','Choreographer#doFrame 1')
        marker(42,42,'app',1.001,'B','measure')
        marker(42,42,'app',1.08,'E','')
        marker(42,42,'app',1.09,'E','')
        if kind=='fence-gap':
            marker(555,555,'surfaceflinger',1.091,'B','Waiting for PresentFence')
            marker(555,555,'surfaceflinger',1.18,'E','')
        begin,end=.99,1.20
    events.extend([(begin,'other-20 ( 20) [000] .... %.6f: sched_switch: prev_pid=20 prev_state=R ==> next_pid=42\n'%begin),
                   (end,'com.example.app-42 ( 42) [000] .... %.6f: sched_switch: prev_pid=42 prev_state=S ==> next_pid=20\n'%end)])
    return ''.join(line for _,line in sorted(events)).encode('utf-8')


@pytest.fixture
def service(tmp_path):
    # A short synthetic workspace avoids imposing pytest node-name depth on
    # Windows SQLite lease files; the production default uses the same bound.
    suffix=hashlib.sha256(tmp_path.name.encode()).hexdigest()[:6]
    store=Store(tmp_path.parent/('s'+suffix)).initialize()
    with store.db(write=True) as db:
        db.execute('INSERT INTO users(id,username,password_hash) VALUES(?,?,?)',('u','synthetic','unused'))
        db.execute('INSERT INTO projects(id,name,created) VALUES(?,?,?)',('p','synthetic',time.time()))
        db.execute('INSERT INTO members VALUES(?,?,?,?,?)',('p','u','analyst',0,1))
    return store


def create_job(store,name,request,kind='analysis',dataset=None,status='running',**extra):
    row=dict(id=name,project_id='p',creator='u',kind=kind,request_key=name,request_digest=name,request=encode(request),
             status=status,dataset_id=dataset,engine_request_id='request-'+name if kind=='analysis' else None,
             attempt=1,created=time.time(),updated=time.time())
    row.update(extra)
    with store.db(write=True) as db:
        db.execute('INSERT INTO jobs('+','.join(row)+') VALUES('+','.join('?' for _ in row)+')',tuple(row.values()))
        db.execute('INSERT INTO attempts(id,job_id,number,status,started) VALUES(?,?,?,?,?)',
                   ('attempt-'+name,name,1,'running',time.time()))
        return dict(db.execute('SELECT * FROM jobs WHERE id=?',(name,)).fetchone())


def prepared_request(store,kind):
    upload=UploadSink(store,'p','u',kind+'.ftrace')
    upload.write(synthetic_trace(kind));accepted=upload.finish()
    preparation=create_job(store,'prepare-'+kind,{},kind='prepare',dataset=accepted['id'])
    worker.execute_job(store,preparation['id'],1)
    with store.db() as db:
        assert db.execute('SELECT status FROM jobs WHERE id=?',(preparation['id'],)).fetchone()[0]=='completed'
        dataset=db.execute('SELECT * FROM datasets WHERE id=?',(accepted['id'],)).fetchone()
    manifest=json.loads(dataset['manifest'])
    assert dataset['status']=='ready' and manifest['complete'] and len(manifest['entries'])==1
    request=dict(dataset_ids=[accepted['id']],configuration=explicit_configuration(),kind=kind)
    if kind!='trace':
        request['windows']=[dict(asset_id=accepted['asset_id'],application_name='com.example.app',start_ms=1000,
                                end_ms=1500 if kind=='startup' else 1185)]
    return request,manifest['entries'][0]


def result_payload(status,kind):
    name='analysis.json' if kind=='trace' else 'result.json'
    return json.loads(Path(status['artifacts'][name]).read_text(encoding='utf-8'))


def test_parser_memory_failure_is_projected_without_blank_error_or_success(service,monkeypatch,caplog):
    from perfsage import native_unit
    request,_=prepared_request(service,'trace')
    def fail_allocation(*args,**kwargs):raise MemoryError()
    for entry in ('execute','execute_checkpoint','execute_owned'):
        monkeypatch.setattr(native_unit,entry,fail_allocation)
    job=create_job(service,'memory-failure',request)
    worker.execute_job(service,job['id'],1)
    with service.db() as db:
        saved=dict(db.execute('SELECT * FROM jobs WHERE id=?',(job['id'],)).fetchone())
        assert not db.execute('SELECT 1 FROM artifacts WHERE job_id=?',(job['id'],)).fetchone()
    assert saved['status']=='failed'
    assert saved['error_code']=='analysis_memory_exhausted'
    assert 'stage=native_unit status=failed' in caplog.text
    assert 'error_type=MemoryError' in caplog.text and 'source_ids=' in caplog.text
    projection=json.loads(saved['projection'])
    # No outcome was returned: neither successful nor failed source counts
    # can be invented, including when earlier units may have completed.
    assert projection['analysis_coverage']['statistics_unavailable'] is True
    assert 'analyzed' not in projection['analysis_coverage']
    assert 'failed' not in projection['analysis_coverage']
    assert str(service.root) not in json.dumps(projection['analysis_coverage'])


def test_failure_projection_rejects_unregistered_artifact_and_preserves_partial(tmp_path):
    workspace=tmp_path/'engine'
    outside=tmp_path/'analysis.json'
    outside.write_text('{"stage_metrics":[{"error_type":"MemoryError"}]}',encoding='utf-8')
    result=dict(status='partial',run_id='synthetic',artifacts={'analysis.json':str(outside)})
    assert worker.analysis_failure_summary(workspace,result)=={'analysis_error_code':'analysis_failed'}
    assert result['status']=='partial'


def semantic_projection(value,identities=None):
    """Drop execution identities, access links and timings, retain root/stat data."""
    if identities is None:identities={}
    excluded={'run_id','run_dir','output_dir','workspace','created','updated','created_at','updated_at',
              'generated_at','generation_time','elapsed_seconds','elapsed_ms','duration_seconds',
              '_workspace','_codrax_index','_codrax_index_start','trace_url','report_path','analysis_path','output_path','artifact_base_url','artifact','trace_cache'}
    if isinstance(value,list):return [semantic_projection(item,identities) for item in value]
    if isinstance(value,dict):
        result={}
        for key,item in value.items():
            if key in excluded:continue
            if key in ('problem_id','problem_revision_id','analysis_fingerprint','unit_identity',
                       'analysis_unit_identity','history_dataset_id','history_evidence_snapshot') and isinstance(item,str) and item:
                # Independent catalogs allocate persistent identities separately;
                # preserve identity relationships through deterministic renaming.
                family={'analysis_unit_identity':'unit_identity','history_evidence_snapshot':'analysis_fingerprint'}.get(key,key)
                mapping=identities.setdefault(family,{})
                result[key]=mapping.setdefault(item,family+'-'+str(len(mapping)))
            else:result[key]=semantic_projection(item,identities)
        return result
    return value


@pytest.mark.parametrize('kind',['trace','fence-gap','startup'])
def test_prepared_service_runs_real_engine_like_direct_facade(service,tmp_path,kind,monkeypatch):
    request,entry=prepared_request(service,kind)
    job=create_job(service,'analysis-'+kind,request)
    accepted=worker.submit_analysis(service,job,request)
    # A previously acknowledged submission is recovered, then really executed
    # and published by the service worker rather than submitted a second time.
    worker.execute_job(service,job['id'],1)
    completed=tasks.task_status(worker.execution_workspace(service,job),accepted['run_id'])
    # Explicit startup windows complete at the supplied end, independently of
    # whether a physical presentation endpoint was observed.
    expected_status='completed'
    assert completed['status']==expected_status,completed
    with service.db() as db:
        assert db.execute('SELECT status FROM jobs WHERE id=?',(job['id'],)).fetchone()[0]==expected_status
        assert db.execute('SELECT COUNT(*) FROM artifacts WHERE job_id=?',(job['id'],)).fetchone()[0]>=2
        report=dict(db.execute("SELECT * FROM artifacts WHERE job_id=? AND name='report.html'",(job['id'],)).fetchone())
    from perfsage.workbench.artifacts import artifact_response
    from fastapi.testclient import TestClient
    response=TestClient(artifact_response(service,report,'online')).get('/')
    assert response.status_code==200 and b'<html' in response.content.lower()
    assert 'sandbox allow-scripts' in response.headers['content-security-policy']
    assert 'allow-same-origin' not in response.headers['content-security-policy']
    assert response.headers['cache-control']=='private, no-store'
    assert b'file://' not in response.content
    workspace=worker.execution_workspace(service,job)
    # Equal-length roots keep path-dependent native audit reservations equal;
    # never remove or renormalize the budget counters for this comparison.
    direct_workspace=workspace.with_name('d'+workspace.name[1:])
    assert direct_workspace!=workspace and len(str(direct_workspace).encode())==len(str(workspace).encode())
    from perfsage.analysis_execution_policy import deterministic_configuration
    from perfsage.analysis_intensity import apply_intensity
    direct_config=apply_intensity(deterministic_configuration(request['configuration']),'medium')
    if kind=='trace':
        direct=tasks.submit_trace_task(direct_workspace,'direct',[entry['path']],configuration=direct_config)
    else:
        rows=[dict(row,trace=entry['path'],side='target') for row in request['windows']]
        for row in rows:row.pop('asset_id')
        direct=tasks.submit_window_task(direct_workspace,'direct',rows,kind=kind,configuration=direct_config)
    direct=tasks.execute_task(direct_workspace,direct['run_id'])
    assert direct['status']==expected_status
    actual=result_payload(completed,kind);expected=result_payload(direct,kind)
    if kind=='trace':
        assert actual['metrics'] and actual['findings']
        assert any(finding.get('causal_function')=='measure' for finding in actual['findings']),actual['findings']
    elif kind=='startup':
        # Excel observation begins at the supplied boundary, including work
        # before bindApplication; submission is not a presentation witness.
        assert actual['startups'] and actual['startups'][0]['durations_ms']['complete']==500
        assert actual['startups'][0]['start_us']==1000000
        assert actual['startups'][0]['complete_us']==1500000
        assert actual['startups'][0]['complete_basis']=='external_Excel_interval_end'
        assert actual['startups'][0]['first_frame_endpoint']['presentation_claim'] is False
    else:
        assert actual['windows'] and actual['windows'][0]['conclusion']
        assert actual['windows'][0]['frame_count']>0
        assert 'source_identity_missing_or_ambiguous' not in actual['windows'][0]['resolution_statuses']
    from native_asset_contract import verified_asset_view
    artifact_name='analysis.json' if kind=='trace' else 'result.json'
    actual_view=semantic_projection(verified_asset_view(actual,Path(completed['artifacts'][artifact_name]).parent))
    expected_view=semantic_projection(verified_asset_view(expected,Path(direct['artifacts'][artifact_name]).parent))
    assert json.dumps(actual_view,sort_keys=True,allow_nan=False)==json.dumps(expected_view,sort_keys=True,allow_nan=False)
    # Another logged-in account, with no membership, downloads the completed
    # result and raw observation without invoking analysis or creating a job.
    from fastapi.testclient import TestClient
    from perfsage.workbench.app import create_app
    app=create_app(service.root,hosts=('testserver',),origins=('http://testserver',))
    with service.db() as db:actor=dict(db.execute("SELECT id,username,enabled,admin,must_change,revision FROM users WHERE id='u'").fetchone())
    account=app.state.auth.create_user('reader','synthetic-reader-secret',actor=actor)
    client=TestClient(app)
    assert client.post('/api/workbench/v1/login',json={'username':'reader','password':'synthetic-reader-secret'},headers={'Origin':'http://testserver'}).status_code==200
    with service.db() as db:
        before=db.execute('SELECT count(*) FROM jobs').fetchone()[0]
        assert db.execute('SELECT count(*) FROM members WHERE user_id=?',(account['id'],)).fetchone()[0]==0
    monkeypatch.setattr(tasks,'execute_task',lambda *a,**kw:pytest.fail('download must not execute analysis'))
    items=client.get('/api/workbench/v1/jobs/'+job['id']+'/artifacts').json()['items']
    assert [item['name'] for item in items]==(['codrax-report.html','result.json'] if kind=='fence-gap' else ['codrax-report.html'])
    for item in items:
        response=client.get('/api/workbench/v1/artifacts/'+item['id']+'/download')
        assert response.status_code==200 and 'attachment' in response.headers['content-disposition']
    response=client.get('/api/workbench/v1/projects/p/assets/'+entry['asset_id']+'/download')
    assert response.status_code==200 and response.content==synthetic_trace(kind)
    with service.db() as db:assert db.execute('SELECT count(*) FROM jobs').fetchone()[0]==before


@pytest.mark.parametrize('kind',['trace','fence-gap','startup'])
def test_cancel_before_execute_and_explicit_resume_reuses_real_run(service,kind):
    request,_=prepared_request(service,kind)
    job=create_job(service,'cancel-'+kind,request)
    accepted=worker.submit_analysis(service,job,request);workspace=worker.execution_workspace(service,job)
    assert tasks.cancel_task(workspace,accepted['run_id'])['cancel_requested']
    assert tasks.execute_task(workspace,accepted['run_id'])['status']=='cancelled'
    result=tasks.execute_task(workspace,accepted['run_id'],resume=True)
    assert result['status']=='completed' and result['run_id']==accepted['run_id']
    if kind=='startup':
        startup=result_payload(result,kind)['startups'][0]
        assert startup['complete_basis']=='external_Excel_interval_end'
        assert startup['first_frame_endpoint']['presentation_claim'] is False
    assert tasks.lookup_task(workspace,job['engine_request_id'])['run_id']==accepted['run_id']
    assert result_payload(result,kind)


def test_history_is_explicit_and_translates_public_task_to_catalog_run(service):
    request,_=prepared_request(service,'trace')
    first=create_job(service,'history-first',request)
    accepted=worker.submit_analysis(service,first,request)
    result=tasks.execute_task(worker.execution_workspace(service,first),accepted['run_id'])
    assert result['status']=='completed'
    with service.db(write=True) as db:
        db.execute('UPDATE jobs SET status=?,engine_run_id=? WHERE id=?',('completed',accepted['run_id'],first['id']))
    second_request=dict(request,history_ids=[first['id']])
    second=create_job(service,'history-second',second_request)
    submitted=worker.submit_analysis(service,second,second_request)
    completed=tasks.execute_task(worker.execution_workspace(service,second),submitted['run_id'])
    analysis=result_payload(completed,'trace')
    assert analysis['history_reviews']['selected_runs']==[accepted['run_id']]
    assert analysis['history_reviews']['queries']==1
    assert not result_payload(result,'trace').get('history_reviews',{}).get('selected_runs',[])


@pytest.mark.parametrize('bad_request',[[],{},dict(dataset_ids='x',configuration={}),
                                          dict(dataset_ids=['x'],configuration={'workers':True}),
                                          dict(dataset_ids=['x'],configuration={},windows={})])
def test_invalid_frozen_request_fails_without_engine_submission(service,monkeypatch,bad_request):
    job=create_job(service,'bad',bad_request)
    monkeypatch.setattr(tasks,'lookup_task',lambda *args:pytest.fail('invalid request queried engine'))
    worker.execute_job(service,job['id'],1)
    with service.db() as db:
        result=db.execute('SELECT status,error_code FROM jobs WHERE id=?',(job['id'],)).fetchone()
    assert tuple(result)==('failed','invalid_frozen_request')


def test_preparation_retains_partial_input_errors(service,tmp_path):
    root=tmp_path/'import';root.mkdir()
    # Registered shared directory discovery accepts hitrace/*.sys; explicit
    # uploads remain a separate intake contract and may accept .ftrace.
    from test_sys_trace import write_sys
    (root/'case_1/hitrace').mkdir(parents=True)
    write_sys(root/'case_1/hitrace/good.sys')
    (root/'ignored.ftrace').write_bytes(synthetic_trace())
    (root/'unrelated.bin').write_bytes(b'not a trace; ignored by directory discovery')
    with service.db(write=True) as db:
        db.execute('INSERT INTO import_roots(id,project_id,path,label) VALUES(?,?,?,?)',('root','p',str(root),'synthetic'))
        db.execute('INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES(?,?,?,?,?,?)',
                   ('dataset','p','u','accepted',encode({'sources':[{'root_id':'root','relative_path':'.'},{'root_id':'unknown-root','relative_path':'.'}]}),time.time()))
    preparation=create_job(service,'partial',{},kind='prepare',dataset='dataset')
    worker.execute_job(service,preparation['id'],1)
    with service.db() as db:
        job=db.execute('SELECT status,projection FROM jobs WHERE id=?',(preparation['id'],)).fetchone()
        dataset=db.execute("SELECT status,error_code,manifest FROM datasets WHERE id='dataset'").fetchone()
    assert job['status']=='partial' and dataset['status']=='ready' and dataset['error_code']=='partial_inputs'
    manifest=json.loads(dataset['manifest'])
    assert len(manifest['entries'])==1 and manifest['errors']
    assert Path(manifest['entries'][0]['path']).name=='good.sys'
    assert json.loads(job['projection'])['input_error_count']==len(manifest['errors'])
    request=dict(dataset_ids=['dataset'],configuration=explicit_configuration(),kind='trace')
    analysis=create_job(service,'partial-analysis',request)
    worker.execute_job(service,analysis['id'],1)
    with service.db() as db:
        analyzed=db.execute('SELECT status,projection,engine_run_id FROM jobs WHERE id=?',(analysis['id'],)).fetchone()
        assert db.execute('SELECT COUNT(*) FROM artifacts WHERE job_id=?',(analysis['id'],)).fetchone()[0]>=2
    assert analyzed['status']=='partial' and json.loads(analyzed['projection'])['input_error_count']>0
    engine=tasks.task_status(worker.execution_workspace(service,analysis),analyzed['engine_run_id'])
    assert engine['status']=='completed' # accepted subset complete, rejected inputs remain visible
