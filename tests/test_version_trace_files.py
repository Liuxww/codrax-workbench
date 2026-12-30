"""Version Trace file-only preparation, download, completion and cleanup."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
import hashlib

import pytest

from test_workbench_inputs import environment
from test_workbench_version_paths import download_server
from perfsage.workbench import version_trace_files as files
from perfsage.workbench.contracts import WorkbenchError,LIMITS
from perfsage.workbench.storage import encode


def setup(store,count=1):
    request=dict(limits=dict(LIMITS,max_project_bytes=10000000,max_upload_bytes=100000),version_groups=[{}])
    with store.db(write=True) as db:
        db.execute('INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES(?,?,?,?,?,0)',
                   ('dataset','project','user','ready',encode(request)))
        db.execute('INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,attempt,created,updated) '
                   'VALUES(?,?,?,?,?,?,?,?,?,0,0)',('job','project','user','analysis','key','digest','{}','running',1))
    entries=[]
    for index in range(count):
        data=('trace-'+str(index)).encode()
        item=dict(id=str(index),name='trace.ftrace',revision='r',kind='trace',size=len(data),sha256=hashlib.sha256(data).hexdigest())
        entry=dict(dataset=dict(id='dataset',project_id='project',creator='user'),request=request,item=item,
                   group=dict(selection_id='selection',snapshot_id='snapshot',version_id='v'),
                   source=dict(acquisition_identity=str(index)))
        entries.append(entry)
    return dict(id='job',project_id='project',attempt=1),entries


def provider():
    # The real download_request's protocol uses item_id; use expected digest to choose bytes.
    def transfer(message,sink,cancelled):
        for index in range(100):
            data=('trace-'+str(index)).encode()
            if hashlib.sha256(data).hexdigest()==message['expected_sha256']:
                sink.write(data);return
        raise AssertionError(message)
    return SimpleNamespace(settings={},transfer=transfer)


def test_43_downloads_and_reuse_never_open_database_after_admission(environment,monkeypatch):
    store,_=environment;job,entries=setup(store,43)
    files.admit(store,job,entries)
    with store.db() as db:
        assert db.execute('SELECT COUNT(*) FROM input_capacity_reservations').fetchone()[0]==0
        original=db.execute("SELECT request FROM datasets WHERE id='dataset'").fetchone()[0]
    def forbidden(*args,**kwargs):raise AssertionError('per-Trace database access')
    with monkeypatch.context() as patch:
        patch.setattr(store,'db',forbidden)
        with ThreadPoolExecutor(max_workers=43) as pool:
            results=list(pool.map(lambda entry:files.acquire(store,entry,provider(),lambda:False),entries))
        for entry,result in zip(entries,results):
            assert Path(result['storage_path']).read_bytes()==('trace-'+entry['item']['id']).encode()
            assert files.acquire(store,entry,SimpleNamespace(transfer=forbidden),lambda:False)==result
    with store.db() as db:
        assert db.execute('SELECT COUNT(*) FROM assets').fetchone()[0]==0
        assert db.execute('SELECT COUNT(*) FROM version_trace_receipts').fetchone()[0]==0
        assert db.execute("SELECT request FROM datasets WHERE id='dataset'").fetchone()[0]==original


def test_download_slot_released_before_retry_and_cache_hit_skips_queue(environment,monkeypatch,caplog):
    from perfsage.workbench import version_transfer
    from perfsage.workbench.compute_pool import ComputeClient,ComputePool
    store,_=environment
    job,entries=setup(store)
    files.admit(store,job,entries)
    pool=ComputePool(1,download_capacity=1)
    pool.start()
    pool.register('worker',(1,'a'))
    client=ComputeClient(pool.address,'worker',1)
    events=[]
    def transfer(*args):
        events.append(('transfer',pool._call(lambda:pool.downloads.used)))
        if len(events)==1:raise WorkbenchError('timeout',retryable=True)
        args[3].write(b'trace-0')
    def pause(*args):
        events.append(('retry',pool._call(lambda:pool.downloads.used)))
    monkeypatch.setattr(version_transfer,'transfer_into',transfer)
    monkeypatch.setattr(version_transfer,'_retry_pause',pause)
    caplog.set_level('INFO',logger=files.__name__)
    try:
        asset=files.acquire(store,entries[0],provider(),lambda:False,download_admission=client.acquire_download)
        assert events==[('transfer',1),('retry',0),('transfer',1)]
        assert pool._call(lambda:pool.downloads.used)==0
        assert files.acquire(store,entries[0],provider(),lambda:False,
                             download_admission=lambda check:pytest.fail('cache hit queued'))==asset
        assert caplog.text.count('stage=version_trace_transfer ')==1
        assert 'attempt=2 bytes=7 slot_wait_s=' in caplog.text
        assert 'transfer_s=' in caplog.text and 'finish_s=' in caplog.text
    finally:pool.close()


def test_repeated_unit_directory_setup_never_reserves_space(environment):
    store,_=environment;job,entries=setup(store,2)
    files.admit(store,job,entries,unit_id='same')
    paths=[entry['unit_directory'] for entry in entries]
    files.admit(store,job,entries,unit_id='same')
    assert [entry['unit_directory'] for entry in entries]==paths
    with store.db() as db:
        assert db.execute('SELECT reserved_bytes FROM input_capacity_projects').fetchone()[0]==0


def test_selected_trace_count_is_checked_before_admission(environment):
    store,_=environment;job,entries=setup(store,2)
    entries[0]['request']['limits']['max_files']=1
    with pytest.raises(WorkbenchError,match='file_limit_exceeded'):files.admit(store,job,entries)
    with store.db() as db:
        assert db.execute('SELECT COUNT(*) FROM input_capacity_reservations').fetchone()[0]==0


def test_lifecycle_close_does_not_write_capacity_sql(environment,monkeypatch):
    from threading import Event
    from perfsage.workbench.version_source_lifecycle import VersionSourceLifecycle
    store,_=environment
    owner=VersionSourceLifecycle.__new__(VersionSourceLifecycle)
    owner.stop=Event();owner.pool=ThreadPoolExecutor(max_workers=1);owner.store=store
    def forbidden(*a,**k):raise AssertionError('close accessed capacity SQL')
    monkeypatch.setattr(store,'db',forbidden)
    owner.close()
    assert owner.stop.is_set()


@pytest.mark.parametrize('failure',['short','cancel','disk'])
def test_failed_download_never_becomes_completed_file(environment,monkeypatch,failure):
    store,_=environment;job,entries=setup(store)
    files.admit(store,job,entries);cancel=[False]
    def transfer(message,sink,check):
        sink.write(b'tr')
        if failure=='cancel':cancel[0]=True
        if failure=='disk':raise OSError(28,'disk full')
    monkeypatch.setattr('perfsage.workbench.version_transfer.TRANSFER_ATTEMPTS',1)
    with pytest.raises((WorkbenchError,OSError)):
        files.acquire(store,entries[0],SimpleNamespace(settings={},transfer=transfer),lambda:cancel[0])
    directory=files.object_directory(store,entries[0])
    assert files.completed_file(directory) is None
    assert list(directory.iterdir())==[]


def test_explicit_release_removes_cache_without_new_space_reservations(environment):
    from perfsage.workbench.version_lifecycle import cleanup_finished
    store,_=environment;job,entries=setup(store)
    files.admit(store,job,entries)
    result=files.acquire(store,entries[0],provider(),lambda:False)
    request=dict(entries[0]['request'],version_abandoned=True)
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET status='completed',request=? WHERE id='job'",(encode(dict(dataset_ids=['dataset'])),))
        db.execute("UPDATE datasets SET request=? WHERE id='dataset'",(encode(request),))
    cleanup_finished(store)
    assert not Path(result['storage_path']).exists()
    with store.db() as db:
        assert db.execute('SELECT reserved_bytes FROM input_capacity_projects').fetchone()[0]==0


def test_real_lifecycle_download_and_sys_analysis_progress_while_service_writer_held(environment,monkeypatch,tmp_path):
    from perfsage.workbench.version_source_lifecycle import VersionSourceLifecycle
    from perfsage.vnext.configuration import load_configuration
    from perfsage.vnext.native_execution import _request
    from perfsage.vnext.source_preparation import prepare_sources
    from perfsage import native_unit
    from test_sys_native_facts import capture,events
    path=capture(tmp_path/'source.sys',events());payload=path.read_bytes()
    store,_=environment;job,entries=setup(store)
    entry=entries[0];entry['item'].update(name='source.sys',size=len(payload),sha256=hashlib.sha256(payload).hexdigest())
    group=dict(entry['group'],side='target',version_revision='r',items=[entry['item']])
    frozen=dict(entry['request'],version_groups=[group],version_provider=['provider','r'])
    with store.db(write=True) as db:
        db.execute("UPDATE datasets SET request=? WHERE id='dataset'",(encode(frozen),))
        db.execute("INSERT INTO settings VALUES('version-provider','{}')")
    def transfer(message,sink,cancelled):sink.write(payload)
    remote=SimpleNamespace(settings=dict(id='provider',revision='r'),transfer=transfer)
    monkeypatch.setattr('perfsage.workbench.version_source_lifecycle.create_provider',lambda *args:remote)
    config=load_configuration();config['trace_streamer']={'enabled':False}
    job.update(projection=encode(dict(allocated_workers=2)))
    owner=VersionSourceLifecycle(store,job,dict(configuration=config,dataset_ids=['dataset']),lambda:False,lambda *a,**k:None)
    try:
        # Admission is per unit, before its transfer starts; the transfer itself
        # still makes no completion writes while another service writer is held.
        owner._admit_batch(owner.sources)
        with ThreadPoolExecutor(max_workers=1) as pool:
            with store.db(write=True):
                sources=pool.submit(owner.acquire,owner.sources,lambda:None).result(timeout=5)
        assert sources[0]['status']=='observed'
        assert sources[0]['acquired_ref'] and not sources[0].get('acquired_asset_id')
        run=tmp_path/'analysis';run.mkdir()
        assets,_=prepare_sources(run,'unit',sources,max_trace_bytes=1024*1024,event_names=[],
            trace_conversion=None,trace_streamer=None,cancelled=lambda:False)
        assert assets[0]['path']==sources[0]['path'] and 'local_copy_identity' not in assets[0]
        assert not list(run.rglob('case-inputs/*'))
        request=_request(dict(run_id='run',config=config,sources=sources,metrics=[],local_scopes=[]),
                         'unit','fp',native_unit.implementation_identity())
        if config.get('frame_fact_window_ms') is not None:
            request['frame_fact_window_ms']=config['frame_fact_window_ms']
        outcome=native_unit.execute(dict(request,input_assets=assets),cancelled=lambda:False)
        assert outcome['analysis']['sources'][0]['status']=='observed'
    finally:owner.close()


def test_unknown_trace_size_is_not_charged_as_five_gib(environment,monkeypatch):
    store,_=environment;job,entries=setup(store,2)
    for entry in entries:
        entry['item']['size']=0
        entry['item'].update(sha256=None,file_path='capture/'+entry['item']['id']+'.ftrace',path_prefix='capture/')
        entry['request']['limits'].update(max_upload_bytes=5*1024**3,max_project_bytes=1024**3)
    files.admit(store,job,entries,unit_id='unknown')
    with store.db() as db:
        assert db.execute('SELECT reserved_bytes FROM input_capacity_projects').fetchone()[0]==0
    monkeypatch.setattr('perfsage.workbench.version_transfer.transfer_into',lambda provider,group,item,sink,cancelled:sink.write(b'1234567'))
    with ThreadPoolExecutor(max_workers=2) as pool:
        remote=SimpleNamespace(settings={})
        results=list(pool.map(lambda entry:files.acquire(store,entry,remote,lambda:False),entries))
    with store.db() as db:
        assert db.execute('SELECT reserved_bytes FROM input_capacity_projects').fetchone()[0]==0
    files.release(store,job,entries)
    assert not any(Path(row['storage_path']).exists() for row in results)
    with store.db() as db:
        assert db.execute('SELECT reserved_bytes FROM input_capacity_projects').fetchone()[0]==0


def test_32_unknown_downloads_do_not_write_sql_after_unit_admission(environment,monkeypatch):
    store,_=environment;job,entries=setup(store,32)
    for entry in entries:
        entry['item'].update(size=0,sha256=None)
        entry['request']['limits']['max_project_bytes']=16*1024**3
    files.admit(store,job,entries,unit_id='unknown-parallel')
    monkeypatch.setattr('perfsage.workbench.version_transfer.transfer_into',
        lambda provider,group,item,sink,cancelled:sink.write(b'trace'))
    with monkeypatch.context() as patch:
        def forbidden(*args,**kwargs):raise AssertionError('unknown Trace download wrote service SQL')
        patch.setattr(store,'db',forbidden)
        with ThreadPoolExecutor(max_workers=32) as pool:
            results=list(pool.map(lambda entry:files.acquire(store,entry,SimpleNamespace(settings={}),lambda:False),entries))
    assert len(results)==32
    with store.db() as db:
        assert db.execute('SELECT reserved_bytes FROM input_capacity_projects').fetchone()[0]==0
    files.release(store,job,entries)


def test_unit_setup_and_unknown_stream_ignore_disk_quota_without_sql(environment,monkeypatch):
    store,_=environment;job,entries=setup(store)
    entry=entries[0];entry['item'].update(size=0,sha256=None)
    entry['request']['limits'].update(max_project_bytes=1,max_upload_bytes=1)
    monkeypatch.setattr('perfsage.workbench.version_transfer.transfer_into',
        lambda provider,group,item,sink,cancelled:sink.write(b'larger than the old disk allowance'))
    with monkeypatch.context() as patch:
        def forbidden(*a,**k):raise AssertionError('temporary version Trace accessed service SQL')
        patch.setattr(store,'db',forbidden)
        files.admit(store,job,entries,unit_id='no-space-accounting',storage={})
        result=files.acquire(store,entry,SimpleNamespace(settings={}),lambda:False)
    assert Path(result['storage_path']).read_bytes()==b'larger than the old disk allowance'
    files.release(store,job,entries)


def test_unknown_http_trace_completes_while_service_writer_is_held(environment,download_server):
    store,_=environment;job,entries=setup(store)
    entry=entries[0];entry['item'].update(size=0,sha256=None,file_path='capture/trace.ftrace')
    entry['request']['limits'].update(max_project_bytes=1,max_upload_bytes=1)
    state,url=download_server
    remote=SimpleNamespace(settings=dict(download=dict(base_url=url),download_seconds=10))
    with ThreadPoolExecutor(max_workers=1) as pool:
        with store.db(write=True):
            files.admit(store,job,entries,unit_id='http')
            result=pool.submit(files.acquire,store,entry,remote,lambda:False).result(timeout=5)
    assert result['size']>1 and Path(result['storage_path']).is_file()
    assert state['calls']==['/files/capture/trace.ftrace']
    files.release(store,job,entries)


@pytest.mark.parametrize('known',[True,False])
def test_32_units_concurrently_admit_download_and_release(environment,monkeypatch,known):
    store,_=environment;job,entries=setup(store,32)
    if not known:
        for entry in entries:
            entry['item'].update(size=0,sha256=None)
            entry['request']['limits']['max_project_bytes']=16*1024**3
    monkeypatch.setattr('perfsage.workbench.version_transfer.transfer_into',
        lambda provider,group,item,sink,cancelled:sink.write(('trace-'+item['id']).encode()))
    def run(entry):
        files.admit(store,job,[entry],unit_id=entry['item']['id'])
        result=files.acquire(store,entry,SimpleNamespace(settings={}),lambda:False)
        assert Path(result['storage_path']).read_bytes()==('trace-'+entry['item']['id']).encode()
        files.release(store,job,[entry])
        assert not Path(result['storage_path']).exists()
    with ThreadPoolExecutor(max_workers=32) as pool:
        list(pool.map(run,entries))
    with store.db() as db:
        assert db.execute('SELECT reserved_bytes FROM input_capacity_projects').fetchone()[0]==0
        assert db.execute('SELECT COUNT(*) FROM input_capacity_reservations').fetchone()[0]==0


def test_unit_directory_setup_ignores_old_disk_quota(environment):
    store,_=environment;job,entries=setup(store,2)
    for entry in entries:entry['request']['limits']['max_project_bytes']=1
    for index,entry in enumerate(entries):
        files.admit(store,job,[entry],unit_id=str(index))
        result=files.acquire(store,entry,provider(),lambda:False)
        assert result['size']>1
        files.release(store,job,[entry])
        assert not Path(result['storage_path']).exists()
    with store.db() as db:
        assert db.execute('SELECT reserved_bytes FROM input_capacity_projects').fetchone()[0]==0


def test_version_trace_does_not_inherit_archive_upload_ceiling(environment):
    store,_=environment;job,entries=setup(store)
    entries[0]['request']['limits'].update(max_upload_bytes=1,max_project_bytes=10)
    assert entries[0]['item']['size']>1
    files.admit(store,job,entries,unit_id='trace-not-archive')
    result=files.acquire(store,entries[0],provider(),lambda:False)
    assert result['size']==entries[0]['item']['size']
    files.release(store,job,entries)
    assert not Path(result['storage_path']).exists()


def test_failed_unlink_preserves_inputs_until_retry(environment,monkeypatch):
    store,_=environment;job,entries=setup(store)
    files.admit(store,job,entries,unit_id='first')
    result=files.acquire(store,entries[0],provider(),lambda:False)
    original=Path.unlink
    def blocked(path,*args,**kwargs):
        if path==Path(result['storage_path']):raise PermissionError('busy Trace')
        return original(path,*args,**kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(Path,'unlink',blocked)
        with pytest.raises(PermissionError,match='busy Trace'):files.release(store,job,entries)
    assert Path(result['storage_path']).exists()
    with store.db() as db:
        assert db.execute('SELECT reserved_bytes FROM input_capacity_projects').fetchone()[0]==0
    files.release(store,job,entries)
    with store.db() as db:
        assert db.execute('SELECT reserved_bytes FROM input_capacity_projects').fetchone()[0]==0


@pytest.mark.parametrize('mutation',['cancel','attempt'])
def test_cancelled_or_stale_unit_cannot_delete_inputs(environment,mutation):
    store,_=environment;job,entries=setup(store)
    files.admit(store,job,entries,unit_id='first')
    result=files.acquire(store,entries[0],provider(),lambda:False)
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET "+('cancel_requested=1' if mutation=='cancel' else 'attempt=2')+" WHERE id='job'")
    with pytest.raises(WorkbenchError,match='cancelled'):files.release(store,job,entries)
    assert Path(result['storage_path']).exists()


@pytest.mark.parametrize('current_limit',[10,2*1024**4])
def test_lifecycle_plan_does_not_reserve_unknown_catalog_at_upload_ceiling(environment,current_limit):
    from perfsage.workbench.version_source_lifecycle import VersionSourceLifecycle
    from perfsage.vnext.configuration import load_configuration
    store,_=environment;job,entries=setup(store,2)
    limits=dict(entries[0]['request']['limits'],max_project_bytes=10,max_upload_bytes=5*1024**3)
    items=[dict(entry['item'],size=0,sha256=None,file_path='capture/'+entry['item']['id']+'.ftrace',path_prefix='capture/') for entry in entries]
    frozen=dict(limits=limits,version_groups=[dict(entries[0]['group'],side='target',version_revision='r',items=items)],version_provider=['provider','r'])
    with store.db(write=True) as db:
        db.execute("UPDATE datasets SET request=? WHERE id='dataset'",(encode(frozen),))
    job['projection']=encode(dict(allocated_workers=1,input_limits=dict(limits,max_project_bytes=current_limit)))
    owner=VersionSourceLifecycle(store,job,dict(configuration=load_configuration(),dataset_ids=['dataset']),lambda:False,lambda *a,**k:None)
    try:
        assert len(owner.sources)==2 and owner.residency_limit is None
        assert all(entry['request']['limits']['max_project_bytes']==current_limit for entry in owner.objects.values())
        with store.db() as db:
            assert db.execute('SELECT COUNT(*) FROM input_capacity_reservations').fetchone()[0]==0
    finally:owner.close()
