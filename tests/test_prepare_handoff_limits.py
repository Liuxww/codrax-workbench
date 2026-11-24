"""Independent input concurrency and bounded completion ownership, not CPU policy."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager,nullcontext
from threading import Event,Lock,enumerate as threads
import json

import pytest

from perfsage import native_unit
from perfsage.runtime_storage import run_storage,validate_storage
from perfsage.vnext import native_execution as execution
from perfsage.vnext.case_scheduler import prepared_batches
from perfsage.vnext.io_writers import CompletionWriters
from perfsage.workbench.contracts import runtime_limits
from test_case_scheduler import jobs
from test_io_publication_pipeline import layout as _layout
from test_native_execution_n01 import _job,_outcome


def layout(run,**overrides):
    settings=_layout(run,**overrides)
    if 'queue_units' not in overrides:
        settings.pop('queue_units')
        (run/'import.json').write_text(json.dumps({'_runtime_storage':settings}),encoding='utf8')
    return settings


def test_operator_prepare_limit_reaches_native_pipeline_without_using_cpu_slots(tmp_path,monkeypatch):
    layout(tmp_path,unit_prepare_workers=16)
    captured={}
    @contextmanager
    def capture(*args,**kwargs):
        captured.update(kwargs);yield iter(())
    from perfsage.vnext import case_scheduler
    monkeypatch.setattr(case_scheduler,'prepared_batches',capture)
    execution._execute_jobs(tmp_path,[],{'budgets':{'max_trace_bytes':1024}},2,
                            nullcontext,lambda:False,resume=False)
    assert captured['input_workers']==16
    assert captured['completion_slot_limit']==8


@pytest.mark.parametrize('width',[8,16])
def test_preparation_width_is_independent_of_two_compute_slots(width):
    entered,release=Event(),Event();lock=Lock();count=0;native_active=0;peak=0
    def inputs(job):
        nonlocal count
        with lock:
            count+=1
            if count==width:entered.set()
        assert release.wait(5)
        return job['id']
    def compute(job,slots,done,value):
        nonlocal native_active,peak
        with lock:native_active+=slots;peak=max(peak,native_active)
        try:return value
        finally:
            with lock:native_active-=slots
            done()
    with prepared_batches(jobs(width,1),2,compute,lambda _:None,lambda:None,
        input_prepare=inputs,input_workers=width,completion_slots=1,
        deferred_completion=True,ordered=False) as results:
        try:
            assert entered.wait(5)
            assert native_active==0
        finally:release.set()
        assert sorted(value for _,value in results)==list(range(width))
    assert peak<=2 and native_active==0


def test_slow_writer_does_not_pin_compute_threads_or_retire_sources_early(tmp_path,monkeypatch):
    layout(tmp_path,writers_per_disk=1,unit_prepare_workers=16)
    release,all_computed=Event(),Event();lock=Lock();computed=[];retired=[]
    planned=[]
    for i in range(12):
        job=_job();job['request']['unit_identity']=str(i);planned.append(job)
    def compute(request,**kwargs):
        with lock:
            computed.append(request['unit_identity'])
            if len(computed)==12:all_computed.set()
        return _outcome(request)
    save=execution._save_outcome
    def slow_save(*args,**kwargs):
        assert release.wait(8)
        return save(*args,**kwargs)
    def retire(run,working,lifecycle):
        assert working['committed'] and release.is_set()
        retired.append(working['unit_id'])
    monkeypatch.setattr(native_unit,'execute',compute)
    monkeypatch.setattr(execution,'prepare_sources',lambda *a,**k:([],[]))
    monkeypatch.setattr(execution,'release_sources',retire)
    monkeypatch.setattr(execution,'_save_outcome',slow_save)
    with ThreadPoolExecutor(max_workers=1) as driver:
        future=driver.submit(execution._execute_jobs,tmp_path,planned,
            {'budgets':{'max_trace_bytes':1024}},2,nullcontext,lambda:False,resume=False)
        try:
            assert all_computed.wait(5),'completion queue pinned both compute threads'
            assert not future.done() and retired==[]
        finally:release.set()
        refs=future.result(timeout=10)
    assert [r['unit_identity'] for r in refs]==list(map(str,range(12)))
    assert sorted(retired)==sorted(map(str,range(12)))
    assert not any(t.name.startswith(('result-writer','case-prepare','source-prepare')) for t in threads())


def test_larger_unit_buffer_keeps_byte_backpressure_and_cancel_cleanup(tmp_path):
    layout(tmp_path,writers_per_disk=1,unit_prepare_workers=16,queue_bytes=1)
    cancel,release=Event(),Event()
    with CompletionWriters(tmp_path,cancel.is_set) as writers:
        assert writers.units==16 and writers.pool._max_workers==1 and writers.capacity==1
        first=writers.submit({'oversized':1},lambda:release.wait(5))
        with ThreadPoolExecutor(max_workers=1) as caller:
            second=caller.submit(writers.submit,{},lambda:None)
            try:
                assert not second.done()
                cancel.set()
                with pytest.raises(native_unit.NativeUnitCancelled):second.result(timeout=3)
            finally:release.set()
        assert first.result(timeout=3)
    assert writers.count==writers.bytes==0


def test_queue_tuning_preserves_layout_writer_freeze_and_existing_run(tmp_path):
    from perfsage.workbench.storage import Store
    store=Store(tmp_path/'control').initialize()
    old=dict(writers_per_disk=1,queue_units=4,queue_bytes=256*1024*1024)
    store.configure_storage(old)
    run=tmp_path/'run';layout(run,**old)
    new=dict(old,queue_units=32,queue_bytes=2*1024**3)
    store.configure_storage(new)
    assert store.runtime_storage()==new
    assert run_storage(run)['queue_bytes']==old['queue_bytes']
    with pytest.raises(ValueError,match='storage layout changed'):
        store.configure_storage(dict(new,writers_per_disk=2))
    with pytest.raises(ValueError,match='storage layout changed'):
        store.configure_storage(dict(new,results=str(tmp_path/'moved')))

    separate=dict(new,shared_traces=str(tmp_path/'shared-copy-disk'))
    store.configure_storage(separate)
    assert store.runtime_storage()==separate
    assert 'shared_traces' not in run_storage(run)
    with pytest.raises(ValueError,match='storage layout changed'):
        store.configure_storage(dict(separate,shared_traces=str(tmp_path/'moved')))


@pytest.mark.parametrize('invalid',[True,0,-1,65,1.5])
def test_prepare_limit_validation_and_private_runtime_boundary(invalid):
    with pytest.raises(ValueError,match='unit_prepare_workers'):
        runtime_limits({'unit_prepare_workers':invalid})
    with pytest.raises(ValueError):validate_storage({'unit_prepare_workers':invalid},internal=True)


def test_deployment_exposes_independent_prepare_limit(tmp_path):
    from test_workbench_deployment import config
    from perfsage.workbench.deployment import load_deployment
    value=load_deployment(config(tmp_path,limits={'workers':43,'download_workers':24,
        'prepare_workers':2,'unit_prepare_workers':16}),8765)
    assert value['limits']['unit_prepare_workers']==16
    with pytest.raises(ValueError):validate_storage({'unit_prepare_workers':16})
    assert validate_storage({'unit_prepare_workers':16},internal=True)['unit_prepare_workers']==16


def test_prepare_step_timing_keeps_validation_and_reports_cancel(tmp_path,monkeypatch,caplog):
    import hashlib
    from perfsage.vnext import source_preparation as module
    from test_native_parallel_1_sources_scopes import FACT_TRACE,_source
    source=_source('timed',FACT_TRACE,sha256=hashlib.sha256(FACT_TRACE.read_bytes()).hexdigest())
    calls=[];validate=module._source_snapshot_error
    def checked(row):calls.append(row['source_id']);return validate(row)
    monkeypatch.setattr(module,'_source_snapshot_error',checked)
    from perfsage.vnext import case_working_set
    stage=case_working_set.stage_sources
    def validated(run,unit,rows,verify,check):
        # Plain local fixtures need no staging validation; exercise the same
        # callback used by immutable/shared inputs without replacing its rule.
        assert verify(rows[0]) is None
        return stage(run,unit,rows,verify,check)
    monkeypatch.setattr(case_working_set,'stage_sources',validated)
    assets,owned=module.prepare_sources(tmp_path,'timed',[source],max_trace_bytes=1024**3,
        event_names=[],trace_conversion={},trace_streamer={},cancelled=lambda:False)
    assert calls and assets[0]['source_id']=='timed'
    messages=[r.getMessage() for r in caplog.records if 'stage=source_prepare_steps' in r.getMessage()]
    assert len(messages)==1 and 'status=completed' in messages[0] and 'validation_s=' in messages[0]
    with pytest.raises(native_unit.NativeUnitCancelled):
        module.prepare_sources(tmp_path,'cancel',[source],max_trace_bytes=1024**3,
            event_names=[],trace_conversion={},trace_streamer={},cancelled=lambda:True)
    assert 'status=cancelled' in caplog.records[-1].getMessage()


def test_operational_prepare_and_buffer_settings_do_not_change_native_identity(tmp_path):
    from perfsage.vnext.native_checkpoints import _request_identity
    manifest=_job()['request']['manifest']
    def identity(width,units):
        request=execution._request(dict(manifest,_runtime_storage={
            'unit_prepare_workers':width,'queue_units':units,'queue_bytes':1024}),
            'same','same',{'abi':1})
        return _request_identity(request)
    assert identity(8,4)==identity(16,32)


def test_dispatch_freezes_new_limits_but_preserves_retry_settings(tmp_path,monkeypatch):
    from test_workbench_scheduler import store as store_fixture,job,get_job
    from perfsage.workbench.scheduler import Scheduler
    store=store_fixture.__wrapped__(tmp_path)
    store.configure_storage({'writers_per_disk':1,'queue_units':32})
    old={'control':str(store.root),'unit_prepare_workers':8,'writers_per_disk':1,'queue_units':4}
    job(store,'retry',attempt=1,projection=json.dumps({'runtime_storage':old}))
    job(store,'fresh')
    class StopLaunch(Exception):pass
    def stopped(*args,**kwargs):raise StopLaunch
    monkeypatch.setattr('perfsage.workbench.scheduler.ProcessTree',stopped)
    scheduler=Scheduler(store,{'workers':43,'unit_prepare_workers':16})
    try:
        for key in ['retry','fresh']:
            with pytest.raises(StopLaunch):scheduler._launch(get_job(store,key),workers=43)
        assert json.loads(get_job(store,'retry')['projection'])['runtime_storage']==old
        fresh=json.loads(get_job(store,'fresh')['projection'])['runtime_storage']
        assert fresh['unit_prepare_workers']==16 and fresh['queue_units']==32
    finally:scheduler.output_sampler.close()
