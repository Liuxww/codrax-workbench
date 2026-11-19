"""Analysis-time completion stays small despite large frozen version selections."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
from threading import Barrier
import time
from types import SimpleNamespace

import pytest
from test_workbench_inputs import environment
from test_version_release_contention import setup_release
from perfsage.workbench.inputs import UploadSink
from perfsage.workbench.storage import Store,encode
from perfsage.workbench.contracts import LIMITS,WorkbenchError
from perfsage.workbench.version_transfer import acquire_item
from perfsage.workbench.version_trace_receipts import restore_legacy


def selection(environment, *, large=False):
    store,job,*_=setup_release(environment)
    with store.db() as db:
        request=json.loads(db.execute("SELECT request FROM datasets WHERE id='version'").fetchone()[0])
    request.update(limits=LIMITS,version_download_mode='on_analysis')
    if large:
        request['version_groups']=[dict(items=[dict(id=str(i),padding='x'*128) for i in range(32000)])]
    with store.db(write=True) as db:
        db.execute("UPDATE datasets SET request=? WHERE id='version'",(encode(request),))
    return store,job,request


def sink_for(store,job,index):
    sink=UploadSink(store,'project','user','trace-%s.sys'%index,serialize_stream_writes=False)
    sink.reserve(8);sink.write(b'12345678')
    context=('version',job['id'],job['attempt'],encode(['selection',str(index)]),'context','expected_content_verified')
    return sink,context


def test_43_parallel_finishes_never_read_back_or_update_large_request(environment,monkeypatch):
    store,job,request=selection(environment,large=True)
    # 32k existing registrations plus a multi-MB frozen selection, without Trace bytes.
    with store.db(write=True) as db:
        db.executemany('INSERT INTO assets(id,dataset_id,project_id,name,storage_path,size,side,kind) '
                       "VALUES(?,'version','project','old.sys',?,1,'target','trace')",
                       ((f'old-{i}',str(store.root/'historical'/f'{i}.sys')) for i in range(32000)))
    sinks=[sink_for(store,job,i) for i in range(43)]
    barrier=Barrier(43);original_db=store.db;writes=[];seconds=[]
    @contextmanager
    def observed_db(write=False,**kwargs):
        with original_db(write=write,**kwargs) as db:
            statements=[]
            db.set_trace_callback(statements.append)
            started=time.perf_counter()
            yield db
            if write:
                writes.extend(statements)
        if write:seconds.append(time.perf_counter()-started)
    monkeypatch.setattr(store,'db',observed_db)
    def forbidden(*args):raise AssertionError('analysis finish rebuilt the frozen dataset request')
    monkeypatch.setattr(UploadSink,'_registration_snapshot',forbidden)
    def finish(pair):
        sink,context=pair;barrier.wait(timeout=30)
        return sink.finish(version_context=context,version_trace=True,cancelled=lambda:False)
    with ThreadPoolExecutor(max_workers=43) as pool:
        accepted=list(pool.map(finish,sinks))
    assert not any('UPDATE datasets SET request' in sql or 'SELECT status,request' in sql for sql in writes)
    with original_db() as db:
        assert db.execute("SELECT request FROM datasets WHERE id='version'").fetchone()[0]==encode(request)
        assert db.execute('SELECT COUNT(*) FROM version_trace_receipts').fetchone()[0]==43
        assert len({row['asset_id'] for row in accepted})==43
        assert db.execute('PRAGMA foreign_key_check').fetchall()==[]
    print('receipt_publication_measurement='+encode(dict(concurrency=43,existing_assets=32002,
        request_bytes=len(encode(request).encode()),writer_seconds=seconds)))
    # Persisted receipts survive a new Store and can be rolled back offline.
    restarted=Store(store.root).initialize()
    with restarted.db(write=True) as db:assert restore_legacy(db)==43
    with restarted.db() as db:
        restored=json.loads(db.execute("SELECT request FROM datasets WHERE id='version'").fetchone()[0])
        assert len(restored['version_completed'])==45
        assert db.execute('PRAGMA user_version').fetchone()[0]==6


@pytest.mark.parametrize('change,code',[("cancel_requested=1",'cancelled'),("attempt=2",'cancelled')])
def test_fresh_job_fence_rolls_back_receipt_and_owned_bytes(environment,change,code):
    store,job,_=selection(environment)
    sink,context=sink_for(store,job,'cancelled')
    with store.db(write=True) as db:db.execute("UPDATE jobs SET "+change+" WHERE id='release-job'")
    with pytest.raises(WorkbenchError,match=code):sink.finish(version_context=context,version_trace=True)
    assert not sink.temporary.exists() and not sink.destination.exists() and not sink.reservation.exists()
    with store.db() as db:assert db.execute('SELECT COUNT(*) FROM version_trace_receipts').fetchone()[0]==0


@pytest.mark.parametrize('state',['deleting','deleted','deletion_failed'])
def test_dataset_delete_fence_prevents_new_receipt(environment,state):
    store,job,_=selection(environment);sink,context=sink_for(store,job,state)
    with store.db(write=True) as db:db.execute("UPDATE datasets SET status=? WHERE id='version'",(state,))
    with pytest.raises(WorkbenchError,match='dataset_deleted'):sink.finish(version_context=context,version_trace=True)
    assert not sink.destination.exists()


def test_duplicate_publish_preserves_first_asset_and_cleanup_is_atomic(environment):
    store,job,_=selection(environment)
    first,context=sink_for(store,job,'same');second,_=sink_for(store,job,'second')
    accepted=first.finish(version_context=context,version_trace=True)
    with pytest.raises(WorkbenchError,match='input_changed'):second.finish(version_context=context,version_trace=True)
    assert first.destination.read_bytes()==b'12345678' and not second.destination.exists()
    with store.db() as db:
        assert db.execute('SELECT asset_id FROM version_trace_receipts').fetchone()[0]==accepted['asset_id']
        assert not db.execute('SELECT 1 FROM assets WHERE id=?',(second.asset_id,)).fetchone()


def test_acquisition_reuses_persisted_receipt_without_loading_dataset_json(environment,monkeypatch):
    store,job,request=selection(environment);group=dict(selection_id='selection',side='target',snapshot_id='s',version_id='v')
    item=dict(id='object',name='object.sys',kind='trace',size=8,revision='r',sha256=hashlib.sha256(b'12345678').hexdigest())
    calls=[]
    def transfer(message,sink,cancelled):calls.append(True);sink.write(b'12345678')
    provider=SimpleNamespace(settings={},transfer=transfer)
    def acquire():return acquire_item(store,job,dict(id='version',creator='user'),request,provider,group,item,'context','trace',lambda:False,version_trace=True)
    accepted=acquire();assert len(calls)==1
    # The legacy read path must not be needed to find a new-format receipt.
    original_db=store.db
    @contextmanager
    def observed_db(write=False,**kwargs):
        with original_db(write=write,**kwargs) as db:
            statements=[];db.set_trace_callback(statements.append)
            yield db
            assert not any('SELECT request FROM datasets' in sql for sql in statements)
    monkeypatch.setattr(store,'db',observed_db)
    assert acquire()['id']==accepted['id'] and len(calls)==1


def test_quota_is_still_checked_before_receipt_publication(environment):
    store,job,_=selection(environment);sink,context=sink_for(store,job,'quota')
    sink.limits=dict(sink.limits,max_project_bytes=1)
    with pytest.raises(WorkbenchError,match='capacity_exceeded'):sink.finish(version_context=context,version_trace=True)
    with store.db() as db:assert db.execute('SELECT COUNT(*) FROM version_trace_receipts').fetchone()[0]==0
    assert not sink.temporary.exists() and not sink.destination.exists()


def test_sql_capacity_aggregate_matches_existing_path_deduplication(environment):
    from perfsage.workbench.local_input_inventory import project_asset_sizes
    store,job,_=selection(environment);directory=store.project_dir('project')/'uploads'
    samples=[('direct',directory/'direct.sys',3,None,1),
             ('nested',directory/'expanded'/'nested.sys',5,None,1),
             ('alias',directory/'expanded'/'nested.sys',7,None,1),
             ('outside',store.root/'other'/'file.sys',11,None,1),
             ('shared',store.root/'shared.sys',23,'root',1),
             ('unavailable',store.root/'gone.sys',29,None,0)]
    with store.db(write=True) as db:
        for name,path,size,root,available in samples:
            db.execute('INSERT INTO assets(id,dataset_id,project_id,name,storage_path,size,side,kind,root_id,available) '
                       "VALUES(?,'version','project',?,?,?,'target','trace',?,?)",
                       (name,name+'.sys',str(path),size,root,available))
    for state in ('ready','deleting','deletion_failed','cleanup_pending','cleaned'):
        with store.db(write=True) as db:db.execute("UPDATE datasets SET status=? WHERE id='version'",(state,))
        with store.db() as db:
            expected=sum(size for path,size in project_asset_sizes(db,'project').items() if Path(path).parent!=directory)
            actual=db.execute('SELECT COALESCE(SUM(asset_bytes),0) FROM input_capacity_paths WHERE project_id=?',('project',)).fetchone()[0]
            assert actual==expected


@pytest.mark.parametrize('trace_path,expected_locator',[
    (None,'capture/link.sys'),
    ('obs://traces/capture/link trace.sys','obs://traces/capture/link%20trace.sys'),
])
def test_report_links_include_new_indexed_completion(environment,trace_path,expected_locator):
    from perfsage.workbench.trace_links import save_download_links,report_projection
    store,job,request=selection(environment);sink,context=sink_for(store,job,'link')
    item=dict(id='link',kind='trace',file_path='capture/link.sys')
    if trace_path:item['trace_path']=trace_path
    request['version_groups']=[dict(selection_id='selection',items=[item])]
    direct=dict(base_url='https://files.example/root/')
    with store.db(write=True) as db:
        db.execute("UPDATE datasets SET request=? WHERE id='version'",(encode(request),))
        db.execute("INSERT INTO settings VALUES('version-provider',?)",(encode(dict(download=direct)),))
        db.execute("INSERT INTO settings VALUES('trace-open-url-prefix',?)",(encode('https://viewer.example/?trace='),))
    accepted=sink.finish(version_context=context,version_trace=True)
    save_download_links(store,job,dict(dataset_ids=['version']),
                        [dict(asset_id=accepted['asset_id'],path=str(sink.destination),name=sink.name)])
    _,project=report_projection(store,job['id'])
    projected=project(dict(trace_url=sink.destination.resolve().as_uri()))
    assert projected['trace_url']=='https://viewer.example/?trace='+expected_locator
