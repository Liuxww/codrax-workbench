"""Large version metadata transforms stay outside real SQLite writer ownership."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import hashlib
from pathlib import Path
from threading import Barrier,Event,local
from types import SimpleNamespace
import time

import pytest

from test_workbench_inputs import environment
from test_version_release_contention import setup_release
from perfsage.workbench import inputs,version_release
from perfsage.workbench.inputs import UploadSink
from perfsage.workbench.storage import encode
from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.contracts import LIMITS


def download(store,job,name):
    sink=UploadSink(store,'project','user',name+'.sys',serialize_stream_writes=False)
    sink.reserve(8);sink.write(b'12345678')
    context=('version',job['id'],job['attempt'],encode(['selection',name]),'context','expected_content_verified')
    return sink,context


def test_large_metadata_json_transform_never_owns_sqlite_writer(environment,monkeypatch):
    store,job,keys,sources,lifecycle=setup_release(environment)
    with store.db() as db:
        row=db.execute("SELECT request,manifest FROM datasets WHERE id='version'").fetchone()
    request=json.loads(row['request']);manifest=json.loads(row['manifest'])
    request['version_groups']=[dict(selection_id='large',items=[dict(id=str(i),name='capture.sys',labels={'padding':'x'*256}) for i in range(4000)])]
    manifest['prepared_metadata']=dict(scopes=[dict(operation_name='scroll',evidence='x'*256) for i in range(4000)])
    with store.db(write=True) as db:
        db.execute("UPDATE datasets SET request=?,manifest=? WHERE id='version'",(encode(request),encode(manifest)))
    state=local();intervals=[];json_events=[]
    original_db=store.db;original_loads=json.loads;original_encode=encode
    @contextmanager
    def observed_db(write=False,**kwargs):
        started=None
        with original_db(write,**kwargs) as db:
            if write:state.writer=True;started=time.perf_counter()
            try:yield db
            finally:
                if write:state.writer=False
        if started is not None:intervals.append(time.perf_counter()-started)
    def transformed(kind):
        assert not getattr(state,'writer',False),'large JSON transform under global SQLite writer'
        json_events.append(kind)
        time.sleep(.02)  # Deterministic slow transform; never blocks another writer.
    def loads(value,*args,**kwargs):
        if isinstance(value,str) and len(value)>100000:transformed('decode')
        return original_loads(value,*args,**kwargs)
    def encoded(value):
        if isinstance(value,dict) and ('version_groups' in value or 'prepared_metadata' in value):transformed('encode')
        return original_encode(value)
    monkeypatch.setattr(store,'db',observed_db)
    monkeypatch.setattr(json,'loads',loads)
    monkeypatch.setattr(inputs,'encode',encoded)
    monkeypatch.setattr(version_release,'encode',encoded)
    sink,context=download(store,job,'c')
    sink.finish(version_context=context,cancelled=lambda:False)
    version_release.release_item(store,'version',keys['a'],job)
    assert json_events.count('decode')>=4 and json_events.count('encode')>=4
    assert len(intervals)==5  # durable reserve + publish + pending + byte refund + finalize.
    metrics=dict(request_bytes=len(row['request']),expanded_request_bytes=len(original_encode(request)),
                 expanded_manifest_bytes=len(original_encode(manifest)),writer_seconds=intervals,
                 transformed_outside_writer=len(json_events),transform_delay_s=.02)
    print('short_writer_measurement='+original_encode(metrics))
    with original_db() as db:latest=original_loads(db.execute("SELECT request FROM datasets WHERE id='version'").fetchone()[0])
    assert keys['b'] in latest['version_completed'] and encode(['selection','c']) in latest['version_completed']
    assert keys['a'] not in latest['version_completed']


def test_parallel_download_transfer_and_release_keep_every_new_source(environment):
    from perfsage.workbench.version_transfer import acquire_item
    store,job,keys,sources,lifecycle=setup_release(environment)
    barrier=Barrier(8)
    def provider_transfer(message,sink,cancelled):
        barrier.wait(timeout=10)  # All eight actual acquisition transfers overlap.
        sink.write(b'12345678')
    provider=SimpleNamespace(settings={},transfer=provider_transfer)
    group=dict(selection_id='selection',side='target',snapshot_id='snapshot',version_id='v1')
    def transfer(index):
        item=dict(id='new-%d'%index,name='download-%d.sys'%index,size=8,
                  sha256=hashlib.sha256(b'12345678').hexdigest(),revision='r1',kind='trace')
        return acquire_item(store,job,dict(id='version',creator='user'),dict(limits=LIMITS,sources=[]),
                            provider,group,item,'context','trace',lambda:False)['id']
    with ThreadPoolExecutor(max_workers=9) as pool:
        pending=[pool.submit(transfer,i) for i in range(8)]
        released=pool.submit(version_release.release_item,store,'version',keys['a'],job)
        added=[future.result(timeout=15) for future in pending]
        released.result(timeout=15)
    with store.db() as db:
        request=json.loads(db.execute("SELECT request FROM datasets WHERE id='version'").fetchone()[0])
        available={row[0] for row in db.execute('SELECT id FROM assets WHERE available=1')}
    assert set(request['version_completed'].values())==set(added)|{'b'}
    assert {row['asset_id'] for row in request['sources']}==set(added)|{'b'}
    assert available==set(added)|{'b'} and not Path(sources['a']['path']).exists()


@pytest.mark.parametrize('context_type',['version','link'])
def test_registration_cas_rebuilds_fresh_snapshot_before_single_file_publish(environment,monkeypatch,context_type):
    store,job,keys,sources,lifecycle=setup_release(environment)
    sink,context=download(store,job,'c');original=sink._registration_snapshot;calls=[]
    def snapshot(*args):
        result=original(*args);calls.append(True)
        if len(calls)==1:
            with store.db(write=True) as db:
                request=json.loads(db.execute("SELECT request FROM datasets WHERE id='version'").fetchone()[0])
                request['concurrent_metadata']='preserved'
                db.execute("UPDATE datasets SET request=? WHERE id='version'",(encode(request),))
        return result
    monkeypatch.setattr(sink,'_registration_snapshot',snapshot)
    sink.finish(**dict({'version_context':context} if context_type=='version' else {'dataset_context':context[:4]},
                       cancelled=lambda:False))
    with store.db() as db:request=json.loads(db.execute("SELECT request FROM datasets WHERE id='version'").fetchone()[0])
    assert len(calls)==2 and request['concurrent_metadata']=='preserved'
    assert sum(row['asset_id']==sink.asset_id for row in request['sources'])==1
    assert request['version_completed' if context_type=='version' else 'link_completed'][context[3]]==sink.asset_id


@pytest.mark.parametrize('phase',['mark','finalize'])
def test_release_cas_preserves_concurrent_request_and_manifest(environment,monkeypatch,phase):
    store,job,keys,sources,lifecycle=setup_release(environment)
    original=version_release.encode;changed=[]
    def encoded(value):
        result=original(value)
        trigger=(isinstance(value,dict) and
                 (bool(value.get('version_release_pending')) if phase=='mark' else value.get('version_metadata_only')))
        if trigger and not changed:
            changed.append(True)
            with store.db(write=True) as db:
                row=db.execute("SELECT request,manifest FROM datasets WHERE id='version'").fetchone()
                request=json.loads(row['request']);manifest=json.loads(row['manifest'])
                request['new_context']='must survive'
                manifest['unrelated_metadata']='must survive'
                db.execute("UPDATE datasets SET request=?,manifest=? WHERE id='version'",(original(request),original(manifest)))
        return result
    monkeypatch.setattr(version_release,'encode',encoded)
    version_release.release_item(store,'version',keys['a'],job)
    with store.db() as db:row=db.execute("SELECT request,manifest FROM datasets WHERE id='version'").fetchone()
    request=json.loads(row['request']);manifest=json.loads(row['manifest'])
    assert changed and request['new_context']=='must survive' and manifest['unrelated_metadata']=='must survive'
    assert request['version_completed']=={keys['b']:'b'}
    assert [row['asset_id'] for row in manifest['entries']]==['b']


@pytest.mark.parametrize('change',["cancel_requested=1","attempt=2"])
def test_fresh_attempt_cancel_fence_is_checked_after_json_work_before_rename(environment,monkeypatch,change):
    store,job,keys,sources,lifecycle=setup_release(environment)
    sink,context=download(store,job,'c');original=sink._registration_snapshot
    def snapshot(*args):
        result=original(*args)
        with store.db(write=True) as db:db.execute("UPDATE jobs SET "+change+" WHERE id='release-job'")
        return result
    monkeypatch.setattr(sink,'_registration_snapshot',snapshot)
    with pytest.raises(WorkbenchError,match='cancelled'):sink.finish(version_context=context,cancelled=lambda:False)
    assert not sink.destination.exists() and not sink.temporary.exists()
    with store.db() as db:assert db.execute('SELECT 1 FROM assets WHERE id=?',(sink.asset_id,)).fetchone() is None


def test_continuous_unguarded_snapshot_changes_are_bounded_and_retryable(environment,monkeypatch):
    store,job,keys,sources,lifecycle=setup_release(environment)
    sink,context=download(store,job,'c');original=sink._registration_snapshot;attempts=[]
    def snapshot(*args):
        result=original(*args);attempts.append(True)
        with store.db(write=True) as db:
            request=json.loads(db.execute("SELECT request FROM datasets WHERE id='version'").fetchone()[0])
            request['uncoordinated_revision']=len(attempts)
            db.execute("UPDATE datasets SET request=? WHERE id='version'",(encode(request),))
        return result
    monkeypatch.setattr(sink,'_registration_snapshot',snapshot)
    with pytest.raises(WorkbenchError,match='input_changed') as caught:
        sink.finish(version_context=context,cancelled=lambda:False)
    assert caught.value.retryable and len(attempts)==8
    assert not sink.destination.exists() and not sink.temporary.exists()
    with store.db() as db:
        request=json.loads(db.execute("SELECT request FROM datasets WHERE id='version'").fetchone()[0])
        assert db.execute('SELECT 1 FROM assets WHERE id=?',(sink.asset_id,)).fetchone() is None
    assert request['version_completed']=={keys[name]:name for name in ('a','b')}


def test_shared_reference_still_blocks_release_before_tombstone_or_unlink(environment):
    store,job,keys,sources,lifecycle=setup_release(environment)
    with store.db(write=True) as db:
        db.execute("INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES('other','project','user','ready','{}',0)")
        db.execute("INSERT INTO assets(id,dataset_id,project_id,name,storage_path,size,side,kind) VALUES('shared','other','project','a.sys',?,11,'target','trace')",(sources['a']['path'],))
    with pytest.raises(WorkbenchError,match='input_changed'):version_release.release_item(store,'version',keys['a'],job)
    assert Path(sources['a']['path']).exists()
    with store.db() as db:
        assert db.execute("SELECT available FROM assets WHERE id='a'").fetchone()[0]==1
        request=json.loads(db.execute("SELECT request FROM datasets WHERE id='version'").fetchone()[0])
    assert 'version_release_pending' not in request


@pytest.mark.parametrize('context_type',['version','link'])
@pytest.mark.parametrize('phase',['decode','encode'])
def test_paused_large_registration_json_allows_unrelated_writer(environment,monkeypatch,context_type,phase):
    store,job,keys,sources,lifecycle=setup_release(environment)
    with store.db() as db:
        request=json.loads(db.execute("SELECT request FROM datasets WHERE id='version'").fetchone()[0])
    request['version_groups']=[{'padding':'x'*200000}]
    with store.db(write=True) as db:
        db.execute("UPDATE datasets SET request=? WHERE id='version'",(encode(request),))
    entered,resume,admitted=Event(),Event(),Event();original_loads=json.loads;original_encode=inputs.encode
    def pause():
        if not entered.is_set():
            entered.set();assert resume.wait(8)
    def loads(value,*args,**kwargs):
        if phase=='decode' and isinstance(value,str) and len(value)>100000:pause()
        return original_loads(value,*args,**kwargs)
    def encoded(value):
        if phase=='encode' and isinstance(value,dict) and 'version_groups' in value:pause()
        return original_encode(value)
    monkeypatch.setattr(json,'loads',loads);monkeypatch.setattr(inputs,'encode',encoded)
    sink,context=download(store,job,'c')
    kwargs={'version_context':context} if context_type=='version' else {'dataset_context':context[:4]}
    def write():
        with store.db(write=True) as db:
            db.execute("INSERT INTO settings VALUES('json-writer-progress','true')")
            admitted.set()  # BEGIN IMMEDIATE and INSERT succeeded while JSON is paused.
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending=pool.submit(sink.finish,**kwargs,cancelled=lambda:False)
        try:
            assert entered.wait(5)
            writer=pool.submit(write)
            assert admitted.wait(5),'large JSON prevented unrelated SQLite writer admission'
        finally:resume.set()
        writer.result(timeout=30)  # Disk commit latency is independent of JSON ownership.
        pending.result(timeout=30)
    with store.db() as db:
        latest=original_loads(db.execute("SELECT request FROM datasets WHERE id='version'").fetchone()[0])
        assert db.execute("SELECT value FROM settings WHERE key='json-writer-progress'").fetchone()[0]=='true'
    expected=original_loads(original_encode(request))
    source=dict(asset_id=sink.asset_id,side=sink.side,kind=sink.kind)
    if context_type=='version':source['context_key']=context[4]
    expected.setdefault('sources',[]).append(source)
    expected.setdefault('version_completed' if context_type=='version' else 'link_completed',{})[context[3]]=sink.asset_id
    if context_type=='version':expected.setdefault('version_verification',{})[context[3]]=context[5]
    assert original_encode(latest)==original_encode(expected)


@pytest.mark.parametrize('context_type',['version','link'])
@pytest.mark.parametrize('initially_missing',[False,True])
def test_registration_revalidates_changed_missing_input_snapshot(environment,monkeypatch,context_type,initially_missing):
    store,job,keys,sources,lifecycle=setup_release(environment)
    def set_missing(missing):
        with store.db(write=True) as db:
            request=json.loads(db.execute("SELECT request FROM datasets WHERE id='version'").fetchone()[0])
            request['input_reconciliation']={'missing_asset_ids':['a'] if missing else []}
            db.execute("UPDATE datasets SET request=? WHERE id='version'",(encode(request),))
    set_missing(initially_missing)
    sink,context=download(store,job,'c');original=sink._registration_snapshot;calls=[]
    def snapshot(*args):
        result=original(*args);calls.append(True)
        if len(calls)==1:set_missing(not initially_missing)
        return result
    monkeypatch.setattr(sink,'_registration_snapshot',snapshot)
    kwargs={'version_context':context} if context_type=='version' else {'dataset_context':context[:4]}
    if initially_missing:
        sink.finish(**kwargs,cancelled=lambda:False)
        assert sink.destination.exists()
    else:
        with pytest.raises(WorkbenchError) as caught:
            sink.finish(**kwargs,cancelled=lambda:False)
        assert caught.value.code=='input_missing'
        assert not sink.destination.exists() and not sink.temporary.exists()
        with store.db() as db:
            assert db.execute('SELECT 1 FROM assets WHERE id=?',(sink.asset_id,)).fetchone() is None
    assert len(calls)==2


@pytest.mark.parametrize('context_type',['version','link'])
@pytest.mark.parametrize('status',['deleting','deletion_failed','deleted'])
def test_registration_checks_fresh_deletion_status_without_request_change(environment,monkeypatch,context_type,status):
    store,job,keys,sources,lifecycle=setup_release(environment)
    sink,context=download(store,job,'c');original=sink._registration_snapshot
    def snapshot(*args):
        result=original(*args)
        with store.db(write=True) as db:db.execute("UPDATE datasets SET status=? WHERE id='version'",(status,))
        return result
    monkeypatch.setattr(sink,'_registration_snapshot',snapshot)
    kwargs={'version_context':context} if context_type=='version' else {'dataset_context':context[:4]}
    with pytest.raises(WorkbenchError,match='dataset_deleted'):
        sink.finish(**kwargs,cancelled=lambda:False)
    assert not sink.destination.exists() and not sink.temporary.exists()
    with store.db() as db:
        assert db.execute('SELECT 1 FROM assets WHERE id=?',(sink.asset_id,)).fetchone() is None
