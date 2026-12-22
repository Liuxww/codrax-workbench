"""Exercise frozen storage, early retirement and ordered source queries."""
from contextlib import nullcontext
import json
from pathlib import Path
from threading import Barrier

import pytest

from perfsage import native_unit
from perfsage.runtime_storage import artifact_directories, artifact_directory, run_storage, validate_storage
from perfsage.vnext import completed_frames, native_execution
from perfsage.vnext.case_working_set import WorkingSetPrefetch
from perfsage.vnext.summary_sources import SummarySourceInputs, load_frame_catalogues
from test_completed_frames_concurrency import case
from test_native_execution_n01 import _outcome
from test_shared_working_prefetch import jobs, wait_ready


@pytest.fixture
def run(tmp_path):
    root=tmp_path/'run'
    root.mkdir()
    storage=dict(shared_traces_roots=[str(tmp_path/name) for name in ('a','b')],
                 completed_frames_roots=[str(tmp_path/name) for name in ('c','d')],
                 summary_source_workers=2,copy_workers_per_server=3)
    (root/'import.json').write_text(json.dumps(dict(_runtime_storage=storage)),encoding='utf8')
    return root


def test_frozen_shards_reopen_and_replay(run):
    layout=run_storage(run)
    layout['completed_frames_roots'].reverse()
    assert run_storage(run)!=layout
    paths=set()
    for index in range(12):
        request,outcome=case(index)
        ref=completed_frames.save(run,request,outcome,nullcontext,lambda:False)
        paths.add(Path(ref['path']).parent)
        assert completed_frames.load(run,request)[0]==outcome
        assert completed_frames.reference(run,request,outcome)==ref
    assert paths==set(artifact_directories(run,'completed-frames'))
    assert not (run/'completed-frames').exists()
    with pytest.raises(ValueError):artifact_directory(run,'completed-frames')


@pytest.mark.parametrize('invalid',[dict(shared_traces_roots=[]),dict(completed_frames_roots=['relative']),
    dict(copy_workers_per_server=0),dict(summary_source_workers=True),dict(window_input_mode='wrong')])
def test_invalid_settings(invalid):
    with pytest.raises(ValueError):validate_storage(invalid)


def test_distinct_device_reservations_do_not_borrow_capacity(run,tmp_path):
    from perfsage.vnext.source_lifecycle import SourceCapacityError
    planned=jobs(tmp_path/'shared',16)
    owner=WorkingSetPrefetch(run,planned,1,lambda:None,lambda job:True)
    first=planned[0]
    other=next(job for job in planned if owner.directories[id(job)]!=owner.directories[id(first)])
    size=owner._weight(first)
    owner.devices={owner.directories[id(first)]:10,owner.directories[id(other)]:11}
    owner.free={10:size,11:size*2}
    owner._adjust_resident(first,size)
    assert owner._storage_full(first,size)
    assert not owner._storage_full(other,size)
    with pytest.raises(SourceCapacityError):owner._storage_blocked(first)
    owner._adjust_resident(first,-size)
    assert owner.free=={10:size,11:size*2}
    owner._shutdown_pool()


@pytest.mark.parametrize('delivery',[True,False])
def test_external_retention_obeys_delivery_and_protected_paths(run,delivery):
    from perfsage.result_retention import clean_completed_run
    from test_result_retention import published
    published_root=run.parent/'published'
    published(published_root)
    (published_root/'import.json').write_bytes((run/'import.json').read_bytes())
    (published_root/'analysis.json').write_text('{}')
    if delivery:(published_root/'case-receipts.json').write_text('{}')
    copies=artifact_directories(published_root,'case-inputs')
    frames=artifact_directories(published_root,'completed-frames')
    for path in copies+frames:
        path.mkdir(parents=True)
        (path/'file').write_bytes(b'x')
    clean_completed_run(published_root,'completed',protected_paths=[copies[0]/'file'])
    assert copies[0].exists() and not copies[1].exists()
    assert all(path.exists()==delivery for path in frames)


def test_pending_copy_released_before_publication(run,tmp_path):
    planned=jobs(tmp_path/'shared',2)
    with WorkingSetPrefetch(run,planned,1,lambda:None,lambda job:True) as owner:
        assert len(owner.free)==1
        assert owner.copy_workers==3
        for job in planned:
            wait_ready(owner,job)
            row,=owner.acquired_job(job)
            unit=job['request']['unit_identity']
            directory=artifact_directory(run,'case-inputs',unit=unit)
            assert directory/unit in Path(row['path']).parents
            owner.release_copy(job)
            assert not Path(row['path']).exists()
            assert Path(row['original_path']).is_file()
        assert owner.resident==0 and sum(owner.free.values())==owner.capacity


@pytest.mark.parametrize('mode',['mapped','buffered'])
def test_real_scheduler_retires_raw_copy_before_save_and_reuses_empty_unit(run,tmp_path,monkeypatch,mode):
    layout=run_storage(run)
    layout['window_input_mode']=mode
    (run/'import.json').write_text(json.dumps(dict(_runtime_storage=layout)),encoding='utf8')
    planned=jobs(tmp_path/'shared',1)
    planned[0]['request'].update(final_frame_results=True)
    config=dict(budgets=dict(max_trace_bytes=1024*1024),frame_fact_window_ms=200)
    calls=[]
    def execute(request,**options):
        assert ('window_inputs' in options)==(mode=='buffered')
        calls.append(Path(request['input_assets'][0]['path']))
        assert calls[-1].is_file()
        outcome=_outcome(request)
        outcome['analysis'].update(findings=[],frame_result_schema='completed-frame-results/1')
        return outcome
    save=completed_frames.save
    def persist(*args):
        if mode=='buffered':
            assert calls[-1]==Path(planned[0]['batch']['sources'][0]['path'])
            assert calls[-1].is_file()
            assert not (artifact_directory(run,'case-inputs',unit='u0')/'u0').exists()
        else:
            assert not calls[-1].exists()
        return save(*args)
    monkeypatch.setattr(native_unit,'execute',execute)
    monkeypatch.setattr(completed_frames,'save',persist)
    for resume in (False,True):
        refs=native_execution._execute_jobs(run,planned,config,1,nullcontext,lambda:False,resume=resume)
        assert refs[0]['frames']==0
    assert len(calls)==1


@pytest.mark.parametrize('mode',['mapped','buffered'])
def test_failed_direct_unit_retains_copy_for_recovery(run,tmp_path,monkeypatch,mode):
    layout=run_storage(run)
    layout['window_input_mode']=mode
    (run/'import.json').write_text(json.dumps(dict(_runtime_storage=layout)),encoding='utf8')
    planned=jobs(tmp_path/'shared',1)
    planned[0]['request'].update(final_frame_results=True)
    source=Path(planned[0]['batch']['sources'][0]['path'])
    expected=source.read_bytes()
    def failed(request,**options):
        assert ('window_inputs' in options)==(mode=='buffered')
        raise RuntimeError('analysis failed before publication')
    monkeypatch.setattr(native_unit,'execute',failed)
    with pytest.raises(RuntimeError,match='analysis failed before publication'):
        native_execution._execute_jobs(run,planned,dict(budgets=dict(max_trace_bytes=1024*1024)),
                                       1,nullcontext,lambda:False,resume=False)
    directory=artifact_directory(run,'case-inputs',unit='u0')
    assert source.read_bytes()==expected
    copies=list((directory/'u0').rglob('*.ftrace'))
    if mode=='mapped':
        assert len(copies)==1 and copies[0].read_bytes()==expected
    else:
        assert not copies


def test_series_scans_independent_sources_once_in_parallel(run,monkeypatch):
    monkeypatch.setenv('PERFSAGE_SUMMARY_FACT_REUSE','0')
    sources=[dict(source_id=sid) for sid in ('a','b')]
    inputs=SummarySourceInputs(run,dict(sources=sources,config={}))
    inputs.borrow=lambda ids,check:nullcontext(inputs.sources)
    barrier=Barrier(2)
    calls=[]
    def scan(request,cancelled):
        calls.append(request['source']['source_id'])
        barrier.wait(timeout=5)
        return dict(sequences=[],scan_complete=False)
    inputs.execute_catalogue=scan
    ranges=[(sid,1,3) for sid in ('a','b') for _ in range(2)]
    cache={}
    with inputs.cached(workers=8):
        for _ in range(2):
            load_frame_catalogues(inputs,'app',ranges,cache,lambda:None)
            assert list(cache)==[('a',1,3),('b',1,3)]
    assert sorted(calls)==['a','b']
