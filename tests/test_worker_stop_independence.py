"""OS cleanup and memory admission do not depend on a successful database write."""
from contextlib import contextmanager
from threading import RLock
from types import SimpleNamespace
import json
import sqlite3
import time
import pytest
from test_workbench_scheduler import store,job,get_job
from perfsage.workbench.scheduler import Scheduler


class Tree:
    def __init__(self,complete=True):
        self.killed=0;self.process=SimpleNamespace(poll=lambda:None);self.complete=complete
    def sample(self):return dict(uss_bytes=20 if self.complete else 0,rss_bytes=100,peak_uss_bytes=20,
        peak_rss_bytes=100,cpu_seconds=1,process_count=1,elapsed_seconds=1,
        memory_sample_complete=self.complete,unmeasured_processes=0 if self.complete else 1)
    def terminate(self):self.killed+=1


def test_stop_timer_fires_even_when_cancellation_write_fails(store,monkeypatch):
    job(store,'owned',status='running',attempt=1)
    scheduler=Scheduler(store,dict(max_tree_rss_bytes=10,task_cpu_seconds=.5,stop_grace_seconds=.05))
    tree=Tree();scheduler.active['owned']=dict(tree=tree,attempt=1,kind='analysis',project='p1',user='u1',workers=1)
    original=store.db
    @contextmanager
    def failed(write=False,**kwargs):
        if write:raise sqlite3.OperationalError('database is locked')
        with original(write=write,**kwargs) as db:yield db
    monkeypatch.setattr(store,'db',failed)
    with pytest.raises(sqlite3.OperationalError):scheduler._poll()
    until=time.monotonic()+1
    while not tree.killed and time.monotonic()<until:time.sleep(.01)
    assert tree.killed==1


def test_unknown_memory_blocks_new_analysis_admission(store):
    job(store,'owned',status='running',attempt=1);job(store,'queued')
    scheduler=Scheduler(store,dict(max_tree_rss_bytes=10))
    scheduler.active['owned']=dict(tree=Tree(complete=False),attempt=1,kind='analysis',project='p1',user='u1',workers=1)
    scheduler._poll()
    assert not scheduler.memory_sample_complete and scheduler._queue('analysis')==[]
    assert get_job(store,'owned')['cancel_requested']==0


def test_unix_root_exit_still_reaps_previously_observed_descendant(monkeypatch):
    import perfsage.workbench.processes as processes
    import psutil
    class Child:
        pid=456
        def __init__(self):self.live=True
        def children(self,recursive):return []
        def kill(self):self.live=False
        def is_running(self):return self.live
    child=Child()
    tree=processes.ProcessTree.__new__(processes.ProcessTree)
    tree.stop_lock=RLock();tree.closed=False;tree.job=None;tree.identity='original'
    tree.process=SimpleNamespace(pid=123,poll=lambda:1,wait=lambda timeout:1)
    tree.members={(456,10):child}
    monkeypatch.setattr(processes,'process_alive',lambda *a:False)
    def group_gone(*args):raise ProcessLookupError()
    monkeypatch.setattr(processes,'os',SimpleNamespace(name='posix',killpg=group_gone))
    monkeypatch.setattr(psutil,'wait_procs',lambda owned,timeout:(owned,[]))
    assert not tree.stopped()
    tree.terminate()
    assert not child.live and tree.stopped()
