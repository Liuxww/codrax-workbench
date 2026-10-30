"""Version Trace completion is file-only after one task-level admission."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
import hashlib

import pytest

from test_workbench_inputs import environment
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
        assert db.execute('SELECT COUNT(*) FROM input_capacity_reservations').fetchone()[0]==1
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


def test_repeated_admission_does_not_double_charge(environment):
    store,_=environment;job,entries=setup(store,2)
    files.admit(store,job,entries)
    files.acquire(store,entries[0],provider(),lambda:False)
    files.admit(store,job,entries)
    with store.db() as db:
        assert db.execute('SELECT reserved_bytes FROM input_capacity_projects').fetchone()[0]==sum(e['item']['size'] for e in entries)


def test_selected_trace_count_is_checked_before_admission(environment):
    store,_=environment;job,entries=setup(store,2)
    entries[0]['request']['limits']['max_files']=1
    with pytest.raises(WorkbenchError,match='file_limit_exceeded'):files.admit(store,job,entries)
    with store.db() as db:
        assert db.execute('SELECT COUNT(*) FROM input_capacity_reservations').fetchone()[0]==0


def test_task_exit_settles_unused_budget_and_does_not_refund_new_owner(environment):
    store,_=environment;job,entries=setup(store,2)
    allocations=files.admit(store,job,entries)
    files.acquire(store,entries[0],provider(),lambda:False)
    files.settle(store,allocations)
    with store.db() as db:
        assert db.execute('SELECT reserved_bytes FROM input_capacity_projects').fetchone()[0]==entries[0]['item']['size']
    files.admit(store,job,entries)
    with store.db(write=True) as db:
        db.execute('UPDATE input_capacity_reservations SET owner_pid=owner_pid+1')
    files.settle(store,allocations)
    with store.db() as db:
        assert db.execute('SELECT reserved_bytes FROM input_capacity_projects').fetchone()[0]==sum(e['item']['size'] for e in entries)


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


def test_explicit_release_removes_cache_and_refunds_directory_budget(environment):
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
        with ThreadPoolExecutor(max_workers=1) as pool:
            with store.db(write=True):
                sources=pool.submit(owner.acquire,owner.sources,lambda:None).result(timeout=5)
        assert sources[0]['status']=='observed'
        assert sources[0]['acquired_ref'] and not sources[0].get('acquired_asset_id')
        run=tmp_path/'analysis';run.mkdir()
        assets,_=prepare_sources(run,'unit',sources,max_trace_bytes=1024*1024,event_names=[],
            trace_conversion=None,trace_streamer=None,cancelled=lambda:False)
        request=_request(dict(run_id='run',config=config,sources=sources),'unit','fp',native_unit.implementation_identity())
        if config.get('frame_fact_window_ms') is not None:
            request['frame_fact_window_ms']=config['frame_fact_window_ms']
        outcome=native_unit.execute(dict(request,input_assets=assets),cancelled=lambda:False)
        assert outcome['analysis']['sources'][0]['status']=='observed'
    finally:owner.close()
