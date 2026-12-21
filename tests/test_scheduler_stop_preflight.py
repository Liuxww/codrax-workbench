"""Owned resource stops are armed before fallible catalog/telemetry work."""
from contextlib import contextmanager
from threading import Event
import sqlite3
import time
import pytest
from test_workbench_scheduler import store, job
from test_worker_stop_independence import Tree
from perfsage.workbench.scheduler import Scheduler


def active(store, count=1):
    scheduler=Scheduler(store,dict(max_tree_rss_bytes=10,stop_grace_seconds=.01))
    trees=[]
    for index in range(count):
        key='owned-'+str(index)
        job(store,key,status='running',attempt=1)
        tree=Tree();trees.append(tree)
        scheduler.active[key]=dict(tree=tree,attempt=1,kind='analysis',project='p1',user='u1',workers=1)
    return scheduler,trees


def wait_stopped(trees):
    until=time.monotonic()+2
    while not all(tree.killed for tree in trees) and time.monotonic()<until:time.sleep(.01)
    assert all(tree.killed for tree in trees)


def test_all_cpu_over_budget_trees_stop_even_when_first_catalog_read_fails(store,monkeypatch):
    scheduler,trees=active(store,2)
    scheduler.limits['task_cpu_seconds']=.5
    @contextmanager
    def failed(**kwargs):
        raise sqlite3.OperationalError('catalog unavailable')
        yield
    monkeypatch.setattr(store,'db',failed)
    with pytest.raises(sqlite3.OperationalError,match='catalog unavailable'):scheduler._poll()
    wait_stopped(trees)


def test_stop_is_armed_before_slow_catalog_read(store,monkeypatch):
    scheduler,trees=active(store)
    scheduler.limits['task_cpu_seconds']=.5
    stopped=Event()
    trees[0].terminate=lambda:stopped.set()
    @contextmanager
    def slow(**kwargs):
        assert stopped.wait(2), 'resource stop waited for catalog read'
        raise sqlite3.OperationalError('slow read failed')
        yield
    monkeypatch.setattr(store,'db',slow)
    with pytest.raises(sqlite3.OperationalError,match='slow read failed'):scheduler._poll()


def test_telemetry_failure_cannot_disable_resource_stop(store,monkeypatch):
    scheduler,trees=active(store)
    scheduler.limits['task_cpu_seconds']=.5
    def failed(*args,**kwargs):raise OSError('telemetry disk failure')
    monkeypatch.setattr('perfsage.workbench.job_progress.ProgressWriter.__call__',failed)
    with pytest.raises(OSError,match='telemetry disk failure'):scheduler._poll()
    wait_stopped(trees)


def test_shutdown_arms_os_stop_before_failed_catalog_write(store,monkeypatch):
    scheduler,trees=active(store)
    original=store.db
    @contextmanager
    def failed(write=False,**kwargs):
        if write:raise sqlite3.OperationalError('shutdown catalog failure')
        with original(write=write,**kwargs) as db:yield db
    monkeypatch.setattr(store,'db',failed)
    with pytest.raises(sqlite3.OperationalError,match='shutdown catalog failure'):scheduler.stop()
    wait_stopped(trees)


@pytest.mark.parametrize('limit,changes',[
    ('process_count',dict(max_task_processes=1)),
    ('cpu_time',dict(task_cpu_seconds=.5)),
    ('wall_time',{}),
    ('output_size',dict(max_output_bytes=5)),
])
def test_other_limits_are_also_enforced_before_catalog_read(store,monkeypatch,limit,changes):
    scheduler,trees=active(store)
    scheduler.limits.update(max_tree_rss_bytes=100,**changes)
    item=scheduler.active['owned-0']
    if limit=='process_count':
        scheduler.process_limit=1
        original=trees[0].sample
        trees[0].sample=lambda:dict(original(),process_count=2)
    if limit=='wall_time':item['delivery_policy']=dict(accepted_at=time.time()-20,deadline=time.time()-1)
    if limit=='output_size':item['output_bytes']=6
    @contextmanager
    def failed(**kwargs):
        raise sqlite3.OperationalError('catalog unavailable')
        yield
    monkeypatch.setattr(store,'db',failed)
    with pytest.raises(sqlite3.OperationalError):scheduler._poll()
    wait_stopped(trees)


def test_healthy_tree_is_not_stopped_when_catalog_is_unavailable(store,monkeypatch):
    scheduler,trees=active(store)
    scheduler.limits['max_tree_rss_bytes']=100
    @contextmanager
    def failed(**kwargs):
        raise sqlite3.OperationalError('catalog unavailable')
        yield
    monkeypatch.setattr(store,'db',failed)
    with pytest.raises(sqlite3.OperationalError):scheduler._poll()
    assert 'cancel_begin' not in scheduler.active['owned-0'] and trees[0].killed==0


def test_actual_owned_worker_stops_while_catalog_is_unavailable(store,tmp_path,monkeypatch):
    import sys
    from perfsage.workbench.processes import ProcessTree
    scheduler,unused=active(store)
    ready=tmp_path/'ready'
    script="import time; from pathlib import Path; Path(%r).touch(); time.sleep(60)" % str(ready)
    tree=ProcessTree([sys.executable,'-c',script],log_path=tmp_path/'worker.log')
    scheduler.active['owned-0']['tree']=tree
    scheduler.active['owned-0']['delivery_policy']=dict(accepted_at=time.time()-20,deadline=time.time()-1)
    try:
        until=time.monotonic()+10
        while not ready.exists() and time.monotonic()<until:time.sleep(.02)
        assert ready.exists()
        @contextmanager
        def failed(**kwargs):
            raise sqlite3.OperationalError('catalog unavailable')
            yield
        monkeypatch.setattr(store,'db',failed)
        with pytest.raises(sqlite3.OperationalError):scheduler._poll()
        tree.process.wait(timeout=10)
        assert tree.stopped()
    finally:
        tree.terminate();tree.close()


def test_superseded_exited_root_does_not_abandon_owned_descendants(store):
    scheduler,trees=active(store)
    scheduler.limits['max_tree_rss_bytes']=100
    tree=trees[0]
    tree.process.poll=lambda:1
    tree.stopped=lambda:bool(tree.killed)
    tree.close=lambda:None
    with store.db(write=True) as db:db.execute("UPDATE jobs SET attempt=2 WHERE id='owned-0'")
    scheduler._poll()
    wait_stopped(trees)
    scheduler._poll()  # Reap only after the independent stop timer confirms exit.
    assert tree.killed and 'owned-0' not in scheduler.active
    with store.db() as db:
        row=db.execute("SELECT attempt,status FROM jobs WHERE id='owned-0'").fetchone()
        assert row['attempt']==2 and row['status']=='running'


def test_superseded_tree_stays_reserved_until_descendants_exit(store,caplog):
    scheduler,trees=active(store)
    scheduler.limits['max_tree_rss_bytes']=100
    tree=trees[0];tree.process.poll=lambda:1
    tree.stopped=lambda:False;tree.close=lambda:pytest.fail('live descendants lost ownership')
    with store.db(write=True) as db:db.execute("UPDATE jobs SET attempt=2 WHERE id='owned-0'")
    scheduler._poll()
    assert scheduler.active['owned-0']['stop_failed'].wait(2)
    assert 'exit is not confirmed' in caplog.text
    assert tree.killed and 'owned-0' in scheduler.active
    tree.stopped=lambda:True
    tree.close=lambda:None
    scheduler._poll()
    assert 'owned-0' not in scheduler.active


def test_resource_reason_survives_catalog_failure_and_process_exit(store,monkeypatch):
    from test_workbench_scheduler import get_job
    import json
    scheduler,trees=active(store)
    scheduler.limits['task_cpu_seconds']=.5
    tree=trees[0];original_sample=tree.sample
    tree.sample=lambda:dict(original_sample(),uss_bytes=0 if tree.killed else 20)
    tree.process.poll=lambda:1 if tree.killed else None
    tree.stopped=lambda:bool(tree.killed);tree.close=lambda:None
    original_db=store.db
    @contextmanager
    def failed(**kwargs):
        raise sqlite3.OperationalError('catalog unavailable')
        yield
    monkeypatch.setattr(store,'db',failed)
    with pytest.raises(sqlite3.OperationalError):scheduler._poll()
    wait_stopped(trees)
    monkeypatch.setattr(store,'db',original_db)
    scheduler._poll()
    row=get_job(store,'owned-0')
    assert row['error_code']=='resource_limit'
    projection=json.loads(row['projection'])
    assert projection['resource_limit_kind']=='cpu_time' and projection['resource_observed_value']==1
