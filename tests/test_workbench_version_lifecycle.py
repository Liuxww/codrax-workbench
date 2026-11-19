"""Per-dataset version cleanup: bounded work, no workspace-wide lease."""
import json
import time
from pathlib import Path

import pytest

from perfsage.workbench.storage import Store, encode, audit
from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.version_lifecycle import (
    adopt_for_cleanup, check_job, cleanup_finished, mark_cleanup_due, mark_unmarked, temporary_prefix)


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
        if policy:adopt_for_cleanup(db,name)


def test_retained_version_requests_are_decoded_once(store,monkeypatch):
    from types import SimpleNamespace
    from perfsage.workbench import version_lifecycle as lifecycle

    for name in ('v1','v2','released','empty'):
        dataset(store,name)
    with store.db(write=True) as db:
        db.execute("UPDATE datasets SET request=? WHERE id='released'",
                   (encode({'version_groups':[{}],'version_cleanup':{'status':'released'}}),))
        db.execute("UPDATE datasets SET request=? WHERE id='empty'",(encode({'version_groups':[]}),))

    decoded=[]
    def loads(value):
        decoded.append(value)
        return json.loads(value)
    monkeypatch.setattr(lifecycle,'json',SimpleNamespace(loads=loads))
    with store.db() as db:
        assert [row['id'] for row,_ in lifecycle.retained_datasets(db)]==['v1','v2']
        assert set(lifecycle.retained_dataset_ids(db))=={'v1','v2'}
    assert len(decoded)==2


def job(store, status, kind='analysis', name='j1', dataset_id='v1'):
    request = {'dataset_ids': [dataset_id]} if kind == 'analysis' else {}
    with store.db(write=True) as db:
        db.execute('INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,dataset_id,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                   (name, 'p1', 'u1', kind, name, name, encode(request), status, dataset_id if kind == 'prepare' else None, time.time(), time.time()))
        mark_cleanup_due(db,name,[dataset_id])


def asset(store, name='a1', dataset='v1'):
    path = store.root/'projects/p1/uploads'/(name+'.ftrace')
    path.parent.mkdir(parents=True, exist_ok=True);path.write_bytes(b'synthetic')
    with store.db(write=True) as db:
        db.execute('INSERT INTO assets(id,dataset_id,project_id,name,storage_path,size,side) VALUES(?,?,?,?,?,?,?)',
                   (name, dataset, 'p1', name, str(path), path.stat().st_size, 'target'))
    return path


def cleanup_status(store, dataset='v1'):
    with store.db() as db:
        return json.loads(db.execute('SELECT request FROM datasets WHERE id=?',(dataset,)).fetchone()[0]).get('version_cleanup',{})


def test_version_datasets_coexist_without_a_global_lease(store):
    for name in ('v1','v2','v3','v4'):dataset(store,name)
    with store.db(write=True) as db:
        for name in ('v2','v3','v4'):check_job(db,'prepare',{},dataset_id=name)  # Same side: no cross-dataset refusal.
    with store.db() as db:assert db.execute('SELECT COUNT(*) FROM datasets').fetchone()[0]==4


def test_new_preparation_is_blocked_while_dataset_has_a_job(store):
    dataset(store);job(store,'queued')
    with store.db(write=True) as db:
        with pytest.raises(WorkbenchError,match='version_capacity_busy'):check_job(db,'prepare',{},dataset_id='v1')


def test_cleanup_only_examines_job_marked_datasets(store):
    dataset(store,'marked');job(store,'completed',name='j1',dataset_id='marked');marked=asset(store,'a1','marked')
    dataset(store,'unmarked');unmarked=asset(store,'a2','unmarked')
    cleanup_finished(store)
    assert marked.exists()
    assert unmarked.exists()
    assert cleanup_status(store,'unmarked')=={}


def test_mark_unmarked_adopts_datasets_whose_jobs_predate_the_marks(store):
    dataset(store);path=asset(store)
    with store.db(write=True) as db:
        db.execute("INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?)",
                   ('old','p1','u1','analysis','old','old',encode({'dataset_ids':['v1']}),'completed',time.time(),time.time()))
    cleanup_finished(store);assert path.exists()  # No job mark: not a cleanup candidate.
    mark_unmarked(store)
    cleanup_finished(store)
    assert path.exists() and cleanup_status(store)=={}


def test_completed_analysis_cleans_only_owned_inputs_and_retains_history(store):
    dataset(store);job(store,'completed');path=asset(store)
    report=store.root/'report.html';report.write_text('published result')
    ordinary=path.parent/'ordinary.part';ordinary.write_bytes(b'keep')
    orphan=path.parent/(temporary_prefix('v1')+'crashed.part');orphan.write_bytes(b'partial')
    cleanup_finished(store)
    assert path.exists() and orphan.exists() and ordinary.exists() and report.exists()
    with store.db() as db:
        assert cleanup_status(store)=={}
        assert db.execute('SELECT status FROM datasets').fetchone()[0]=='ready'
        assert db.execute('SELECT available FROM assets').fetchone()[0]==1
        assert db.execute('SELECT status FROM jobs').fetchone()[0]=='completed'
        assert db.execute("SELECT COUNT(*) FROM audit WHERE action='version.inputs_cleaned'").fetchone()[0]==0
    cleanup_finished(store)  # Idempotent recovery after cleanup commit.


@pytest.mark.parametrize('status',['queued','running','stopping','recovery_required','failed','partial'])
def test_unfinished_and_recoverable_jobs_keep_their_inputs(store,status):
    dataset(store);job(store,status);path=asset(store)
    cleanup_finished(store)
    assert path.exists()
    with store.db() as db:
        assert json.loads(db.execute('SELECT request FROM datasets').fetchone()[0])['version_groups']


def test_prepared_data_waiting_for_analysis_keeps_its_inputs(store):
    dataset(store);job(store,'completed',kind='prepare');path=asset(store)
    cleanup_finished(store);assert path.exists()
    with store.db(write=True) as db:
        check_job(db,'analysis',{'dataset_ids':['v1']})
    job(store,'queued',name='j2')
    with store.db(write=True) as db:
        check_job(db,'analysis',{'dataset_ids':['v1']})
        check_job(db,'analysis',{'dataset_ids':['v1']},ignore_job='j2')


def test_shutdown_cancellation_is_not_explicit_discard(store):
    dataset(store);job(store,'cancelled',kind='prepare');path=asset(store)
    cleanup_finished(store);assert path.exists()
    with store.db(write=True) as db:audit(db,'u1','job.cancel','j1','p1')
    cleanup_finished(store);assert path.exists()


def test_cleanup_waits_for_process_exit(store,monkeypatch):
    dataset(store);job(store,'completed');path=asset(store)
    with store.db(write=True) as db:db.execute("UPDATE jobs SET pid=123,start_identity='alive'")
    monkeypatch.setattr('perfsage.workbench.processes.process_alive',lambda *args:True)
    cleanup_finished(store);assert path.exists()
    monkeypatch.setattr('perfsage.workbench.processes.process_alive',lambda *args:False)
    cleanup_finished(store);assert path.exists()


def test_old_cancel_does_not_discard_resumed_task_after_shutdown(store):
    dataset(store);job(store,'cancelled',kind='prepare');path=asset(store)
    with store.db(write=True) as db:
        audit(db,'u1','job.cancel','j1','p1')
        audit(db,'u1','job.resume','j1','p1')
    cleanup_finished(store);assert path.exists()
    with store.db(write=True) as db:audit(db,'u1','job.cancel','j1','p1')
    cleanup_finished(store);assert path.exists()


def test_failed_unlink_keeps_inputs_and_retries_missing_files(store,monkeypatch):
    dataset(store);job(store,'completed');first=asset(store);second=asset(store,'a2')
    with store.db(write=True) as db:
        request=json.loads(db.execute('SELECT request FROM datasets').fetchone()[0]);request['version_abandoned']=True
        db.execute('UPDATE datasets SET request=?',(encode(request),))
    original=Path.unlink
    def unlink(path,*args,**kwargs):
        if path==second:raise PermissionError('synthetic busy file')
        return original(path,*args,**kwargs)
    monkeypatch.setattr(Path,'unlink',unlink)
    cleanup_finished(store)
    assert not first.exists() and second.exists()
    assert cleanup_status(store)['status']=='failed'
    monkeypatch.setattr(Path,'unlink',original)
    cleanup_finished(store);assert not second.exists()
    assert cleanup_status(store)['status']=='released'


def test_escape_path_is_never_deleted(store):
    dataset(store);job(store,'completed');path=asset(store)
    outside=store.root/'outside.ftrace';outside.write_bytes(b'keep')
    with store.db(write=True) as db:db.execute('UPDATE assets SET storage_path=?',(str(outside),))
    with store.db(write=True) as db:
        request=json.loads(db.execute('SELECT request FROM datasets').fetchone()[0]);request['version_abandoned']=True
        db.execute('UPDATE datasets SET request=?',(encode(request),))
    cleanup_finished(store);assert outside.exists() and path.exists()
    assert cleanup_status(store)['status']=='failed'


def test_crash_mid_cleanup_keeps_persistent_tombstone_until_retry(store,monkeypatch):
    dataset(store);job(store,'completed');first=asset(store);second=asset(store,'a2')
    with store.db(write=True) as db:
        request=json.loads(db.execute('SELECT request FROM datasets').fetchone()[0]);request['version_abandoned']=True
        db.execute('UPDATE datasets SET request=?',(encode(request),))
    original=Path.unlink
    def unlink(path,*args,**kwargs):
        if path==second:raise SystemExit('synthetic cleanup crash')
        return original(path,*args,**kwargs)
    monkeypatch.setattr(Path,'unlink',unlink)
    with pytest.raises(SystemExit):cleanup_finished(store)
    assert not first.exists() and second.exists()
    with store.db(write=True) as db:
        assert db.execute('SELECT status FROM datasets').fetchone()[0]=='cleanup_pending'
        assert all(row[0]==0 for row in db.execute('SELECT available FROM assets'))
        with pytest.raises(WorkbenchError,match='version_data_cleaned'):check_job(db,'analysis',{'dataset_ids':['v1']})
    monkeypatch.setattr(Path,'unlink',original)
    cleanup_finished(store)
    assert not second.exists()
    assert cleanup_status(store)['status']=='released'


def test_old_retained_data_requires_explicit_release(store):
    dataset(store,policy=False);job(store,'completed');path=asset(store)
    cleanup_finished(store);assert path.exists()
    with store.db(write=True) as db:
        request=json.loads(db.execute('SELECT request FROM datasets').fetchone()[0]);request['version_abandoned']=True
        db.execute('UPDATE datasets SET request=?',(encode(request),))
    cleanup_finished(store);assert not path.exists()


def test_released_dataset_cannot_be_reanalyzed(store):
    dataset(store);job(store,'completed');asset(store)
    with store.db(write=True) as db:
        request=json.loads(db.execute('SELECT request FROM datasets').fetchone()[0]);request['version_abandoned']=True
        db.execute('UPDATE datasets SET request=?',(encode(request),))
    cleanup_finished(store)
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
