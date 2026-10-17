"""Saturation and ordering under slow heads, instant completions and publication."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event,Thread,Lock,Barrier
from time import perf_counter
import hashlib
import pytest
from perfsage.query_runtime import bounded_results
from perfsage.vnext.case_scheduler import prepared_batches


@pytest.mark.parametrize('workers',[1,2,16,32])
def test_instant_completions_do_not_drop_remaining_input(workers):
    with ThreadPoolExecutor(max_workers=workers) as pool:
        assert list(bounded_results(pool,lambda x:x,range(1000),workers))==list(range(1000))


def test_slow_head_keeps_tail_running_and_output_order():
    release=Event();tail=Event();result=[]
    def compute(i):
        if i==0:assert release.wait(5)
        if i==7:tail.set()
        return i
    with ThreadPoolExecutor(max_workers=2) as pool:
        thread=Thread(target=lambda:result.extend(bounded_results(pool,compute,range(8),2)))
        thread.start()
        try:assert tail.wait(5)
        finally:release.set();thread.join(5)
    assert result==list(range(8))


def test_ready_batches_free_compute_slots_during_ordered_publication():
    all_prepared=Event();lock=Lock();started=[];released=[];active=0;peak=0
    jobs=[dict(id=i,batch=dict(sources=[{}],case_identities=[])) for i in range(10)]
    def prepare(job,slots):
        nonlocal active,peak
        with lock:
            active+=slots;peak=max(peak,active);started.append(job['id'])
            active-=slots
            if len(started)==10:all_prepared.set()
        return job['id']
    with prepared_batches(jobs,2,prepare,released.append,lambda:None) as batches:
        for _,result in batches:
            if result==0:
                assert all_prepared.wait(5)
                assert released==[]
    assert released==list(range(10)) and peak<=2








def test_output_scan_cannot_block_dispatcher_observation():
    from perfsage.workbench.output_sampler import OutputSizeSampler
    started=Event();release=Event()
    def measure(roots):
        started.set();assert release.wait(5);return 123
    sampler=OutputSizeSampler(2,measure)
    try:
        assert sampler.sample(('job',1),[]) is None
        assert started.wait(5)
        assert sampler.sample(('job',1),[]) is None
        release.set();sampler.pending[('job',1)].result(timeout=5)
        assert sampler.sample(('job',1),[])==123
        sampler.discard(('job',1));assert not sampler.values
    finally:release.set();sampler.close()


def test_cancelled_ordered_wait_checks_before_slow_result_finishes():
    release=Event();started=Event();cancelled=Event();exited=Event();errors=[]
    def check():
        if cancelled.is_set():raise RuntimeError('cancelled')
    def work(i):started.set();assert release.wait(5);return i
    with ThreadPoolExecutor(max_workers=1) as pool:
        def consume():
            try:list(bounded_results(pool,work,[1],1,check))
            except RuntimeError as exc:errors.append(str(exc))
            finally:exited.set()
        thread=Thread(target=consume);thread.start()
        try:
            assert started.wait(5);cancelled.set();assert exited.wait(2)
        finally:release.set();thread.join(5)
    assert errors==['cancelled']
