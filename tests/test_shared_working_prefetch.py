"""Real working-copy IO; synthetic input, explicit native-vs-orchestration checks."""
from contextlib import nullcontext
from pathlib import Path
from threading import Barrier, Event, Lock
import time
import pytest

from perfsage.source_identity import immutable_identity, fingerprint
from perfsage.vnext import case_working_set as copies
from perfsage.vnext import native_execution as execution
from perfsage.vnext.source_preparation import prepare_sources
from test_native_execution_n01 import _outcome
from test_native_unit_sources_production import TRACE


def jobs(root,count=4,files=1):
    root.mkdir()
    result=[]
    for unit in range(count):
        sources=[]
        for i in range(files):
            path=root/f'{unit}-{i}.ftrace';path.write_text(TRACE,encoding='utf-8')
            identity=immutable_identity(path,'shared',fingerprint(path.stat()))
            sources.append(dict(source_id=f's{unit}-{i}',path=str(path),size_bytes=path.stat().st_size,
                format='text_ftrace',sha256=identity['key'],file_identity=identity,side='target',status='observed'))
        manifest=dict(run_id='run',config={},sources=sources)
        request=execution._request(manifest,f'u{unit}','fp',dict(abi=1,artifact_sha256='a'*64))
        result.append(dict(batch=dict(sources=sources),request=request))
    return result


def wait_ready(owner,job):
    deadline=time.monotonic()+10
    while not owner.ready(job):
        assert time.monotonic()<deadline,'copy did not complete'
        time.sleep(.01)


def test_prefetch_interleaves_mounts_across_units_without_reordering_compute(tmp_path,monkeypatch):
    planned=jobs(tmp_path/'shared',16,8);run=tmp_path/'run';run.mkdir()
    order=[id(job) for job in planned]
    for index,job in enumerate(planned):
        for source in job['batch']['sources']:source['file_identity']['fingerprint'][0]=100+index//4
    release=Event();full=Event();lock=Lock();active={100+i:0 for i in range(4)}
    def blocked(root,batch,unit,source,*args):
        device=source['file_identity']['fingerprint'][0]
        with lock:
            active[device]+=1
            if all(count==8 for count in active.values()):full.set()
        assert release.wait(8)
        return source
    monkeypatch.setattr(copies,'_stage_source',blocked)
    with copies.WorkingSetPrefetch(run,planned,2,lambda:None,lambda job:True) as owner:
        try:
            assert full.wait(3),'the four-unit prefetch window must reach all four mounts'
            assert id(planned[0]) in owner.states,'keep the ordered head in the prefetch frontier'
            assert len(owner.states)==4
        finally:release.set()
    assert [id(job) for job in planned]==order


@pytest.mark.parametrize('mounts',[2,4])
def test_multiple_mounts_copy_concurrently_with_eight_turns_each(tmp_path,monkeypatch,mounts):
    planned=jobs(tmp_path/'shared',2,8*mounts);run=tmp_path/'run';run.mkdir()
    # The first mount is queued first. It must not occupy the second mount's
    # threads while all its copies are blocked on slow IO.
    for job in planned:
        for i,source in enumerate(job['batch']['sources']):
            source['file_identity']['fingerprint'][0]=100+i//8
    lock=Lock();release=Event();full=Event();active={100+i:0 for i in range(mounts)};peaks=dict(active)
    def blocked(root,batch,unit,source,*args):
        device=source['file_identity']['fingerprint'][0]
        with lock:
            active[device]+=1;peaks[device]=max(peaks[device],active[device])
            if sum(active.values())==8*mounts:full.set()
        try:
            assert release.wait(8)
            return source
        finally:
            with lock:active[device]-=1
    monkeypatch.setattr(copies,'_stage_source',blocked)
    with copies.WorkingSetPrefetch(run,planned,1,lambda:None,lambda job:True) as owner:
        try:assert full.wait(4),'multiple mounts must provide more than eight copy turns'
        finally:release.set()
        for job in planned:wait_ready(owner,job)
    assert peaks=={100+i:8 for i in range(mounts)}


@pytest.mark.parametrize('lanes,files',[(1,8),(4,1)])
def test_eight_real_copy_workers_with_bounded_lookahead(tmp_path,monkeypatch,lanes,files):
    planned=jobs(tmp_path/'shared',4*lanes,files);run=tmp_path/'run';run.mkdir()
    original=copies._stage_source;barrier=Barrier(8);lock=Lock();active=peak=started=0
    def observed(*args):
        nonlocal active,peak,started
        with lock:active+=1;peak=max(peak,active);started+=1;first=started<=8
        try:
            if first:barrier.wait(timeout=10)
            return original(*args)
        finally:
            with lock:active-=1
    monkeypatch.setattr(copies,'_stage_source',observed)
    width=2*lanes
    with copies.WorkingSetPrefetch(run,planned,lanes,lambda:None,lambda job:True) as owner:
        for job in planned[:width]:wait_ready(owner,job)
        assert peak==8 and len(owner.states)==width
        assert not (run/f'case-inputs/u{width}').exists()
        rows=owner.acquired_job(planned[0])
        assert owner.contains(planned[0]['batch']['sources'])
        assert owner.acquired(planned[0]['batch']['sources'])==rows
        assert all(Path(row['path']).read_text(encoding='utf-8')==TRACE for row in rows)
        copies.release_batch(run,'u0',rows,{})
        owner.release(planned[0]);wait_ready(owner,planned[width])
        assert not (run/'case-inputs/u0').exists() and not (run/f'case-inputs/u{width+1}').exists()
    assert not list((run/'case-inputs').glob('*/**/*.ftrace'))
    assert len(list((tmp_path/'shared').glob('*.ftrace')))==4*lanes*files


def test_prefetched_copy_is_reused_without_comparing_original_contents(tmp_path):
    planned=jobs(tmp_path/'shared',2);run=tmp_path/'run';run.mkdir()
    with copies.WorkingSetPrefetch(run,planned,1,lambda:None,lambda job:True) as owner:
        wait_ready(owner,planned[0]);wait_ready(owner,planned[1])
        Path(planned[0]['batch']['sources'][0]['path']).write_bytes(b'changed')
        acquired=owner.acquired_job(planned[0])[0]
        assert acquired['status']=='observed'
        assert Path(acquired['path']).read_text(encoding='utf8')==TRACE
        owner.release(planned[1])  # A checkpoint may become reusable after read-ahead.
        assert not (run/'case-inputs/u1').exists()
    assert (run/'case-inputs/u0').exists()  # Claimed bytes remain until checkpoint commit.


def test_cancel_drains_copy_workers_before_removing_unconsumed_data(tmp_path,monkeypatch):
    planned=jobs(tmp_path/'shared',2,8);run=tmp_path/'run';run.mkdir()
    entered=Event();stop=Event();original=copies._stage_source
    def slow(*args):
        entered.set();assert stop.wait(10)
        return original(*args)
    monkeypatch.setattr(copies,'_stage_source',slow)
    with copies.WorkingSetPrefetch(run,planned,1,lambda:None,lambda job:True):
        assert entered.wait(5)
        stop.set()
    assert not list((run/'case-inputs').glob('*/**/*.copying'))
    assert not list((run/'case-inputs').glob('*/**/*.ftrace'))


def test_production_scheduler_prefetches_successor_during_compute_and_deletes_completed_units(tmp_path,monkeypatch):
    from perfsage import native_unit
    planned=jobs(tmp_path/'shared',3);run=tmp_path/'run';run.mkdir()
    successor=Event();original=copies._stage_source
    def copied(*args):
        result=original(*args)
        if args[2]=='u1':successor.set()
        return result
    monkeypatch.setattr(copies,'_stage_source',copied)
    def kernel(request,**kwargs):
        if request['unit_identity']=='u0':
            assert successor.wait(5)
            assert list((run/'case-inputs/u1').glob('**/*.ftrace'))
            assert not (run/'case-inputs/u2').exists()
        assert request['execution_slots']==1
        return _outcome(request)
    monkeypatch.setattr(native_unit,'execute',kernel)
    result=execution._execute_jobs(run,planned,dict(budgets=dict(max_trace_bytes=1024*1024)),1,
        nullcontext,lambda:False,resume=False)
    assert len(result)==3
    assert not list((run/'case-inputs').glob('*/**/*.ftrace'))


def test_real_native_analysis_matches_existing_serial_working_copy(tmp_path,monkeypatch):
    from perfsage import native_unit
    from perfsage.vnext.configuration import load_configuration
    planned=jobs(tmp_path/'shared',1);run=tmp_path/'run';run.mkdir();job=planned[0]
    config=load_configuration();config['trace_streamer']={'enabled':False}
    from test_sys_native_facts import capture, events
    source=job['batch']['sources'][0]
    path=capture(tmp_path/'shared/native.sys',events())
    identity=immutable_identity(path,'shared',fingerprint(path.stat()))
    source.update(path=str(path),format='openharmony_sys',file_identity=identity,
                  sha256=identity['key'],size_bytes=path.stat().st_size)
    job['request']['manifest']['config']=config
    def analyze(staged=None):
        assets,_=prepare_sources(run,'u0',job['batch']['sources'],max_trace_bytes=1024*1024,
            event_names=[],trace_conversion=None,trace_streamer=None,cancelled=lambda:False,staged_sources=staged)
        return native_unit.execute(dict(job['request'],implementation=native_unit.implementation_identity(),input_assets=assets))['analysis']
    baseline=analyze()
    assert baseline['sources'][0]['status']=='observed'
    copies.remove_owned(run,run/'case-inputs/u0')
    import shutil
    cache=run/'native-facts'
    cache.resolve().relative_to(tmp_path.resolve())
    if cache.exists():shutil.rmtree(cache)
    with copies.WorkingSetPrefetch(run,planned,1,lambda:None,lambda job:True) as owner:
        wait_ready(owner,job)
        staged=owner.acquired_job(job)
        monkeypatch.setattr(copies,'_stage_source',lambda *args:pytest.fail('prefetched source copied twice'))
        assert analyze(staged)==baseline


def test_retire_unconsumed_batch_drains_writer_before_deletion(tmp_path,monkeypatch):
    from threading import Thread
    planned=jobs(tmp_path/'shared',1);run=tmp_path/'run';run.mkdir()
    entered=Event();finish=Event();written=Event();retired=Event();errors=[]
    original=copies._stage_source;remove=copies.remove_owned
    def slow(*args):
        entered.set();assert finish.wait(5)
        try:return original(*args)
        finally:written.set()
    def checked_remove(*args):
        assert written.is_set(),'deleted a directory with an active writer'
        return remove(*args)
    monkeypatch.setattr(copies,'_stage_source',slow)
    monkeypatch.setattr(copies,'remove_owned',checked_remove)
    with copies.WorkingSetPrefetch(run,planned,1,lambda:None,lambda job:True) as owner:
        assert entered.wait(5)
        def retire():
            try:owner.release(planned[0])
            except BaseException as error:errors.append(error)
            finally:retired.set()
        thread=Thread(target=retire);thread.start()
        try:
            assert not retired.wait(.05)
        finally:
            finish.set();thread.join(5)
        assert retired.is_set() and not errors
        assert owner.resident==0
        assert not (run/'case-inputs/u0').exists()


def test_retained_failed_units_do_not_refund_storage_or_deadlock_next_copy(tmp_path,monkeypatch):
    from types import SimpleNamespace
    import shutil
    from perfsage.vnext.source_lifecycle import SourceCapacityError
    planned=jobs(tmp_path/'shared',3);run=tmp_path/'run';run.mkdir()
    size=planned[0]['batch']['sources'][0]['size_bytes']
    monkeypatch.setattr(shutil,'disk_usage',lambda path:SimpleNamespace(free=2*size))
    with copies.WorkingSetPrefetch(run,planned,1,lambda:None,lambda job:True) as owner:
        for job in planned[:2]:
            wait_ready(owner,job);owner.acquired_job(job);owner.release(job)
        assert owner.resident==2*size
        with pytest.raises(SourceCapacityError,match='retained by failed units'):
            owner.ready(planned[2])


def test_cancel_after_partial_file_write_removes_unconsumed_copy(tmp_path):
    from threading import current_thread, local
    from perfsage.vnext.execution_control import check_cancelled
    planned=jobs(tmp_path/'shared',1);run=tmp_path/'run';run.mkdir()
    source=planned[0]['batch']['sources'][0];path=Path(source['path'])
    path.write_text(TRACE*100,encoding='utf-8')
    identity=immutable_identity(path,'shared',fingerprint(path.stat()))
    source.update(size_bytes=path.stat().st_size,file_identity=identity,sha256=identity['key'])
    partial=Event();stop=Event();state=local()
    def check():
        if current_thread().name.startswith('shared-copy'):
            state.calls=getattr(state,'calls',0)+1
            if state.calls==3:
                partial.set();assert stop.wait(5)
            check_cancelled(stop.is_set)
    with copies.WorkingSetPrefetch(run,planned,1,check,lambda job:True):
        assert partial.wait(5)
        assert any(path.stat().st_size>0 for path in (run/'case-inputs').glob('**/*.copying'))
        stop.set()
    assert not list((run/'case-inputs').glob('**/*.copying'))
    assert not list((run/'case-inputs').glob('**/*.ftrace'))
