"""Stage-one leases and acquisition through the existing execution boundaries."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event,Lock
from pathlib import Path
import json
import time

import pytest

from perfsage.native_unit import NativeUnitCancelled
from perfsage.vnext.case_scheduler import prepared_batches
from perfsage.vnext import native_execution as execution
from perfsage.workbench.contracts import runtime_limits
from perfsage.workbench.version_source_lifecycle import VersionSourceLifecycle
from perfsage.workbench.scheduler import Scheduler
from test_workbench_scheduler import store,job
from test_native_execution_n01 import _job,_outcome


@pytest.mark.parametrize('bad',[0,-1,True,1.5])
def test_download_capacity_requires_positive_integer(bad):
    with pytest.raises(ValueError,match='download_workers'):
        runtime_limits(dict(download_workers=bad))


def test_two_large_version_jobs_launch_even_when_all_downloads_are_busy(store,monkeypatch):
    from contextlib import ExitStack
    from unittest.mock import Mock
    from perfsage.workbench.compute_pool import ComputeClient
    tree=Mock(pid=12345,identity='test')
    tree.process.poll.return_value=None
    tree.sample.return_value=dict(uss_bytes=1,rss_bytes=1,cpu_seconds=0,elapsed_seconds=0,process_count=1)
    monkeypatch.setattr('perfsage.workbench.scheduler.ProcessTree',Mock(return_value=tree))
    for index,project in enumerate(('p1','p2')):
        groups=[dict(selection_id=project+side,side=side,items=[
            dict(id=str(i),kind='trace') for i in range(1000)]) for side in ('target','baseline')]
        with store.db(write=True) as db:
            db.execute('UPDATE datasets SET request=? WHERE project_id=?',(json.dumps(dict(version_groups=groups)),project))
        job(store,project,project=project,created=index+1)
    scheduler=Scheduler(store,dict(workers=48,download_workers=24,max_tasks=2)).start(background=False)
    try:
        scheduler.tick()
        pool=scheduler.compute_pool
        client=ComputeClient(pool.address,scheduler.active['p1']['compute_token'],48)
        with ExitStack() as grants:
            for _ in range(24):grants.enter_context(client.acquire_download(lambda:None))
            assert pool._call(lambda:pool.downloads.used)==24
            scheduler.tick()
            assert list(scheduler.active)==['p1','p2']
            with store.db() as db:
                projections=[json.loads(r[0]) for r in db.execute("SELECT projection FROM jobs WHERE status='running'")]
            assert len(projections)==2
            assert all(p['shared_downloads'] and p['allocated_workers']==48 and
                       p['allocated_download_workers']==24 for p in projections)
        assert pool._call(lambda:pool.downloads.used)==0
    finally:
        scheduler.active.clear()
        scheduler.stop()


@pytest.mark.parametrize('projection,reserved',[({},8),({'allocated_download_workers':3},3),
    ({'allocated_download_workers':0},0),({'allocated_download_workers':8,'shared_downloads':True},8)])
def test_live_recovery_reserves_previous_download_width(store,monkeypatch,projection,reserved):
    scheduler=Scheduler(store,dict(workers=4,download_workers=8)).start(background=False)
    try:
        job(store,'old',status='recovery_required',pid=123,start_identity='owned',projection=json.dumps(projection))
        job(store,'prepare',kind='prepare',status='recovery_required',pid=123,start_identity='owned')
        monkeypatch.setattr('perfsage.workbench.scheduler.process_alive',lambda *args:True)
        scheduler.tick()
        assert scheduler.compute_pool.downloads.unowned==reserved
        monkeypatch.setattr('perfsage.workbench.scheduler.process_alive',lambda *args:False)
        scheduler.tick()
        assert scheduler.compute_pool.downloads.unowned==0
    finally:scheduler.stop()


@pytest.mark.parametrize('workers',[1,3,8])
@pytest.mark.parametrize('sources',[5,9,13,20])
def test_large_units_preserve_minimum_budget_and_result_order(tmp_path,monkeypatch,sources,workers):
    jobs=[]
    for i in range(5):
        value=_job();value['request']['unit_identity']='large-'+str(i)
        value['batch']['sources']=[{}]*sources
        value['request']['manifest']['sources']*=sources
        jobs.append(value)
    allocations={};active=0;peak=0;guard=Lock()
    def compute(request,**kwargs):
        nonlocal active,peak
        slots=request['execution_slots']
        with guard:allocations[request['unit_identity']]=slots;active+=slots;peak=max(peak,active)
        try:
            time.sleep(.02)
            return _outcome(request)
        finally:
            with guard:active-=slots
    monkeypatch.setattr(execution.native_unit,'execute',compute)
    monkeypatch.setattr(execution,'prepare_sources',lambda *a,**k:([],[]))
    monkeypatch.setattr(execution,'release_sources',lambda *a:None)
    refs=execution._execute_jobs(tmp_path,jobs,{'budgets':{'max_trace_bytes':1024}},workers,
                                  lambda:__import__('contextlib').nullcontext(),lambda:False,resume=False)
    minimum=min(workers,4,(sources+3)//4)
    # Minimums still gate admission. Remaining ready units can now receive
    # additional permits instead of leaving the tail permanently at minimum.
    assert all(minimum<=allocations[j['request']['unit_identity']]<=min(workers,sources) for j in jobs)
    assert peak<=workers and active==0
    assert [r['unit_identity'] for r in refs]==[j['request']['unit_identity'] for j in jobs]


def test_minimum_grant_waits_instead_of_starting_large_unit_with_one_slot():
    small_done=Event();big_started=Event();values=[dict(id=i,batch=dict(sources=[{}]*n)) for i,n in enumerate([3,20])]
    allocations={}
    def prepare(value,slots):
        allocations[value['id']]=slots
        if value['id']==0:
            assert not big_started.wait(.05)
            small_done.set()
        else:
            assert small_done.is_set();big_started.set()
        return value['id']
    with prepared_batches(values,4,prepare,lambda _:None,lambda:None,max_job_slots=4,
                          slot_limit=lambda j:3 if j['id']==0 else 4,
                          minimum_slots=lambda j:1 if j['id']==0 else 4,ordered=False) as result:
        assert sorted(value for _,value in result)==[0,1]
    assert allocations=={0:3,1:4}


def test_waiting_for_minimum_cancels_and_can_run_again_without_leaked_slots():
    cancelled=Event();big_started=Event();released=[]
    jobs=[dict(id=i,batch=dict(sources=[{}]*n)) for i,n in enumerate([3,20])]
    def check():
        if cancelled.is_set():raise NativeUnitCancelled('cancelled while waiting for slots')
    def prepare(job,slots):
        if job['id']==0:
            assert slots==3 and not big_started.wait(.05)
            cancelled.set()
        else:big_started.set()
        return job['id']
    options=dict(max_job_slots=4,slot_limit=lambda j:3 if j['id']==0 else 4,
                 minimum_slots=lambda j:1 if j['id']==0 else 4,ordered=False)
    with pytest.raises(NativeUnitCancelled):
        with prepared_batches(jobs,4,prepare,released.append,check,**options) as result:list(result)
    assert released==[0] and not big_started.is_set()
    cancelled.clear();allocations={};released.clear()
    def resumed(job,slots):allocations[job['id']]=slots;return job['id']
    with prepared_batches(jobs,4,resumed,released.append,check,**options) as result:
        assert sorted(value for _,value in result)==[0,1]
    assert allocations=={0:3,1:4} and sorted(released)==[0,1]


@pytest.mark.parametrize('workers',[1,2,4])
def test_ready_tail_can_use_compute_while_head_download_is_slow(workers):
    ready=Event();admitted=[]
    jobs=[dict(id=i,batch=dict(sources=[{}])) for i in range(2)]
    def compute(value,slots):
        admitted.append(value['id'])
        return value['id']
    def release(value):
        if value==1:ready.set()
    with prepared_batches(jobs,workers,compute,release,lambda:None,
                          ready=lambda j:j['id']==1 or ready.is_set(),ordered=False) as result:
        assert [value for _,value in result]==[1,0]
    assert admitted==[1,0]


def test_source_downloads_are_independent_of_one_cpu_and_write_each_source_once(tmp_path,monkeypatch):
    monkeypatch.setattr(VersionSourceLifecycle,'_plan',lambda self:None)
    lifecycle=VersionSourceLifecycle(None,dict(projection=json.dumps(dict(allocated_workers=1,allocated_download_workers=4))),
                                     dict(configuration={'workers':1}),lambda:False,lambda *a,**k:None)
    slow_done=Event();lock=Lock();active=0;peak=0;written=[];retired=[]
    jobs=[dict(id=i,batch=dict(sources=[dict(source_id=f'{i}-{n}',acquisition_ref=f'{i}-{n}',size_bytes=32)
                                      for n in range(4)])) for i in range(2)]
    monkeypatch.setattr(lifecycle,'validate',lambda sources:None)
    monkeypatch.setattr(lifecycle,'_admit_batch',lambda sources:None)
    def acquire(row,provider,check):
        nonlocal active,peak
        with lock:active+=1;peak=max(peak,active)
        try:
            if row['source_id']=='0-0':
                while not slow_done.wait(.01):check()
            path=tmp_path/row['source_id'];path.write_bytes(b'x'*32)
            with lock:written.append(path)
            return dict(row,path=str(path))
        finally:
            with lock:active-=1
    monkeypatch.setattr(lifecycle,'_acquire',acquire)
    try:
        with lifecycle.prefetch(jobs,1,lambda:None,lambda _:True) as owner:
            assert owner.download_workers==4 and owner.max_pending==8
            def compute(j,slots):return owner.acquired(j['batch']['sources'])
            def release(rows):
                retired.append(rows[0]['source_id'][0])
                for row in rows:Path(row['path']).unlink()
                slow_done.set()
            with prepared_batches(jobs,1,compute,release,lambda:None,ready=owner.ready,
                                  retire=owner.release,ordered=False) as results:
                assert [j['id'] for j,_ in results]==[1,0]
            assert owner.resident==0 and not owner.futures
        assert 1<peak<=4 and active==0
        assert len(written)==len(set(written))==8 and retired==['1','0']
        assert not list(tmp_path.iterdir())  # No extra intermediate/staging files.
    finally:
        slow_done.set();lifecycle.close()


def test_cancel_during_source_acquisition_does_not_hold_prefetch_lock(monkeypatch):
    monkeypatch.setattr(VersionSourceLifecycle,'_plan',lambda self:None)
    stop=Event();started=Event();active=0;lock=Lock()
    def check():
        if stop.is_set():raise NativeUnitCancelled('cancelled')
    lifecycle=VersionSourceLifecycle(None,dict(projection='{"allocated_workers":1,"allocated_download_workers":4}'),
                                     dict(configuration={'workers':1}),stop.is_set,lambda *a,**k:None)
    monkeypatch.setattr(lifecycle,'validate',lambda rows:None)
    monkeypatch.setattr(lifecycle,'_admit_batch',lambda rows:None)
    def acquire(row,provider,checked):
        nonlocal active
        checked()
        with lock:active+=1;started.set()
        try:
            while True:checked();stop.wait(.01)
        finally:
            with lock:active-=1
    monkeypatch.setattr(lifecycle,'_acquire',acquire)
    jobs=[dict(batch=dict(sources=[dict(source_id=str(n),acquisition_ref=str(n)) for n in range(20)]))]
    began=time.monotonic()
    try:
        with lifecycle.prefetch(jobs,1,check,lambda _:True) as owner:
            assert started.wait(3)
            assert not owner.ready(jobs[0])
            stop.set()
        assert active==0 and time.monotonic()-began<3
    finally:stop.set();lifecycle.close()


def test_slow_control_read_does_not_hold_prefetch_state_lock():
    from perfsage.vnext.source_prefetch import SourcePrefetch
    from threading import current_thread
    entered=Event();finish=Event()
    value=dict(batch=dict(sources=[dict(source_id='s')]))
    def check():
        if current_thread().name=='source-prefetch-admission':
            entered.set();assert finish.wait(5)
    with SourcePrefetch([value],1,None,lambda sources,check:sources,check,lambda _:True) as owner:
        try:
            assert entered.wait(3)
            with ThreadPoolExecutor(max_workers=1) as pool:
                assert pool.submit(owner.ready,value).result(timeout=1) is False
        finally:finish.set()


def test_twenty_source_windowed_native_matches_serial_without_fact_spill(tmp_path):
    from copy import deepcopy
    from perfsage import native_unit
    from test_native_window_facts import request

    value=None;sources=[];assets=[]
    for index in range(20):
        directory=tmp_path/str(index);directory.mkdir()
        item=request(directory,False)
        for row in item['manifest']['sources']:row['source_id']='capture-'+str(index)
        for row in item['input_assets']:row['source_id']='capture-'+str(index)
        sources.extend(item['manifest']['sources']);assets.extend(item['input_assets'])
        if value is None:value=item
    value['manifest']['sources']=sources;value['input_assets']=assets
    value['frame_fact_window_ms']=200

    def business(result):
        result=deepcopy(result);result.pop('diagnostics',None)
        def visit(node,path=()):
            if isinstance(node,dict):
                if path[-2:]==('resource_measurements','runnable_contention') and 'elapsed_ns' in node:
                    elapsed=node.pop('elapsed_ns')
                    assert type(elapsed) is int and elapsed>=0
                for key,child in node.items():visit(child,(*path,key))
            elif isinstance(node,list):
                for child in node:visit(child,path)
        visit(result)
        return result

    value['execution_slots']=1;serial=business(native_unit.execute(deepcopy(value)))
    value['execution_slots']=4;parallel=business(native_unit.execute(deepcopy(value)))
    assert serial==parallel
    assert len(parallel['analysis']['findings'])==20
    assert not list(tmp_path.rglob('*.psfacts'))
