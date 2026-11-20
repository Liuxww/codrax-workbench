"""Quota projection, constant-work publication and actual crashed writers."""
from concurrent.futures import ProcessPoolExecutor,ThreadPoolExecutor
import json
import multiprocessing
import os
from pathlib import Path
import subprocess
import sys

import pytest
from test_workbench_inputs import environment
from perfsage.workbench.storage import SCHEMA_VERSION,Store
from perfsage.workbench.inputs import UploadSink
from perfsage.workbench import input_capacity as capacity
from perfsage.workbench.contracts import WorkbenchError


def totals(store):
    with store.db() as db:
        row=capacity.snapshot(db,'project')
        return row['used_bytes'],row['reserved_bytes'],row['available_files']


def test_reserve_publish_cancel_are_balanced(environment):
    store,_=environment;limits=dict(max_project_bytes=100,max_upload_bytes=100)
    a=UploadSink(store,'project','user','a.sys',limits=limits,serialize_stream_writes=False)
    b=UploadSink(store,'project','user','b.sys',limits=limits,serialize_stream_writes=False)
    a.reserve(80)
    assert totals(store)==(0,80,0)
    with pytest.raises(WorkbenchError,match='capacity_exceeded'):b.reserve(30)
    a.abort();b.reserve(30);b.write(b'x'*30)
    assert totals(store)==(0,30,0)
    b.finish();assert totals(store)==(30,0,1)


@pytest.mark.parametrize('count',[0,1000,4000,32000])
def test_known_size_hot_path_does_not_scan_files_assets_or_json(environment,monkeypatch,count):
    store,_=environment;directory=store.project_dir('project')/'uploads';directory.mkdir()
    with store.db(write=True) as db:
        db.execute("INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES('old','project','user','ready','{}',0)")
        db.executemany("INSERT INTO assets(id,dataset_id,project_id,name,storage_path,size,side) VALUES(?,'old','project','old.sys',?,1,'target')",
                       ((f'old-{i}',str(store.root/'historical'/f'{i}.sys')) for i in range(count)))
    def forbidden(*args,**kwargs):raise AssertionError('quota hot path performed a census')
    monkeypatch.setattr(UploadSink,'_disk_usage',forbidden)
    monkeypatch.setattr(Path,'iterdir',forbidden)
    monkeypatch.setattr(UploadSink,'_capacity_guard',forbidden,raising=False)
    sink=UploadSink(store,'project','user','new.sys',serialize_stream_writes=False)
    sink.reserve(8);sink.write(b'12345678');sink.finish()
    assert totals(store)==(count+8,0,count+1)


def _reserve_process(root,index):
    store=Store(root)
    sink=UploadSink(store,'project','user',f'{index}.sys',limits=dict(max_project_bytes=100,max_upload_bytes=100),serialize_stream_writes=False)
    try:
        sink.reserve(30);sink.stream.close();return True
    except WorkbenchError:
        sink.abort();return False


def test_multiple_processes_cannot_overcommit_and_dead_owners_recover(environment):
    store,_=environment
    with ProcessPoolExecutor(max_workers=4,mp_context=multiprocessing.get_context('spawn')) as pool:
        results=list(pool.map(_reserve_process,[str(store.root)]*8,range(8)))
    assert sum(results)==3 and totals(store)==(0,90,0)
    capacity.recover_stopped_writers(store)
    assert totals(store)==(0,0,0)


@pytest.mark.parametrize('window',['part','renamed','zip'])
def test_process_crash_keeps_charge_until_owned_bytes_are_removed(environment,window):
    store,_=environment
    script='''
import os,sys
from pathlib import Path
from perfsage.workbench.storage import Store
from perfsage.workbench.inputs import UploadSink
store=Store(sys.argv[1]);sink=UploadSink(store,'project','user','crashed.sys',serialize_stream_writes=False)
if sys.argv[2]=='zip':
    stage=sink.directory/'zip-crash-test';stage.mkdir();(stage/'member.sys').write_bytes(b'zip-bytes')
    sink.capacity_cleanup=stage
sink.reserve(80);sink.write(b'12345678');sink.stream.close()
if sys.argv[2]=='renamed':os.replace(sink.temporary,sink.destination)
os._exit(23)
'''
    result=subprocess.run([sys.executable,'-B','-c',script,str(store.root),window],env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'),capture_output=True)
    assert result.returncode==23,result.stderr
    assert totals(store)==(0,80,0)
    Store(store.root).initialize()
    assert totals(store)==(0,0,0)
    assert not list((store.project_dir('project')/'uploads').iterdir())


def test_live_owner_and_persistent_http_promise_are_never_expired(environment):
    store,_=environment
    live=UploadSink(store,'project','user','live.sys',serialize_stream_writes=False);live.reserve(8)
    saved=UploadSink(store,'project','user','http.sys',serialize_stream_writes=False);saved.capacity_persistent=True;saved.reserve(8)
    with store.db(write=True) as db:
        db.execute('UPDATE input_capacity_reservations SET owner_pid=99999999,owner_identity=? WHERE part_path=?',('dead',capacity.key(saved.temporary)))
    Store(store.root).initialize()
    assert totals(store)==(0,16,0) and live.temporary.exists() and saved.temporary.exists()
    live.abort();saved.abort();assert totals(store)==(0,0,0)


def test_live_external_writer_survives_worker_abort_until_process_stops(environment):
    store,_=environment;sink=UploadSink(store,'project','user','external.sys',serialize_stream_writes=False)
    sink.reserve(8);sink.write(b'12345678');sink.prepare_external(8)
    process=subprocess.Popen([sys.executable,'-B','-c','import sys;sys.stdin.buffer.read()'],stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=os.name!='nt',
        creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
    try:
        sink.bind_external(process.pid)
        sink.abort();capacity.recover_stopped_writers(store)
        assert sink.temporary.exists() and totals(store)==(0,8,0)
        process.stdin.close();process.wait(timeout=10)
        capacity.recover_stopped_writers(store)
        assert not sink.temporary.exists() and totals(store)==(0,0,0)
    finally:
        if process.poll() is None:process.terminate();process.wait(timeout=10)


def test_unconfirmed_tool_handoff_never_refunds_or_unlinks_on_worker_abort(environment):
    store,_=environment
    sink=UploadSink(store,'project','user','handoff.sys',serialize_stream_writes=False)
    sink.prepare_external(8)
    code="import sys;sys.stdin.buffer.read(1);f=open(sys.argv[1],'r+b');f.write(b'12345678');f.close()"
    process=subprocess.Popen([sys.executable,'-B','-c',code,str(sink.temporary)],stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=os.name!='nt',
        creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
    try:
        # Crash/cancellation can occur after spawn but before bind_external.
        sink.external_finished(aborting=True)
        sink.abort();capacity.recover_stopped_writers(store)
        assert sink.temporary.exists() and totals(store)==(0,8,0)
        process.stdin.write(b'x');process.stdin.close()
        assert process.wait(timeout=10)==0
        assert sink.temporary.read_bytes()==b'12345678'
        capacity.recover_stopped_writers(store)
        assert totals(store)==(0,8,0)  # Unknown handoff needs explicit confirmation.
    finally:
        if process.poll() is None:process.terminate();process.wait(timeout=10)


def test_abort_unlink_failure_keeps_quota_and_has_explicit_cleanup_retry(environment,monkeypatch):
    store,_=environment
    sink=UploadSink(store,'project','user','cleanup.sys',serialize_stream_writes=False);sink.reserve(8);sink.write(b'12345678')
    unlink=Path.unlink
    def fail(path,*args,**kwargs):
        if path==sink.temporary:raise PermissionError('synthetic unlink failure')
        return unlink(path,*args,**kwargs)
    with monkeypatch.context() as m:
        m.setattr(Path,'unlink',fail)
        with pytest.raises(PermissionError):sink.abort()
        assert totals(store)==(0,8,0)
    capacity.recover_stopped_writers(store)
    assert totals(store)==(0,0,0) and not sink.temporary.exists()


def test_abort_after_commit_boundary_never_removes_registered_bytes(environment):
    store,_=environment;sink=UploadSink(store,'project','user','committed.sys')
    sink.write(b'committed');sink.finish()
    sink.closed=False  # Interrupt between SQL commit and the local closed flag.
    sink.abort()
    assert sink.destination.read_bytes()==b'committed' and totals(store)==(9,0,1)


def test_shared_path_is_charged_once_and_failed_deletion_retains_disk_bytes(environment):
    store,_=environment;sink=UploadSink(store,'project','user','shared.sys');sink.write(b'abc');first=sink.finish()
    with store.db(write=True) as db:
        db.execute("INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES('alias','project','user','ready','{}',0)")
        db.execute("INSERT INTO assets(id,dataset_id,project_id,name,storage_path,size,side) VALUES('alias','alias','project','shared.sys',?,3,'target')",(str(sink.destination),))
    assert totals(store)==(3,0,2)
    with store.db(write=True) as db:
        db.execute('UPDATE datasets SET status=? WHERE id=?',('deletion_failed',first['id']))
        db.execute('UPDATE assets SET available=0')
    assert totals(store)==(3,0,0)
    sink.destination.unlink();capacity.forget_removed(store,[sink.destination])
    assert totals(store)==(0,0,0)


def test_schema7_census_preserves_legacy_promises_and_unknown_owned_files(environment):
    store,_=environment;directory=store.project_dir('project')/'uploads';directory.mkdir()
    with store.db(write=True) as db:capacity.restore_legacy(db)
    (directory/'orphan.sys').write_bytes(b'123')
    (directory/'old.part').write_bytes(b'12345')
    (directory/'old.part.capacity.json').write_text('12')
    Store(store.root).initialize()
    assert totals(store)==(3,12,0)
    with store.db() as db:assert db.execute('PRAGMA user_version').fetchone()[0]==SCHEMA_VERSION


def test_rollback_exports_live_sql_promises_for_schema7(environment):
    store,_=environment;sink=UploadSink(store,'project','user','rollback.sys',serialize_stream_writes=False)
    sink.reserve(80);sink.write(b'12345678');sink.stream.close()
    with store.db(write=True) as db:capacity.restore_legacy(db)
    assert int(sink.reservation.read_text())==80
    Store(store.root).initialize();assert totals(store)==(0,80,0)


def test_missing_input_projection_is_updated_by_request_writer(environment):
    store,_=environment
    with store.db(write=True) as db:
        db.execute("INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES('missing','project','user','ready','{}',0)")
        db.execute('UPDATE datasets SET request=? WHERE id=?',(json.dumps(dict(input_reconciliation=dict(missing_asset_ids=['x']))),'missing'))
        assert db.execute("SELECT missing_inputs FROM input_capacity_dataset_state WHERE dataset_id='missing'").fetchone()[0]==1


@pytest.mark.parametrize('full',[True,False])
def test_backup_restore_preserves_or_cancels_chunk_promise_without_touching_source(environment,tmp_path,full):
    import hashlib
    from perfsage.workbench.upload_sessions import UploadSessions,CHUNK_SIZE
    from perfsage.workbench.contracts import LIMITS
    from perfsage.workbench.operations import backup,restore
    store,_=environment;payload=b'x'*(CHUNK_SIZE*2);digest=hashlib.sha256(payload).hexdigest()
    session=UploadSessions(store,LIMITS).begin('project','user','resume.sys',len(payload),digest)
    sessions=UploadSessions(store,LIMITS);first=payload[:CHUNK_SIZE]
    sessions.put(session['session_id'],'project','user',0,first,hashlib.sha256(first).hexdigest())
    archive=tmp_path/'before.zip';backup(store,archive,full=full)
    clone=tmp_path/'clone';restore(archive,clone);restored=Store(clone).initialize()
    assert totals(store)==(0,len(payload),0)
    target=UploadSessions(restored,LIMITS)
    if full:
        assert totals(restored)==(0,len(payload),0)
        assert target.status(session['session_id'],'project','user')['received']==[0]
        second=payload[CHUNK_SIZE:]
        target.put(session['session_id'],'project','user',1,second,hashlib.sha256(second).hexdigest())
        target.complete(session['session_id'],'project','user',lambda:False)
        assert totals(restored)==(len(payload),0,1)
    else:
        assert totals(restored)==(0,0,0) and target.listing('project','user')['items']==[]
        assert target.begin('project','user','resume.sys',len(payload),digest)['session_id']!=session['session_id']
