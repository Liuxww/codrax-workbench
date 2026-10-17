"""Execution boundaries, publication-before-cleanup and external input safety."""
from pathlib import Path
import re
import pytest

from perfsage.synthetic_trace import write_trace
from perfsage.vnext import engine, native_execution
from perfsage import native_unit
from perfsage.vnext.case_working_set import stage_sources, release_batch


def make_run(tmp_path):
    traces=[]
    for side in ('target','baseline'):
        for execution in ('101','102'):
            path=tmp_path/side/('启动_'+execution)/'hitrace'/'capture.ftrace'
            path.parent.mkdir(parents=True)
            write_trace(path,2,'running',side)
            # Expand the existing fixture's 100us cycles to 100ms frames.
            text=path.read_text(encoding='utf-8')
            text=re.sub(r'1\.(\d{6}):',lambda match:'%d.%06d:' %
                divmod(1000000+int(match.group(1))*1000,1000000),text)
            text=text.replace('worker-10','com.example.app-10')
            frame_ids=iter(range(123,125))
            text=re.sub('DrawFrame',lambda _: 'Choreographer#doFrame '+str(next(frame_ids)),text)
            path.write_text(text,encoding='utf-8')
            traces.append(path)
    run=engine.create_run([tmp_path/'target'],tmp_path/'workspace',baseline=[tmp_path/'baseline'],
        workers=1,backend='python',jank_mode='frame_duration')
    return run,traces


def test_case_batches_share_one_root_runtime_without_changing_input_ownership(tmp_path,monkeypatch):
    run,traces=make_run(tmp_path)
    requests=[];execute=native_unit.execute
    def investigate(request,**options):
        requests.append(request)
        return execute(request,**options)
    monkeypatch.setattr(native_unit,'execute',investigate)
    result=engine.analyze_run(run,workers=1,backend='python')
    assert len(requests)==2
    assert len({row['unit_identity'] for row in requests})==2
    assert len({row['analysis_fingerprint'] for row in requests})==1
    assert {row['manifest']['run_id'] for row in requests}=={result['run_id']}
    assert [len(row['manifest']['sources']) for row in requests]==[2,2]
    assert all(row['execution_slots']==1 for row in requests)
    assert result['case_batch_execution']['completed']==2
    assert all(path.is_file() for path in traces)


def test_complete_execution_precedes_next_parse_and_preserves_external_inputs(tmp_path,monkeypatch):
    run,traces=make_run(tmp_path)
    originals={path:path.read_bytes() for path in traces}
    calls=[];prepare=native_execution._prepare_assets;execute=native_unit.execute
    save=native_execution._save_outcome;release=native_execution._release_working
    def acquire(root,unit,sources,*args,**kwargs):
        assert not list((run/'case-inputs').glob('*'))
        calls.append(('prepare',unit))
        assets,owned=prepare(root,unit,sources,*args,**kwargs)
        assert len(assets)==len(sources)==2
        assert all(Path(row['path']).relative_to(run/'case-inputs'/unit) for row in assets)
        return assets,owned
    def compute(request,**kwargs):
        calls.append(('execute',request['unit_identity']))
        return execute(request,**kwargs)
    def publish(root,request,outcome,*args):
        reference=save(root,request,outcome,*args)
        assert Path(reference['path']).is_file()
        calls.append(('committed',request['unit_identity']))
        return reference
    def cleanup(root,working,*args):
        assert working['committed']
        assert calls[-1]==('committed',working['unit_id'])
        release(root,working,*args)
        assert not (run/'case-inputs'/working['unit_id']).exists()
        calls.append(('released',working['unit_id']))
    monkeypatch.setattr(native_execution,'_prepare_assets',acquire)
    monkeypatch.setattr(native_unit,'execute',compute)
    monkeypatch.setattr(native_execution,'_save_outcome',publish)
    monkeypatch.setattr(native_execution,'_release_working',cleanup)
    result=engine.analyze_run(run,workers=1,backend='python')
    assert [name for name,_ in calls]==['prepare','execute','committed','released']*2
    assert result['case_batch_execution']['completed']==2
    assert len(result['sources'])==4
    assert len(result['metrics'])==8 and len(result['findings'])>=8
    assert result['coverage']['observations']>=8
    assert all(Path(row['path']) in originals for row in result['sources'])
    assert all(path.read_bytes()==data for path,data in originals.items())
    assert (run/'report.html').is_file()
    assert not list((run/'case-inputs').glob('*'))


def test_resume_reuses_completed_batch_without_parse_or_original_deletion(tmp_path,monkeypatch):
    run,traces=make_run(tmp_path)
    execute=native_unit.execute;committed=[];save=native_execution._save_outcome
    def publish(root,request,outcome,*args):
        reference=save(root,request,outcome,*args);committed.append(request['unit_identity'])
        return reference
    def fail_second(request,**kwargs):
        if committed:raise RuntimeError('interrupt second execution')
        return execute(request,**kwargs)
    monkeypatch.setattr(native_execution,'_save_outcome',publish)
    monkeypatch.setattr(native_unit,'execute',fail_second)
    with pytest.raises(RuntimeError,match='interrupt second'):
        engine.analyze_run(run,workers=1,backend='python')
    assert len(list((run/'native-unit-checkpoints').glob('*.reference.json')))==1
    assert len(committed)==1 and all(path.is_file() for path in traces)
    executed=[]
    def record(request,**kwargs):
        executed.append(request['unit_identity']);return execute(request,**kwargs)
    monkeypatch.setattr(native_unit,'execute',record)
    result=engine.analyze_run(run,workers=1,backend='python',resume=True)
    assert len(executed)==1 and committed[0] not in executed
    assert result['case_batch_execution']['completed']==2
    assert all(path.is_file() for path in traces)


def test_unassigned_traces_finish_evidence_before_next_worker_sized_batch(tmp_path,monkeypatch):
    _,traces=make_run(tmp_path)
    folder=tmp_path/'captures';folder.mkdir()
    for index in range(5):(folder/('capture%d.ftrace'%index)).write_bytes(traces[0].read_bytes())
    run=engine.create_run([folder],tmp_path/'rolling',workers=2,backend='python',jank_mode='frame_duration')
    execute=native_unit.execute;release=native_execution._release_working;events=[]
    def compute(request,**kwargs):
        assert len(request['manifest']['sources'])<=2
        assert 1<=request['execution_slots']<=2
        events.append(('execute',request['unit_identity'],len(request['manifest']['sources'])))
        return execute(request,**kwargs)
    def cleanup(root,working,*args):
        release(root,working,*args)
        assert not (run/'case-inputs'/working['unit_id']).exists()
        events.append(('released',working['unit_id'],len(working['manifest']['sources'])))
    monkeypatch.setattr(native_unit,'execute',compute)
    monkeypatch.setattr(native_execution,'_release_working',cleanup)
    result=engine.analyze_run(run,workers=2,backend='python')
    assert sorted(count for name,_,count in events if name=='execute')==[1,2,2]
    assert {unit for name,unit,_ in events if name=='execute'}=={unit for name,unit,_ in events if name=='released'}
    for unit in {unit for _,unit,_ in events}:
        assert [name for name,identity,_ in events if identity==unit]==['execute','released']
    assert len(result['sources'])==5 and result['case_batch_execution']['completed']==3
    assert all(path.is_file() for path in folder.glob('*.ftrace'))


def test_copy_preserves_import_identity_and_detects_local_mutation(tmp_path):
    from perfsage.source_identity import immutable_identity,fingerprint
    original=tmp_path/'external'/'case_123'/'hitrace'/'one.ftrace'
    original.parent.mkdir(parents=True);original.write_bytes(b'original')
    identity=immutable_identity(original,'version',fingerprint(original.stat()))
    source=dict(path=str(original),source_id='one',sha256=identity['key'],file_identity=identity,
        status='discovered',side='target')
    run=tmp_path/'run';run.mkdir()
    staged=stage_sources(run,'batch',[source],engine._source_snapshot_error,lambda:None)[0]
    assert staged['sha256']==source['sha256'] and staged['case_directory']==str(original.parent.parent)
    assert engine._source_snapshot_error(staged) is None
    Path(staged['path']).write_bytes(b'mutated')
    assert engine._source_snapshot_error(staged)
    release_batch(run,'batch',[source],{'cache_scope':'run'})
    assert original.read_bytes()==b'original'


def test_batch_copy_checks_only_owned_subtree_and_ancestry(tmp_path,monkeypatch):
    import hashlib
    from perfsage.vnext import case_working_set
    original=tmp_path/'external';original.mkdir()
    run=tmp_path/'run';run.mkdir()
    existing=run/'case-inputs'/'older';existing.mkdir(parents=True)
    (existing/'prior.ftrace').write_bytes(b'prior')
    sources=[]
    for i in range(24):
        path=original/('%d.ftrace'%i);path.write_bytes(b'original')
        sources.append(dict(path=str(path),source_id=str(i),status='observed',
                            sha256=hashlib.sha256(b'original').hexdigest()))
    checks=[];owned=case_working_set._owned_files
    def check(root,target):
        paths=owned(root,target);checks.append((target,len(paths)));return paths
    monkeypatch.setattr(case_working_set,'_owned_files',check)
    copied=stage_sources(run,'batch',sources,lambda source:None,lambda:None)
    from perfsage.stage_cache_vnext import _native_path
    assert checks[0][0]==Path(_native_path(run/'case-inputs'/'batch'))
    assert [target for target,_ in checks[1:]]==[Path(_native_path(run/'case-inputs'/'batch'/str(i))) for i in range(24)]
    assert sum(size for _,size in checks[1:])==24
    assert all(Path(row['path']).read_bytes()==b'original' for row in copied)
    assert all(row['sha256']==sources[i]['sha256'] for i,row in enumerate(copied))
    release_batch(run,'batch',copied,{'cache_scope':'run'})
    assert all(Path(row['path']).read_bytes()==b'original' for row in sources)
    assert (existing/'prior.ftrace').read_bytes()==b'prior'


@pytest.mark.parametrize('link_location',['older','batch/current'])
def test_copy_preflight_rejects_external_links_before_writing(tmp_path,link_location):
    external=tmp_path/'external';external.mkdir()
    original=external/'original.ftrace';original.write_bytes(b'original')
    run=tmp_path/'run';run.mkdir()
    link=run/'case-inputs'/link_location;link.parent.mkdir(parents=True)
    try:link.symlink_to(external,target_is_directory=True)
    except OSError:pytest.skip('directory symlinks unavailable')
    source=dict(path=str(original),source_id='current',status='observed')
    with pytest.raises(ValueError,match='external link'):
        stage_sources(run,'batch',[source],lambda source:None,lambda:None)
    assert original.read_bytes()==b'original'
    assert not (external/'original.ftrace.copying').exists()


def test_diagnostic_merge_does_not_add_medians_or_budget_and_keeps_all_candidates():
    from perfsage.vnext.case_checkpoint import merge_diagnostics
    rows=[dict(target_population=4,investigation_frames=2,coverage_ratio=.5,
               candidates=[dict(median=9)],budget=10,status='succeeded'),
          dict(target_population=6,investigation_frames=3,coverage_ratio=.5,
               candidates=[dict(median=11)],budget=10,status='failed')]
    result=merge_diagnostics(rows)
    assert result['target_population']==10 and result['investigation_frames']==5
    assert result['coverage_ratio']==.5 and result['budget']==10 and result['status']=='partial'
    assert result['candidates']==[dict(median=9),dict(median=11)]


def test_same_basename_cannot_admit_other_execution_metrics(tmp_path):
    from perfsage.vnext.case_batches import batch_metrics
    source=dict(source_id='one',side='target',path=str(tmp_path/'case_1'/'hitrace'/'capture.ftrace'))
    records=[dict(metric_id=str(i),side='target',scope=dict(test_case_name='case',test_case_execution_id=str(i)),
                  locations=[dict(trace_id='capture.ftrace')]) for i in (1,2)]
    assert batch_metrics(records,[source])==records[:1]


def test_shared_metric_index_preserves_occurrences_identity_and_exact_scope(tmp_path,monkeypatch):
    from perfsage.vnext import metric_locations
    from perfsage.vnext.case_batches import batch_metrics
    source=dict(source_id='one',side='target',path=str(tmp_path/'case_1'/'hitrace'/'capture.ftrace'))
    record=dict(metric_id='one',side='target',scope=dict(test_case_name='case',test_case_execution_id='1'),
                locations=[dict(trace_id='capture.ftrace')])
    other=dict(metric_id='other',side='target',scope=dict(test_case_name='case',test_case_execution_id='2'),
               locations=[dict(trace_id='capture.ftrace')])
    records=[record,other,record]
    expected=batch_metrics(records,[source])
    index=metric_locations.MetricLocationIndex(records)
    def unexpected(*args):raise AssertionError('reconstructed shared metric index')
    monkeypatch.setattr(metric_locations,'MetricLocationIndex',unexpected)
    actual=batch_metrics(records,[source],index=index)
    assert actual==expected==[record,record]
    assert actual[0] is record and actual[1] is record


def test_precise_executions_overlap_with_isolated_caches_and_ordered_decisions(tmp_path,monkeypatch):
    from threading import Event, Lock
    run,traces=make_run(tmp_path)
    second=Event();allocations={};roots={};completed=[];lock=Lock()
    execute=native_unit.execute;release=native_execution._release_working
    def compute(request,**kwargs):
        sources=request['manifest']['sources']
        ids={row['test_case_execution_id'] for row in sources}
        assert len(ids)==1 and {row['side'] for row in sources}=={'target','baseline'}
        identity=ids.pop()
        with lock:
            allocations[identity]=request['execution_slots']
            roots[identity]={Path(row['cache_directory']) for row in request['input_assets']}
        assert len(roots[identity])==2
        if identity=='102':second.set()
        else:assert second.wait(10)
        return execute(request,**kwargs)
    def cleanup(root,working,*args):
        identity=working['manifest']['sources'][0]['test_case_execution_id']
        assert working['committed'] and Path(working['reference']['path']).is_file()
        release(root,working,*args)
        completed.append(identity)
    monkeypatch.setattr(native_unit,'execute',compute)
    monkeypatch.setattr(native_execution,'_release_working',cleanup)
    result=engine.analyze_run(run,workers=3,backend='python')
    assert allocations=={'101':2,'102':1}
    assert completed==['101','102']
    assert roots['101'].isdisjoint(roots['102'])
    assert result['case_batch_execution']['completed']==2
    assert len(result['sources'])==4 and len(result['metrics'])==8
    assert all(path.is_file() for path in traces)
    assert not list((run/'case-inputs').glob('*'))


def test_parallel_preparation_keeps_serial_analysis_outputs(tmp_path):
    run,_=make_run(tmp_path)
    serial=engine.analyze_run(run,workers=1,backend='python')
    # Snapshot the selected records before explicitly replacing this run's
    # publication. Control-plane callers retain result references, not copies.
    serial['findings']=list(serial['findings'])
    parallel=engine.analyze_run(run,workers=3,backend='python')
    for key in ('metrics','findings','case_comparison_contracts','case_batch_execution'):
        assert parallel[key]==serial[key],key


def test_parallel_failure_preserves_completed_checkpoint_for_resume(tmp_path,monkeypatch):
    from threading import Event
    run,traces=make_run(tmp_path)
    execute=native_unit.execute;save=native_execution._save_outcome
    published=Event();committed=[]
    def publish(root,request,outcome,*args):
        reference=save(root,request,outcome,*args)
        committed.append(request['unit_identity']);published.set()
        return reference
    def fail_second(request,**kwargs):
        if request['manifest']['sources'][0]['test_case_execution_id']=='102':
            assert published.wait(10)
            raise RuntimeError('second execution preparation')
        return execute(request,**kwargs)
    monkeypatch.setattr(native_execution,'_save_outcome',publish)
    monkeypatch.setattr(native_unit,'execute',fail_second)
    with pytest.raises(RuntimeError,match='second execution preparation'):
        engine.analyze_run(run,workers=3,backend='python')
    assert len(list((run/'native-unit-checkpoints').glob('*.reference.json')))==1
    assert len(committed)==1 and all(path.is_file() for path in traces)
    executed=[]
    def record(request,**kwargs):
        executed.append(request['unit_identity']);return execute(request,**kwargs)
    monkeypatch.setattr(native_unit,'execute',record)
    result=engine.analyze_run(run,workers=3,backend='python',resume=True)
    assert len(executed)==1 and committed[0] not in executed
    assert result['case_batch_execution']['completed']==2


def test_global_reduction_reads_receipts_lazily(tmp_path,monkeypatch):
    import hashlib,json
    run,_=make_run(tmp_path)
    reduce=native_unit.reduce;called=[]
    def inspect(request,**options):
        references=request['receipts']
        assert len(references)==2
        assert all(row['schema']=='native-analysis-unit-reference/1' for row in references)
        assert all('analysis' not in row and 'payload' not in row for row in references)
        for reference in references:
            raw=Path(reference['path']).read_bytes()
            assert len(raw)==reference['bytes']
            assert hashlib.sha256(raw).hexdigest()==reference['sha256']
            outcome=json.loads(raw)
            assert outcome['unit_identity']==reference['unit_identity']
            assert outcome['analysis']['findings']
        called.append([row['unit_identity'] for row in references])
        return reduce(request,**options)
    def eager_load(*args,**kwargs):
        raise AssertionError('Python eagerly decoded a full native case outcome before reduction')
    monkeypatch.setattr(native_unit,'reduce',inspect)
    monkeypatch.setattr(native_execution,'_load_outcome',eager_load)
    result=engine.analyze_run(run,workers=1,backend='python')
    assert len(called)==1 and len(set(called[0]))==2
    assert result['case_batch_execution']['completed']==2


def test_diagnostic_incremental_reduction_preserves_counts_and_inputs():
    from copy import deepcopy
    from perfsage.vnext.case_checkpoint import merge_diagnostics,_extend_diagnostics
    parts=[dict(records=[i],requested=2,status='ok',coverage_ratio=.5,
        target_population=4,investigation_frames=2,ineligible_reasons={'missing':1}) for i in range(10)]
    before=deepcopy(parts);accumulator={}
    for part in parts:_extend_diagnostics(accumulator,[part])
    assert merge_diagnostics([accumulator])==merge_diagnostics(parts)
    assert parts==before
    assert accumulator['records']==list(range(10))
