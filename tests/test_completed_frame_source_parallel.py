"""Final frame CPU work reuses task permits after ordered tools finish."""
from threading import Event, Lock
from time import sleep

import pytest

from perfsage import native_unit
from perfsage.vnext.case_scheduler import prepared_batches
from test_case_scheduler import jobs


def test_completed_frames_reenter_shared_capacity_after_tool_wait():
    next_native=Event();lock=Lock();active=0;peak=0;grants=[];released=[]
    def work(job,slots,done):
        nonlocal active,peak
        if job['id']==1:next_native.set()
        done()
        # A completed unit cannot retain its original grant while tools wait.
        if job['id']==0:assert next_native.wait(5)
        with done.reacquire() as final_slots:
            with lock:
                active+=final_slots;peak=max(peak,active);grants.append(final_slots)
            try:sleep(.01)
            finally:
                with lock:active-=final_slots
        done()  # Still idempotent after the temporary lease was returned.
        return job['id']
    with prepared_batches(jobs(8,8),8,work,released.append,lambda:None,
        max_job_slots=8,minimum_slots=lambda _:4,completion_slots=1,
        deferred_completion=True,ordered=False) as results:
        assert sorted(value for _,value in results)==list(range(8))
    assert active==0 and 0<peak<=8
    assert all(1<=grant<=8 for grant in grants)
    assert sorted(released)==list(range(8))


def test_cancelled_completion_wait_drains_native_and_releases_sources():
    waiting=Event();holder=Event();abort=Event();released=[];retired=[]
    def check():
        if abort.is_set():raise native_unit.NativeUnitCancelled('cancelled completion wait')
    def work(job,slots,done):
        if job['id']==0:
            done();assert holder.wait(5);waiting.set()
            with done.reacquire():raise AssertionError('holder still owns all CPU permits')
        holder.set()
        assert waiting.wait(5)
        # The blocked completion checks authority outside the budget lock.
        abort.set();sleep(.08);done()
        return job['id']
    with pytest.raises(native_unit.NativeUnitCancelled,match='completion wait'):
        with prepared_batches(jobs(2,4),4,work,released.append,check,
            max_job_slots=4,minimum_slots=lambda _:4,completion_slots=1,
            deferred_completion=True,ordered=False,retire=lambda job:retired.append(job['id'])) as results:
            list(results)
    assert sorted(retired)==[0,1]
    assert released==[1]


def test_finalization_failure_returns_temporary_permits_and_drains():
    finished=Event();retired=[]
    def work(job,slots,done):
        done()
        with done.reacquire():
            if job['id']==0:
                assert finished.wait(5)
                raise ValueError('frame evidence rejected')
            finished.set()
        return job['id']
    with pytest.raises(ValueError,match='frame evidence rejected'):
        with prepared_batches(jobs(2,2),4,work,lambda _:None,lambda:None,
            max_job_slots=2,completion_slots=1,deferred_completion=True,
            ordered=False,retire=lambda job:retired.append(job['id'])) as results:
            list(results)
    assert sorted(retired)==[0,1]


def test_actual_owned_finalizer_receives_reacquired_source_slots(tmp_path,monkeypatch):
    from contextlib import nullcontext
    from perfsage.vnext import native_execution as execution, native_tools
    from test_native_source_planning_parallel import planning_request
    request=planning_request(tmp_path/'inputs','frame_duration',count=6)
    request.update(output_profile='report',final_frame_results=True,frame_cards_only=True)
    config=request['manifest']['config']
    config['codrax']['enabled']=True
    class Tools:
        def __enter__(self):return self
        def __exit__(self,*_):pass
        def run(self,order,outcome,assets,**_):return outcome
        def skip(self,order):pass
    monkeypatch.setattr(native_tools,'ToolSession',lambda *a,**kw:Tools())
    monkeypatch.setattr(execution,'prepare_sources',lambda *a,**kw:(request['input_assets'],[]))
    monkeypatch.setattr(execution,'release_sources',lambda *a:None)
    calls=[];finalize=native_unit.NativeOwnedOutcome.finalize_frames
    def observed(self,*args,**kwargs):
        calls.append(kwargs['execution_slots'])
        return finalize(self,*args,**kwargs)
    monkeypatch.setattr(native_unit.NativeOwnedOutcome,'finalize_frames',observed)
    run=tmp_path/'run';run.mkdir()
    refs=execution._execute_jobs(run,[dict(batch=dict(sources=request['manifest']['sources']),request=request)],
        config,8,nullcontext,lambda:False,resume=False)
    assert calls==[6] and len(refs)==1
    assert not list(tmp_path.rglob('*.psfacts'))
