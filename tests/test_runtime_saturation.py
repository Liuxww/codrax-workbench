"""Saturation and ordering under slow heads, instant completions and publication."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event,Thread,Lock,Barrier
from time import perf_counter
import hashlib
import pytest
from perfsage.query_runtime import bounded_results
from perfsage.vnext.case_scheduler import prepared_batches


@pytest.mark.parametrize('workers',[1,2,16,32])
def test_instant_completions_do_not_drop_remaining_input(workers):
    with ThreadPoolExecutor(max_workers=workers) as pool:
        assert list(bounded_results(pool,lambda x:x,range(1000),workers))==list(range(1000))


def test_slow_head_keeps_tail_running_and_output_order():
    release=Event();tail=Event();result=[]
    def compute(i):
        if i==0:assert release.wait(5)
        if i==7:tail.set()
        return i
    with ThreadPoolExecutor(max_workers=2) as pool:
        thread=Thread(target=lambda:result.extend(bounded_results(pool,compute,range(8),2)))
        thread.start()
        try:assert tail.wait(5)
        finally:release.set();thread.join(5)
    assert result==list(range(8))


def test_ready_batches_free_compute_slots_during_ordered_publication():
    all_prepared=Event();lock=Lock();started=[];released=[];active=0;peak=0
    jobs=[dict(id=i,batch=dict(sources=[{}],case_identities=[])) for i in range(10)]
    def prepare(job,slots):
        nonlocal active,peak
        with lock:
            active+=slots;peak=max(peak,active);started.append(job['id'])
            active-=slots
            if len(started)==10:all_prepared.set()
        return job['id']
    with prepared_batches(jobs,2,prepare,released.append,lambda:None) as batches:
        for _,result in batches:
            if result==0:
                assert all_prepared.wait(5)
                assert released==[]
    assert released==list(range(10)) and peak<=2


def test_independent_jank_detection_uses_all_32_slots(monkeypatch,tmp_path):
    from perfsage.vnext import engine
    barrier=Barrier(32);seen=[];lock=Lock()
    def detect(raw,source,config,diagnostics):
        with lock:seen.append(source['source_id'])
        barrier.wait(timeout=10)
        return []
    monkeypatch.setattr(engine,'detect_jank',detect)
    rows=[(dict(source_id=str(i),path=str(tmp_path/('%d.ftrace'%i)),side='target'),{'threads':{}}, {}) for i in range(32)]
    actual=engine._resolve_run_metric_authority(dict(run_id='test',metrics=[]),
        {'jank_detection':{'mode':'frame_duration'}},rows,workers=32)
    assert actual.metrics==[] and len(seen)==32


def test_parse_pipeline_refills_before_slowest_source_finishes(tmp_path,monkeypatch):
    from perfsage.vnext import engine
    from perfsage.vnext.run_pipeline import AnalysisContext
    release=Event();tail=Event();outcome=[];errors=[]
    def parser(task):
        source=task[0]
        if source['source_id']=='0':assert release.wait(10)
        if source['source_id']=='3':tail.set()
        return source,{'threads':{}},{'stage':'parse'}
    monkeypatch.setattr(engine,'_parse_source',parser)
    monkeypatch.setattr(engine,'_validated_source',lambda row:row)
    monkeypatch.setattr(engine,'_parse_cache_hit',lambda task:None)
    monkeypatch.setattr(engine,'_source_snapshot_error',lambda source:None)
    monkeypatch.setattr(engine,'discover_native_library',lambda:None)
    run=tmp_path/'run';run.mkdir();sources=[]
    for i in range(4):
        path=tmp_path/('%d.ftrace'%i);payload=str(i).encode();path.write_bytes(payload)
        sources.append(dict(source_id=str(i),path=str(path),sha256=hashlib.sha256(payload).hexdigest(),status='observed'))
    with ThreadPoolExecutor(max_workers=2) as parsers:
        context=AnalysisContext(run,dict(run_id='test',sources=sources),{},2,'python','fingerprint',None,perf_counter(),parse_executor=parsers)
        def execute():
            try:outcome.append(engine._parse_source_batch(context))
            except BaseException as exc:errors.append(exc)
        thread=Thread(target=execute);thread.start()
        try:assert tail.wait(10)
        finally:release.set();thread.join(10)
    assert not errors
    assert [row[0]['source_id'] for row in outcome[0].parsed]==['0','1','2','3']
    assert all(__import__('pathlib').Path(row['path']).exists() for row in sources)


def test_actual_case_roots_overlap_but_external_decisions_stay_ordered(tmp_path,monkeypatch):
    from perfsage.vnext import engine
    from test_case_execution_pipeline import make_run
    run,_=make_run(tmp_path);second=Event();computed=[];decisions=[]
    calculate=engine._calculate_run_roots;investigate=engine._investigate_run_evidence
    def roots(context,facts):
        case=context.manifest['sources'][0]['test_case_execution_id']
        computed.append(case)
        if case=='102':second.set()
        else:assert second.wait(15)
        return calculate(context,facts)
    def ordered(context,facts):
        assert context.root_calculations is not None
        decisions.append(context.manifest['sources'][0]['test_case_execution_id'])
        return investigate(context,facts)
    monkeypatch.setattr(engine,'_calculate_run_roots',roots)
    monkeypatch.setattr(engine,'_investigate_run_evidence',ordered)
    actual=engine.analyze_run(run,workers=3,backend='python')
    assert set(computed)=={'101','102'} and decisions==['101','102']
    assert actual['case_batch_execution']['completed']==2


def test_output_scan_cannot_block_dispatcher_observation():
    from perfsage.workbench.output_sampler import OutputSizeSampler
    started=Event();release=Event()
    def measure(roots):
        started.set();assert release.wait(5);return 123
    sampler=OutputSizeSampler(2,measure)
    try:
        assert sampler.sample(('job',1),[]) is None
        assert started.wait(5)
        assert sampler.sample(('job',1),[]) is None
        release.set();sampler.pending[('job',1)].result(timeout=5)
        assert sampler.sample(('job',1),[])==123
        sampler.discard(('job',1));assert not sampler.values
    finally:release.set();sampler.close()


def test_cancelled_ordered_wait_checks_before_slow_result_finishes():
    release=Event();started=Event();cancelled=Event();exited=Event();errors=[]
    def check():
        if cancelled.is_set():raise RuntimeError('cancelled')
    def work(i):started.set();assert release.wait(5);return i
    with ThreadPoolExecutor(max_workers=1) as pool:
        def consume():
            try:list(bounded_results(pool,work,[1],1,check))
            except RuntimeError as exc:errors.append(str(exc))
            finally:exited.set()
        thread=Thread(target=consume);thread.start()
        try:
            assert started.wait(5);cancelled.set();assert exited.wait(2)
        finally:release.set();thread.join(5)
    assert errors==['cancelled']
