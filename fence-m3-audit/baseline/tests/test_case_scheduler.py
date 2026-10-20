"""Execution admission reserves a single bounded Trace working set."""
from threading import Event, Lock
import pytest
from perfsage.vnext.case_scheduler import prepared_batches
from perfsage.result_retention import cache_home, source_cache_root
from perfsage.vnext.case_working_set import release_batch


def jobs(count=3, size=2):
    return [dict(id=index,batch=dict(case_identities=[dict(execution=index)],
                                   sources=[{}]*size)) for index in range(count)]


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
    with prepared_batches(planned,3,prepare,released.append,lambda:None,byte_capacity=10) as batches:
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
