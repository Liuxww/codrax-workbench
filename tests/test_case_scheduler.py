"""Execution admission reserves a single bounded Trace working set."""
from threading import Event, Lock
import pytest
from perfsage.vnext.case_scheduler import prepared_batches, resident_batch_bytes
from perfsage.result_retention import cache_home, source_cache_root
from perfsage.vnext.case_working_set import release_batch


def jobs(count=3, size=2):
    return [dict(id=index,batch=dict(case_identities=[dict(execution=index)],
                                   sources=[{}]*size)) for index in range(count)]


def test_unassigned_group_bound_is_logged_before_preparation(caplog):
    planned=jobs(1,4000)
    planned[0]['batch']['ownership']='unassigned'
    with prepared_batches(planned,48,lambda job,n:n,lambda _:None,lambda:None,
                          max_job_slots=8,ready_slots=True) as results:
        assert [value for job,value in results]==[8]
    assert 'max_sources=4000 case_groups=0 shared_groups=0 unassigned_groups=1 unassigned_sources=4000 main_ceiling=8' in caplog.text


def test_staged_inputs_report_residency_gate_while_compute_has_room(caplog):
    from time import sleep
    def prepare(job,slots,done,value):
        sleep(.08)
        done()
        return value
    with prepared_batches(jobs(2,1),4,prepare,lambda _:None,lambda:None,
            ordered=False,input_prepare=lambda job:job['id'],completion_slots=1,
            byte_capacity=1,prepared_weight=lambda job:1) as results:
        assert [value for _,value in results]==[0,1]
    assert 'status=ended reason=resident_storage' in caplog.text


def test_compressed_inputs_reclaim_only_measured_savings_before_compute_finishes():
    second=Event()
    def prepare(job,slots,done,value):
        if job['id']==0:assert second.wait(5)
        else:second.set()
        done()
        return value
    with prepared_batches(jobs(2,1),2,prepare,lambda _:None,lambda:None,
            input_prepare=lambda job:job['id'],completion_slots=1,ordered=False,
            prepared_weight=lambda job:8,byte_capacity=10,prepared_savings=lambda value:6) as results:
        assert sorted(value for _,value in results)==[0,1]


def test_consumed_buffer_releases_capacity_before_slow_frame_writer():
    from concurrent.futures import ThreadPoolExecutor
    successor=Event()
    def write():
        assert successor.wait(5),'buffer remained charged while writing'
        return 0
    def compute(job,slots,done,value):
        done()
        done()
        if value==0:return writer.submit(write)
        successor.set()
        return value
    with ThreadPoolExecutor(max_workers=1) as writer:
        with prepared_batches(jobs(2,1),2,compute,lambda _:None,lambda:None,ordered=False,
                deferred_completion=True,completion_slots=1,input_prepare=lambda job:job['id'],
                prepared_weight=lambda job:1,byte_capacity=1) as results:
            assert sorted(value for _,value in results)==[0,1]


def test_slow_memory_sample_allows_compute_release_and_result_consumption():
    sampling=Event();consumed=Event();started=[];checks=0

    def can_admit():
        nonlocal checks
        checks+=1
        if checks==2:
            sampling.set()
            assert consumed.wait(3)
        return True

    def prepare(job,slots,complete_compute):
        started.append(job['id'])
        if job['id']==0:
            assert sampling.wait(3)
        complete_compute()
        return job['id']

    with prepared_batches(jobs(2,size=1),2,prepare,lambda _:None,lambda:None,
                          can_admit=can_admit,completion_slots=1,deferred_completion=True) as batches:
        try:
            assert next(batches)[1]==0
            assert started==[0]
        finally:
            consumed.set()
        assert [result for _,result in batches]==[1]


def test_cancellation_during_memory_sample_prevents_admission():
    cancelled=Event()
    def can_admit():
        cancelled.set()
        return True
    def check():
        if cancelled.is_set():raise RuntimeError('cancelled during memory sample')
    def prepare(*_):
        pytest.fail('cancelled unit was submitted')

    with pytest.raises(RuntimeError,match='cancelled during memory sample'):
        with prepared_batches(jobs(1),2,prepare,lambda _:None,check,can_admit=can_admit) as batches:
            list(batches)


def test_spare_slot_admits_next_execution_and_results_keep_order():
    second=Event();third=Event();released=[];allocations={};lock=Lock()
    def prepare(job,slots):
        with lock:allocations[job['id']]=slots
        if job['id']==1:second.set()
        if job['id']==2:third.set()
        return job['id']
    with prepared_batches(jobs(),3,prepare,released.append,lambda:None) as batches:
        for job,result in batches:
            if result==0:
                assert second.wait(5)
                assert all(0<slots<=3 for slots in allocations.values())
    assert set(allocations)=={0,1,2}
    assert released==[0,1,2]


def test_failure_drains_and_closes_unconsumed_resources():
    other=Event();released=[]
    def prepare(job,slots):
        if job['id']==1:other.set()
        return job['id']
    with pytest.raises(RuntimeError,match='publication'):
        with prepared_batches(jobs(2),3,prepare,released.append,lambda:None) as batches:
            for job,result in batches:
                assert other.wait(5)
                raise RuntimeError('publication failure')
    assert sorted(released)==[0,1]


def test_cancel_stops_next_admission_and_releases_current():
    cancelled=False;started=[];released=[]
    def check():
        if cancelled:raise RuntimeError('cancelled')
    def prepare(job,slots):
        started.append(job['id']);return job['id']
    with pytest.raises(RuntimeError,match='cancelled'):
        with prepared_batches(jobs(),2,prepare,released.append,check) as batches:
            for _,result in batches:cancelled=True
    assert released==started and started[0]==0


def test_legacy_shared_cache_batch_remains_a_serial_barrier():
    planned=jobs(2);started=[];released=[]
    def prepare(job,slots):
        started.append(job['id']);return job['id']
    with prepared_batches(planned,4,prepare,released.append,lambda:None,parallel=False) as batches:
        for _,result in batches:
            if result==0:assert started==[0]
    assert released==[0,1]


@pytest.mark.parametrize('identities',[[],[dict(execution=1),dict(execution=2)]])
def test_non_single_identity_batch_refills_spare_workers(identities):
    planned=jobs(4,size=2);planned[0]['batch']['case_identities']=identities
    second=Event();allocations={};released=[]
    def prepare(job,slots):
        allocations[job['id']]=slots
        if job['id']==1:second.set()
        elif job['id']==0:assert second.wait(5)
        return job['id']
    with prepared_batches(planned,4,prepare,released.append,lambda:None) as batches:
        for _,result in batches:
            if result==0:
                assert allocations[0]==2 and allocations[1]==2
    assert released==[0,1,2,3]


def test_mixed_batches_fill_32_slots_without_changing_consumer_order():
    planned=jobs(4,size=1)
    for job,size in zip(planned,[13,11,8,2]):
        job['batch']['sources']=[{}]*size
        job['batch']['case_identities']=[]
    full=Event();allocations={};released=[];lock=Lock()
    def prepare(job,slots):
        with lock:
            allocations[job['id']]=slots
            if sum(allocations.values())==32:full.set()
        if job['id']<3:assert full.wait(5)
        return job['id']
    with prepared_batches(planned,32,prepare,released.append,lambda:None) as batches:
        for _,result in batches:
            if result==0:assert {key:allocations[key] for key in range(3)}=={0:13,1:11,2:8}
    assert released==[0,1,2,3]


def test_large_units_share_24_slots_at_the_native_four_worker_limit():
    planned=jobs(6,size=12);full=Event();allocations={};lock=Lock();released=[]
    def prepare(job,slots):
        with lock:
            allocations[job['id']]=slots
            if len(allocations)==6:full.set()
        assert full.wait(5), 'a large unit reserved workers it cannot execute'
        return job['id']
    with prepared_batches(planned,24,prepare,released.append,lambda:None,max_job_slots=4) as batches:
        for job,result in batches:pass
    assert allocations=={index:4 for index in range(6)}
    assert released==list(range(6))


@pytest.mark.parametrize('limit',[True,False,0,-1,1.5])
def test_invalid_per_unit_capacity_is_rejected(limit):
    with pytest.raises(ValueError,match='max_job_slots'):
        with prepared_batches(jobs(),24,lambda *args:None,lambda *args:None,lambda:None,max_job_slots=limit):pass


def test_memory_wait_is_observable_without_changing_order(caplog):
    import logging
    checks=[0];released=[]
    def can_admit():
        checks[0]+=1
        return checks[0]>2,dict(uss_bytes=112,budget_bytes=100,available_bytes=24,
            memory_sample_complete=True,unmeasured_processes=0,root_pid=123)
    with caplog.at_level(logging.WARNING):
        with prepared_batches(jobs(2,size=1),24,lambda job,slots:job['id'],released.append,
                lambda:None,can_admit=can_admit,max_job_slots=4) as batches:
            for job,result in batches:pass
    assert released==[0,1]
    assert any('status=waiting reason=memory_headroom' in row.message for row in caplog.records)
    assert 'uss_bytes=112 budget_bytes=100 available_bytes=24' in caplog.text
    assert 'memory_sample_complete=True unmeasured_processes=0 root_pid=123' in caplog.text
    assert any('status=ended reason=memory_headroom' in row.message for row in caplog.records)


@pytest.mark.parametrize('capacity',[2,4])
def test_private_pair_reads_follow_compute_capacity(capacity):
    from threading import Barrier
    concurrent=capacity//2
    started=Barrier(concurrent)
    extra=Event()
    def read(job):
        if job['id']==concurrent:extra.set()
        return job['id']
    def prepare(job,slots,done,index):
        if index<concurrent:
            started.wait(5)
            early=extra.wait(.2)
            started.wait(5)
            assert not early
        done()
        return index
    with prepared_batches(jobs(concurrent+1,size=2),capacity,prepare,lambda _:None,lambda:None,
            ordered=False,ready_slots=True,slot_limit=lambda job:2,completion_slots=1,
            deferred_completion=True,input_prepare=read,input_workers=capacity,
            prepared_weight=lambda job:2,byte_capacity=20) as batches:
        assert sorted(result for _,result in batches)==list(range(concurrent+1))


def test_last_private_pair_takes_back_projection_slot_before_write_finishes():
    from concurrent.futures import ThreadPoolExecutor
    projecting=Event()
    loaded=Event()
    computing=Event()
    def project(done):
        with done.reacquire(maximum=1):
            projecting.set()
            assert loaded.wait(5)
            computing.wait(.25)
        assert computing.wait(5)
        return 0
    def read(job):
        if job['id']==1:loaded.set()
        return job['id']
    def prepare(job,slots,done,index):
        if index==0:
            done()
            return writer.submit(project,done)
        computing.set()
        assert slots==2
        done()
        return index
    with ThreadPoolExecutor(max_workers=1) as writer:
        with prepared_batches(jobs(2,size=2),2,prepare,lambda _:None,lambda:None,
                ordered=False,ready_slots=True,share_pending=True,completion_slots=1,
                ready=lambda job:job['id']==0 or projecting.is_set(),
                deferred_completion=True,input_prepare=read,prepared_weight=lambda job:2,
                byte_capacity=20) as batches:
            assert sorted(result for _,result in batches)==[0,1]


def test_two_tasks_stop_prefetch_when_compute_waits_for_memory():
    """Both tasks have one ready input. A second wave would exhaust headroom."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    held=set()
    lock=Lock()
    snapshots=[]
    blocked=Barrier(2,action=lambda:snapshots.append(len(held)),timeout=5)

    def run(task):
        attempts=0
        def reserve(job):
            key=task,job['id']
            with lock:held.add(key)
            return 1
        def release(key):
            with lock:held.remove(key)
        def admit():
            nonlocal attempts
            attempts+=1
            if attempts==1:
                blocked.wait()
                return False
            if attempts==2:blocked.wait()
            return True
        def compute(job,slots,done,key):
            release(key)
            done()
            return job['id']
        with prepared_batches(jobs(2,1),1,compute,lambda _:None,lambda:None,
                ready=lambda job:job['id']==0 or attempts>0,
                input_prepare=lambda job:(task,job['id']),input_workers=1,discard_input=release,can_admit=admit,
                byte_capacity=2,prepared_weight=reserve,completion_slots=1,
                deferred_completion=True) as batches:
            return [result for _,result in batches]
    with ThreadPoolExecutor(max_workers=2) as workers:
        assert list(workers.map(run,range(2)))==[[0,1],[0,1]]
    assert snapshots==[2,2]
    assert not held


def test_case_cleanup_does_not_delete_other_active_cache_or_external_inputs(tmp_path):
    run=tmp_path/'run';run.mkdir()
    a=dict(cache_scope='run',_case_cache_namespace='abcd')
    b=dict(cache_scope='run',_case_cache_namespace='ef01')
    for manifest in (a,b):
        root=source_cache_root(run,manifest);root.mkdir(parents=True)
        (root/'one.sqlite').write_bytes(b'db')
        (cache_home(run,manifest)/'fact-query-cache.sqlite').write_bytes(b'facts')
    original=tmp_path/'original.ftrace';original.write_bytes(b'original')
    release_batch(run,'a',[dict(path=str(original))],a)
    assert not cache_home(run,a).exists()
    assert (source_cache_root(run,b)/'one.sqlite').read_bytes()==b'db'
    assert original.read_bytes()==b'original'
    with pytest.raises(ValueError):cache_home(run,dict(cache_scope='run',_case_cache_namespace='../outside'))


@pytest.mark.parametrize('known',[False,True])
def test_resident_byte_budget_holds_ready_batches_until_consumption(known):
    planned=jobs(3,size=1);started=[];released=[]
    for job in planned:
        job['batch']['sources']=[dict(acquisition_ref=str(job['id']),size_bytes=6 if known else None,max_size_bytes=6)]
    def prepare(job,slots):
        started.append(job['id']);return job['id']
    capacity=10 if known else 400*1024*1024
    with prepared_batches(planned,3,prepare,released.append,lambda:None,byte_capacity=capacity) as batches:
        for _,result in batches:
            assert started==list(range(result+1))
    assert released==[0,1,2]


def test_oversized_known_case_is_rejected_before_acquisition():
    planned=jobs(1,size=1);started=[]
    planned[0]['batch']['sources']=[dict(acquisition_ref='one',size_bytes=11)]
    with pytest.raises(ValueError,match='resident storage budget'):
        with prepared_batches(planned,3,lambda *args:started.append(args),lambda _:None,
                              lambda:None,byte_capacity=10) as batches:
            list(batches)
    assert not started


@pytest.mark.parametrize('unknown',[{}, {'size_bytes':0}, {'size_bytes':None}])
def test_unknown_trace_residency_uses_per_trace_estimate(unknown):
    sources=[dict(acquisition_ref='unknown-a',**unknown),
             dict(acquisition_ref='unknown-b',**unknown),
             dict(acquisition_ref='known',size_bytes=123),
             dict(path='external.ftrace',size_bytes=0)]
    assert resident_batch_bytes(sources,1024**3)==2*250*1024*1024+123


def test_unknown_trace_units_overlap_within_byte_budget():
    planned=jobs(2,size=1);second=Event();released=[]
    for job in planned:
        job['batch']['sources']=[dict(acquisition_ref=str(job['id']),size_bytes=0)]
    def prepare(job,slots):
        if job['id']==1:second.set()
        else:assert second.wait(5), 'unknown Trace reserved the entire byte budget'
        return job['id']
    with prepared_batches(planned,2,prepare,released.append,lambda:None,
                          byte_capacity=500*1024*1024) as batches:
        assert [result for _,result in batches]==[0,1]
    assert released==[0,1]


def test_unknown_trace_estimates_still_enforce_batch_capacity():
    from perfsage.vnext.source_lifecycle import SourceCapacityError
    sources=[dict(acquisition_ref=str(index),size_bytes=0) for index in range(3)]
    with pytest.raises(SourceCapacityError,match='resident storage budget'):
        resident_batch_bytes(sources,500*1024*1024)
