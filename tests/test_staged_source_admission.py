"""Independent bounded input preparation precedes native compute admission."""
from contextlib import nullcontext
from threading import Event, Lock, enumerate as threads

import pytest

from perfsage import native_unit
from perfsage.vnext.case_scheduler import prepared_batches
from test_case_scheduler import jobs


def test_disabled_bypass_keeps_input_room_for_delayed_head():
    from time import monotonic
    head_ready,first_successor,second_successor=Event(),Event(),Event()
    prepared=[];released=[];retired=[];deadline=monotonic()+3
    def check():
        if monotonic()>deadline:raise TimeoutError('head blocked by successor input window')
    def inputs(job):
        prepared.append(job['id'])
        if job['id']==1:first_successor.set()
        if job['id']==2:second_successor.set()
        return job['id']
    def compute(job,slots,done,value):
        assert slots==1
        done();return value
    with prepared_batches(jobs(3,1),1,compute,released.append,check,
            ordered=False,ready_bypass=False,completion_slots=1,deferred_completion=True,
            input_prepare=inputs,input_workers=1,
            ready=lambda job:job['id']!=0 or head_ready.is_set(),
            retire=lambda job:retired.append(job['id'])) as results:
        # The fixed scheduler may reserve its only input worker for the head;
        # the old scheduler prepares both successors before the head is ready.
        first_successor.wait(.2)
        # Before the fix both ready successors fill the two-input window;
        # compute cannot bypass them, and the newly ready head has no room.
        second_successor.wait(.2)
        head_ready.set()
        assert [value for _,value in results]==[0,1,2]
    assert prepared.index(0)<prepared.index(2)
    assert released==retired==[0,1,2]


def test_slow_preparation_does_not_reserve_native_compute_slots():
    planned=jobs(2,20);slow=Event();native=Event();released=[]
    def inputs(job):
        if job['id']==0:assert slow.wait(5)
        return job['id']
    def compute(job,slots,done,value):
        try:
            assert value==job['id'] and slots==8
            if job['id']==1:native.set();slow.set()
            return value
        finally:done()
    with prepared_batches(planned,8,compute,released.append,lambda:None,ordered=False,
        completion_slots=1,deferred_completion=True,ready_slots=True,minimum_slots=lambda _:4,
        max_job_slots=8,input_prepare=inputs,input_workers=2) as results:
        try:assert native.wait(5), 'slow IO held the native lease'
        finally:slow.set()
        assert sorted(value for _,value in results)==[0,1]
    assert sorted(released)==[0,1]


def test_preparation_pool_and_waiting_input_frontier_are_bounded():
    release_io,release_compute,first_wave,buffered,overflow=Event(),Event(),Event(),Event(),Event()
    lock=Lock();started=[];active=0;peak=0
    def inputs(job):
        nonlocal active,peak
        with lock:
            active+=1;peak=max(peak,active);started.append(job['id'])
            if len(started)==2:first_wave.set()
            if len(started)==6:buffered.set()
            if len(started)>6:overflow.set()
        try:assert release_io.wait(5);return job['id']
        finally:
            with lock:active-=1
    def compute(job,slots,done,value):
        try:assert release_compute.wait(5);return value
        finally:done()
    with prepared_batches(jobs(20,1),2,compute,lambda _:None,lambda:None,ordered=False,
        completion_slots=1,deferred_completion=True,input_prepare=inputs,input_workers=2) as results:
        try:
            assert first_wave.wait(5)
            release_io.set();assert buffered.wait(5)
            assert not overflow.wait(.1), 'waiting input metadata was unbounded'
        finally:release_io.set();release_compute.set()
        assert sorted(value for _,value in results)==list(range(20))
    assert peak==2 and active==0


def test_raw_byte_reservation_transfers_to_compute_until_consumer_release():
    planned=jobs(4,1);second,third=Event(),Event()
    for job in planned:job['batch']['sources']=[dict(acquisition_ref=str(job['id']),size_bytes=4)]
    def inputs(job):
        if job['id']==1:second.set()
        if job['id']==2:third.set()
        return job['id']
    def compute(job,slots,done,value):done();return value
    with prepared_batches(planned,2,compute,lambda _:None,lambda:None,ordered=False,byte_capacity=8,
        completion_slots=1,deferred_completion=True,input_prepare=inputs,input_workers=2) as results:
        assert second.wait(5)
        assert not third.wait(.1), 'compute handoff released resident bytes prematurely'
        first=next(results)[1]
        tail=[value for _,value in results]
    assert sorted([first,*tail])==list(range(4)) and third.is_set()


@pytest.mark.parametrize('failure',['prepare','cancel'])
def test_preparation_failure_and_cancel_abort_and_drain_all_owners(failure):
    stopped,entered=Event(),Event();retired=[]
    primary=ValueError('input preparation failed')
    def check():
        if stopped.is_set():raise native_unit.NativeUnitCancelled('cancel staged preparation')
    def inputs(job):
        if job['id']==0:
            entered.set()
            while not stopped.wait(.01):check()
            check()
        assert entered.wait(5)
        if failure=='prepare':raise primary
        stopped.set();check()
    def forbidden(*args):raise AssertionError('unprepared unit entered native')
    expected=ValueError if failure=='prepare' else native_unit.NativeUnitCancelled
    with pytest.raises(expected) as caught:
        with prepared_batches(jobs(2,1),2,forbidden,lambda _:None,check,ordered=False,
            ordered_followup=True,completion_slots=1,deferred_completion=True,
            input_prepare=inputs,input_workers=2,retire=lambda job:retired.append(job['id'])) as results:
            try:list(results)
            finally:stopped.set()
    if failure=='prepare':assert caught.value is primary
    assert sorted(retired)==[0,1]
    assert not any(t.name.startswith(('source-prepare','case-prepare','case-admission')) for t in threads())


def test_native_owner_prepares_outside_compute_and_caps_large_units_at_eight(tmp_path,monkeypatch,caplog):
    from perfsage.vnext import native_execution as execution
    from test_native_execution_n01 import _job,_outcome
    planned=[];unblock=Event();allocations={};prepared=[]
    for index in range(2):
        job=_job();job['request']['unit_identity']='unit-'+str(index)
        job['batch']['sources']=[{}]*20;job['request']['manifest']['sources']*=20
        planned.append(job)
    def inputs(run,unit,*args,**kwargs):
        prepared.append(unit)
        if unit=='unit-0':assert unblock.wait(5)
        return [],[]
    def execute(request,**kwargs):
        allocations[request['unit_identity']]=request['execution_slots']
        if request['unit_identity']=='unit-1':unblock.set()
        return _outcome(request)
    monkeypatch.setattr(execution,'prepare_sources',inputs)
    monkeypatch.setattr(execution,'release_sources',lambda *args:None)
    monkeypatch.setattr(native_unit,'execute',execute)
    try:
        refs=execution._execute_jobs(tmp_path,planned,{'budgets':{'max_trace_bytes':1024}},16,
                                     nullcontext,lambda:False,resume=False)
    finally:unblock.set()
    assert allocations=={'unit-1':8,'unit-0':8} and sorted(prepared)==['unit-0','unit-1']
    assert [ref['unit_identity'] for ref in refs]==['unit-0','unit-1']
    messages=[row.getMessage() for row in caplog.records if 'stage=unit_phase status=running' in row.getMessage()
              and 'phase=source_prepare ' in row.getMessage()]
    assert len(messages)==2 and all('workers=0 ' in message for message in messages)


def test_full_prepared_frontier_keeps_room_for_missing_ordered_head(tmp_path,monkeypatch):
    from test_ready_unit_bypass import tool_session
    head_ready,waiting,stopped=Event(),Event(),Event()
    grants=[];blocked=[];lock=Lock()
    session=tool_session(tmp_path,monkeypatch,stopped,grants)
    def compute(job,slots,done,value):
        done()
        if job['id']:
            with lock:
                blocked.append(job['id'])
                if len(blocked)==2:waiting.set()
        return int(session.run(job['id'],{'unit_identity':str(value)},[])['unit_identity'])
    with prepared_batches(jobs(12,1),3,compute,lambda _:None,lambda:None,ordered=False,
        ready=lambda job:job['id']!=0 or head_ready.is_set(),ordered_followup=True,
        completion_slots=1,deferred_completion=True,input_prepare=lambda job:job['id'],input_workers=2) as results:
        try:
            assert waiting.wait(5) and grants==[]
            head_ready.set()
            assert sorted(value for _,value in results)==list(range(12))
        finally:head_ready.set();stopped.set()
    assert grants==list(range(12))


def test_queued_checkpoint_replay_revalidates_source_then_can_resume(tmp_path,monkeypatch):
    from perfsage.vnext import native_execution as execution
    from test_native_execution_n01 import _job,_outcome
    job=_job();changed=Event()
    saved=execution._save_outcome(tmp_path/'native-unit-checkpoints',job['request'],
                                  _outcome(job['request']),nullcontext,lambda:False)
    original=execution._load_outcome(saved)
    monkeypatch.setattr(execution,'_source_snapshot_error',lambda _: 'changed' if changed.is_set() else None)
    def forbidden(*args,**kwargs):raise AssertionError('reusable checkpoint was computed or reacquired')
    monkeypatch.setattr(native_unit,'execute',forbidden)
    monkeypatch.setattr(execution,'prepare_sources',forbidden)
    monkeypatch.setattr(execution,'release_sources',lambda *args:None)
    def admit():changed.set();return True
    with pytest.raises(native_unit.NativeUnitRejected,match='source changed after checkpoint preparation'):
        execution._execute_jobs(tmp_path,[job],{'budgets':{'max_trace_bytes':1024}},8,nullcontext,
                                lambda:False,resume=True,can_admit=admit)
    assert execution._load_outcome(saved)==original
    changed.clear()
    assert execution._execute_jobs(tmp_path,[job],{'budgets':{'max_trace_bytes':1024}},8,
                                    nullcontext,lambda:False,resume=True)==[saved]


def test_cancel_real_input_copy_cleans_temporary_then_reruns(tmp_path,monkeypatch):
    import hashlib
    from perfsage.vnext import native_execution as execution
    from test_native_execution_n01 import _job,_outcome
    job=_job();path=tmp_path/'input.ftrace';data=b'# synthetic copy payload\n'*50000
    path.write_bytes(data)
    job['batch']['sources'][0].update(path=str(path),format='text_ftrace',status='observed',
                                     sha256=hashlib.sha256(data).hexdigest())
    computed=[];stop=Event()
    def execute(request,**kwargs):computed.append(request);return _outcome(request)
    monkeypatch.setattr(native_unit,'execute',execute)
    def cancelled():
        if stop.is_set():return True
        for p in tmp_path.rglob('*.copying'):
            try:
                if p.stat().st_size>0:stop.set();return True
            except FileNotFoundError:pass
        return False
    config={'budgets':{'max_trace_bytes':len(data)+1}}
    with pytest.raises(native_unit.NativeUnitCancelled):
        execution._execute_jobs(tmp_path,[job],config,8,nullcontext,cancelled,resume=False)
    assert not computed and not list(tmp_path.rglob('*.copying'))
    refs=execution._execute_jobs(tmp_path,[job],config,8,nullcontext,lambda:False,resume=True)
    assert len(refs)==len(computed)==1 and path.read_bytes()==data
    assert not list(tmp_path.rglob('*.copying'))
