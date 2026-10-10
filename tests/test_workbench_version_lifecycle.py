"""Global disk lease, safe managed cleanup and retained recovery inputs."""
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from perfsage.workbench.storage import Store, encode, audit
from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.version_lifecycle import claim, owner, check_job, cleanup_finished, temporary_prefix


@pytest.fixture
def store(tmp_path):
    store = Store(tmp_path).initialize()
    with store.db(write=True) as db:
        for value in ('1', '2'):
            db.execute('INSERT INTO users(id,username,password_hash) VALUES(?,?,?)', ('u'+value, 'user'+value, 'unused'))
            db.execute('INSERT INTO projects(id,name,created) VALUES(?,?,?)', ('p'+value, 'project'+value, time.time()))
    return store


def dataset(store, name='v1', project='p1', policy=True):
    request = {'version_groups': [{'selection_id': 'target-1'}]}
    if policy:request['version_cleanup_policy'] = 'after_completed_analysis'
    with store.db(write=True) as db:
        db.execute('INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES(?,?,?,?,?,?)',
                   (name, project, 'u1', 'ready', encode(request), time.time()))


def job(store, status, kind='analysis', name='j1', dataset_id='v1'):
    request = {'dataset_ids': [dataset_id]} if kind == 'analysis' else {}
    with store.db(write=True) as db:
        db.execute('INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,dataset_id,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                   (name, 'p1', 'u1', kind, name, name, encode(request), status, dataset_id if kind == 'prepare' else None, time.time(), time.time()))


def asset(store, name='a1'):
    path = store.root/'projects/p1/uploads'/(name+'.ftrace')
    path.parent.mkdir(parents=True, exist_ok=True);path.write_bytes(b'synthetic')
    with store.db(write=True) as db:
        db.execute('INSERT INTO assets(id,dataset_id,project_id,name,storage_path,size,side) VALUES(?,?,?,?,?,?,?)',
                   (name, 'v1', 'p1', name, str(path), path.stat().st_size, 'target'))
    return path


def test_global_claim_is_atomic_across_projects_and_threads(store):
    def admit(number):
        with store.db(write=True) as db:
            if owner(db):return False
            db.execute('INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES(?,?,?,?,?,?)',
                       ('v'+number, 'p'+number, 'u'+number, 'accepted', encode({'version_groups':[{}]}), time.time()))
            claim(db, 'v'+number)
            return True
    with ThreadPoolExecutor(2) as pool:results=list(pool.map(admit, ('1','2')))
    assert sorted(results)==[False,True]
    with store.db() as db:assert db.execute('SELECT COUNT(*) FROM datasets').fetchone()[0]==1


def test_complementary_version_ingestion_does_not_wait_for_analysis(store):
    dataset(store,'v1');dataset(store,'v2')
    with store.db(write=True) as db:
        for name,side in [('v1','target'),('v2','baseline')]:
            db.execute('UPDATE datasets SET request=? WHERE id=?',(encode({'version_groups':[{'side':side}]}),name))
        claim(db,'v1')
    job(store,'running',dataset_id='v1')
    with store.db(write=True) as db:
        check_job(db,'prepare',{},dataset_id='v2')
        with pytest.raises(WorkbenchError,match='version_capacity_busy'):check_job(db,'prepare',{},dataset_id='v1')


def test_completed_analysis_cleans_only_owned_inputs_and_retains_history(store):
    dataset(store);job(store,'completed');path=asset(store)
    report=store.root/'report.html';report.write_text('published result')
    ordinary=path.parent/'ordinary.part';ordinary.write_bytes(b'keep')
    orphan=path.parent/(temporary_prefix('v1')+'crashed.part');orphan.write_bytes(b'partial')
    cleanup_finished(store)
    assert not path.exists() and not orphan.exists() and ordinary.exists() and report.exists()
    with store.db() as db:
        assert owner(db) is None
        assert db.execute('SELECT status FROM datasets').fetchone()[0]=='cleaned'
        assert db.execute('SELECT available FROM assets').fetchone()[0]==0
        assert db.execute('SELECT status FROM jobs').fetchone()[0]=='completed'
        assert db.execute("SELECT COUNT(*) FROM audit WHERE action='version.inputs_cleaned'").fetchone()[0]==1
    cleanup_finished(store)  # Idempotent recovery after cleanup commit.


@pytest.mark.parametrize('status',['queued','running','stopping','recovery_required','failed','partial'])
def test_unfinished_and_recoverable_jobs_keep_disk_lease(store,status):
    dataset(store);job(store,status);path=asset(store)
    cleanup_finished(store)
    assert path.exists()
    with store.db() as db:assert owner(db)=='v1'
    with store.db(write=True) as db:
        with pytest.raises(WorkbenchError):claim(db,'v2')


def test_prepared_data_waiting_for_analysis_still_occupies_capacity(store):
    dataset(store);job(store,'completed',kind='prepare');path=asset(store)
    cleanup_finished(store);assert path.exists()
    with store.db(write=True) as db:
        check_job(db,'analysis',{'dataset_ids':['v1']})
    job(store,'queued',name='j2')
    with store.db(write=True) as db:
        with pytest.raises(WorkbenchError,match='version_capacity_busy'):check_job(db,'analysis',{'dataset_ids':['v1']})
        check_job(db,'analysis',{'dataset_ids':['v1']},ignore_job='j2')


def test_shutdown_cancellation_is_not_explicit_discard(store):
    dataset(store);job(store,'cancelled',kind='prepare');path=asset(store)
    cleanup_finished(store);assert path.exists()
    with store.db(write=True) as db:audit(db,'u1','job.cancel','j1','p1')
    cleanup_finished(store);assert not path.exists()


def test_cleanup_waits_for_process_exit(store,monkeypatch):
    dataset(store);job(store,'completed');path=asset(store)
    with store.db(write=True) as db:db.execute("UPDATE jobs SET pid=123,start_identity='alive'")
    monkeypatch.setattr('perfsage.workbench.processes.process_alive',lambda *args:True)
    cleanup_finished(store);assert path.exists()
    monkeypatch.setattr('perfsage.workbench.processes.process_alive',lambda *args:False)
    cleanup_finished(store);assert not path.exists()


def test_old_cancel_does_not_discard_resumed_task_after_shutdown(store):
    dataset(store);job(store,'cancelled',kind='prepare');path=asset(store)
    with store.db(write=True) as db:
        audit(db,'u1','job.cancel','j1','p1')
        audit(db,'u1','job.resume','j1','p1')
    cleanup_finished(store);assert path.exists()
    with store.db(write=True) as db:audit(db,'u1','job.cancel','j1','p1')
    cleanup_finished(store);assert not path.exists()


def test_failed_unlink_keeps_lease_and_retries_missing_files(store,monkeypatch):
    dataset(store);job(store,'completed');first=asset(store);second=asset(store,'a2')
    original=Path.unlink
    def unlink(path,*args,**kwargs):
        if path==second:raise PermissionError('synthetic busy file')
        return original(path,*args,**kwargs)
    monkeypatch.setattr(Path,'unlink',unlink)
    cleanup_finished(store)
    assert not first.exists() and second.exists()
    with store.db() as db:
        assert owner(db)=='v1'
        assert json.loads(db.execute('SELECT request FROM datasets').fetchone()[0])['version_cleanup']['status']=='failed'
    monkeypatch.setattr(Path,'unlink',original)
    cleanup_finished(store);assert not second.exists()
    with store.db() as db:assert owner(db) is None


def test_escape_path_is_never_deleted(store):
    dataset(store);job(store,'completed');path=asset(store)
    outside=store.root/'outside.ftrace';outside.write_bytes(b'keep')
    with store.db(write=True) as db:db.execute('UPDATE assets SET storage_path=?',(str(outside),))
    cleanup_finished(store);assert outside.exists() and path.exists()
    with store.db() as db:assert owner(db)=='v1'


def test_crash_mid_cleanup_keeps_persistent_tombstone_until_retry(store,monkeypatch):
    dataset(store);job(store,'completed');first=asset(store);second=asset(store,'a2')
    original=Path.unlink
    def unlink(path,*args,**kwargs):
        if path==second:raise SystemExit('synthetic cleanup crash')
        return original(path,*args,**kwargs)
    monkeypatch.setattr(Path,'unlink',unlink)
    with pytest.raises(SystemExit):cleanup_finished(store)
    assert not first.exists() and second.exists()
    with store.db(write=True) as db:
        assert owner(db)=='v1'
        assert db.execute('SELECT status FROM datasets').fetchone()[0]=='cleanup_pending'
        assert all(row[0]==0 for row in db.execute('SELECT available FROM assets'))
        with pytest.raises(WorkbenchError,match='version_data_cleaned'):check_job(db,'analysis',{'dataset_ids':['v1']})
    monkeypatch.setattr(Path,'unlink',original)
    cleanup_finished(store)
    assert not second.exists()
    with store.db() as db:assert owner(db) is None


def test_old_retained_data_requires_explicit_release(store):
    dataset(store,policy=False);job(store,'completed');path=asset(store)
    cleanup_finished(store);assert path.exists()
    with store.db(write=True) as db:
        request=json.loads(db.execute('SELECT request FROM datasets').fetchone()[0]);request['version_abandoned']=True
        db.execute('UPDATE datasets SET request=?',(encode(request),))
    cleanup_finished(store);assert not path.exists()


def test_released_dataset_cannot_be_reanalyzed(store):
    dataset(store);job(store,'completed');asset(store);cleanup_finished(store)
    with store.db(write=True) as db:
        with pytest.raises(WorkbenchError,match='version_data_cleaned'):check_job(db,'analysis',{'dataset_ids':['v1']})
        check_job(db,'analysis',{'dataset_ids':[]})  # Ordinary admission is unaffected.


def test_expanded_quota_is_released_only_after_cleanup_finishes(store):
    from perfsage.workbench.inputs import UploadSink
    dataset(store)
    path=store.root/'projects/p1/uploads/expanded/missing.ftrace'
    with store.db(write=True) as db:
        db.execute('INSERT INTO assets(id,dataset_id,project_id,name,storage_path,size,side,available) VALUES(?,?,?,?,?,?,?,?)',
                   ('expanded','v1','p1','expanded',str(path),100,'target',0))
        db.execute("UPDATE datasets SET status='cleanup_pending'")
    limits={'max_project_bytes':32,'max_upload_bytes':32}
    sink=UploadSink(store,'p1','u1','new.ftrace',limits=limits)
    with pytest.raises(WorkbenchError,match='capacity_exceeded'):sink.write(b'new')
    with store.db(write=True) as db:db.execute("UPDATE datasets SET status='cleaned'")
    sink=UploadSink(store,'p1','u1','new.ftrace',limits=limits)
    sink.write(b'new');sink.abort()
