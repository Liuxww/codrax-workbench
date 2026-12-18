import json
from pathlib import Path
import time

import pytest

from test_workbench_app import service
from perfsage.workbench.inputs import prepare_dataset
from perfsage.workbench.storage import encode
from perfsage.workbench.worker import execution_workspace

API='/api/workbench/v1'
CONTENT=b' demo-10 ( 10) [000] .... 1.000001: print: B|10|doFrame 1\n demo-10 ( 10) [000] .... 1.050001: print: E|10\n'


def task(service,dataset=None,key='delete-test'):
    app,client,headers,project,_=service;store=app.state.store
    base=API+'/projects/'+project['id']
    if dataset is None:
        uploaded=client.post(base+'/uploads',params={'name':'demo.ftrace'},content=CONTENT,headers=headers).json()
        dataset=uploaded['id'];prepare_dataset(store,dataset)
        with store.db(write=True) as db:
            db.execute("UPDATE jobs SET status='completed' WHERE id=?",(uploaded['job']['id'],))
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    job=client.post(base+'/jobs',json=dict(request_key=key,dataset_ids=[dataset],profile_id=profile,kind='trace'),headers=headers).json()
    run='run-'+key
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET status='completed',engine_run_id=? WHERE id=?",(run,job['id']))
        row=dict(db.execute('SELECT * FROM jobs WHERE id=?',(job['id'],)).fetchone())
        asset=Path(db.execute('SELECT storage_path FROM assets WHERE dataset_id=?',(dataset,)).fetchone()[0])
    directory=execution_workspace(store,row)/'e'/run;directory.mkdir(parents=True)
    report=directory/'codrax-report.html';report.write_text('synthetic report')
    (directory/'analysis.json').write_text('{}');(directory/'scratch.db').write_bytes(b'process data')
    with store.db(write=True) as db:
        db.execute('INSERT INTO artifacts(id,job_id,project_id,name,path,media_type,access) VALUES(?,?,?,?,?,?,?)',
                   ('art-'+key,job['id'],project['id'],'report.html',str(report),'text/html','report'))
    return row,dataset,asset,directory


def test_expired_inputs(service,tmp_path):
    app,client,headers,project,_=service
    store=app.state.store
    first,dataset,asset,directory=task(service,key='expired')
    from perfsage.workbench.version_trace_files import cache_directory,unit_name
    from perfsage.workbench.version_trace_retention import remember
    cache=cache_directory(store,project['id'],dataset)
    private=cache/unit_name(first['id'],'batch')
    kept=cache/unit_name('job-retained','batch')
    for unit in (private,kept):
        unit.mkdir(parents=True)
        (unit/'copy.ftrace').write_bytes(CONTENT)
    remember(store,first,dataset,'batch',private)
    external=tmp_path/'original.ftrace'
    external.write_bytes(CONTENT)
    second=dict(first,id='job-retained',engine_run_id='run-retained',
                engine_request_id='engine-retained',request_key='retained')
    with store.db(write=True) as db:
        db.execute('INSERT INTO jobs('+','.join(second)+') VALUES('+','.join('?' for _ in second)+')',
                   list(second.values()))
        db.execute("UPDATE jobs SET status='cancelled',updated=0 WHERE id=?",(first['id'],))
        db.execute("""INSERT INTO assets(id,dataset_id,project_id,name,storage_path,size,side,root_id)
                      VALUES('external',?,?,?,?,?,'target','mounted')""",
                   (dataset,project['id'],external.name,str(external),len(CONTENT)))
    url=API+'/maintenance/cleanup?categories=cancelled_jobs&dry_run=false'
    login=client.post(API+'/login',json={'username':'admin','password':'synthetic-password-1234'},
                      headers={'Origin':'http://testserver'})
    headers=dict(headers,**{'X-CSRF-Token':login.json()['csrf']})
    result=client.post(url,headers=headers).json()
    assert result['categories']['cancelled_jobs']['removed_jobs']==1,result
    assert not directory.exists() and asset.exists()
    assert not private.exists() and (kept/'copy.ftrace').read_bytes()==CONTENT
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET status='cancelled',updated=0 WHERE id=?",(second['id'],))
    result=client.post(url,headers=headers).json()
    assert result['categories']['cancelled_jobs']['removed_jobs']==1,result
    assert not asset.exists() and external.read_bytes()==CONTENT


def test_delete_clears_owned_data_and_run_catalog_but_not_other_runs(service):
    app,client,headers,project,_=service;store=app.state.store
    job,dataset,asset,directory=task(service)
    from perfsage.vnext.catalog import Catalog
    catalog=Catalog(execution_workspace(store,job)/'catalog.sqlite')
    catalog.create(job['engine_run_id'],{},'[]');catalog.create('unrelated',{},'[]')
    logs=store.root/'logs';logs.mkdir();log=logs/(job['id']+'-1.log');log.write_text('log')
    metadata=store.project_dir(project['id'])/'metadata'/('a'*32)
    metadata.mkdir(parents=True);(metadata/'inode.json').write_text('{}')
    revisions=store.project_dir(project['id'])/'summary-reports'/job['id']
    for name in ('r-previous','r-current'):
        snapshot=revisions/name;snapshot.mkdir(parents=True);(snapshot/'report.html').write_text(name)
    other_revision=revisions.parent/'other-task';other_revision.mkdir();(other_revision/'report.html').write_text('keep')
    with store.db(write=True) as db:
        manifest=json.loads(db.execute('SELECT manifest FROM datasets WHERE id=?',(dataset,)).fetchone()[0])
        manifest['prepared_metadata']=dict(directories=[str(metadata)])
        db.execute('UPDATE datasets SET manifest=? WHERE id=?',(encode(manifest),dataset))
    route=API+'/jobs/'+job['id']
    assert client.delete(route).status_code==403
    assert 'delete' in client.get(route).json()['allowed_actions']
    # The old POST action endpoint must never interpret delete as resume.
    assert client.post(route+'/delete',json={},headers=headers).status_code==409
    response=client.delete(route,headers=headers)
    assert response.status_code==200,response.text
    assert response.json()['deleted']
    assert not directory.exists() and not asset.exists() and not log.exists() and not metadata.exists()
    assert not revisions.exists() and (other_revision/'report.html').read_text()=='keep'
    assert client.get(route).status_code==404
    with store.db() as db:
        assert not db.execute('SELECT 1 FROM artifacts WHERE job_id=?',(job['id'],)).fetchone()
        assert not db.execute('SELECT 1 FROM assets WHERE dataset_id=?',(dataset,)).fetchone()
        assert db.execute('SELECT status,manifest FROM datasets WHERE id=?',(dataset,)).fetchone()[0]=='cleaned'
        assert db.execute("SELECT action FROM audit WHERE object_id=? ORDER BY id DESC",(job['id'],)).fetchone()[0]=='job.deleted'
    with catalog.db(write=False) as db:
        assert not db.execute('SELECT 1 FROM run WHERE run_id=?',(job['engine_run_id'],)).fetchone()
        assert db.execute("SELECT 1 FROM run WHERE run_id='unrelated'").fetchone()


def test_other_analysis_reference_preserves_input_until_last_task_deleted(service):
    app,client,headers,_,_=service
    first,dataset,asset,directory=task(service,key='first')
    # Directly add a distinct frozen task: HTTP dedup intentionally reuses results.
    second=dict(first,id='job-second',engine_run_id='run-second',engine_request_id='engine-second',request_key='second')
    with app.state.store.db(write=True) as db:
        columns=list(second)
        db.execute('INSERT INTO jobs('+','.join(columns)+') VALUES('+','.join('?' for _ in columns)+')',
                   [second[key] for key in columns])
    assert client.delete(API+'/jobs/'+first['id'],headers=headers).status_code==200
    assert asset.exists() and not directory.exists()
    assert client.delete(API+'/jobs/'+second['id'],headers=headers).status_code==200
    assert not asset.exists()


def test_external_shared_original_is_never_deleted(service,tmp_path):
    app,client,headers,project,_=service
    job,dataset,uploaded,directory=task(service)
    shared=tmp_path/'shared.ftrace';shared.write_bytes(CONTENT)
    with app.state.store.db(write=True) as db:
        db.execute('UPDATE assets SET storage_path=?,root_id=? WHERE dataset_id=?',(str(shared),'shared-root',dataset))
    assert client.delete(API+'/jobs/'+job['id'],headers=headers).status_code==200
    assert shared.read_bytes()==CONTENT


def test_active_job_and_transfer_cannot_be_deleted(service):
    app,client,headers,_,_=service;job,_,_,_=task(service)
    route=API+'/jobs/'+job['id']
    with app.state.store.db(write=True) as db:db.execute("UPDATE jobs SET status='running' WHERE id=?",(job['id'],))
    assert client.delete(route,headers=headers).json()['error_code']=='task_must_stop_before_delete'
    with app.state.store.db(write=True) as db:
        db.execute("UPDATE jobs SET status='completed' WHERE id=?",(job['id'],))
        db.execute("INSERT INTO result_archives(job_id,state,updated) VALUES(?,'archiving',?)",(job['id'],time.time()))
    assert client.delete(route,headers=headers).status_code==409


def test_failed_cleanup_retains_retry_plan_and_no_resumable_task(service,monkeypatch):
    import perfsage.workbench.job_deletion as deletion
    app,client,headers,_,_=service;job,_,asset,directory=task(service)
    route=API+'/jobs/'+job['id'];original=deletion.shutil.rmtree
    def denied(path):raise PermissionError('synthetic locked file')
    monkeypatch.setattr(deletion.shutil,'rmtree',denied)
    assert client.delete(route,headers=headers).status_code==409
    detail=client.get(route).json()
    assert detail['error_code']=='task_deletion_failed' and detail['allowed_actions']==['delete']
    assert directory.exists() and asset.exists()
    monkeypatch.setattr(deletion.shutil,'rmtree',original)
    assert client.delete(route,headers=headers).status_code==200
    assert not directory.exists() and not asset.exists()


@pytest.mark.parametrize('shards',[False,True])
def test_external_trace_copy_deletion_can_retry_after_run_is_removed(service,tmp_path,monkeypatch,shards):
    from perfsage.runtime_storage import artifact_directories
    import perfsage.workbench.job_deletion as deletion

    app,client,headers,_,_=service
    job,_,_,directory=task(service)
    storage={'shared_traces':str(tmp_path/'trace-disk')}
    if shards:
        storage=dict(shared_traces_roots=[str(tmp_path/'a'),str(tmp_path/'b')],
                     completed_frames_roots=[str(tmp_path/'c'),str(tmp_path/'d')])
    projection=dict(json.loads(job['projection'] or '{}'),runtime_storage=storage)
    with app.state.store.db(write=True) as db:
        db.execute('UPDATE jobs SET projection=? WHERE id=?',(encode(projection),job['id']))
    (directory/'import.json').write_text(encode({'_runtime_storage':storage}))
    targets=list(artifact_directories(directory,'case-inputs'))
    if shards:targets.extend(artifact_directories(directory,'completed-frames'))
    for copies in targets:
        copies.mkdir(parents=True)
        (copies/'retained.ftrace').write_bytes(CONTENT)
    original=deletion.shutil.rmtree
    def locked_copy(path):
        if Path(path)==copies:raise PermissionError('synthetic locked copy')
        return original(path)
    monkeypatch.setattr(deletion.shutil,'rmtree',locked_copy)
    route=API+'/jobs/'+job['id']
    assert client.delete(route,headers=headers).status_code==409
    assert not directory.exists() and copies.exists()
    monkeypatch.setattr(deletion.shutil,'rmtree',original)
    response=client.delete(route,headers=headers)
    assert response.status_code==200,response.text
    assert not any(path.exists() for path in targets)


def test_archive_copy_is_deleted_with_task(service,tmp_path):
    app,client,headers,project,_=service;job,_,_,_=task(service)
    remote=tmp_path.parent/(tmp_path.name+'-large-storage');remote.mkdir()
    app.state.result_archives.root=remote
    key=project['id']+'/'+job['id']+'/archive.zip'
    archive=remote/'codrax-result-archives'/key;archive.parent.mkdir(parents=True);archive.write_bytes(b'archive')
    with app.state.store.db(write=True) as db:
        db.execute("INSERT INTO result_archives(job_id,state,object_key,updated) VALUES(?,'archived',?,?)",(job['id'],key,time.time()))
    assert client.delete(API+'/jobs/'+job['id'],headers=headers).status_code==200
    assert not archive.parent.exists() and remote.exists()


def test_unmanaged_upload_path_is_rejected_without_deleting_external_file(service,tmp_path):
    app,client,headers,_,_=service;job,dataset,_,directory=task(service)
    external=tmp_path.parent/(tmp_path.name+'-external.ftrace');external.write_bytes(CONTENT)
    with app.state.store.db(write=True) as db:
        db.execute('UPDATE assets SET storage_path=? WHERE dataset_id=?',(str(external),dataset))
    response=client.delete(API+'/jobs/'+job['id'],headers=headers)
    assert response.status_code==409 and response.json()['error_code']=='unsafe_deletion_path'
    assert external.read_bytes()==CONTENT and directory.exists()


def test_retry_plan_from_another_workspace_is_rejected(service,tmp_path):
    app,client,headers,_,_=service;job,_,_,directory=task(service)
    outside=tmp_path.parent/(tmp_path.name+'-old');outside.mkdir();file=outside/'data';file.write_text('old data')
    plan=dict(targets=[dict(path=str(file),root=str(outside))],datasets=[],run_id=None)
    with app.state.store.db(write=True) as db:
        db.execute("UPDATE jobs SET error_code='task_deletion_failed',projection=? WHERE id=?",(encode(dict(deletion_plan=plan)),job['id']))
    assert client.delete(API+'/jobs/'+job['id'],headers=headers).status_code==409
    assert file.read_text()=='old data' and directory.exists()


def test_live_engine_lease_prevents_deletion_even_if_service_status_is_terminal(service):
    from perfsage.vnext.window_tasks import _catalog
    app,client,headers,_,_=service;job,_,asset,directory=task(service)
    catalog=_catalog(execution_workspace(app.state.store,job))
    with catalog.db() as db:
        db.execute('INSERT INTO window_task(request_id,run_id,owner,lease_until) VALUES(?,?,?,?)',
                   ('request-test',job['engine_run_id'],'active-worker',time.time()+60))
    response=client.delete(API+'/jobs/'+job['id'],headers=headers)
    assert response.status_code==409 and response.json()['error_code']=='task_must_stop_before_delete'
    assert directory.exists() and asset.exists()


def test_parent_traversal_is_rejected():
    from perfsage.workbench.job_deletion import _safe_target
    from perfsage.workbench.contracts import WorkbenchError
    with pytest.raises(WorkbenchError):_safe_target(Path.cwd()/'safe'/'..'/'outside',Path.cwd()/'safe')
