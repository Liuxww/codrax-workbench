import json
from pathlib import Path
import pytest

from perfsage.workbench.inputs import UploadSink
from perfsage.workbench.local_input_inventory import reconcile_local_inputs, project_asset_sizes
from perfsage.workbench.dataset_deletion import require_available
from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.storage import encode
from perfsage.workbench.version_source_lifecycle import VersionSourceLifecycle
from test_workbench_inputs import environment
from test_workbench_app import service


def uploaded(store):
    sink=UploadSink(store,'project','user','one.ftrace')
    sink.write(b'synthetic');result=sink.finish()
    return result, sink.destination


def clone_asset(store,result,*,dataset='alias',root_id=None,size=None,path=None,status='ready'):
    with store.db(write=True) as db:
        asset=dict(db.execute('SELECT * FROM assets WHERE id=?',(result['asset_id'],)).fetchone())
        db.execute('INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES(?,?,?,?,?,0)',
                   (dataset,'project','user',status,encode(dict(sources=[]))))
        asset.update(id='asset-'+dataset,dataset_id=dataset,root_id=root_id)
        if size is not None:asset['size']=size
        if path is not None:asset['storage_path']=str(path)
        db.execute('INSERT INTO assets('+','.join(asset)+') VALUES('+','.join('?' for _ in asset)+')',tuple(asset.values()))


def test_missing_file_releases_all_aliases_but_keeps_history_and_blocks_reuse(environment):
    store,_=environment;result,path=uploaded(store)
    clone_asset(store,result)
    path.unlink()
    assert reconcile_local_inputs(store,project_id='project')==2
    with store.db() as db:
        assert project_asset_sizes(db,'project')=={}
        assert db.execute('SELECT COUNT(*) FROM datasets').fetchone()[0]==2
        assert {row[0] for row in db.execute('SELECT available FROM assets')}=={0}
        for dataset in (result['id'],'alias'):
            with pytest.raises(WorkbenchError) as error:require_available(db,{},dataset)
            assert error.value.code=='input_missing'
    assert reconcile_local_inputs(store,project_id='project')==0


def test_version_plan_does_not_census_other_local_inputs(environment):
    store,external=environment;result,path=uploaded(store)
    clone_asset(store,result)
    clone_asset(store,result,dataset='shared',root_id='root',size=2*1024**4,path=external/'remote.sys')
    clone_asset(store,result,dataset='manually-removed',size=1024**4,path=path.parent/'removed.ftrace')
    group=dict(selection_id='selection',side='target',snapshot_id='snapshot',version_revision='r',
        items=[dict(id='item',name='one.ftrace',kind='trace',revision='r',size=10,sha256='a'*64,
                    file_path='case_01/hitrace/one.ftrace',path_prefix='case_01')])
    with store.db(write=True) as db:
        request=dict(sources=[],version_groups=[group],version_provider=['provider','r'],
                     limits=dict(max_project_bytes=100,max_upload_bytes=50))
        db.execute("INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES('version','project','user','registered',?,0)",
                   (encode(request),))
    lifecycle=VersionSourceLifecycle(store,dict(id='job-own',project_id='project',projection='{}'),
        dict(dataset_ids=['version'],configuration=dict(workers=1)),lambda:False,lambda *args,**kwargs:None)
    try:
        assert lifecycle.residency_limit is None
        assert len(lifecycle.sources)==1
    finally:lifecycle.close()
    with store.db() as db:
        assert project_asset_sizes(db,'project')=={str(path):len(b'synthetic'),str(path.parent/'removed.ftrace'):1024**4}
        assert db.execute("SELECT available FROM assets WHERE dataset_id='manually-removed'").fetchone()[0]==1
    assert not (external/'remote.sys').exists()


def test_empty_version_is_reported_without_project_quota_gate(environment):
    store,_=environment;uploaded(store)
    with store.db(write=True) as db:
        db.execute("INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES('version','project','user','registered',?,0)",
            (encode(dict(version_groups=[dict(items=[])],limits=dict(max_project_bytes=8))),))
    with pytest.raises(WorkbenchError) as error:
        VersionSourceLifecycle(store,dict(id='own',project_id='project',projection='{}'),
            dict(dataset_ids=['version'],configuration=dict(workers=1)),lambda:False,lambda *a,**kw:None)
    assert error.value.code=='test_case_unavailable'


def test_inaccessible_or_external_paths_are_not_marked_missing(environment,monkeypatch):
    store,external=environment;result,path=uploaded(store)
    clone_asset(store,result,dataset='legacy-shared',path=external/'not-mounted.sys')
    original=Path.lstat
    def denied(self,*args,**kwargs):
        if self==path:raise PermissionError('unreadable')
        return original(self,*args,**kwargs)
    monkeypatch.setattr(Path,'lstat',denied)
    assert reconcile_local_inputs(store,project_id='project')==0
    with store.db() as db:assert {row[0] for row in db.execute('SELECT available FROM assets')}=={1}


def test_active_job_protects_shared_local_alias_from_reconciliation(environment):
    store,_=environment;result,path=uploaded(store);clone_asset(store,result)
    path.unlink()
    with store.db(write=True) as db:
        db.execute("INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,created,updated) "
                   "VALUES('active','project','user','analysis','active','digest',?,'running',0,0)",
                   (encode(dict(dataset_ids=['alias'])),))
    assert reconcile_local_inputs(store,project_id='project')==0
    assert reconcile_local_inputs(store,project_id='project',owner_job_id='active')==2


def test_dataset_revision_race_does_not_publish_stale_missing_observation(environment,monkeypatch):
    store,_=environment;result,path=uploaded(store);path.unlink()
    from perfsage.workbench import local_input_inventory as inventory
    original=inventory._missing
    def racing(root,path,observations=None):
        missing=original(root,path,observations)
        with store.db(write=True) as db:db.execute('UPDATE datasets SET revision=revision+1 WHERE id=?',(result['id'],))
        return missing
    monkeypatch.setattr(inventory,'_missing',racing)
    assert reconcile_local_inputs(store,project_id='project')==0
    with store.db() as db:assert db.execute('SELECT available FROM assets').fetchone()[0]==1


def test_http_lists_use_saved_availability_and_submission_detects_missing_inputs(service,monkeypatch):
    from perfsage.workbench import local_input_inventory as inventory, version_lifecycle
    app,client,headers,project,_=service
    base='/api/workbench/v1/projects/'+project['id']
    data=client.post(base+'/uploads',params={'name':'one.ftrace'},content=b'synthetic',headers=headers).json()
    with app.state.store.db(write=True) as db:
        path=db.execute('SELECT storage_path FROM assets WHERE dataset_id=?',(data['id'],)).fetchone()[0]
        request=json.loads(db.execute('SELECT request FROM datasets WHERE id=?',(data['id'],)).fetchone()[0])
        request['version_groups']=[dict(product_id='synthetic',version_id='v1',selection_id='selection',items=[])]
        db.execute("UPDATE datasets SET status='ready',request=? WHERE id=?",(encode(request),data['id']))
        db.execute("UPDATE jobs SET status='completed' WHERE dataset_id=? AND kind='prepare'",(data['id'],))
    Path(path).unlink()
    reconciled=[];listed=[]
    def reconcile(*args,**kwargs):
        reconciled.append(kwargs)
        return reconcile_local_inputs(*args,**kwargs)
    listing=version_lifecycle.listing
    def counted_listing(db):
        listed.append(True)
        return listing(db)
    monkeypatch.setattr(inventory,'reconcile_local_inputs',reconcile)
    monkeypatch.setattr(version_lifecycle,'listing',counted_listing)
    for params in ({},{'poll':'true'}):
        for url in ('/api/workbench/v1/datasets',base+'/datasets'):
            items=client.get(url,params=params).json()['items']
            assert next(row for row in items if row['id']==data['id'])['input_availability']=='registered'
        versions=client.get('/api/workbench/v1/version-datasets',params=params).json()['datasets']
        assert next(row for row in versions if row['dataset_id']==data['id'])['input_availability']=='registered'
    assert not reconciled and len(listed)==2
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    reply=client.post(base+'/jobs',headers=headers,json=dict(request_key='missing',dataset_ids=[data['id']],
                         profile_id=profile,kind='trace',frame_platform='aosp'))
    assert reply.status_code==409 and reply.json()['error_code']=='input_missing'
    versions=client.get('/api/workbench/v1/version-datasets').json()['datasets']
    assert next(row for row in versions if row['dataset_id']==data['id'])['input_availability']=='missing'
    assert reconciled==[{'dataset_ids':[data['id']]}] and len(listed)==3
    rows=client.get('/api/workbench/v1/datasets').json()['items']
    found=next(row for row in rows if row['id']==data['id'])
    assert found['input_availability']=='missing' and found['missing_asset_count']==1
    assert not found['assets'][0]['available'] and 'input_reconciliation' not in found
    project_rows=client.get(base+'/datasets').json()['items']
    assert next(row for row in project_rows if row['id']==data['id'])['input_availability']=='missing'
    assert client.post('/api/workbench/v1/datasets/'+data['id']+'/release-version',headers=headers,json={}).status_code==202
    assert client.delete('/api/workbench/v1/datasets/'+data['id'],headers=headers).status_code==200


def test_filesystem_checks_do_not_hold_a_database_transaction(environment,monkeypatch):
    from contextlib import contextmanager
    store,_=environment;result,path=uploaded(store);clone_asset(store,result);path.unlink()
    original_db=store.db;original_stat=Path.lstat;open_transactions=[];probes=[]
    @contextmanager
    def tracked_db(*args,**kwargs):
        with original_db(*args,**kwargs) as db:
            open_transactions.append(True)
            try:yield db
            finally:open_transactions.pop()
    def checked_stat(self,*args,**kwargs):
        assert not open_transactions
        probes.append(self)
        return original_stat(self,*args,**kwargs)
    monkeypatch.setattr(store,'db',tracked_db)
    monkeypatch.setattr(Path,'lstat',checked_stat)
    assert reconcile_local_inputs(store,project_id='project')==2
    assert probes.count(path)==1


def test_alias_directory_does_not_authorize_missing_registration(environment,monkeypatch):
    store,_=environment;result,path=uploaded(store);path.unlink()
    from perfsage.workbench import inputs
    linked=inputs._linked
    monkeypatch.setattr(inputs,'_linked',lambda candidate:True if candidate==path.parent else linked(candidate))
    assert reconcile_local_inputs(store,project_id='project')==0


def test_job_arriving_after_probe_protects_input_before_write(environment,monkeypatch):
    store,_=environment;result,path=uploaded(store);path.unlink()
    from perfsage.workbench import local_input_inventory as inventory
    original=inventory._missing
    def queued_during_probe(root,path,observations=None):
        missing=original(root,path,observations)
        with store.db(write=True) as db:
            db.execute("INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,created,updated) "
                       "VALUES('new-job','project','user','analysis','new','digest',?,'queued',0,0)",
                       (encode(dict(dataset_ids=[result['id']])),))
        return missing
    monkeypatch.setattr(inventory,'_missing',queued_during_probe)
    assert reconcile_local_inputs(store,project_id='project')==0
