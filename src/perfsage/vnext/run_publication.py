"""Commit native results, history receipts and report in one ordered publication."""
from pathlib import Path
from .phase_progress import PhaseProgress
from time import perf_counter
from .catalog import Catalog
from .run_pipeline import AnalysisContext, ValidatedAnalysis
from typing import Any, Dict
from perfsage import native_unit
from .run_store import write_json, append_event
from .report_publication import render_mode_report
from .execution_control import check_cancelled
from perfsage.report_recovery import atomic_json
from contextlib import contextmanager,nullcontext
from tempfile import TemporaryDirectory
import os
import logging

LOG=logging.getLogger(__name__)


@contextmanager
def prepared_publication(run):
    """Write each payload once beside its destination, then rename under fence."""
    run=Path(run);run.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(prefix='.publication-',dir=run) as name:
        staging=Path(name)
        plan=[]
        def prepare():
            for source in sorted(staging.rglob('*')):
                if source.is_symlink():raise ValueError('unexpected publication symlink')
                target=run/source.relative_to(staging)
                target.parent.resolve().relative_to(run.resolve())
                target.parent.mkdir(parents=True,exist_ok=True)
                if source.is_dir():target.mkdir(parents=True,exist_ok=True)
                else:plan.append((source,target))
        def publish():
            for source,target in plan:os.replace(source,target)
        publish.prepare=prepare
        yield staging,publish


def persist_analysis(context: AnalysisContext, validated: ValidatedAnalysis, *, finding_reader=None,cancelled=lambda:False,terminal=True) -> Dict[str, Any]:
    """Persist terminal artifacts and report; reconciliation is an explicit export."""
    catalog = context.catalog
    groups = validated.groups
    manifest = context.manifest
    result = validated.result
    run = context.run
    from .io_writers import disk_writer
    from .report_publication import render_trace_report
    # Mark the existing render node before the one result write, rather than
    # copying the entire result again to change only this metadata.
    if isinstance(result.get('task_graph'),dict):
        graph=dict(result['task_graph']);graph['nodes']=[dict(node,status='succeeded')
            if node.get('kind')=='render' else node for node in graph.get('nodes',[])]
        result=dict(result,task_graph=graph)
    from .run_control import cancellation_requested
    from .frame_card_records import SCHEMA
    stopped=lambda:cancelled() or cancellation_requested(run)
    with disk_writer(run,run,stopped),prepared_publication(run) as (staging,publish):
        check_cancelled(stopped)
        writing=perf_counter()
        read_s=scan_s=0.
        count=0
        frame_scan=None
        if finding_reader is None:write_json(staging/'analysis.json',result)
        else:
            from .result_store import write_result
            if result.get('frame_card_schema')==SCHEMA:
                from .frame_card_report import FrameReportScan
                frame_scan=FrameReportScan(result)
            def checked_findings():
                nonlocal read_s,scan_s,count
                before=perf_counter()
                for position,row in enumerate(finding_reader()):
                    fetched=perf_counter()
                    read_s+=fetched-before
                    check_cancelled(stopped)
                    if frame_scan is not None:frame_scan.add(position,row)
                    scan_s+=perf_counter()-fetched
                    count+=1
                    yield row
                    before=perf_counter()
            write_result(staging/'analysis.json',dict(result,findings=checked_findings()))
        check_cancelled(stopped)
        elapsed=perf_counter()-writing
        saved=(staging/'analysis.json').stat()
        LOG.warning('stage=analysis_persistence run_id=%s terminal=%s findings=%d bytes=%d device=%s '
                    'read_s=%.6f scan_check_s=%.6f encode_write_s=%.6f total_s=%.6f',
                    run.name,terminal,count,saved.st_size,saved.st_dev,
                    read_s,scan_s,elapsed-read_s-scan_s,elapsed)
        started=perf_counter()
        with PhaseProgress('report_generation',heartbeat_seconds=None,run_id=run.name):
            report=render_trace_report(run,result,output=staging,frame_scan=frame_scan)
        LOG.warning('stage=analysis_render run_id=%s terminal=%s elapsed_s=%.6f',
                    run.name,terminal,perf_counter()-started)
        publish.prepare()
        with context.publication_guard():
            check_cancelled(stopped)
            if not result.get('frame_card_schema'):catalog.save_groups(manifest['run_id'],groups)
            publish()
            catalog.stage(manifest['run_id'],'analyze',result['status'],str(run/'analysis.json'),elapsed_ms=result['elapsed_ms'])
            catalog.stage(manifest['run_id'],'render','succeeded',str(run/report.name),elapsed_ms=round((perf_counter()-started)*1000,3))
            if terminal:
                catalog.stage(manifest['run_id'],'complete',result['status'],str(run/report.name))
                for pattern in ('trace-frame-analysis/*/planned-*/planning-progress.json',
                                'platforms/*/trace-frame-analysis/*/planned-*/planning-progress.json'):
                    for checkpoint in run.glob(pattern):checkpoint.unlink(missing_ok=True)
        append_event(run,run_id=manifest['run_id'],stage='analyze',status=result['status'],elapsed_ms=result['elapsed_ms'],groups=len(groups))
        append_event(run,run_id=manifest['run_id'],stage='render',status='succeeded',artifact=str(run/report.name))
    if finding_reader is not None:
        # Control-plane completion returns published references, not another
        # full population decoded from checkpoints that are about to be cleaned.
        from .result_store import ResultFindings
        result=dict(result,findings=ResultFindings(run/'analysis.json'))
    return result

def render_run(run_dir, *, publication_guard=nullcontext,cancelled=lambda:False):
    # The report phase uses synchronous transitions only, never a log heartbeat.
    with PhaseProgress('report_generation',heartbeat_seconds=None,stage_index=3,stage_total=3,run_id=Path(run_dir).name):
        return _render_run(run_dir,publication_guard=publication_guard,cancelled=cancelled)


def _render_run(run_dir, *, publication_guard=nullcontext,cancelled=lambda:False):
    run=Path(run_dir).resolve();started=perf_counter()
    from .result_store import ResultReader
    reader=ResultReader(run/'analysis.json')
    result=reader.read(('run_id','task_graph','coverage','status'))
    changed=False
    for node in result.get('task_graph',{}).get('nodes',[]):
        if node.get('kind')=='render' and node.get('status')!='succeeded':
            node['status']='succeeded';changed=True
    from .result_writer import update_fields
    from .report_publication import render_trace_report
    from .io_writers import disk_writer
    from .run_control import cancellation_requested
    stopped=lambda:cancelled() or cancellation_requested(run)
    with disk_writer(run,run,stopped),prepared_publication(run) as (staging,publish):
        analysis=run/'analysis.json'
        if changed:
            analysis=staging/'analysis.json'
            update_fields(run/'analysis.json',{'task_graph':result.get('task_graph',{})},destination=analysis)
        report=render_trace_report(run,result,output=staging,analysis_path=analysis)
        publish.prepare();path=run/report.name
        with publication_guard():
            check_cancelled(stopped);publish()
            Catalog(run.parent/'catalog.sqlite').stage(result['run_id'],'render','succeeded',str(path),elapsed_ms=round((perf_counter()-started)*1000,3))
            Catalog(run.parent/'catalog.sqlite').stage(result['run_id'],'complete',result['status'],str(path))
    append_event(run,run_id=result['run_id'],stage='render',status='succeeded',artifact=str(path))
    return path

def _investigate_published_frames(context,result,groups,publication,cancelled,*,publish_first=False):
    from .run_control import cancellation_requested
    from .single_version_summary import eligible, refresh_investigation_summaries
    from .trace_frame_analysis import analyze

    publication.state.update(unit='frames',total=sum(len(group['target_ids']) for group in groups))
    if publish_first:
        publication.refresh(result,finished=0)
    result=analyze(context,result,groups,cancelled=cancelled,on_progress=publication.refresh,resume_investigation=True)
    if eligible(context.manifest,result) and (result['overview'].get('agent_version_summary') or {}).get('html'):
        result=refresh_investigation_summaries(context,result,
            lambda:check_cancelled(lambda:cancelled() or cancellation_requested(context.run)))
    return result


def _publish_platform_reports(context,result,rows,cancelled,*,resume=False):
    from dataclasses import replace
    from .frame_card_report import PlatformFindings
    from .operation_agent_summary import add_summaries
    from .single_version_summary import eligible as single_version, selected_operation_keys, refresh_investigation_summaries
    from .summary_publication import SummaryPublication
    from .trace_frame_analysis import analyze,eligible as ordinary_trace,frame_groups
    reports=dict(result['platform_reports'])
    config=context.manifest['config']
    with SummaryPublication(context,result,rows,cancelled,total=len(reports)) as publication:
        publication.state['unit']='platforms'
        for index,(key,meta) in enumerate(tuple(reports.items())):
            check_cancelled(cancelled)
            selected_context=replace(context,report_platform=key)
            scoped={**result,**meta,'findings':PlatformFindings(rows,key)}
            del scoped['platform_reports']
            def refresh(current,**progress):
                reports[key]={**meta,'overview':current['overview']}
                snapshot=dict(result,platform_reports=dict(reports))
                if not ordinary and not single:
                    return publication.operation_progress(snapshot,platform=key,platform_index=index,**progress)
                return publication.refresh(snapshot,finished=index)
            ordinary=ordinary_trace(context.manifest,scoped)
            single=single_version(context.manifest,scoped)
            scoped=add_summaries(selected_context,scoped,cancelled=cancelled,statistics_only=ordinary,
                on_progress=refresh,resume_investigation=resume and not ordinary and not single)
            investigate=(ordinary and (resume or config.get('analysis_intensity')=='high')
                or single and (resume or (config.get('analysis_intensity')!='low' and
                                          (config.get('codrax') or {}).get('executables'))))
            if investigate:
                selected=selected_operation_keys(scoped['overview'],config) if single else None
                groups=frame_groups(scoped,lambda:check_cancelled(cancelled),operation_keys=selected)
                if groups:
                    scoped=analyze(selected_context,scoped,groups,cancelled=cancelled,
                        on_progress=refresh,resume_investigation=resume or single)
                    if single and (scoped['overview'].get('agent_version_summary') or {}).get('html'):
                        scoped=refresh_investigation_summaries(selected_context,scoped,lambda:check_cancelled(cancelled))
            reports[key]={**meta,'overview':scoped['overview']}
            publication.state.pop('platform_progress',None)
        result=persist_analysis(context,ValidatedAnalysis(result=dict(result,platform_reports=reports),groups=[]),
            finding_reader=lambda:iter(rows),cancelled=cancelled)
        publication.state.update(finished=len(reports),report_available=True)
        publication.published()
        return result


def resume_frame_investigation(context,result,rows,*,cancelled):
    if result.get('platform_reports'):
        return _publish_platform_reports(context,result,rows,cancelled,resume=True)
    from .operation_agent_summary import COMPARISON_SUMMARY_STAGES, add_summaries
    from .single_version_summary import eligible as single_version, selected_operation_keys
    from .summary_framewise import ARCHITECTURE
    from .summary_publication import SummaryPublication
    from .trace_frame_analysis import frame_groups
    operations=result['overview'].get('operation_comparison') or {}
    aligned=(context.config.get('summary_architecture')==ARCHITECTURE
             and (result['overview'].get('operation_summary_completed_stages') in (COMPARISON_SUMMARY_STAGES,[1,2,3,6])
                  or result['overview'].get('operation_summary_deep_pending')
                  or any('execution_flow' in (row.get('operation_evidence') or {}) for row in operations.get('rows',()))))
    selected=(selected_operation_keys(result['overview'],context.manifest['config'])
              if single_version(context.manifest,result) else None)
    groups=[] if aligned else frame_groups(result,lambda:check_cancelled(cancelled),operation_keys=selected)
    publication=SummaryPublication(context,result,rows,cancelled,total=sum(len(group['target_ids']) for group in groups))
    if not aligned:publication.state['unit']='frames'
    with publication:
        if aligned:
            result=add_summaries(context,result,cancelled=cancelled,on_progress=publication.operation_progress,resume_investigation=True)
        else:
            result=_investigate_published_frames(context,result,groups,publication,cancelled)
        result=persist_analysis(context,ValidatedAnalysis(result=result,groups=[]),finding_reader=lambda:iter(rows),cancelled=cancelled)
        publication.published()
        return result


def publish_trace(context,result,history,*,cancelled=lambda:False,summarize_version=True):
    """Persist native review receipts and publish; never recompute a review."""
    from .frame_card_records import SCHEMA
    if result.get('frame_card_schema')==SCHEMA:
        rows=result['findings']
        try:
            if summarize_version and result.get('platform_reports'):
                return _publish_platform_reports(context,result,rows,cancelled)
            if summarize_version:
                from .operation_agent_summary import add_summaries,select
                from .single_version_summary import (
                    SCHEMA as SINGLE_VERSION_SCHEMA, eligible as single_version, selected_operation_keys)
                if single_version(context.manifest,result):
                    from perfsage.output_branding import report_path
                    from .summary_publication import SummaryPublication
                    from .trace_frame_analysis import frame_groups
                    config=context.manifest['config']
                    selected=selected_operation_keys(result['overview'],config)
                    total=len(selected)
                    with SummaryPublication(context,result,rows,cancelled,total=total) as summaries:
                        first_summary=result['overview'].get('agent_version_summary') or {}
                        has_first_summary=first_summary.get('schema')==SINGLE_VERSION_SCHEMA
                        if not has_first_summary:
                            result=add_summaries(context,result,cancelled=cancelled)
                        if (config.get('analysis_intensity')!='low'
                                and (config.get('codrax') or {}).get('executables')):
                            groups=frame_groups(result,lambda:check_cancelled(cancelled),operation_keys=selected)
                            if groups:
                                result=_investigate_published_frames(context,result,groups,summaries,cancelled,
                                    publish_first=not has_first_summary or not report_path(context.run).is_file())
                        result=persist_analysis(context,ValidatedAnalysis(result=result,groups=[]),finding_reader=lambda:iter(rows),cancelled=cancelled)
                        summaries.state.update(finished=summaries.state['total'],report_available=True)
                        summaries.published()
                        return result
                from .trace_frame_analysis import eligible as ordinary_trace,frame_groups,analyze,without_narratives
                if ordinary_trace(context.manifest,result):
                    result=without_narratives(result)
                    result=add_summaries(context,result,cancelled=cancelled,statistics_only=True)
                    if context.manifest.get('config',{}).get('analysis_intensity','medium')!='high':
                        return persist_analysis(context,ValidatedAnalysis(result=result,groups=[]),finding_reader=lambda:iter(rows),cancelled=cancelled)
                    groups=frame_groups(result,lambda:check_cancelled(cancelled))
                    from .summary_publication import SummaryPublication
                    publication=SummaryPublication(context,result,rows,cancelled,total=sum(len(g['target_ids']) for g in groups))
                    publication.state['unit']='frames'
                    with publication:
                        publication.refresh(result,finished=0)
                        result=analyze(context,result,groups,cancelled=cancelled,on_progress=publication.refresh)
                        result=persist_analysis(context,ValidatedAnalysis(result=result,groups=[]),finding_reader=lambda:iter(rows),cancelled=cancelled)
                        publication.published()
                        return result
                from .version_summary import _eligible
                if _eligible(context.manifest,result) and context.manifest.get('config',{}).get('analysis_intensity')!='low':
                    from .summary_framewise import ARCHITECTURE
                    from .summary_publication import SummaryPublication
                    framewise=context.manifest.get('config',{}).get('summary_architecture')==ARCHITECTURE and result.get('kind')!='fence-gap'
                    total=len(select(result.get('overview') or {},
                        has_baseline=(result.get('report_layout') or {}).get('has_baseline') is not False,
                        intensity=context.manifest.get('config',{}).get('analysis_intensity','medium')))
                    with SummaryPublication(context,result,rows,cancelled,total=total) as summaries:
                        if not framewise:
                            summaries.refresh(result,finished=0)
                        result=add_summaries(context,result,cancelled=cancelled,on_progress=summaries.operation_progress)
                        result=persist_analysis(context,ValidatedAnalysis(result=result,groups=[]),finding_reader=lambda:iter(rows),cancelled=cancelled)
                        summaries.published()
                        return result
                else:result=add_summaries(context,result,cancelled=cancelled)
            return persist_analysis(context,ValidatedAnalysis(result=result,groups=[]),finding_reader=lambda:iter(rows),cancelled=cancelled)
        finally:rows.close()
    reviews=result.get('history_reviews')
    if reviews is not None and not isinstance(reviews,dict):
        raise native_unit.NativeUnitRejected('native historical reviews must be an object')
    if context.config.get('history_runs') and not isinstance(reviews,dict):
        raise native_unit.NativeUnitRejected('native result omitted explicitly requested historical reviews')
    pending=(reviews or {}).get('persistence_requests',[])
    if not isinstance(pending,list):raise native_unit.NativeUnitRejected('native historical persistence requests must be an array')
    allowed={row['revision_id'] for row in history}
    committed=[]
    with context.publication_guard():
        for row in pending:
            required=('request_id','revision_id','dataset_id','context','status','payload')
            if (not isinstance(row,dict) or any(key not in row for key in required) or
                    row['revision_id'] not in allowed or row['dataset_id']!=context.manifest['run_id'] or
                    not isinstance(row['context'],dict) or not isinstance(row['payload'],dict)):
                raise native_unit.NativeUnitRejected('native historical receipt is outside the explicit selection')
            # Catalog owns immutable revisions, transaction/idempotency and
            # stale-parent checks. It cannot query a Trace or promote evidence.
            receipt=context.catalog.review_problem(*(row[key] for key in required))
            committed.append(dict(request_id=row['request_id'],revision_id=row['revision_id'],**receipt))
        if reviews is not None:
            result=dict(result,history_reviews=dict(reviews,persistence_receipts=committed))
    from .native_preview_projection import PreviewRows
    rows=result.get('findings')
    if isinstance(rows,PreviewRows):
        try:
            return persist_analysis(context,ValidatedAnalysis(result=result,groups=result['groups']),
                finding_reader=lambda:iter(rows),cancelled=cancelled)
        finally:rows.close()
    return persist_analysis(context,ValidatedAnalysis(result=result,groups=result['groups']),cancelled=cancelled)


def publish_mode_result(run, result, kind, guard, cancelled, *, result_names):
    """Preserve each established artifact order under the owning publication gate."""
    from .io_writers import disk_writer
    with disk_writer(run,run,cancelled),prepared_publication(run) as (staging,publish):
        for index,name in enumerate(result_names):
            check_cancelled(cancelled)
            if index:
                # Startup registers two names for one immutable result. Each
                # publication replaces both directory entries under the gate.
                try:
                    os.link(staging/result_names[0],staging/name)
                except OSError:
                    # Network shares may not support hard links.
                    from shutil import copyfile
                    copyfile(staging/result_names[0],staging/name)
            else:
                atomic_json(staging/name,result,ensure_ascii=False,allow_nan=False)
        with PhaseProgress('report_generation',heartbeat_seconds=None,stage_index=3,stage_total=3,run_id=run.name):
            render_mode_report(staging,result,kind)
        publish.prepare()
        with guard():
            check_cancelled(cancelled)
            publish()
    return result
