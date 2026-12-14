"""Submission cost depends on the selected manifest and unique auxiliary files."""
import json
from pathlib import Path
from time import perf_counter

import pytest

from perfsage.source_identity import immutable_identity, fingerprint
from perfsage.workbench.storage import Store, encode
from perfsage.workbench.analysis_reuse import submission_identity, remember_job
from perfsage.vnext import window_tasks
from test_workbench_app import service


@pytest.fixture
def prepared(tmp_path):
    trace=tmp_path/'capture.ftrace';trace.write_text('synthetic trace')
    source=immutable_identity(trace,['root',1,'target'],fingerprint(trace.stat()))
    entry=dict(asset_id='asset',path=str(trace),sha256=source['key'],size=trace.stat().st_size,
        fingerprint=source['fingerprint'],file_identity=source,side='target',kind='trace',
        root_id='root',format='unverified_trace')
    store=Store(tmp_path/'service').initialize()
    with store.db(write=True) as db:
        db.execute("INSERT INTO projects(id,name,created) VALUES('p','p',0)")
        db.execute("INSERT INTO import_roots(id,project_id,path,label) VALUES('root','p',?,'sample')",(str(tmp_path),))
        db.execute("INSERT INTO users(id,username,password_hash) VALUES('u','u','unused')")
        db.execute("INSERT INTO profiles(id,project_id,name,config) VALUES('profile','p','profile','{}')")
        db.execute('INSERT INTO datasets(id,project_id,creator,status,request,manifest,created) VALUES(?,?,?,?,?,?,?)',
            ('data','p','u','ready',encode(dict(sources=[dict(root_id='root',relative_path='capture.ftrace')])),
             encode(dict(complete=True,entries=[entry])),0))
    return store,trace,entry,dict(profile_id='profile',dataset_ids=['data'],kind='trace')


def test_shared_submit_miss_uses_manifest_without_mount_or_history_io(prepared,monkeypatch):
    store,trace,entry,value=prepared
    # Legacy completed jobs must not cause catalog probing or a project scan.
    from perfsage.analysis_execution_policy import deterministic_configuration
    previous=dict(value,configuration=deterministic_configuration({}))
    with store.db(write=True) as db:
        db.execute('INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,created,updated) '
            'VALUES(?,?,?,?,?,?,?,?,?,?)',('old','p','u','analysis','old','old',encode(previous),'completed',0,0))
    original=Path.stat
    def no_input_stat(path,*args,**kwargs):
        if path==trace or path.name=='catalog.sqlite':pytest.fail('submission accessed mount or historical catalog')
        return original(path,*args,**kwargs)
    monkeypatch.setattr(Path,'stat',no_input_stat)
    _,key,historical=submission_identity(store,'p',value,'engine')
    assert key and historical is None


def test_shared_index_hit_still_checks_changed_input(prepared):
    store,trace,entry,value=prepared
    _,key,_=submission_identity(store,'p',value,'engine')
    with store.db(write=True) as db:
        db.execute('INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,created,updated) '
            'VALUES(?,?,?,?,?,?,?,?,?,?)',('active','p','u','analysis','first','first','{}','queued',0,0))
        remember_job(db,key,dict(id='active'))
    assert submission_identity(store,'p',value,'engine')[1]==key
    trace.write_text('changed input')
    assert submission_identity(store,'p',value,'engine')[1] is None


@pytest.mark.parametrize('platform',['guest','harmony'])
def test_platform_policy_separates_legacy_result_identity(prepared,monkeypatch,platform):
    from perfsage.workbench import analysis_reuse
    store,trace,entry,value=prepared
    request=dict(value,frame_platform=platform,configuration={})
    digest=analysis_reuse.request_digest;semantics=[]
    def capture(value):
        semantics.append(value.copy());return digest(value)
    monkeypatch.setattr(analysis_reuse,'request_digest',capture)
    with store.db() as db:
        current=analysis_reuse.analysis_identity(db,'p',request,'engine',verify_files=False)
    legacy=semantics[-1]
    assert legacy.pop('case_platform_policy')=={'guest':'case-platform-dh/2','harmony':'case-platform-dh/1'}[platform]
    if platform=='guest':
        assert current!='analysis-reuse:p:'+digest(dict(legacy,case_platform_policy='case-platform-dh/1'))
    assert current!='analysis-reuse:p:'+digest(legacy)


def test_post_accepts_shared_job_without_submission_identity(service,monkeypatch):
    app,client,headers,project,_=service
    store=app.state.store
    with store.db(write=True) as db:
        actor=db.execute("SELECT id FROM users WHERE username='analyst'").fetchone()[0]
        db.execute("INSERT INTO import_roots(id,project_id,path,label) VALUES('root',?,?,'sample')",
                   (project['id'],str(store.root/'offline')))
        db.execute('INSERT INTO datasets(id,project_id,creator,status,request,manifest,created) VALUES(?,?,?,?,?,?,?)',
            ('shared',project['id'],actor,'ready',encode(dict(sources=[dict(root_id='root',relative_path='capture')])),
             encode(dict(complete=True,entries=[])),0))
    def blocked(*args,**kwargs):pytest.fail('POST waited for submission identity')
    monkeypatch.setattr('perfsage.workbench.analysis_reuse.submission_identity',blocked)
    monkeypatch.setattr('perfsage.workbench.analysis_reuse.analysis_identity',blocked)
    profile=client.get('/api/workbench/v1/profiles').json()['items'][0]['id']
    value=dict(request_key='shared-submit',dataset_ids=['shared'],profile_id=profile,kind='trace')
    url='/api/workbench/v1/projects/'+project['id']+'/jobs'
    first=client.post(url,json=value,headers=headers)
    assert first.status_code==202,first.text
    assert first.json()['status']=='queued'
    assert client.post(url,json=value,headers=headers).json()['id']==first.json()['id']
    with store.db() as db:
        request=json.loads(db.execute('SELECT request FROM jobs WHERE id=?',(first.json()['id'],)).fetchone()[0])
    assert request['submission_identity']=='background-shared/1'
    # Requests accepted before this server marker existed remain idempotent.
    from perfsage.workbench.contracts import request_digest
    request.pop('submission_identity')
    with store.db(write=True) as db:
        db.execute('UPDATE jobs SET request=?,request_digest=? WHERE id=?',
            (encode(request),request_digest(request),first.json()['id']))
    assert client.post(url,json=value,headers=headers).json()['id']==first.json()['id']


def test_background_identity_cache_uses_manifest_fingerprint_without_stat(prepared,monkeypatch):
    from perfsage.workbench import analysis_reuse
    store,trace,entry,value=prepared
    job=dict(id='background',project_id='p')
    request=dict(value,configuration={})
    original=analysis_reuse.analysis_identity;calls=[]
    def identity(*args,**kwargs):
        calls.append(1);return original(*args,**kwargs)
    monkeypatch.setattr(analysis_reuse,'analysis_identity',identity)
    stat=Path.stat
    def no_mount_stat(path,*args,**kwargs):
        if path==trace:pytest.fail('background reuse stat-ed immutable shared input')
        return stat(path,*args,**kwargs)
    monkeypatch.setattr(Path,'stat',no_mount_stat)
    for _ in range(2):
        assert analysis_reuse.background_shared_identity(store,job,request,'engine') is None
    assert len(calls)==1
    with store.db(write=True) as db:
        entry=dict(entry,sha256='changed-prepared-identity')
        db.execute('UPDATE datasets SET revision=revision+1,manifest=? WHERE id=?',
            (encode(dict(complete=True,entries=[entry])),'data'))
    analysis_reuse.background_shared_identity(store,job,request,'engine')
    assert len(calls)==2


def test_worker_reuses_completed_mapping_and_recovers_it(prepared,monkeypatch):
    from perfsage.workbench import worker
    store,trace,entry,value=prepared
    request=dict(value,configuration={},submission_identity='background-shared/1')
    with store.db(write=True) as db:
        db.execute('INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,attempt,engine_request_id,created,updated) '
            'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',('current','p','u','analysis','current','current',encode(request),'running',1,'new-request',0,0))
    prior=dict(id='prior',engine_request_id='old-request',engine_run_id='old-run')
    monkeypatch.setattr('perfsage.workbench.analysis_reuse.background_shared_identity',lambda *args:prior)
    monkeypatch.setattr(window_tasks,'_engine_revision',lambda:'engine')
    result=dict(run_id='old-run',status='completed',artifacts={})
    monkeypatch.setattr(worker.tasks,'lookup_task',lambda workspace,key:result if key=='old-request' else None)
    executed=[]
    def execute(workspace,run_id,**kwargs):
        with store.db() as db:running=dict(db.execute("SELECT * FROM jobs WHERE id='current'").fetchone())
        assert worker.reconcile_mapping(store,running)==result
        executed.append(run_id)
        return result
    monkeypatch.setattr(worker.tasks,'execute_task',execute)
    monkeypatch.setattr(worker.tasks,'task_status',lambda *args:result)
    monkeypatch.setattr(worker,'submit_analysis',lambda *args,**kwargs:pytest.fail('resubmitted completed inputs'))
    published=[]
    monkeypatch.setattr('perfsage.workbench.artifacts.publish_job',lambda *args,**kwargs:published.append(args[1]) or True)
    worker.execute_job(store,'current',1)
    with store.db() as db:job=dict(db.execute("SELECT * FROM jobs WHERE id='current'").fetchone())
    assert job['status']=='completed' and job['engine_run_id']=='old-run'
    assert executed==['old-run'] and published==['current']
    # Terminal attempts retain the alias but cannot be rebound during recovery.
    assert json.loads(job['projection'])['reused_engine_request_id']=='old-request'
    assert worker.reconcile_mapping(store,job) is None


@pytest.mark.parametrize('kind',['trace','startup','acquisition'])
def test_submission_snapshots_unique_auxiliaries_once(prepared,tmp_path,monkeypatch,kind):
    _,trace,entry,_=prepared
    operation=tmp_path/'steps.json';operation.write_text('[]')
    inode=tmp_path/'inode.json';inode.write_text('{}')
    calls=[];original=window_tasks.digest
    def digest(path):
        calls.append(str(Path(path).resolve()));return original(path)
    monkeypatch.setattr(window_tasks,'digest',digest)
    monkeypatch.setattr(window_tasks,'_engine_revision',lambda:'engine')
    monkeypatch.setattr(window_tasks,'_submit',lambda workspace,key,request,storage=None,*,run_id=None:request)
    def no_scan(*args,**kwargs):pytest.fail('prepared input triggered directory discovery')
    monkeypatch.setattr('perfsage.vnext.importer._directory_candidates',no_scan)
    context=dict(file_identity=entry['file_identity'],operation_files=[str(operation)],
        io_map_files=[str(inode)],io_map_file=str(inode))
    contexts={str(trace):context}
    # Thousands of captures can share the same execution's auxiliary paths.
    contexts.update({str(tmp_path/('unused-%d.ftrace'%i)):context for i in range(3999)})
    submit=window_tasks.submit_startup_task if kind=='startup' else window_tasks.submit_trace_task
    extra={}
    if kind=='acquisition':
        extra['acquisition_metadata']=dict(source_contexts={str(trace):context},prepared_local_tools={})
    started=perf_counter()
    request=submit(tmp_path/'engine','request',[str(trace)],configuration=dict(source_contexts=contexts),**extra)
    elapsed=perf_counter()-started
    assert calls==[str(operation),str(inode)]
    assert request['sources'][str(trace)]==entry['sha256']
    assert request['sources'][str(inode)]==original(inode)
    (tmp_path/'submission-cost.json').write_text(json.dumps(dict(contexts=4000,auxiliary_reads=len(calls),seconds=elapsed)))


def test_registered_file_replaced_by_directory_is_rejected_without_scanning(prepared,tmp_path,monkeypatch):
    _,trace,entry,_=prepared
    trace.unlink();trace.mkdir();(trace/'unexpected.ftrace').write_text('unselected')
    def no_scan(*args,**kwargs):pytest.fail('registered input expanded into directory')
    monkeypatch.setattr('perfsage.vnext.importer._directory_candidates',no_scan)
    with pytest.raises(ValueError,match='no longer a file'):
        window_tasks.submit_trace_task(tmp_path/'engine','request',[str(trace)],
            configuration=dict(source_contexts={str(trace):dict(file_identity=entry['file_identity'])}))
