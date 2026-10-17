from concurrent.futures import ThreadPoolExecutor
from threading import Event
from pathlib import Path
import pytest
from perfsage.parse_admission import admit


def test_ample_memory_admits_more_than_eight_parsers(tmp_path,monkeypatch):
    from contextlib import ExitStack
    from perfsage.parse_admission import settings
    monkeypatch.delenv('PERFSAGE_PARSE_ADMISSION',raising=False)
    source=tmp_path/'trace.sys';source.write_bytes(b'trace')
    policy=dict(settings(tmp_path,workers=32),memory_bytes=80*1024**3)
    assert policy['slots']==32
    with ExitStack() as held:
        for _ in range(12):
            held.enter_context(admit(source,policy,sample=lambda root:(0,100*1024**3)))
        assert len(list(Path(policy['directory']).glob('[0-9]*.lock')))==32


def test_standalone_capacity_uses_cpu_not_fixed_eight(tmp_path,monkeypatch):
    from perfsage.parse_admission import settings
    monkeypatch.delenv('PERFSAGE_PARSE_ADMISSION',raising=False)
    monkeypatch.setattr('perfsage.parse_admission.os.cpu_count',lambda:64)
    assert settings(tmp_path)['slots']==64
    assert settings(tmp_path,workers=24)['slots']==24


def _process_parser(source,policy,active,peak,guard):
    import time
    with admit(source,policy,sample=lambda root:(0,100*1024**3)):
        with guard:
            active.value+=1
            peak.value=max(peak.value,active.value)
        time.sleep(.4)
        with guard:active.value-=1


def test_spawned_processes_share_parser_slots(tmp_path):
    import multiprocessing
    context=multiprocessing.get_context('spawn')
    source=tmp_path/'trace.sys';source.write_bytes(b'trace')
    policy=dict(directory=str(tmp_path/'global-gate'),slots=2)
    active=context.Value('i',0);peak=context.Value('i',0);guard=context.Lock()
    processes=[context.Process(target=_process_parser,args=(str(source),policy,active,peak,guard)) for _ in range(4)]
    try:
        for process in processes:process.start()
        for process in processes:
            process.join(15)
            assert process.exitcode==0
        assert peak.value==2 and active.value==0
    finally:
        for process in processes:
            if process.is_alive():process.terminate();process.join(3)


def test_shared_slots_wait_then_release_without_stale_ownership(tmp_path):
    source=tmp_path/'trace.sys';source.write_bytes(b'trace')
    policy=dict(directory=str(tmp_path/'gate'),slots=1)
    release=Event();entered=Event();second=Event()
    sample=lambda root:(0,100*1024**3)
    def first():
        with admit(source,policy,sample=sample):
            entered.set();assert release.wait(3)
    def later():
        with admit(source,policy,sample=sample):second.set()
    with ThreadPoolExecutor(2) as pool:
        a=pool.submit(first);assert entered.wait(3)
        b=pool.submit(later)
        try:assert not second.wait(.3)
        finally:release.set()
        a.result();b.result()
    assert second.is_set()
    with admit(source,policy,sample=sample):pass


def test_memory_pressure_defers_new_parser_and_obeys_cancellation(tmp_path):
    source=tmp_path/'trace.sys';source.write_bytes(b'trace')
    policy=dict(directory=str(tmp_path/'gate'),slots=8,memory_bytes=4*1024**3,
                cancel_path=str(tmp_path/'cancel'))
    calls=[]
    def sample(root):
        calls.append(root)
        Path(policy['cancel_path']).touch()
        return 4*1024**3,100*1024**3
    with pytest.raises(RuntimeError,match='cancelled'):
        with admit(source,policy,sample=sample):pytest.fail('parser started under pressure')
    assert calls
    Path(policy['cancel_path']).unlink()
    with admit(source,policy,sample=lambda root:(0,100*1024**3)):pass


def test_failure_releases_slot_and_invalid_budget_is_explicit(tmp_path):
    source=tmp_path/'trace.sys';source.write_bytes(b'trace')
    policy=dict(directory=str(tmp_path/'gate'),slots=1)
    with pytest.raises(ValueError,match='failure'):
        with admit(source,policy,sample=lambda root:(0,100*1024**3)):raise ValueError('failure')
    with admit(source,policy,sample=lambda root:(0,100*1024**3)):pass
    with admit(source,dict(policy,memory_bytes=10),sample=lambda root:(0,100*1024**3)):pass


def test_runtime_admission_does_not_change_parse_cache_identity(tmp_path,monkeypatch):
    from perfsage.vnext import engine
    source=dict(source_id='source',path=str(tmp_path/'trace.sys'),status='observed',
                format='openharmony_sys',sha256='content')
    Path(source['path']).write_bytes(b'trace')
    limits=dict(max_bytes=100,max_events=100,lexer_backend='python',trace_streamer=None)
    seen=[]
    def snapshot(source,cache,options):
        seen.append(options)
        return dict(event_count=1,thread_names={})
    monkeypatch.setattr(engine,'_snapshot_source',snapshot)
    cache=str(tmp_path/'cache.sqlite')
    first=engine._parse_source((source,cache,limits))
    changed=dict(limits,_parse_admission=dict(directory=str(tmp_path/'gate'),slots=1))
    warm=engine._parse_source((source,cache,changed))
    assert first[2]['status']=='succeeded'
    assert warm[2]['cache_hit']
    assert engine._parse_cache_hit((source,cache,changed)) is not None
    assert len(seen)==1 and '_parse_admission' not in seen[0]


def _context(tmp_path):
    from time import perf_counter
    from perfsage.vnext.run_pipeline import AnalysisContext
    sources=[dict(source_id=str(i),sha256=str(i),status='observed',format='openharmony_sys',
                  path=str(tmp_path/('%d.sys'%i))) for i in range(32)]
    return AnalysisContext(tmp_path,dict(run_id='test',sources=sources),{},32,'python','identity',None,perf_counter())
