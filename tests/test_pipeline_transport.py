"""Real native equivalence and acquisition/compute overlap without Trace fixtures."""
from copy import deepcopy
from threading import Event
import json
import pytest
from perfsage import native_unit
from perfsage.vnext.tool_transport import context,apply_updates,restore_preanalysis,application_plan
from perfsage.vnext.source_prefetch import SourcePrefetch
from perfsage.vnext.case_scheduler import prepared_batches
from test_native_unit_sources_production import execute,TRACE


def test_compact_tools_equal_full_native_path_and_preserve_unknown_fields(tmp_path):
    def configure(config):config['codrax']['enabled']=True
    outcome=execute(tmp_path,TRACE.replace('sched_switch:','unused_event:'),configure=configure)
    outcome['analysis']['large_extension']=['retained evidence '*10000]
    outcome['receipt']['payload']['large_extension']=deepcopy(outcome['analysis']['large_extension'])
    outcome['analysis']['findings'][0]['unknown_extension']={'keep':True}
    original=deepcopy(outcome)
    def tools(action,value,**extra):
        return native_unit.tools(dict(schema='native-analysis-tools-request/1',action=action,outcome=value,**extra))
    full=tools('plan',outcome,state={})
    compact=restore_preanalysis(outcome,tools('plan',context(outcome),state={}))
    assert full==compact
    plan=full['plan'];identity=plan['codrax'][0]['id']
    replies=dict(plan_identity=plan['plan_identity'],io=[],codrax=[dict(observation_id=identity,
        status='succeeded',result=dict(status='explained',conclusions=[dict(mechanism='test',cause='test')]))])
    expected=tools('apply',outcome,plan=plan,replies=replies)
    patch=tools('apply_updates',context(outcome,applying=True),plan=application_plan(plan),replies=replies)
    updated=apply_updates(outcome,patch)
    assert updated==expected and outcome==original
    assert len(json.dumps(context(outcome)))<len(json.dumps(outcome))/2
    assert len(json.dumps(patch))<len(json.dumps(expected))/2
    # A replay keeps model candidate deduplication and the parent binding.
    again=tools('apply_updates',context(updated,applying=True),plan=application_plan(plan),replies=replies)
    assert apply_updates(updated,again)==tools('apply',updated,plan=plan,replies=replies)
    wrong=deepcopy(plan);wrong['codrax'][0]['id']='foreign'
    with pytest.raises(native_unit.NativeUnitRejected,match='plan differs'):
        tools('apply_updates',context(outcome,applying=True),plan=wrong,replies=replies)


def test_native_shared_transport_preserves_business_and_independent_mutability(tmp_path):
    import ctypes
    from perfsage.vnext.native_execution import _request
    from perfsage.vnext.checkpoint_codec import decode
    from perfsage.vnext.native_checkpoints import durable_outcome
    from test_native_parallel_1_sources_scopes import _config,_source
    from test_native_frame_matching_parity import _trace
    path=tmp_path/'wire.ftrace'
    _trace(path,[(i,1.+i*.1,.032,['bindTexture']) for i in range(12)])
    source=_source('wire',path,side='target')
    config=_config('frame_duration');config['frame_platform']='aosp'
    manifest=dict(run_id='wire',config=config,sources=[source],metrics=[],local_scopes=[])
    request=_request(manifest,'wire-unit','wire-fp',native_unit.implementation_identity())
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'))]
    library=native_unit.available_library()
    def raw_call(value):
        encoded=json.dumps(value).encode('utf8');result=native_unit._Result();flag=ctypes.c_uint32()
        call=library.perfsage_execute_analysis_unit
        call.argtypes=(ctypes.c_char_p,ctypes.c_size_t,ctypes.POINTER(ctypes.c_uint32),ctypes.POINTER(native_unit._Result))
        call.restype=ctypes.c_int
        release=library.perfsage_analysis_unit_result_free;release.argtypes=(ctypes.c_void_p,)
        try:
            assert call(encoded,len(encoded),ctypes.byref(flag),ctypes.byref(result))==0
            return ctypes.string_at(result.data,result.size)
        finally:
            if result.owner:release(result.owner)
    full=raw_call(request)
    compact=raw_call(dict(request,transport_codec='native-checkpoint-shared-fields/1'))
    document=json.loads(compact);codec=document['checkpoint_codec']
    assert len(compact)<len(full)
    restored=decode(document)
    assert durable_outcome(restored)==durable_outcome(json.loads(full))
    field=codec['receipt_payload_from_analysis'][0]
    assert restored['analysis'][field] is not restored['receipt']['payload'][field]
    assert durable_outcome(native_unit.execute(request))==durable_outcome(restored)


def test_real_tool_session_preserves_successful_replies_and_retries_failures(tmp_path,monkeypatch):
    from perfsage.vnext.native_tools import ToolSession
    from perfsage.vnext import codrax_runner
    def configure(config):config['codrax']['enabled']=True
    outcome=execute(tmp_path,TRACE.replace('sched_switch:','unused_event:'),configure=configure)
    outcome['analysis']['unknown_extension']={'kept':True}
    calls=[]
    def tool(*args,**kwargs):
        calls.append(1)
        if len(calls)==1:raise OSError('temporary failure')
        return dict(result=dict(status='unknown',conclusions=[]))
    monkeypatch.setattr(codrax_runner,'_execute',tool)
    config=dict(enabled=True,executables=[dict(id='fake',path='unused')],timeout_seconds=1)
    assets=[dict(source_id='s',path=str(tmp_path/'actual.ftrace'),format='text_ftrace')]
    def run():
        return ToolSession(tmp_path/'tools',codrax=config,io_conversion={'enabled':False},
                           cancelled=lambda:False).run(0,outcome,assets)
    first=run();second=run();third=run()
    assert first['analysis']['codrax']['failed']==1
    assert second==third and len(calls)==2
    assert second['analysis']['unknown_extension']==outcome['analysis']['unknown_extension']
    assert second['continuation']==outcome['continuation']


def jobs(count):
    return [dict(id=i,batch=dict(sources=[dict(source_id=str(i),acquisition_ref=str(i),size_bytes=6)]))
            for i in range(count)]


def test_tool_wait_follows_independent_preparation_and_cancels(tmp_path,monkeypatch,caplog):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Condition
    from perfsage.vnext import native_tools
    waiting=Event();cancelled=Event();calls=[]
    class ObservedCondition(Condition):
        def wait(self,timeout=None):
            waiting.set()
            return super().wait(timeout)
    session=native_tools.ToolSession(tmp_path,codrax={},io_conversion={},cancelled=cancelled.is_set)
    session.condition=ObservedCondition()
    monkeypatch.setattr(native_tools,'_native',lambda *args,**kwargs:calls.append(args))
    with ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(session.run,1,{'unit_identity':'later-unit'},[])
        assert waiting.wait(5)
        assert [row[0] for row in calls]==['prepare']
        cancelled.set()
        with session.condition:session.condition.notify_all()
        with pytest.raises(native_unit.NativeUnitCancelled):future.result(timeout=5)
    assert [row[0] for row in calls]==['prepare']
    assert any('stage=tool_admission status=started' in row.message and 'unit=later-unit' in row.message
               for row in caplog.records)
    assert not any('stage=tool_native' in row.message for row in caplog.records)


def test_download_next_unit_while_single_compute_slot_busy():
    planned=jobs(2);downloaded=Event();released=[]
    def acquire(sources,check):
        check()
        if sources[0]['source_id']=='1':downloaded.set()
        return sources
    with SourcePrefetch(planned,1,12,acquire,lambda:None,lambda job:True) as prefetch:
        def compute(job,slots):
            assert prefetch.acquired(job['batch']['sources'])==job['batch']['sources']
            if job['id']==0:assert downloaded.wait(5)
            return job['id']
        with prepared_batches(planned,1,compute,released.append,lambda:None,
                ready=prefetch.ready,retire=prefetch.release,byte_capacity=12) as completed:
            assert [result for _,result in completed]==[0,1]
    assert released==[0,1]


def test_prefetch_bytes_remain_reserved_until_ordered_release():
    planned=jobs(3);started=[]
    def acquire(sources,check):started.append(sources[0]['source_id']);return sources
    with SourcePrefetch(planned,3,6,acquire,lambda:None,lambda job:True) as prefetch:
        def compute(job,slots):
            assert started==[str(i) for i in range(job['id']+1)]
            return job['id']
        with prepared_batches(planned,3,compute,lambda result:None,lambda:None,
                ready=prefetch.ready,retire=prefetch.release,byte_capacity=6) as completed:
            assert [result for _,result in completed]==[0,1,2]


def test_prefetch_without_byte_budget_bounds_units_until_ordered_retirement():
    planned=jobs(9);filled=Event();started=[]
    def acquire(sources,check):
        started.append(sources[0]['source_id'])
        if len(started)==4:filled.set()
        return sources
    with SourcePrefetch(planned,2,None,acquire,lambda:None,lambda job:True) as prefetch:
        assert filled.wait(5)
        with prefetch.guard:
            assert len(prefetch.futures)==4
            assert not prefetch.ready(planned[4])
        prefetch.release(planned[0])
        with prefetch.guard:
            assert prefetch.guard.wait_for(lambda:id(planned[4]) in prefetch.futures,timeout=5)
            assert len(prefetch.futures)==4


def test_prefetch_skips_completed_units_and_propagates_acquisition_failure():
    planned=jobs(2);started=[]
    def acquire(sources,check):started.append(sources[0]['source_id']);raise RuntimeError('acquisition')
    with SourcePrefetch(planned,2,12,acquire,lambda:None,lambda job:job['id']!=0) as prefetch:
        def compute(job,slots):
            if job['id']:prefetch.acquired(job['batch']['sources'])
            return job['id']
        with pytest.raises(RuntimeError,match='acquisition'):
            with prepared_batches(planned,2,compute,lambda result:None,lambda:None,
                    ready=prefetch.ready,retire=prefetch.release) as completed:list(completed)
    assert started==['1']


def test_prefetch_exit_cancels_and_drains_active_acquisition():
    from time import sleep
    started=Event();finished=Event()
    def acquire(sources,check):
        started.set()
        try:
            while True:check();sleep(.01)
        finally:finished.set()
    with pytest.raises(RuntimeError,match='publication'):
        with SourcePrefetch(jobs(1),1,6,acquire,lambda:None,lambda job:True):
            assert started.wait(5)
            raise RuntimeError('publication')
    assert finished.is_set()


def test_slow_first_download_does_not_block_ready_compute_or_deadlock_ordered_tools():
    from threading import Thread
    planned=jobs(3);first_ready=Event();tail_started=Event();first_computed=Event()
    published=[]
    def ready(job):return job['id']!=0 or first_ready.is_set()
    def compute(job,slots):
        if job['id']==0:first_computed.set()
        else:
            tail_started.set()
            assert first_computed.wait(5), 'tail must leave a slot for ordered head'
        return job['id']
    def transfer():
        assert tail_started.wait(5), 'ready tail should run while first download waits'
        first_ready.set()
    downloader=Thread(target=transfer);downloader.start()
    try:
        with prepared_batches(planned,2,compute,lambda result:None,lambda:None,
                              ready=ready,max_job_slots=1) as completed:
            published=[result for _,result in completed]
    finally:first_ready.set();first_computed.set();downloader.join(5)
    assert published==[0,1,2]


def test_ordered_transport_waiters_do_not_exhaust_missing_predecessor_headroom():
    planned=jobs(3);attempts=[0];started=[]
    def ready(job):
        if job['id']==0:
            attempts[0]+=1
            return attempts[0]>=3
        return True
    def check():
        assert attempts[0]<100, 'later ordered waiters blocked predecessor admission'
    def compute(job,slots):
        if job['id']!=0:assert 0 in started
        started.append(job['id']);return job['id']
    def headroom():return not started or 0 in started
    with prepared_batches(planned,2,compute,lambda result:None,check,ready=ready,
                          can_admit=headroom,ready_bypass=False) as completed:
        assert [result for _,result in completed]==[0,1,2]


def test_28_slots_admit_seven_units_instead_of_one(caplog):
    planned=jobs(7);full=Event();started=[]
    for job in planned:job['batch']['sources']=[{}]*20
    def compute(job,slots):
        assert slots==4
        started.append(job['id'])
        if len(started)==7:full.set()
        assert full.wait(5)
        return job['id']
    with prepared_batches(planned,28,compute,lambda result:None,lambda:None,max_job_slots=4) as completed:
        assert [result for _,result in completed]==list(range(7))
    assert any('peak_units=7 peak_reserved_slots=28' in record.message for record in caplog.records)


def test_real_native_prefetch_matches_original_acquisition_and_resume_skips_download(tmp_path,monkeypatch):
    from contextlib import nullcontext
    from perfsage.workbench.version_source_lifecycle import VersionSourceLifecycle
    from perfsage.vnext.configuration import load_configuration
    from perfsage.vnext.native_execution import _execute_jobs,_request
    from perfsage.vnext.native_checkpoints import _load_outcome
    from perfsage.vnext import case_working_set,native_execution
    import hashlib
    config=load_configuration();config['trace_streamer']={'enabled':False}
    config['codrax']['enabled']=False;config['llm']['enabled']=False
    config['jank_detection']['mode']='frame_duration'
    monkeypatch.setattr(VersionSourceLifecycle,'_plan',lambda self:None)
    monkeypatch.setattr(VersionSourceLifecycle,'validate',lambda *args:None)
    monkeypatch.setattr(VersionSourceLifecycle,'_admit_batch',lambda *args:None)
    monkeypatch.setattr(VersionSourceLifecycle,'release',lambda *args:None)
    calls=[];traces={}
    # Hold verified staging files constant across both executions; fresh copies
    # intentionally have different OS identities. Cleanup is covered separately.
    staged={};stage_sources=case_working_set.stage_sources
    def same_staging(run,unit,sources,*args):
        if unit not in staged:staged[unit]=stage_sources(run,unit,sources,*args)
        return staged[unit]
    monkeypatch.setattr(case_working_set,'stage_sources',same_staging)
    monkeypatch.setattr(native_execution,'release_sources',lambda run,working,lifecycle:
                        lifecycle.release(working['sources']) if working['sources'] else None)
    def acquire(owner,row,provider,check):
        check();calls.append(row['source_id'])
        scanned=owner._scan(traces[row['source_id']],row['side'])
        actual=dict(row,**{key:value for key,value in scanned.items() if key not in ('source_id','side')})
        actual.pop('acquisition_ref');actual['acquired_ref']=row['acquisition_ref']
        return actual
    monkeypatch.setattr(VersionSourceLifecycle,'_acquire',acquire)
    owner=VersionSourceLifecycle(None,{'projection':'{"allocated_workers":2}'},
        {'configuration':config},lambda:False,lambda *args,**kwargs:None)
    planned=[];implementation=native_unit.implementation_identity()
    for i in range(2):
        path=tmp_path/('raw-%d.ftrace'%i);path.write_text(TRACE)
        sid=str(i);traces[sid]=path;owner.objects[sid]={}
        source=dict(source_id=sid,path=str(tmp_path/('planned-%d.ftrace'%i)),side='target',
                    format='text_ftrace',status='discovered',acquisition_ref=sid,
                    size_bytes=path.stat().st_size,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        manifest=dict(run_id='test',config=config,sources=[source],metrics=[],local_scopes=[],cache_scope='run')
        planned.append(dict(batch=dict(sources=[source]),request=_request(manifest,'unit-'+sid,'fp',implementation)))
    owner.residency_limit=sum(job['batch']['sources'][0]['size_bytes'] for job in planned)
    class OriginalAcquisition:
        residency_limit=owner.residency_limit
        acquire=owner.acquire
        release=owner.release
    try:
        def run(lifecycle,resume):
            return _execute_jobs(tmp_path,planned,config,2,nullcontext,lambda:False,
                                 resume=resume,lifecycle=lifecycle)
        original=[_load_outcome(ref) for ref in run(OriginalAcquisition(),False)]
        prefetched=run(owner,False)
        actual=[_load_outcome(ref) for ref in prefetched]
        from test_native_source_residency import business_result
        assert [business_result(value) for value in actual]==[business_result(value) for value in original]
        assert sorted(calls)==['0','0','1','1']
        assert all(ref['reusable'] for ref in prefetched)
        assert run(owner,True)==prefetched
        assert len(calls)==4
    finally:owner.close()
