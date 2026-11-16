"""Production slot policy: more ready units, weighted floors, wide tail grants."""
from contextlib import nullcontext
from threading import Event, Lock, enumerate as threads

from perfsage.vnext.case_scheduler import prepared_batches
from test_native_execution_n01 import _job


def policy(tmp_path, monkeypatch, widths, capacity):
    from perfsage.vnext import case_scheduler, native_execution
    planned=[]
    for index,width in enumerate(widths):
        job=_job()
        job['request']['unit_identity']='unit-'+str(index)
        sources=[dict(job['batch']['sources'][0],source_id=f'{index}-{i}') for i in range(width)]
        job['batch']['sources']=sources
        job['request']['manifest']['sources']=sources
        planned.append(job)
    captured={}
    class Captured(Exception):pass
    def capture(jobs,capacity,*args,**kwargs):
        captured.update(minimum={id(j):kwargs['minimum_slots'](j) for j in jobs},
                        limit={id(j):kwargs['slot_limit'](j) for j in jobs})
        raise Captured
    with monkeypatch.context() as patch:
        patch.setattr(case_scheduler,'prepared_batches',capture)
        try:
            native_execution._execute_jobs(tmp_path,planned,{'budgets':{'max_trace_bytes':1024}},
                capacity,nullcontext,lambda:False,resume=False)
        except Captured:pass
        else:raise AssertionError('production slot policy was not captured')
    return planned,captured


def test_production_floors_preserve_source_size_and_worker_budget(tmp_path,monkeypatch):
    widths=[1,4,8,9,15,16,17,20,25,40]
    for capacity in [1,2,43]:
        jobs,grants=policy(tmp_path/str(capacity),monkeypatch,widths,capacity)
        assert [grants['minimum'][id(j)] for j in jobs]==[
            min(capacity,n) for n in [1,1,1,2,2,2,3,3,4,4]]
        assert [grants['limit'][id(j)] for j in jobs]==[
            min(capacity,n) for n in [1,4,8,8,8,8,8,8,8,8]]


def test_ready_backlog_admits_43_units_instead_of_21(tmp_path,monkeypatch):
    jobs,policy_values=policy(tmp_path,monkeypatch,[8]*53,43)
    release,full=Event(),Event();lock=Lock();active={};granted={};retired=[]
    def compute(job,slots,done):
        with lock:
            active[id(job)]=slots;granted[id(job)]=slots
            assert sum(active.values())<=43
            if len(active)==43:full.set()
        try:
            assert release.wait(10)
            return job['request']['unit_identity']
        finally:
            with lock:active.pop(id(job))
            done();done()  # Completion remains idempotent with many small grants.
    with prepared_batches(jobs,43,compute,retired.append,lambda:None,ordered=False,
        ready_slots=True,completion_slots=1,deferred_completion=True,max_job_slots=8,
        minimum_slots=lambda j:policy_values['minimum'][id(j)],
        slot_limit=lambda j:policy_values['limit'][id(j)]) as results:
        try:
            assert full.wait(10),granted
            with lock:assert len(granted)==43 and set(granted.values())=={1}
        finally:release.set()
        assert len(list(results))==53
    assert len(retired)==53 and not active
    assert not any(t.name.startswith(('case-admission','case-prepare')) for t in threads())


def test_large_unit_keeps_weighted_grant_and_tail_recovers_eight_slots(tmp_path,monkeypatch):
    jobs,policy_values=policy(tmp_path,monkeypatch,[20,2,20],8)
    full,release,tail_ready=Event(),Event(),Event();lock=Lock();granted={};finished=0
    def compute(job,slots,done):
        nonlocal finished
        index=jobs.index(job)
        with lock:
            granted[index]=slots
            if 0 in granted and 1 in granted:full.set()
        try:
            if index<2:assert release.wait(10)
            return index
        finally:
            done()
            with lock:
                finished+=1
                if finished==2:tail_ready.set()
    with prepared_batches(jobs,8,compute,lambda _:None,lambda:None,ordered=False,
        ready=lambda job:job is not jobs[2] or tail_ready.is_set(),
        ready_slots=True,completion_slots=1,deferred_completion=True,max_job_slots=8,
        minimum_slots=lambda j:policy_values['minimum'][id(j)],
        slot_limit=lambda j:policy_values['limit'][id(j)]) as results:
        try:
            assert full.wait(10)
            assert granted=={0:6,1:2}
        finally:release.set()
        assert sorted(value for _,value in results)==[0,1,2]
    assert granted=={0:6,1:2,2:8}


def test_twenty_source_native_three_slot_result_and_recovery_match_eight(tmp_path):
    from copy import deepcopy
    from perfsage import native_unit
    from test_native_source_residency import request, business_result
    value=request(tmp_path,count=20,workers=8)
    frozen=deepcopy(value)
    wide=native_unit.execute(value)
    narrow_request=dict(value,execution_slots=3)
    narrow=native_unit.execute(narrow_request)
    recovered=native_unit.execute(dict(narrow_request,input_assets=deepcopy(narrow['continuation']['assets'])))
    assert business_result(wide)==business_result(narrow)==business_result(recovered)
    assert value==frozen
