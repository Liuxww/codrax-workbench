"""Isolated vNext orchestration: import, analyze, render, resume and compare."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path
from time import perf_counter
import logging

from perfsage.result_retention import clean_completed_run
from perfsage.output_branding import report_path
from perfsage.query_runtime import bounded_results
from .catalog import Catalog
from .run_pipeline import AnalysisContext
from .phase_progress import PhaseProgress

from functools import partial
from .run_admission import create_run, revise_run, _configuration, time_id
from .run_store import read_json, write_json, append_event
from .source_snapshot import _source_snapshot_error
from .run_control import (AnalysisCancelled, request_cancel, cancellation_requested,
    _raise_if_cancelled, _clear_cancellation, _cancel_path)
from .run_identity import _analysis_fingerprint
from .run_publication import render_run, publish_trace
from .history_snapshots import freeze_history

LOG=logging.getLogger('perfsage.vnext')


def _resume_sources_available(run,manifest,workers,cancelled):
    from .delivery_control import delivery_policy,check_cutoff,DeliveryCutoffReached
    policy=delivery_policy()
    sources=manifest['sources']
    workers=min(workers,max(1,len(sources)))

    def check():
        if cancelled is not None and cancelled():raise AnalysisCancelled('task cancelled or lease no longer owned')
        _raise_if_cancelled(run,'source_validation')
        check_cutoff(policy)

    def validate(row):
        return row,_source_snapshot_error(row)

    with PhaseProgress('source_validation',run_id=manifest['run_id'],finished=0,total=len(sources),workers=workers) as progress:
        failed=0
        try:
            with (ThreadPoolExecutor(max_workers=workers) if workers>1 else nullcontext()) as pool:
                if pool is None:
                    results=(validate(row) for row in sources)
                else:
                    results=bounded_results(pool,validate,sources,workers,check)
                check()
                for position,(row,error) in enumerate(results,1):
                    failed+=bool(error)
                    progress.update(finished=position,failed=failed,side=row.get('side'),current=row.get('path'))
                    if pool is None:check()
                if pool is not None:check()
        except DeliveryCutoffReached:
            progress.update(reason='delivery_cutoff')
            return False
    return not failed


def _analyze_run(run_dir,*,workers=None,backend=None,resume=False,publication_guard=nullcontext,source_lifecycle=None,capture_case_receipt=False,cancelled=None,summary_model=None,summary_observer=None,resume_stage=None,compute_admission=None):
    from .summary_publication import PUBLISHED_FRAME_RESUME,published_frame_input,SUMMARY_INPUT,restore_summary_input
    if type(capture_case_receipt) is not bool:raise ValueError('derived receipt request must be boolean')
    if resume_stage not in (None,'version_summary_only',PUBLISHED_FRAME_RESUME):raise ValueError('unknown summary resume stage')
    if resume_stage and (not resume or capture_case_receipt):raise ValueError('summary resume requires explicit non-capture resume')
    resume_published=resume_stage==PUBLISHED_FRAME_RESUME
    run=Path(run_dir).resolve();manifest=read_json(run/'import.json');config=manifest['config']
    _raise_if_cancelled(run,'analysis_start')
    if cancelled is not None and cancelled():raise AnalysisCancelled('task cancelled or lease no longer owned')
    # An intermediate successful native snapshot is not a completed summary.
    # Retain this receipt across repeated resumes; only its time policy resets.
    summary=None;summary_path=run/'summary-progress.json'
    try:
        summary=read_json(summary_path)
    except (OSError,ValueError):pass
    if not isinstance(summary,dict) or summary.get('run_id')!=manifest['run_id']:summary=None
    summary_published=summary is not None and summary.get('terminal_published') is True
    unfinished_summary=(not capture_case_receipt and summary is not None and not summary_published
                        and config.get('analysis_intensity')!='low')
    if summary is not None:
        with publication_guard():
            _raise_if_cancelled(run,'summary_resume')
            if cancelled is not None and cancelled():raise AnalysisCancelled('task cancelled or lease no longer owned')
            stage='frame_investigation_resume' if resume_published else 'native_resume'
            write_json(summary_path,dict(summary,stage=stage,summary_unbounded=False))
    workers=config.get('workers',8) if workers is None else workers;backend=backend or config.get('backend','numpy')
    if workers<1 or workers>64:raise ValueError('workers must be between 1 and 64')
    if not resume_published and any(row.get('acquisition_ref') for row in manifest['sources']):
        if source_lifecycle is None:raise ValueError('deferred sources require their acquisition owner')
        source_lifecycle.validate(manifest['sources'])
    if resume_published:
        existing=published_frame_input(run)
        if existing is None:raise ValueError('published frame investigation input is unavailable')
        analysis_fingerprint=existing['analysis_fingerprint']
    else:
        analysis_fingerprint=_analysis_fingerprint(manifest,backend)
    existing_path=run/'analysis.json'
    summary_resume=None
    checkpoint=None
    if (resume and not capture_case_receipt and not summary_published and resume_stage!='version_summary_only'
            and (run/SUMMARY_INPUT).is_file()):
        checkpoint=restore_summary_input(run,manifest,analysis_fingerprint,cancelled or (lambda:False))
        if checkpoint and checkpoint[1]['stage']=='input' and existing_path.is_file():
            # An intermediate report contains newer operation and frame conclusions.
            checkpoint=None
    if checkpoint:
        if 'effective_operation_scopes' in checkpoint[0]:
            manifest=dict(manifest,local_scopes=checkpoint[0]['effective_operation_scopes'])
    elif resume_published:
        from .result_store import ResultReader
        saved_reader=ResultReader(existing_path)
        summary_resume=(saved_reader.read_metadata(),saved_reader)
    elif resume and existing_path.is_file():
        from .result_store import ResultReader
        saved_reader=ResultReader(existing_path)
        existing=saved_reader.read_metadata()
        from .summary_publication import summary_publication_pending
        pending=summary_publication_pending(manifest,existing,summary,capture_case_receipt=capture_case_receipt)
        if pending:
            unfinished_summary=True
            if summary is None:
                with publication_guard():
                    _raise_if_cancelled(run,'summary_resume')
                    if cancelled is not None and cancelled():raise AnalysisCancelled('task cancelled or lease no longer owned')
                    write_json(summary_path,dict(run_id=manifest['run_id'],stage='native_resume',
                        summary_unbounded=False,terminal_published=False))
        from .native_checkpoints import completed_kernel_matches
        from .frame_card_records import SCHEMA as FRAME_CARD_SCHEMA
        reusable=(existing.get('analysis_fingerprint')==analysis_fingerprint
                and existing.get('run_id')==manifest['run_id']
                and completed_kernel_matches(run)
                and existing.get('status')=='succeeded' and (not capture_case_receipt
                    or _has_single_case_receipt(run,analysis_fingerprint))
                and (not capture_case_receipt and existing.get('frame_card_schema')==FRAME_CARD_SCHEMA
                     or _resume_sources_available(run,manifest,workers,cancelled)))
        if resume_stage=='version_summary_only':
            from .summary_publication import version_summary_retry_input
            if not reusable or not version_summary_retry_input(run,existing):
                raise ValueError('saved version summary retry proof is unavailable')
            summary_resume=(existing,saved_reader)
        elif reusable and pending and existing.get('frame_card_schema')==FRAME_CARD_SCHEMA:
            summary_resume=(existing,saved_reader)
        elif reusable and not unfinished_summary:
            LOG.warning('run_id=%s stage=resume status=reused reason=successful_analysis_fingerprint_match',manifest['run_id'])
            append_event(run,run_id=manifest['run_id'],stage='resume',status='reused',reason='successful_analysis_fingerprint_match')
            if not report_path(run).is_file():
                render_run(run,publication_guard=publication_guard,cancelled=cancelled or (lambda:False))
            return read_json(existing_path)
    if resume_stage and summary_resume is None and not checkpoint:raise ValueError('saved version summary retry proof is unavailable')
    if summary_resume and 'effective_operation_scopes' in summary_resume[0]:
        manifest=dict(manifest,local_scopes=summary_resume[0]['effective_operation_scopes'])
    catalog=Catalog(run.parent/'catalog.sqlite');catalog.stage(manifest['run_id'],'analyze','running')
    started=perf_counter()
    context = AnalysisContext(
        run=run,
        manifest=manifest,
        config=config,
        workers=workers,
        backend=backend,
        analysis_fingerprint=analysis_fingerprint,
        catalog=catalog,
        started=started,
        publication_guard=publication_guard,
        source_lifecycle=source_lifecycle,
        summary_model=summary_model,
        summary_observer=summary_observer,
        compute_admission=compute_admission,
        resumed_summary=checkpoint[1] if checkpoint else None,
    )
    LOG.warning('run_id=%s stage=scope_catalog status=loaded cases=%d operations=%d origin=import_snapshot',
                manifest['run_id'],len({row.get('test_case_name') for row in manifest.get('local_scopes') or []}),
                len(manifest.get('local_scopes') or []))
    from .native_execution import run_trace
    from perfsage.native_unit import NativeUnitCancelled
    try:
        if checkpoint:
            from .run_publication import persist_analysis,ValidatedAnalysis
            from .summary_publication import SummaryPublication
            restored,progress=checkpoint
            reason='summary_'+progress['stage']
            LOG.warning('run_id=%s stage=resume status=reused reason=%s',manifest['run_id'],reason)
            append_event(run,run_id=manifest['run_id'],stage='resume',status='reused',reason=reason)
            if progress['stage']=='input':
                return publish_trace(context,restored,[],cancelled=cancelled or (lambda:False))
            rows=restored['findings']
            try:
                if progress['stage']=='progress':
                    from .run_publication import resume_frame_investigation
                    return resume_frame_investigation(context,restored,rows,cancelled=cancelled or (lambda:False))
                publication=SummaryPublication(context,restored,rows,cancelled or (lambda:False))
                if summary:
                    publication.state.update(unit=summary.get('unit','operations'),total=summary.get('total',0),
                                             finished=summary.get('total',0),revision=summary.get('revision',0))
                result=persist_analysis(context,ValidatedAnalysis(result=restored,groups=[]),
                    finding_reader=publication.finding_reader,cancelled=publication.cancelled)
                publication.state.update(stage='summary_finalization',summary_complete=True,report_available=True)
                publication.published()
                return result
            finally:rows.close()
        if summary_resume is not None:
            from contextlib import ExitStack
            from perfsage.memory_observation import MemoryObservation
            from .external_rows import JsonRows
            from .result_store import PreviewRows,ResultFindings
            observation=MemoryObservation('summary_resume',run.name,full=False,timing=True)
            observation.mark('start')
            existing,reader=summary_resume
            # Legacy multi-platform previews marked the aggregate rows as pending.
            # Only platform rows own the actual investigation state.
            if existing.get('platform_reports'):
                for row in (existing['overview'].get('operation_comparison') or {}).get('rows',()):
                    if row.get('agent_analysis')=={'status':'pending','generation_in_progress':True}:
                        del row['agent_analysis']
            def check_resume():
                _raise_if_cancelled(run,'summary_resume')
                if cancelled is not None and cancelled():raise AnalysisCancelled('task cancelled or lease no longer owned')
            # Only legacy inline cards share the file being replaced on refresh.
            sealed=reader.frame_payload is not None
            if sealed:
                reader.verify_frame_payload(check=check_resume)
                observation.mark('verify_sealed_frames')
            with ExitStack() as stack:
                if sealed:
                    rows=PreviewRows(reader)
                elif reader.index_start is not None:
                    # Pin the indexed generation across atomic preview replacements.
                    import os,shutil
                    from tempfile import TemporaryDirectory
                    directory=stack.enter_context(TemporaryDirectory(dir=run,prefix='.summary-'))
                    pinned=Path(directory)/existing_path.name
                    check_resume()
                    try:os.link(existing_path,pinned)
                    except OSError:shutil.copyfile(existing_path,pinned)
                    rows=ResultFindings(pinned)
                    check_resume()
                    observation.mark('pin_indexed_frames')
                else:
                    rows=stack.enter_context(JsonRows(directory=run))
                    for row in reader.iter_findings():
                        check_resume()
                        rows.append_row(row)
                    observation.mark('stage_legacy_frames')
                reason=PUBLISHED_FRAME_RESUME if resume_published else 'saved_native_summary_pending'
                LOG.warning('run_id=%s stage=resume status=reused reason=%s',manifest['run_id'],reason)
                append_event(run,run_id=manifest['run_id'],stage='resume',status='reused',reason=reason)
                if resume_stage=='version_summary_only':
                    from .summary_publication import retry_version_summary
                    return retry_version_summary(context,dict(existing,findings=rows),rows,cancelled=cancelled or (lambda:False))
                if (resume_published or existing['overview'].get('operation_summary_completed_stages') or
                        any(meta['overview'].get('operation_summary_completed_stages')
                            for meta in existing.get('platform_reports',{}).values())):
                    from .run_publication import resume_frame_investigation
                    return resume_frame_investigation(context,dict(existing,findings=rows),rows,cancelled=cancelled or (lambda:False))
                return publish_trace(context,dict(existing,findings=rows),[],cancelled=cancelled or (lambda:False))
        from dataclasses import replace
        from .operation_forecast import forecast_session
        with forecast_session(context,cancelled,resume=resume,capture=capture_case_receipt) as forecast:
            if forecast is not None:
                context=replace(context,operation_forecast=forecast)
            return run_trace(context.execution_input(),resume=resume,capture_case_receipt=capture_case_receipt,cancelled=cancelled,
                load_history=partial(freeze_history,context.run,context.analysis_fingerprint,
                    context.config.get('history_runs') or [],context.catalog.selected_problem_revisions,context.publication_guard,
                    result_refs=context.config.get('history_result_refs'),
                    read_revision_catalog=context.catalog.selected_problem_revision_snapshot,
                    comparison_pairs=context.config.get('history_comparison_pairs')),
                publish=partial(publish_trace,context,cancelled=cancelled or (lambda:False),
                    summarize_version=not capture_case_receipt),
                **({'forecast':forecast} if forecast is not None else {}))
    except NativeUnitCancelled as exc:
        raise AnalysisCancelled(str(exc)) from exc


def _has_single_case_receipt(run,fingerprint):
    order=run/'native-unit-order.json'
    if order.is_file():
        header=read_json(order)
        refs=header.get('receipts') or []
        return (header.get('schema')=='native-analysis-unit-order/1' and
                header.get('analysis_fingerprint')==fingerprint and len(refs)==1 and
                Path(refs[0]['path']).is_file())
    return False


def analyze_run(run_dir,*,workers=None,backend=None,resume=False,publication_guard=nullcontext,source_lifecycle=None,capture_case_receipt=False,cancelled=None,summary_model=None,summary_observer=None,resume_stage=None,compute_admission=None,defer_retention=False):
    """Run analysis and durably record terminal failures without caching them."""
    run=Path(run_dir).resolve();manifest=read_json(run/'import.json')
    catalog=Catalog(run.parent/'catalog.sqlite')
    if cancelled is not None and cancelled():raise AnalysisCancelled('task cancelled or lease no longer owned')
    if resume:_clear_cancellation(run,manifest['run_id'])
    try:
        result=_analyze_run(run,workers=workers,backend=backend,resume=resume,publication_guard=publication_guard,source_lifecycle=source_lifecycle,
            capture_case_receipt=capture_case_receipt,cancelled=cancelled,summary_model=summary_model,summary_observer=summary_observer,resume_stage=resume_stage,compute_admission=compute_admission)
        if not defer_retention:clean_completed_run(run,result['status'])
        return result
    except AnalysisCancelled as exc:
        with publication_guard():
            catalog.stage(manifest['run_id'],'analyze','cancelled',error=str(exc))
            append_event(run,run_id=manifest['run_id'],stage='analyze',status='cancelled',
                         error_type='AnalysisCancelled',error=str(exc))
        raise
    except KeyboardInterrupt:
        try:
            with publication_guard():
                catalog.stage(manifest['run_id'],'analyze','cancelled',error='KeyboardInterrupt')
                append_event(run,run_id=manifest['run_id'],stage='analyze',status='cancelled',error_type='KeyboardInterrupt')
        finally:
            raise
    except Exception as exc:
        try:
            with publication_guard():
                catalog.stage(manifest['run_id'],'analyze','failed',error='%s: %s' % (type(exc).__name__,exc))
                append_event(run,run_id=manifest['run_id'],stage='analyze',status='failed',
                             error_type=type(exc).__name__,error=str(exc))
        except Exception:
            LOG.exception('run_id=%s stage=analyze status=failure_record_failed',manifest['run_id'])
        raise


def _continue_investigation(run_dir, *, additional_nodes=256, observation_ids=None):
    from .run_continuation import continue_run
    from perfsage.native_unit import NativeUnitCancelled
    try:
        return continue_run(run_dir,additional_nodes=additional_nodes,observation_ids=observation_ids)
    except NativeUnitCancelled as exc:
        raise AnalysisCancelled(str(exc)) from exc


def continue_investigation(run_dir,*,additional_nodes=256,observation_ids=None):
    """Explicitly continue a bounded investigation and record cancellation."""
    run=Path(run_dir).resolve();manifest=read_json(run/'import.json')
    # Reissuing ``continue`` is an explicit resume of this continuation lane.
    _clear_cancellation(run,manifest['run_id'])
    catalog=Catalog(run.parent/'catalog.sqlite')
    try:
        result=_continue_investigation(run,additional_nodes=additional_nodes,
                                       observation_ids=observation_ids)
        clean_completed_run(run,result['status'])
        return result
    except AnalysisCancelled as exc:
        catalog.stage(manifest['run_id'],'continue_investigation','cancelled',error=str(exc))
        append_event(run,run_id=manifest['run_id'],stage='continue_investigation',status='cancelled',
                     error_type='AnalysisCancelled',error=str(exc))
        raise


def run_status(run_dir):
    run=Path(run_dir).resolve();manifest=read_json(run/'import.json')
    stages=Catalog(run.parent/'catalog.sqlite').stages(manifest['run_id'])
    from .result_store import read_result
    analysis=read_result(run/'analysis.json',('stage_metrics','analysis_fingerprint','sources','constraint_revision',
        'analysis_execution_contract')) if (run/'analysis.json').is_file() else {}
    native_mode=analysis.get('analysis_execution_contract')=='native-complete-unit/1'
    stage_metrics=analysis.get('stage_metrics',[])
    by_stage={}
    for row in stage_metrics:
        item=by_stage.setdefault(row.get('stage','unknown'),dict(hits=0,misses=0,elapsed_ms=0.0,
                                                                  reasons={}))
        item['hits' if row.get('cache_hit') else 'misses']+=1
        item['elapsed_ms']=round(item['elapsed_ms']+float(row.get('elapsed_ms',0)),3)
        reason=row.get('cache_reason') or ('not_cacheable_or_failed' if row.get('cache_hit') is None
                                           else 'unspecified')
        item['reasons'][reason]=item['reasons'].get(reason,0)+1
    extractor_backends={};scheduler_backends={};marker_backends={};trace_conversions={}
    for source in analysis.get('sources',[]):
        name=source.get('extractor_backend','unknown')
        extractor_backends[name]=extractor_backends.get(name,0)+1
        name=source.get('scheduler_backend','unknown')
        scheduler_backends[name]=scheduler_backends.get(name,0)+1
        name=source.get('marker_backend','unknown')
        marker_backends[name]=marker_backends.get(name,0)+1
        if source.get('format')=='external_binary':
            conversion=source.get('conversion') or {}
            name=conversion.get('semantic_version','failed_or_missing')
            trace_conversions[name]=trace_conversions.get(name,0)+1
    cancel_request=(read_json(_cancel_path(run)) if cancellation_requested(run) else None)
    return dict(run_id=manifest['run_id'],run_dir=str(run),stages=stages,
        cancellation=dict(requested=cancel_request is not None,request=cancel_request),
        lineage=dict(parent_run_id=manifest.get('parent_run_id'),revision_kind=manifest.get('revision_kind'),
                     revision_id=manifest.get('revision_id'),
                     constraint_revision=analysis.get('constraint_revision')),
        execution_backend=dict(interval='cpp' if native_mode else manifest.get('config',{}).get('backend','unknown'),
                               trace_extractors=extractor_backends,
                               scheduler_semantics=scheduler_backends,
                               marker_semantics=marker_backends,
                               trace_conversions=trace_conversions),
        cache=dict(hits=sum(item['hits'] for item in by_stage.values()),
                   misses=sum(item['misses'] for item in by_stage.values()),by_stage=by_stage,
                   analysis_fingerprint=analysis.get('analysis_fingerprint'),
                   reuse_rule=('same source/config/kernel identity reuses native units on explicit resume; completed working facts are reclaimed; failed stages never count as success'
                       if native_mode else 'same content/parser version reuses parse, shallow and deep facts; same observation/constraints/rule digest reuses investigation; failed stages never count as success')),
        artifacts={name:str(path) for name in ('import.json','analysis.json','analysis-frame-explanations.json','reconciliation.json','report.html','events.jsonl')
                   if (path := report_path(run) if name=='report.html' else run/name).is_file()})


def publish_case_receipts(context,receipts,batch_count,*,excluded=()):

    """Publication entry consumes derived data; all reduction is native."""

    from .native_execution import publish_receipts

    return publish_receipts(context.execution_input(),receipts,batch_count,excluded=excluded,
        load_history=partial(freeze_history,context.run,context.analysis_fingerprint,
            context.config.get('history_runs') or [],context.catalog.selected_problem_revisions,context.publication_guard,
                result_refs=context.config.get('history_result_refs'),
                read_revision_catalog=context.catalog.selected_problem_revision_snapshot,
                comparison_pairs=context.config.get('history_comparison_pairs')),
        publish=partial(publish_trace,context))


def publish_derived_run(manifest,run,receipts,batch_count,*,workers):

    """Application facade for committed immutable case shards only."""

    run=Path(run).resolve();run.mkdir(parents=True,exist_ok=False)

    config=manifest['config'];catalog=Catalog(run.parent/'catalog.sqlite')

    catalog.create(manifest['run_id'],config,str(run/'import.json'))

    write_json(run/'import.json',manifest)

    context=AnalysisContext(run,manifest,config,workers,config.get('backend','numpy'),

        _analysis_fingerprint(manifest,config.get('backend','numpy')),catalog,perf_counter())

    return publish_case_receipts(context,receipts,batch_count)

