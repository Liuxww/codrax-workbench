"""Compute permits and bounded completion overlap preserve ordered durability."""
from contextlib import nullcontext
from threading import Event, Lock

import pytest

from perfsage.vnext.case_scheduler import prepared_batches
from test_case_scheduler import jobs


def test_completed_compute_refills_capacity_before_checkpoint_finishes():
    second=Event();allocations={};released=[]
    def prepare(job,slots,complete_compute):
        allocations[job['id']]=slots
        if job['id']==0:
            complete_compute();complete_compute()  # release is idempotent
            assert second.wait(10), 'checkpoint wait kept the whole compute lease'
        else:second.set()
        return job['id']
    with prepared_batches(jobs(2,4),4,prepare,released.append,lambda:None,
                          max_job_slots=4,completion_slots=1) as completed:
        assert [result for _,result in completed]==[0,1]
    assert allocations=={0:4,1:3} and released==[0,1]


def test_completion_overlap_is_bounded_while_results_are_retained():
    full=Event();overflow=Event();tail=Event();released=[];allocations={};lock=Lock()
    def prepare(job,slots,complete_compute):
        with lock:
            allocations[job['id']]=slots
            weight=sum(allocations.values())
            if weight==6:full.set()
            if weight>6:overflow.set()
        complete_compute()
        assert tail.wait(10)
        return job['id']
    try:
        with prepared_batches(jobs(12,2),4,prepare,released.append,lambda:None,
                              max_job_slots=2,completion_slots=1) as completed:
            assert full.wait(10)
            # The contract bounds initial slot weight by capacity+job_limit.
            # A one-slot grant is legal; interleaving completion callbacks can
            # therefore admit four units with weights 2,2,1,1, rather than 3x2.
            assert not overflow.wait(.1), 'retained initial slot weight exceeded completion backpressure'
            with lock:assert sum(allocations.values())==6
            tail.set()
            assert [result for _,result in completed]==list(range(12))
    finally:tail.set()
    assert released==list(range(12))


def test_early_compute_release_still_obeys_resident_bytes():
    admitted=[];released=[]
    planned=jobs(3,2)
    for job in planned:
        job['batch']['sources']=[dict(acquisition_ref=str(job['id'])+'-'+str(i),size_bytes=3) for i in range(2)]
    def prepare(job,slots,done):
        admitted.append(job['id']);done();return job['id']
    with prepared_batches(planned,4,prepare,released.append,lambda:None,
                          byte_capacity=6,completion_slots=1) as completed:
        for _,result in completed:assert admitted==list(range(result+1))
    assert released==[0,1,2]


def test_completion_does_not_bypass_actual_memory_admission():
    headroom_checked=Event();other=Event();tail=Event();started=[];checks=[0]
    def can_admit():
        checks[0]+=1
        if checks[0]>1:
            headroom_checked.set();return tail.is_set()
        return True
    def prepare(job,slots,done):
        started.append(job['id']);done()
        if job['id']==0:
            assert headroom_checked.wait(10)
            assert not other.wait(.1)
            tail.set()
        else:other.set()
        return job['id']
    with prepared_batches(jobs(2,2),4,prepare,lambda _:None,lambda:None,
                          can_admit=can_admit,max_job_slots=2,completion_slots=1) as completed:
        assert [result for _,result in completed]==[0,1]


def test_failure_after_compute_release_drains_and_retires_other_units():
    second=Event();released=[];retired=[]
    def prepare(job,slots,done):
        done()
        if job['id']==0:
            assert second.wait(10)
            raise RuntimeError('checkpoint failed')
        second.set();return job['id']
    with pytest.raises(RuntimeError,match='checkpoint failed'):
        with prepared_batches(jobs(2,4),4,prepare,released.append,lambda:None,
                max_job_slots=4,completion_slots=1,retire=lambda job:retired.append(job['id'])) as completed:
            list(completed)
    assert released==[1] and sorted(retired)==[0,1]


def test_cancel_after_compute_release_drains_successful_tail_without_next_admission():
    cancelled=Event();tail=Event();released=[];started=[];retired=[]
    def check():
        if cancelled.is_set():raise RuntimeError('cancelled')
    def prepare(job,slots,done):
        started.append(job['id'])
        if job['id']==0:
            cancelled.set()
        done();tail.set()
        assert tail.wait(10)
        return job['id']
    with pytest.raises(RuntimeError,match='cancelled'):
        with prepared_batches(jobs(8,4),4,prepare,released.append,check,
                completion_slots=1,max_job_slots=4,retire=lambda job:retired.append(job['id'])) as completed:
            list(completed)
    assert started==released==retired==[0]


def test_ready_bypass_preserves_room_for_the_first_unit_after_compute_release():
    head_ready=Event();released=[];started=[]
    def prepare(job,slots,done):
        started.append(job['id']);done()
        if job['id']==1:head_ready.set()
        return job['id']
    with prepared_batches(jobs(6,2),4,prepare,released.append,lambda:None,
            ready=lambda job:job['id']!=0 or head_ready.is_set(),
            completion_slots=1,max_job_slots=2) as completed:
        assert [result for _,result in completed]==list(range(6))
    assert started[0]==1 and released==list(range(6))


@pytest.mark.parametrize('parallel,capacity',[(False,4),(True,1)])
def test_shared_cache_and_single_worker_remain_serial(parallel,capacity):
    started=[]
    def prepare(job,slots,done):
        started.append(job['id']);done();return job['id']
    with prepared_batches(jobs(3),capacity,prepare,lambda _:None,lambda:None,
                          parallel=parallel,completion_slots=1) as completed:
        for _,result in completed:assert started==list(range(result+1))


@pytest.mark.parametrize('invalid',[0,-1,True,False,1.5])
def test_invalid_completion_allowance_is_rejected(invalid):
    with pytest.raises(ValueError,match='completion_slots'):
        with prepared_batches(jobs(),4,lambda *args:None,lambda _:None,lambda:None,
                              completion_slots=invalid):pass


def test_native_orchestrator_releases_parallel_allowance_before_durable_write(tmp_path,monkeypatch):
    from perfsage import native_unit
    from perfsage.vnext import native_execution as execution
    from test_native_execution_n01 import _job,_outcome
    second=Event();allocations={};writes=[];real_save=execution._save_outcome
    planned=[]
    for ordinal in range(2):
        job=_job();job['request']['unit_identity']='unit-'+str(ordinal)
        job['request']['manifest']['sources']*=4
        planned.append(job)
    def execute(request,**kwargs):
        allocations[request['unit_identity']]=request['execution_slots']
        if request['unit_identity']=='unit-1':second.set()
        return _outcome(request)
    def save(root,request,outcome,guard,cancelled):
        if request['unit_identity']=='unit-0':assert second.wait(10)
        result=real_save(root,request,outcome,guard,cancelled)
        writes.append(request['unit_identity']);return result
    monkeypatch.setattr(native_unit,'execute',execute)
    monkeypatch.setattr(execution,'prepare_sources',lambda *args,**kwargs:([{'source_id':'s','path':'prepared'}],[]))
    monkeypatch.setattr(execution,'release_sources',lambda *args:None)
    monkeypatch.setattr(execution,'_save_outcome',save)
    result=execution._execute_jobs(tmp_path,planned,{'budgets':{'max_trace_bytes':1024}},
        4,nullcontext,lambda:False,resume=False)
    # Preparation completion now determines the ready set at native admission;
    # a lone ready unit may receive spare slots before its peer is prepared.
    assert set(allocations)=={'unit-0','unit-1'} and all(1<=slots<=4 for slots in allocations.values())
    assert [ref['unit_identity'] for ref in result]==['unit-0','unit-1']
    assert sorted(writes)==['unit-0','unit-1']


def test_completed_checkpoint_replay_releases_compute_without_reanalysis(tmp_path,monkeypatch):
    from perfsage import native_unit
    from perfsage.vnext import native_execution as execution
    from test_native_execution_n01 import _job,_outcome
    planned=[];original=[];second=Event();callbacks=[]
    for ordinal in range(2):
        job=_job();job['request']['unit_identity']='unit-'+str(ordinal)
        job['request']['manifest']['sources']*=4
        planned.append(job)
        original.append(execution._save_outcome(tmp_path/'native-unit-checkpoints',
            job['request'],_outcome(job['request']),nullcontext,lambda:False))
    def forbidden(*args,**kwargs):raise AssertionError('completed checkpoint was recomputed or reacquired')
    monkeypatch.setattr(native_unit,'execute',forbidden)
    monkeypatch.setattr(execution,'prepare_sources',forbidden)
    monkeypatch.setattr(execution,'_source_snapshot_error',lambda source:None)
    monkeypatch.setattr(execution,'release_sources',lambda *args:None)
    def replay(job,outcome):
        identity=job['request']['unit_identity']
        assert outcome['continuation']['budget_receipt']=={'spent':7}
        callbacks.append(identity)
        if identity=='unit-0':assert second.wait(10)
        else:second.set()
    result=execution._execute_jobs(tmp_path,planned,{'budgets':{'max_trace_bytes':1024}},
        4,nullcontext,lambda:False,resume=True,on_unit=replay)
    assert result==original and sorted(callbacks)==['unit-0','unit-1']
