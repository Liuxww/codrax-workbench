"""Execution boundaries, publication-before-cleanup and external input safety."""
from pathlib import Path
import re
import pytest

from perfsage.synthetic_trace import write_trace
from perfsage.vnext import engine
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
    runtimes=[];original=engine._investigate_run_evidence
    def investigate(context,facts):
        runtimes.append(context.investigation_runtime)
        return original(context,facts)
    monkeypatch.setattr(engine,'_investigate_run_evidence',investigate)
    result=engine.analyze_run(run,workers=1,backend='python')
    assert len(runtimes)==2 and runtimes[0] is runtimes[1] and runtimes[0] is not None
    assert result['case_batch_execution']['completed']==2
    assert all(path.is_file() for path in traces)


def test_complete_execution_precedes_next_parse_and_preserves_external_inputs(tmp_path,monkeypatch):
    run,traces=make_run(tmp_path)
    originals={path:path.read_bytes() for path in traces}
    calls=[]
    for name in ('_parse_source_batch','_prepare_run_facts','_extract_run_evidence','_investigate_run_evidence'):
        original=getattr(engine,name)
        def record(context,*args,_name=name,_original=original,**kwargs):
            calls.append((_name,[row['source_id'] for row in context.manifest['sources']]))
            if _name=='_parse_source_batch':
                # Copy admission is now parser-slot scoped, not the whole execution.
                assert not list((run/'case-inputs').glob('*'))
            return _original(context,*args,**kwargs)
        monkeypatch.setattr(engine,name,record)
    parse_staged=engine._parse_staged_source_batch
    def check_local(context,*args,**kwargs):
        assert len(context.manifest['sources'])<=context.workers
        assert all(Path(row['path']).relative_to(run/'case-inputs') for row in context.manifest['sources'])
        assert len(list((run/'case-inputs').glob('*')))==1
        return parse_staged(context,*args,**kwargs)
    monkeypatch.setattr(engine,'_parse_staged_source_batch',check_local)
    result=engine.analyze_run(run,workers=1,backend='python')
    assert [name for name,_ in calls]==['_parse_source_batch','_parse_source_batch','_prepare_run_facts',
        '_extract_run_evidence','_investigate_run_evidence']*2
    assert all(len(ids)==(1 if name=='_parse_source_batch' else 2) for name,ids in calls)
    assert result['case_batch_execution']['completed']==2
    assert len(result['sources'])==4
    assert len(result['metrics'])==8 and len(result['findings'])>=8
    assert result['coverage']['observations']>=8
    assert all(Path(row['path']) in originals for row in result['sources'])
    assert all(path.read_bytes()==data for path,data in originals.items())
    assert (run/'report.html').is_file()
    assert not (run/'case-checkpoints').exists()
    assert not list((run/'case-inputs').glob('*'))


def test_resume_reuses_completed_batch_without_parse_or_original_deletion(tmp_path,monkeypatch):
    run,traces=make_run(tmp_path)
    prepare=engine._prepare_run_facts
    count=0
    def fail_second(*args,**kwargs):
        nonlocal count
        count+=1
        if count==2:raise RuntimeError('interrupt second execution')
        return prepare(*args,**kwargs)
    monkeypatch.setattr(engine,'_prepare_run_facts',fail_second)
    with pytest.raises(RuntimeError,match='interrupt second'):
        engine.analyze_run(run,workers=1,backend='python')
    assert len(list((run/'case-checkpoints').glob('*.json')))==1
    assert all(path.is_file() for path in traces)
    monkeypatch.setattr(engine,'_prepare_run_facts',prepare)
    parsed=[];parse=engine._parse_source_batch
    def record(*args,**kwargs):
        parsed.append(True);return parse(*args,**kwargs)
    monkeypatch.setattr(engine,'_parse_source_batch',record)
    result=engine.analyze_run(run,workers=1,backend='python',resume=True)
    assert len(parsed)==2 and result['case_batch_execution']['completed']==2
    assert all(path.is_file() for path in traces)


def test_unassigned_traces_finish_evidence_before_next_worker_sized_batch(tmp_path,monkeypatch):
    _,traces=make_run(tmp_path)
    folder=tmp_path/'captures';folder.mkdir()
    for index in range(5):(folder/('capture%d.ftrace'%index)).write_bytes(traces[0].read_bytes())
    run=engine.create_run([folder],tmp_path/'rolling',workers=2,backend='python',jank_mode='frame_duration')
    phases=[]
    for name in ('_parse_source_batch','_investigate_run_evidence'):
        original=getattr(engine,name)
        def record(context,*args,_name=name,_original=original,**kwargs):
            phases.append((_name,len(context.manifest['sources'])))
            assert not list((run/'case-inputs').rglob('*.ftrace'))
            return _original(context,*args,**kwargs)
        monkeypatch.setattr(engine,name,record)
    result=engine.analyze_run(run,workers=2,backend='python')
    assert phases==[('_parse_source_batch',2),('_investigate_run_evidence',2),
                    ('_parse_source_batch',2),('_investigate_run_evidence',2),
                    ('_parse_source_batch',1),('_investigate_run_evidence',1)]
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


def test_batch_copy_checks_only_current_subtree_after_full_preflight(tmp_path,monkeypatch):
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
    assert checks[0][0]==run/'case-inputs'
    assert [target for target,_ in checks[1:]]==[run/'case-inputs'/'batch'/str(i) for i in range(24)]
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
    from perfsage.result_retention import cache_home
    run,traces=make_run(tmp_path)
    second=Event();allocations={};roots={};decisions=[];lock=Lock()
    parse=engine._parse_source_batch
    def record(context,*args,**kwargs):
        ids={row['test_case_execution_id'] for row in context.manifest['sources']}
        assert len(ids)==1
        identity=ids.pop()
        assert len({row['side'] for row in context.manifest['sources']})==1
        with lock:
            allocations[identity]=context.workers
            roots[identity]=cache_home(context.run,context.manifest)
        if identity=='102':second.set()
        else:assert second.wait(10)
        return parse(context,*args,**kwargs)
    investigate=engine._investigate_run_evidence
    def inspect(context,*args,**kwargs):
        from dataclasses import replace
        identity=context.manifest['sources'][0]['test_case_execution_id']
        decisions.append(identity)
        if identity=='101':assert roots['102'].exists()
        else:
            assert not roots['101'].exists()
            assert context.config['codrax']['_prior_delegation']==dict(population=7,admitted=1)
        outcome=investigate(context,*args,**kwargs)
        if identity=='101':
            return replace(outcome,codrax_summary=dict(outcome.codrax_summary,total_target_jank=7,admitted=1))
        return outcome
    monkeypatch.setattr(engine,'_parse_source_batch',record)
    monkeypatch.setattr(engine,'_investigate_run_evidence',inspect)
    result=engine.analyze_run(run,workers=3,backend='python')
    assert allocations=={'101':2,'102':1}
    assert decisions==['101','102']
    assert roots['101']!=roots['102']
    assert result['case_batch_execution']['completed']==2
    assert len(result['sources'])==4 and len(result['metrics'])==8
    assert all(path.is_file() for path in traces)
    assert not (run/'case-caches').exists()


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
    run,traces=make_run(tmp_path)
    prepare=engine._prepare_run_facts
    def fail_second(context,*args,**kwargs):
        if context.manifest['sources'][0]['test_case_execution_id']=='102':
            raise RuntimeError('second execution preparation')
        return prepare(context,*args,**kwargs)
    monkeypatch.setattr(engine,'_prepare_run_facts',fail_second)
    with pytest.raises(RuntimeError,match='second execution preparation'):
        engine.analyze_run(run,workers=3,backend='python')
    assert len(list((run/'case-checkpoints').glob('*.json')))==1
    assert all(path.is_file() for path in traces)
    monkeypatch.setattr(engine,'_prepare_run_facts',prepare)
    parsed=[];parse=engine._parse_source_batch
    def record(context,*args,**kwargs):
        parsed.append(context.manifest['sources'][0]['test_case_execution_id'])
        return parse(context,*args,**kwargs)
    monkeypatch.setattr(engine,'_parse_source_batch',record)
    result=engine.analyze_run(run,workers=3,backend='python',resume=True)
    assert parsed==['102','102'] and result['case_batch_execution']['completed']==2


def test_global_reduction_reads_receipts_lazily(tmp_path,monkeypatch):
    from perfsage.vnext import case_checkpoint
    run,_=make_run(tmp_path)
    original=case_checkpoint.combine;called=[]
    def inspect(receipts,manifest,excluded,**options):
        assert not isinstance(receipts,(list,tuple))
        called.append(True)
        assert callable(options.get('finding_projector'))
        return original(receipts,manifest,excluded,**options)
    monkeypatch.setattr(case_checkpoint,'combine',inspect)
    result=engine.analyze_run(run,workers=1,backend='python')
    assert called==[True]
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
