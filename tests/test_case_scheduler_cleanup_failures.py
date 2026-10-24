"""Cleanup failures must not strand other admitted results or hide the cause."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock
from pathlib import Path

import pytest

from perfsage.vnext import case_scheduler as scheduler


@pytest.mark.parametrize('failure', ['release', 'retire', 'both'])
@pytest.mark.parametrize('exit_mode', ['break', 'consumer_error', 'exhaust'])
def test_cleanup_failure_drains_every_admitted_result(monkeypatch, failure, exit_mode):
    pools=[];shutdown=[];started=[];released=[];retired=[]
    ready=Event();lock=Lock();primary=ValueError('publication failed')

    class Pool(ThreadPoolExecutor):
        def __init__(self,*args,**kwargs):
            super().__init__(*args,**kwargs);pools.append(self)
        def shutdown(self,*args,**kwargs):
            shutdown.append(True)
            return super().shutdown(*args,**kwargs)

    monkeypatch.setattr(scheduler,'ThreadPoolExecutor',Pool)
    def prepare(job,slots):
        with lock:
            started.append(job['id'])
            if len(started)==3:ready.set()
        return job['id']
    def release(value):
        released.append(value)
        if failure in ('release','both'):raise OSError('release failed '+str(value))
    def retire(job):
        retired.append(job['id'])
        if failure in ('retire','both'):raise OSError('retire failed '+str(job['id']))
    jobs=[dict(id=i,batch=dict(sources=[{}])) for i in range(3)]
    try:
        with pytest.raises((OSError,ValueError)) as caught:
            with scheduler.prepared_batches(jobs,3,prepare,release,lambda:None,retire=retire) as batches:
                assert next(batches)[1]==0
                assert ready.wait(5)
                if exit_mode=='consumer_error':raise primary
                if exit_mode=='exhaust':list(batches)
        assert shutdown, 'pool shutdown skipped when iterator.close/release/retire failed'
        assert released==[0,1,2]
        assert retired==[0,1,2]
        assert caught.value.cleanup_failures
        if exit_mode=='consumer_error':assert caught.value is primary
    finally:
        # Also clean up the old implementation when this regression is run red.
        for pool in pools:ThreadPoolExecutor.shutdown(pool,wait=True)


@pytest.mark.parametrize('parallel,capacity',[(False,3),(True,1)])
def test_serial_cleanup_preserves_consumer_failure(parallel,capacity):
    primary=ValueError('publication failed');released=[];retired=[]
    def release(result):
        released.append(result);raise OSError('release failed')
    def retire(job):
        retired.append(job['id']);raise OSError('retire failed')
    with pytest.raises(ValueError) as caught:
        with scheduler.prepared_batches([dict(id=0,batch=dict(sources=[{}]))],capacity,
                lambda job,slots:0,release,lambda:None,parallel=parallel,retire=retire) as batches:
            next(batches)
            raise primary
    assert caught.value is primary
    assert released==retired==[0]


def test_cancellation_with_cleanup_errors_keeps_original_signal():
    ready=Event();cancelled=Event();lock=Lock();started=[];released=[];retired=[]
    primary=RuntimeError('cancelled by owner')
    def check():
        if cancelled.is_set():raise primary
    def prepare(job,slots):
        with lock:
            started.append(job['id'])
            if len(started)==3:ready.set()
        return job['id']
    def release(value):
        released.append(value);raise OSError('cleanup while cancelling')
    jobs=[dict(id=i,batch=dict(sources=[{}])) for i in range(3)]
    with pytest.raises(RuntimeError) as caught:
        with scheduler.prepared_batches(jobs,3,prepare,release,check,
                retire=lambda job:retired.append(job['id'])) as batches:
            assert ready.wait(5)
            cancelled.set()
            next(batches)
    assert caught.value is primary
    assert released==retired==[0,1,2]
    assert primary.cleanup_failures


def test_real_batch_delete_failure_still_releases_other_owned_directories(tmp_path,monkeypatch):
    from perfsage.vnext.case_working_set import release_batch
    from perfsage.stage_cache_vnext import _native_path
    ready=Event();lock=Lock();started=[];retired=[]
    jobs=[dict(id=i,batch=dict(sources=[{}])) for i in range(3)]
    for job in jobs:
        directory=tmp_path/'case-inputs'/str(job['id']);directory.mkdir(parents=True)
        (directory/'input.ftrace').write_text('owned synthetic input',encoding='utf8')
    protected=tmp_path/'external.ftrace';protected.write_text('keep',encoding='utf8')
    unlink=Path.unlink
    def fail_one(path,*args,**kwargs):
        if path==Path(_native_path(tmp_path/'case-inputs'/'0'/'input.ftrace')):
            raise PermissionError('controlled file busy')
        return unlink(path,*args,**kwargs)
    monkeypatch.setattr(Path,'unlink',fail_one)
    def prepare(job,slots):
        with lock:
            started.append(job['id'])
            if len(started)==3:ready.set()
        return job['id']
    with pytest.raises(PermissionError,match='controlled file busy'):
        with scheduler.prepared_batches(jobs,3,prepare,
                lambda result:release_batch(tmp_path,str(result),[],{}),lambda:None,
                retire=lambda job:retired.append(job['id'])) as batches:
            next(batches);assert ready.wait(5)
    assert retired==[0,1,2]
    assert (tmp_path/'case-inputs'/'0'/'input.ftrace').is_file()
    assert not (tmp_path/'case-inputs'/'1').exists()
    assert not (tmp_path/'case-inputs'/'2').exists()
    assert protected.read_text(encoding='utf8')=='keep'


@pytest.mark.parametrize('phase',['admission_join','pool_shutdown'])
def test_drain_failure_is_reported_after_successful_tail_cleanup(monkeypatch,phase):
    ready=Event();started=[];lock=Lock();released=[];retired=[]
    thread=scheduler.Thread
    class Owner(thread):
        def join(self,*args,**kwargs):
            super().join(*args,**kwargs)
            if phase=='admission_join':raise OSError('admission_join confirmation failed')
    class Pool(ThreadPoolExecutor):
        def shutdown(self,*args,**kwargs):
            super().shutdown(*args,**kwargs)
            if phase=='pool_shutdown':raise OSError('pool_shutdown confirmation failed')
    monkeypatch.setattr(scheduler,'Thread',Owner)
    monkeypatch.setattr(scheduler,'ThreadPoolExecutor',Pool)
    def prepare(job,slots):
        with lock:
            started.append(job['id'])
            if len(started)==3:ready.set()
        return job['id']
    with pytest.raises(OSError,match=phase+' confirmation failed'):
        with scheduler.prepared_batches([dict(id=i,batch=dict(sources=[{}])) for i in range(3)],
                3,prepare,released.append,lambda:None,retire=lambda job:retired.append(job['id'])) as batches:
            next(batches);assert ready.wait(5)
    assert released==retired==[0,1,2]


def test_release_failure_waits_for_running_tail_and_retains_compute_error():
    tail_started=Event();drain=Event();released=[];retired=[]
    primary=ValueError('native computation failed')
    def prepare(job,slots):
        if job['id']==0:
            assert tail_started.wait(5)
            drain.set()
            raise primary
        tail_started.set()
        assert drain.wait(5)
        return job['id']
    def release(value):
        released.append(value);raise OSError('tail release failed')
    with pytest.raises(ValueError) as caught:
        with scheduler.prepared_batches([dict(id=i,batch=dict(sources=[{}])) for i in range(2)],
                2,prepare,release,lambda:None,retire=lambda job:retired.append(job['id'])) as batches:
            list(batches)
    assert caught.value is primary
    assert released==[1] and retired==[0,1]
    assert any(row['phase']=='release' for row in primary.cleanup_failures)
