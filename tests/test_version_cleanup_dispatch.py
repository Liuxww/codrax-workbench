"""Explicit input release must not occupy the dispatcher or starve later work."""
import json
from pathlib import Path
from threading import Event,Thread
import pytest

from test_workbench_scheduler import store,job,get_job
from test_worker_stop_independence import Tree
from perfsage.workbench.scheduler import Scheduler
from perfsage.workbench.storage import encode
from perfsage.workbench import version_lifecycle


def released_input(store,name='release',created=0):
    root=store.root/'projects'/'p1'/'uploads';root.mkdir(parents=True,exist_ok=True)
    path=root/(name+'.ftrace');path.write_bytes(b'trace')
    request=dict(version_groups=[dict(selection_id=name)],version_abandoned=True)
    with store.db(write=True) as db:
        db.execute('INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES(?,?,?,?,?,?)',
                   (name,'p1','u1','ready',encode(request),created))
        db.execute('INSERT INTO assets(id,dataset_id,project_id,name,storage_path,size,side,available) VALUES(?,?,?,?,?,?,?,?)',
                   ('asset-'+name,name,'p1',path.name,str(path),5,'target',1))
    return path


def close_helpers(scheduler):
    scheduler.started=False
    for item in scheduler.active.values():
        if item.get('stop_timer'):item['stop_timer'].cancel()
    scheduler.result_cleanup.close();scheduler.output_sampler.close();scheduler.gap_collection.close()


def test_slow_release_does_not_block_queue_admission(store,monkeypatch):
    path=released_input(store);job(store,'next')
    scheduler=Scheduler(store,dict(workers=1));scheduler.started=True
    entered,release,launched,finished=Event(),Event(),Event(),Event()
    with store.db() as db:queued=dict(db.execute("SELECT * FROM jobs WHERE id='next'").fetchone())
    # Exercise dispatcher admission after cleanup without timing unrelated SQL
    # projections or an actual worker launch against a blocked filesystem.
    monkeypatch.setattr(scheduler.gap_collection,'kick',lambda:None)
    monkeypatch.setattr(scheduler,'_queue',lambda kind:[queued] if kind=='analysis' and not launched.is_set() else [])
    monkeypatch.setattr('perfsage.workbench.scheduler.worker_demand',lambda *args:1)
    original=Path.unlink
    def slow(target,*args,**kwargs):
        if target==path:
            entered.set();assert release.wait(30)
        return original(target,*args,**kwargs)
    monkeypatch.setattr(Path,'unlink',slow)
    monkeypatch.setattr('perfsage.vnext.tasks.lookup_task',lambda *args:None)
    def launch(row,workers=None):
        scheduler.active[row['id']]=dict(kind='analysis',workers=workers)
        launched.set()
    monkeypatch.setattr(scheduler,'_launch',launch)
    def tick():
        try:scheduler.tick()
        finally:finished.set()
    thread=Thread(target=tick)
    try:
        thread.start();assert entered.wait(10)
        assert launched.wait(2), 'queued analysis waited for explicit input deletion'
        assert finished.wait(2)
    finally:
        release.set();thread.join(5);close_helpers(scheduler)


def test_new_cancel_is_observed_while_release_is_slow(store,monkeypatch):
    path=released_input(store);job(store,'owned',status='running',attempt=1)
    scheduler=Scheduler(store,dict(workers=1,max_tree_rss_bytes=1000,stop_grace_seconds=.01));scheduler.started=True
    tree=Tree()
    monkeypatch.setattr(scheduler.gap_collection,'kick',lambda:None)
    monkeypatch.setattr('perfsage.workbench.job_progress.ProgressWriter.__call__',lambda *args,**kwargs:None)
    entered,release,finished,stopped=Event(),Event(),Event(),Event()
    tree.terminate=lambda:stopped.set()
    original=Path.unlink
    def slow(target,*args,**kwargs):
        if target==path:
            entered.set();assert release.wait(30)
        return original(target,*args,**kwargs)
    monkeypatch.setattr(Path,'unlink',slow)
    def tick():
        try:scheduler.tick()
        finally:finished.set()
    thread=Thread(target=tick)
    try:
        thread.start();assert entered.wait(10)
        assert finished.wait(2), 'dispatcher remained inside input cleanup'
        scheduler.active['owned']=dict(tree=tree,attempt=1,kind='analysis',project='p1',user='u1',workers=1)
        with store.db(write=True) as db:
            from perfsage.workbench.job_authority import request_cancel
            request_cancel(db,'owned')
        scheduler.tick()
        assert stopped.wait(1)
        assert get_job(store,'owned')['status']=='stopping'
    finally:
        release.set();thread.join(5);close_helpers(scheduler)


def test_failed_release_batch_does_not_starve_later_datasets(store,monkeypatch):
    paths=[released_input(store,'release-%02d'%index,index) for index in range(9)]
    original=Path.unlink
    def failed(target,*args,**kwargs):
        if target in paths[:8]:raise PermissionError('synthetic busy file')
        return original(target,*args,**kwargs)
    monkeypatch.setattr(Path,'unlink',failed)
    version_lifecycle.cleanup_finished(store)
    assert all(path.exists() for path in paths)
    version_lifecycle.cleanup_finished(store)
    assert not paths[-1].exists(), 'failed first batch monopolized every cleanup sweep'
    assert all(path.exists() for path in paths[:8])
    with store.db() as db:
        request=json.loads(db.execute("SELECT request FROM datasets WHERE id='release-00'").fetchone()[0])
        assert request['version_cleanup']['error_message']=='synthetic busy file'


def test_release_cleans_configured_trace_cache_and_legacy_cache(store, monkeypatch, tmp_path):
    from perfsage.workbench.version_trace_files import cache_directories
    path=released_input(store)
    monkeypatch.setattr(store,'runtime_storage',lambda:{'traces':str(tmp_path/'trace-storage')})
    caches=cache_directories(store,'p1','release')
    for directory in caches:
        directory.mkdir(parents=True)
        (directory/'saved.ftrace').write_bytes(b'trace')
    version_lifecycle.cleanup_finished(store)
    assert not path.exists()
    assert all(not directory.exists() for directory in caches)
    with store.db() as db:
        assert db.execute("SELECT status FROM datasets WHERE id='release'").fetchone()[0]=='cleaned'


def test_unsafe_version_cache_stops_repeated_sweeps(store, monkeypatch):
    from perfsage.workbench.contracts import WorkbenchError
    path=released_input(store)
    def blocked(*args):raise WorkbenchError('unsafe_deletion_path',409)
    monkeypatch.setattr('perfsage.workbench.deletion_safety.safe_target',blocked)
    version_lifecycle.cleanup_finished(store)
    with store.db() as db:
        first=db.execute("SELECT request FROM datasets WHERE id='release'").fetchone()[0]
    version_lifecycle.cleanup_finished(store)
    with store.db() as db:
        assert db.execute("SELECT request FROM datasets WHERE id='release'").fetchone()[0]==first
    assert path.exists() and json.loads(first)['version_cleanup']['blocked']


def test_stop_between_files_keeps_recoverable_tombstone(store,monkeypatch):
    first=released_input(store)
    second=first.with_name('second.ftrace');second.write_bytes(b'trace')
    with store.db(write=True) as db:
        db.execute('INSERT INTO assets(id,dataset_id,project_id,name,storage_path,size,side,available) VALUES(?,?,?,?,?,?,?,?)',
                   ('second','release','p1',second.name,str(second),5,'target',1))
    stopped=Event();original=Path.unlink
    def unlink(target,*args,**kwargs):
        outcome=original(target,*args,**kwargs)
        if target==first:stopped.set()
        return outcome
    monkeypatch.setattr(Path,'unlink',unlink)
    version_lifecycle.cleanup_finished(store,stopped=stopped.is_set)
    assert not first.exists() and second.exists()
    with store.db() as db:
        row=db.execute("SELECT status,request FROM datasets WHERE id='release'").fetchone()
        assert row['status']=='cleanup_pending'
        assert json.loads(row['request'])['version_cleanup']['status']=='cleaning'
        assert all(not item[0] for item in db.execute("SELECT available FROM assets WHERE dataset_id='release'"))
    version_lifecycle.cleanup_finished(store)
    assert not second.exists()


def test_stop_after_dataset_gate_does_not_delete(store,monkeypatch):
    from contextlib import contextmanager
    from perfsage.vnext.task_publication import PublicationGate
    path=released_input(store);stopped=Event()
    original=PublicationGate.hold
    @contextmanager
    def hold(gate,**kwargs):
        with original(gate,**kwargs):
            stopped.set()
            yield
    monkeypatch.setattr(PublicationGate,'hold',hold)
    version_lifecycle.cleanup_finished(store,stopped=stopped.is_set)
    assert path.exists()
    with store.db() as db:
        assert db.execute("SELECT available FROM assets WHERE id='asset-release'").fetchone()[0]==1


def test_sweep_reuses_one_worker_and_shutdown_does_not_wait_for_unlink(store,monkeypatch):
    from perfsage.workbench.result_cleanup import ResultCleanup
    entered,release,closed=Event(),Event(),Event();calls=[]
    def slow(*args,**kwargs):
        calls.append(1);entered.set();assert release.wait(15)
    monkeypatch.setattr(version_lifecycle,'cleanup_finished',slow)
    cleanup=ResultCleanup(store)
    closing=Thread(target=lambda:(cleanup.close(),closed.set()))
    try:
        cleanup.tick();assert entered.wait(3)
        for _ in range(5):cleanup.tick()
        assert calls==[1]
        closing.start()
        assert closed.wait(6), 'maintenance shutdown waited for the blocked filesystem call'
        cleanup.tick();assert calls==[1]
    finally:
        release.set();closing.join(5)
        if cleanup.thread:cleanup.thread.join(5)


def test_failed_dataset_gate_does_not_skip_other_cleanup(store,monkeypatch,caplog):
    first=released_input(store,'first');second=released_input(store,'second')
    original=version_lifecycle._cleanup_finished_dataset
    def fail(store,dataset_id,**kwargs):
        if dataset_id=='first':raise TimeoutError('synthetic dataset gate timeout')
        return original(store,dataset_id,**kwargs)
    monkeypatch.setattr(version_lifecycle,'_cleanup_finished_dataset',fail)
    version_lifecycle.cleanup_finished(store)
    assert first.exists() and not second.exists()
    assert 'synthetic dataset gate timeout' in caplog.text and 'elapsed_seconds=' in caplog.text


@pytest.mark.parametrize('change',['revoked','active_job'])
def test_dataset_authority_is_rechecked_after_gate_wait(store,monkeypatch,change):
    from contextlib import contextmanager
    from perfsage.vnext.task_publication import PublicationGate
    path=released_input(store);original=PublicationGate.hold
    @contextmanager
    def hold(gate,**kwargs):
        with original(gate,**kwargs):
            if change=='revoked':
                with store.db(write=True) as db:
                    request=json.loads(db.execute("SELECT request FROM datasets WHERE id='release'").fetchone()[0])
                    request['version_abandoned']=False
                    db.execute("UPDATE datasets SET request=? WHERE id='release'",(encode(request),))
            else:
                job(store,'new-user',request=encode(dict(dataset_ids=['release'],configuration={'workers':1},kind='trace')))
            yield
    monkeypatch.setattr(PublicationGate,'hold',hold)
    version_lifecycle.cleanup_finished(store)
    assert path.exists()
    with store.db() as db:
        assert db.execute("SELECT available FROM assets WHERE id='asset-release'").fetchone()[0]==1
