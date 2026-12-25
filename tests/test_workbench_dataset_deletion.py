import json
from pathlib import Path
import pytest
from test_workbench_app import service
from test_workbench_job_deletion import task,CONTENT
from perfsage.workbench.dataset_deletion import delete_dataset,require_available
from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.storage import encode

API='/api/workbench/v1'

def test_cleanup_exemptions_are_independent_and_reversible(service):
    from perfsage.workbench.maintenance import run_cleanup
    app,client,headers,project,_=service
    store=app.state.store
    job,dataset,asset,directory=task(service)
    with store.db(write=True) as db:
        db.execute("UPDATE datasets SET created=0 WHERE id=?",(dataset,))
        db.execute("UPDATE jobs SET status='cancelled',updated=0 WHERE id=?",(job['id'],))
    data_url=API+'/datasets/'+dataset+'/cleanup-exemption'
    job_url=API+'/jobs/'+job['id']+'/cleanup-exemption'
    for url in (data_url,job_url):
        assert client.put(url+'?enabled=true').status_code==403
        assert client.put(url+'?enabled=true',headers=headers).json()=={'cleanup_exempt':True}
    assert client.get(API+'/datasets').json()['items'][0]['cleanup_exempt']
    assert client.get(API+'/jobs/'+job['id']).json()['cleanup_exempt']
    assert next(x for x in client.get(API+'/jobs').json()['items'] if x['id']==job['id'])['cleanup_exempt']
    categories=['cancelled_jobs','prepared_datasets']
    for preview in (True,False):
        result=run_cleanup(store,categories=categories,dry_run=preview)
        assert not result['errors'] and result['candidate_files']==0
        for name in categories:assert result['categories'][name]['skipped']['cleanup_exempt']==1
    assert asset.exists() and (directory/'codrax-report.html').exists()
    assert client.put(job_url+'?enabled=false',headers=headers).json()=={'cleanup_exempt':False}
    result=run_cleanup(store,categories=categories,dry_run=False)
    assert result['categories']['cancelled_jobs']['removed_jobs']==1 and asset.exists()
    assert client.put(data_url+'?enabled=false',headers=headers).json()=={'cleanup_exempt':False}
    result=run_cleanup(store,categories=categories,dry_run=False)
    assert result['categories']['prepared_datasets']['removed_datasets']==1 and not asset.exists()

def test_cleanup_exemption_owner_or_admin_only(service):
    app,client,headers,project,outsider=service
    job,dataset,asset,directory=task(service)
    with app.state.store.db(write=True) as db:
        db.execute('UPDATE datasets SET creator=? WHERE id=?',(outsider['id'],dataset))
        db.execute('UPDATE jobs SET creator=? WHERE id=?',(outsider['id'],job['id']))
    urls=[API+'/'+kind+'/'+key+'/cleanup-exemption?enabled=true' for kind,key in [('datasets',dataset),('jobs',job['id'])]]
    for url in urls:assert client.put(url,headers=headers).status_code==403
    login=client.post(API+'/login',json={'username':'admin','password':'synthetic-password-1234'},headers={'Origin':'http://testserver'}).json()
    for url in urls:assert client.put(url,headers={**headers,'X-CSRF-Token':login['csrf']}).status_code==200

def test_nightly_prepared_cleanup_preserves_busy_inputs_and_reports(service,monkeypatch):
    from perfsage.workbench import maintenance,version_trace_retention
    app,client,headers,project,_=service
    store=app.state.store
    job,dataset,asset,directory=task(service)
    with store.db(write=True) as db:
        db.execute("UPDATE datasets SET created=1 WHERE id=?",(dataset,))
        db.execute("UPDATE jobs SET status='queued' WHERE id=?",(job['id'],))
    category='prepared_datasets'
    result=maintenance.run_cleanup(store,categories=[category],dry_run=False)
    assert result['categories'][category]['skipped']['dataset_in_use']==1 and asset.exists()
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET status='completed' WHERE id=?",(job['id'],))
    preview=maintenance.run_cleanup(store,categories=[category])['categories'][category]
    assert preview['candidate_datasets']==1 and preview['candidate_bytes']>=asset.stat().st_size
    assert asset.exists()
    monkeypatch.setattr(version_trace_retention,'midnight_date',lambda:'2030-01-01')
    version_trace_retention.nightly_cleanup(store,'2030-01-01')
    assert not asset.exists() and (directory/'codrax-report.html').exists()
    with store.db() as db:
        assert db.execute('SELECT status FROM datasets WHERE id=?',(dataset,)).fetchone()[0]=='deleted'
        assert db.execute('SELECT status FROM jobs WHERE id=?',(job['id'],)).fetchone()[0]=='completed'

def test_upload_delete_preserves_history_and_reports(service):
    app,client,headers,project,_=service
    job,dataset,asset,directory=task(service)
    route=API+'/datasets/'+dataset
    assert client.delete(route).status_code==403
    response=client.delete(route,headers=headers)
    assert response.status_code==200,response.text
    assert not asset.exists() and (directory/'codrax-report.html').exists()
    assert client.get(API+'/jobs/'+job['id']).status_code==200
    assert 'rerun' not in client.get(API+'/jobs/'+job['id']).json()['allowed_actions']
    assert client.post(API+'/jobs/'+job['id']+'/rerun',json={'request_key':'again'},headers=headers).status_code==409
    assert dataset not in {row['id'] for row in client.get(API+'/datasets').json()['items']}
    assert dataset not in {row['id'] for row in client.get(API+'/projects/'+project['id']+'/datasets').json()['items']}
    assert client.delete(route,headers=headers).status_code==200
    with app.state.store.db() as db:
        assert db.execute('SELECT status FROM datasets WHERE id=?',(dataset,)).fetchone()[0]=='deleted'
        assert db.execute('SELECT available FROM assets WHERE dataset_id=?',(dataset,)).fetchone()[0]==0
        with pytest.raises(WorkbenchError):require_available(db,{'dataset_ids':[dataset]})

def test_in_use_and_shared_original(service,tmp_path):
    app,client,headers,project,_=service;store=app.state.store
    job,dataset,asset,_=task(service)
    with store.db(write=True) as db:db.execute("UPDATE jobs SET status='queued' WHERE id=?",(job['id'],))
    assert client.delete(API+'/datasets/'+dataset,headers=headers).json()['error_code']=='dataset_in_use'
    assert asset.exists()
    external=tmp_path/'source.ftrace';external.write_bytes(CONTENT)
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET status='cancelled' WHERE id=?",(job['id'],))
        db.execute('UPDATE assets SET storage_path=?,root_id=? WHERE dataset_id=?',(str(external),'external-root',dataset))
    assert client.delete(API+'/datasets/'+dataset,headers=headers).status_code==200
    assert external.read_bytes()==CONTENT

def test_reused_upload_retained_until_last_registration(service):
    app,client,headers,project,_=service;store=app.state.store
    job,dataset,asset,_=task(service)
    with store.db(write=True) as db:
        original=db.execute('SELECT * FROM datasets WHERE id=?',(dataset,)).fetchone()
        db.execute('INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES(?,?,?,?,?,?)',('copy',project['id'],original['creator'],'ready','{}',0))
        db.execute("INSERT INTO assets(id,dataset_id,project_id,name,storage_path,sha256,size,side,kind,available) SELECT 'copy-asset','copy',project_id,name,storage_path,sha256,size,side,kind,1 FROM assets WHERE dataset_id=?",(dataset,))
    assert client.delete(API+'/datasets/'+dataset,headers=headers).status_code==200
    assert asset.exists()
    assert client.delete(API+'/datasets/copy',headers=headers).status_code==200
    assert not asset.exists()

def test_version_deletion_releases_capacity_without_download(service):
    app,client,headers,project,_=service;store=app.state.store
    with store.db(write=True) as db:
        actor=db.execute("SELECT id FROM users WHERE username='analyst'").fetchone()[0]
        db.execute('INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES(?,?,?,?,?,?)',('version',project['id'],actor,'registered',encode({'version_groups':[{'side':'target','product_id':'p','version_id':'v'}]}),0))
    assert client.delete(API+'/datasets/version',headers=headers).status_code==200
    from perfsage.workbench.version_lifecycle import cleanup_finished
    cleanup_finished(store)
    with store.db() as db:
        assert json.loads(db.execute("SELECT request FROM datasets WHERE id='version'").fetchone()[0])['version_cleanup']['status']=='released'
        assert db.execute("SELECT status FROM datasets WHERE id='version'").fetchone()[0]=='deleted'

def test_cleanup_failure_retry(service,monkeypatch):
    app,client,headers,_,_=service;store=app.state.store
    job,dataset,asset,_=task(service)
    unlink=Path.unlink
    def fail(path,*args,**kwargs):
        if path==asset:raise PermissionError('synthetic')
        return unlink(path,*args,**kwargs)
    monkeypatch.setattr(Path,'unlink',fail)
    response=client.delete(API+'/datasets/'+dataset,headers=headers)
    assert response.status_code==409
    from perfsage.workbench.local_input_inventory import project_asset_sizes
    with store.db() as db:
        assert db.execute('SELECT status FROM datasets WHERE id=?',(dataset,)).fetchone()[0]=='deletion_failed'
        assert str(asset) in project_asset_sizes(db,job['project_id'])
    monkeypatch.setattr(Path,'unlink',unlink)
    assert client.delete(API+'/datasets/'+dataset,headers=headers).status_code==200

def test_path_bounds(service):
    app,client,headers,_,_=service;store=app.state.store
    job,dataset,asset,_=task(service,key='unsafe')
    external=store.root.parent/'unowned.ftrace';external.write_bytes(CONTENT)
    with store.db(write=True) as db:db.execute('UPDATE assets SET storage_path=? WHERE dataset_id=?',(str(external),dataset))
    assert client.delete(API+'/datasets/'+dataset,headers=headers).status_code==409
    assert external.exists() and asset.exists()


def test_deleted_dataset_survives_later_job_deletion(service):
    app,client,headers,_,_=service
    job,dataset,asset,_=task(service)
    assert client.delete(API+'/datasets/'+dataset,headers=headers).status_code==200
    assert client.delete(API+'/jobs/'+job['id'],headers=headers).status_code==200
    with app.state.store.db() as db:
        assert db.execute('SELECT status FROM datasets WHERE id=?',(dataset,)).fetchone()[0]=='deleted'


def test_deletion_plan_can_resume_after_crash(service):
    app,client,headers,_,_=service;store=app.state.store
    job,dataset,asset,_=task(service)
    from perfsage.workbench.dataset_deletion import _plan
    with store.db(write=True) as db:
        row=db.execute('SELECT * FROM datasets WHERE id=?',(dataset,)).fetchone()
        request=json.loads(row['request']);request['deletion']={'plan':_plan(store,db,row)}
        db.execute("UPDATE datasets SET status='deleting',request=? WHERE id=?",(encode(request),dataset))
        db.execute('UPDATE assets SET available=0 WHERE dataset_id=?',(dataset,))
    assert client.delete(API+'/datasets/'+dataset,headers=headers).status_code==200
    assert not asset.exists()


def test_zip_upload_deletes_archive_and_expanded_inputs(service):
    import io,zipfile
    from perfsage.workbench.inputs import prepare_dataset
    app,client,headers,project,_=service;store=app.state.store
    stream=io.BytesIO()
    with zipfile.ZipFile(stream,'w') as archive:archive.writestr('case/demo.ftrace',CONTENT)
    response=client.post(API+'/projects/'+project['id']+'/uploads',params={'name':'traces.zip'},content=stream.getvalue(),headers=headers).json()
    prepare_dataset(store,response['id'])
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET status='completed' WHERE dataset_id=?",(response['id'],))
        paths=[Path(row[0]) for row in db.execute('SELECT storage_path FROM assets WHERE dataset_id=?',(response['id'],))]
    assert len(paths)==2 and all(path.exists() for path in paths)
    assert client.delete(API+'/datasets/'+response['id'],headers=headers).status_code==200
    assert all(not path.exists() for path in paths)


def test_downloaded_version_cleans_staging_and_releases_inputs(service):
    app,client,headers,_,_=service;store=app.state.store
    job,dataset,asset,_=task(service)
    from perfsage.workbench.version_lifecycle import temporary_prefix
    stage=asset.parent/(temporary_prefix(dataset)+'download.part');stage.write_bytes(b'synthetic staging')
    with store.db(write=True) as db:
        request=json.loads(db.execute('SELECT request FROM datasets WHERE id=?',(dataset,)).fetchone()[0])
        request['version_groups']=[{'side':'target','product_id':'p','version_id':'v'}]
        db.execute('UPDATE datasets SET request=? WHERE id=?',(encode(request),dataset))
    assert client.delete(API+'/datasets/'+dataset,headers=headers).status_code==200
    assert not stage.exists() and not asset.exists()
    with store.db() as db:
        assert json.loads(db.execute('SELECT request FROM datasets WHERE id=?',(dataset,)).fetchone()[0])['version_cleanup']['status']=='released'


def test_only_admin_can_delete_other_users_data(service):
    app,client,headers,_,_=service
    job,dataset,asset,_=task(service)
    login=client.post(API+'/login',json={'username':'outsider','password':'synthetic-password-1234'},headers={'Origin':'http://testserver'}).json()
    headers={'Origin':'http://testserver','X-CSRF-Token':login['csrf']}
    assert client.delete(API+'/datasets/'+dataset,headers=headers).status_code==403
    assert asset.exists()
    login=client.post(API+'/login',json={'username':'admin','password':'synthetic-password-1234'},headers={'Origin':'http://testserver'}).json()
    headers={'Origin':'http://testserver','X-CSRF-Token':login['csrf']}
    assert client.delete(API+'/datasets/'+dataset,headers=headers).status_code==200
    assert not asset.exists()


def test_shared_input_is_protected_in_both_deletion_directions(service):
    app,client,headers,project,outsider=service
    job,dataset,asset,directory=task(service)
    with app.state.store.db(write=True) as db:
        db.execute('UPDATE jobs SET creator=? WHERE id=?',(outsider['id'],job['id']))
    assert client.delete(API+'/datasets/'+dataset,headers=headers).status_code==409
    assert asset.exists()
    session=client.post(API+'/login',json=dict(username='outsider',password='synthetic-password-1234'),headers={'Origin':'http://testserver'}).json()
    headers={'Origin':'http://testserver','X-CSRF-Token':session['csrf']}
    assert client.delete(API+'/jobs/'+job['id'],headers=headers).status_code==200
    assert asset.exists() and not directory.exists()
