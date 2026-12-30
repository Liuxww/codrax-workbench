"""Commit native results, history receipts and report in one ordered publication."""
from pathlib import Path
from .phase_progress import PhaseProgress
from time import perf_counter
from .catalog import Catalog
from .run_pipeline import AnalysisContext, ValidatedAnalysis
from typing import Any, Dict
from perfsage import native_unit
from perfsage.memory_observation import MemoryObservation
from .run_store import write_json, append_event
from .report_publication import render_mode_report
from .execution_control import check_cancelled
from .application_summary import add_application_summaries
from perfsage.report_recovery import atomic_json
from contextlib import contextmanager,nullcontext
from tempfile import TemporaryDirectory
import os
import logging

LOG=logging.getLogger(__name__)


class PublishedCardRows:
    """One summary's finalized checkpoint sequence, never a previous attempt's output."""
    def __init__(self,rows):
        self.rows=rows
        self.snapshot=None

    def __call__(self):
        return iter(self.rows)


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
                elif source.name.startswith('frame-data-') and target.exists() and source.samefile(target):
                    continue  # Staged link to the previous immutable generation.
                else:plan.append((source,target))
            # A reader must never see a manifest before its frame set.
            plan.sort(key=lambda pair:not pair[0].name.startswith('frame-data-'))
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
    if terminal:
        from .summary_publication import SUMMARY_INPUT,save_summary_input
        if ((context.run/SUMMARY_INPUT).is_file() and
                (context.resumed_summary or {}).get('stage')!='ready'):
            save_summary_input(context,result,cancelled,stage='ready')
        from .goal_review import delivery
        # A retry must replace the previous goal outcome even when all gaps closed.
        if outcome:=delivery(result):
            result=dict(result,goal_outcome=outcome)
        elif 'goal_outcome' in result:
            result={k:v for k,v in result.items() if k!='goal_outcome'}
    run = context.run
    from .io_writers import disk_writer
    from .report_publication import render_trace_report,frame_render_identity,report_file_identity
    observe=MemoryObservation('terminal_publication' if terminal else 'preview_publication',
                              run.name,full=False,timing=True)
    observe.mark('start')
    # Mark the existing render node before the one result write, rather than
    # copying the entire result again to change only this metadata.
    if isinstance(result.get('task_graph'),dict):
        graph=dict(result['task_graph']);graph['nodes']=[dict(node,status='succeeded')
            if node.get('kind')=='render' else node for node in graph.get('nodes',[])]
        result=dict(result,task_graph=graph)
    from .run_control import cancellation_requested
    from .frame_card_records import SCHEMA
    stopped=lambda:cancelled() or cancellation_requested(run)
    # Keep baseline-only observations in the result, never in target issue history.
    # Preview publications must not create revisions. Catalog adds database IDs
    # to its input, so give it separate rows from the immutable report projection.
    frame_groups=[]
    if terminal and result.get('frame_card_schema')==SCHEMA and result.get('frame_problem_index'):
        index=result['frame_problem_index']
        frame_groups=[dict(group) for level in ('groups','issues')
                      for group in index.get(level,()) if group['members']]
        if frame_groups and context.config.get('history_runs'):
            catalog.annotate_history(manifest['run_id'],frame_groups,context.config['history_runs'])
    with disk_writer(run,run,stopped),prepared_publication(run) as (staging,publish):
        check_cancelled(stopped)
        observe.mark('acquire_and_stage')
        writing=perf_counter()
        read_s=scan_s=0.
        count=0
        frame_scan=None
        reused=False
        previous=None
        payload_bytes=0
        finalized=(isinstance(finding_reader,PublishedCardRows) and finding_reader.rows is result.get('findings')
                   and result.get('frame_card_schema')==SCHEMA)
        reuse_html=False
        render_key=frame_render_identity(result) if finalized and (not terminal or finding_reader.snapshot) else None
        if finding_reader is None:write_json(staging/'analysis.json',result)
        else:
            from .result_store import PreviewRows,write_result
            if result.get('frame_card_schema')==SCHEMA:
                from .frame_card_report import CardRecords,FrameReportScan
                frame_scan=FrameReportScan(result,index_rows=finalized and not terminal)
                if finalized and finding_reader.snapshot:
                    previous,scan,count,last_key,last_html=finding_reader.snapshot
                    before=perf_counter()
                    # Only the final export may retain an already-published HTML.
                    # Intermediate revisions still refresh the dynamic review index.
                    if terminal and render_key==last_key and last_html and report_file_identity(last_html[0])==last_html:
                        report=last_html[0]
                        reuse_html=True
                    else:
                        frame_scan.refresh(scan,previous,lambda:check_cancelled(stopped))
                    scan_s=perf_counter()-before
                    reused=True
            def checked_findings():
                nonlocal read_s,scan_s,count
                before=perf_counter()
                if terminal and finalized and isinstance(finding_reader.rows,CardRecords):
                    rows=finding_reader.rows.publication_rows(frame_scan.packed)
                else:
                    rows=finding_reader()
                for position,row in enumerate(rows):
                    fetched=perf_counter()
                    read_s+=fetched-before
                    check_cancelled(stopped)
                    if frame_scan is not None:frame_scan.add(position,row)
                    scan_s+=perf_counter()-fetched
                    count+=1
                    yield row
                    before=perf_counter()
            if finalized and not reused and isinstance(finding_reader.rows,PreviewRows):
                # The report index is process-local. Rebuild it once, without
                # re-encoding or spooling the saved evidence population.
                previous=finding_reader.rows.preview
                for _ in checked_findings():pass
                reused=True
            if finalized and not terminal:
                from .result_writer import write_frame_preview
                ref=write_frame_preview(staging/'analysis.json',dict(result,findings=checked_findings()),
                                        previous=previous,check=lambda:check_cancelled(stopped))
                if not reused:payload_bytes=ref['bytes']
            elif reused:
                from .result_writer import replace_frame_metadata
                replace_frame_metadata(previous,staging/'analysis.json',result,lambda:check_cancelled(stopped))
            else:
                write_result(staging/'analysis.json',dict(result,findings=checked_findings()))
            if previous is not None:previous.release_frame_index()
        check_cancelled(stopped)
        elapsed=perf_counter()-writing
        saved=(staging/'analysis.json').stat()
        LOG.warning('stage=analysis_persistence run_id=%s terminal=%s findings=%d bytes=%d device=%s '
                    'read_s=%.6f scan_check_s=%.6f encode_write_s=%.6f total_s=%.6f reused_frame_bytes=%s '
                    'metadata_or_export_bytes=%d new_frame_payload_bytes=%d',
                    run.name,terminal,count,saved.st_size+payload_bytes,saved.st_dev,
                    read_s,scan_s,elapsed-read_s-scan_s,elapsed,reused,saved.st_size,payload_bytes)
        observe.mark('persist_json')
        started=perf_counter()
        with PhaseProgress('report_generation',heartbeat_seconds=None,run_id=run.name):
            if reuse_html:
                from ..trace_validity import save_notice
                save_notice(staging,result.get('coverage',{}).get('invalid_traces',0))
            else:
                report=render_trace_report(run,result,output=staging,frame_scan=frame_scan)
        LOG.warning('stage=analysis_render run_id=%s terminal=%s elapsed_s=%.6f reused_html=%s',
                    run.name,terminal,perf_counter()-started,reuse_html)
        observe.mark('render_html')
        publish.prepare()
        observe.mark('prepare_files')
        waiting=perf_counter()
        with context.publication_guard():
            acquired=perf_counter()
            check_cancelled(stopped)
            if not result.get('frame_card_schema'):catalog.save_groups(manifest['run_id'],groups)
            elif frame_groups:catalog.save_groups(manifest['run_id'],frame_groups)
            if finalized:
                # A catalogue error after rename must not leave a stale generation for the next refresh.
                finding_reader.snapshot=None
            renaming=perf_counter()
            publish()
            renamed=perf_counter()
            catalog.stage(manifest['run_id'],'analyze',result['status'],str(run/'analysis.json'),elapsed_ms=result['elapsed_ms'])
            catalog.stage(manifest['run_id'],'render','succeeded',str(run/report.name),elapsed_ms=round((perf_counter()-started)*1000,3))
            if terminal:
                catalog.stage(manifest['run_id'],'complete',result['status'],str(run/report.name))
            catalogued=perf_counter()
            if terminal:
                if previous is not None:
                    payload=previous.frame_payload
                    if payload is not None:
                        try:payload.unlink(missing_ok=True)
                        except PermissionError:
                            LOG.warning('stage=frame_payload_cleanup run_id=%s file=%s in_use=true',run.name,payload.name)
                for pattern in ('trace-frame-analysis/*/planned-*/planning-progress.json',
                                'platforms/*/trace-frame-analysis/*/planned-*/planning-progress.json'):
                    for checkpoint in run.glob(pattern):checkpoint.unlink(missing_ok=True)
            cleaned=perf_counter()
        released=perf_counter()
        observe.mark('publish')
        LOG.warning('stage=publication_commit run_id=%s terminal=%s wait_s=%.6f groups_s=%.6f '
                    'rename_s=%.6f catalog_s=%.6f cleanup_s=%.6f release_s=%.6f',
                    run.name,terminal,acquired-waiting,renaming-acquired,renamed-renaming,
                    catalogued-renamed,cleaned-catalogued,released-cleaned)
        append_event(run,run_id=manifest['run_id'],stage='analyze',status=result['status'],elapsed_ms=result['elapsed_ms'],groups=len(groups))
        append_event(run,run_id=manifest['run_id'],stage='render',status='succeeded',artifact=str(run/report.name))
        observe.mark('append_events')
    observe.mark('release_staging_and_writer')
    if finding_reader is not None:
        # Control-plane completion returns published references, not another
        # full population decoded from checkpoints that are about to be cleaned.
        from .result_store import ResultFindings
        result=dict(result,findings=ResultFindings(run/'analysis.json'))
        if finalized and not terminal:
            reader=result['findings'].reader
            if reader.frame_payload is None:raise ValueError('published preview missing frame payload')
            finding_reader.snapshot=(reader,frame_scan.publication_index(),count,render_key,
                                     report_file_identity(run/report.name))
    observe.mark('return_result')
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

def _analyze_frames(context,result,groups,*,cancelled,on_progress,resume_investigation,budget):
    from .run_control import cancellation_requested
    from .single_version_summary import eligible, refresh_investigation_summaries
    from .trace_frame_analysis import analyze

    def investigate(completed=None,inputs=None):
        return analyze(context,result,groups,cancelled=cancelled,on_progress=on_progress,
            resume_investigation=resume_investigation,budget=budget,on_group_complete=completed,source_inputs=inputs)

    if eligible(context.manifest,result) and (result['overview'].get('agent_version_summary') or {}).get('html'):
        return refresh_investigation_summaries(context,result,
            lambda:check_cancelled(lambda:cancelled() or cancellation_requested(context.run)),investigate=investigate)
    return investigate()


def _investigate_published_frames(context,result,groups,publication,cancelled,*,publish_first=False,resume=False):
    from .single_version_summary import eligible

    publication.state.update(unit='frames',total=sum(len(group['target_ids']) for group in groups))
    if publish_first:
        publication.refresh(result,finished=0)
    budget=publication.single_frame_budget(resume=resume) if eligible(context.manifest,result) else None
    return _analyze_frames(context,result,groups,cancelled=cancelled,on_progress=publication.refresh,
                           resume_investigation=True,budget=budget)


def _publish_platform_reports(context,result,rows,cancelled,*,resume=False):
    from .frame_card_report import PlatformFindings
    from .operation_agent_summary import add_summaries
    from .single_version_summary import eligible as single_version, selected_operation_keys, finalize_version
    from .summary_publication import SummaryPublication,empty_jank_scope,run_platform_summaries
    from .trace_frame_analysis import eligible as ordinary_trace,frame_groups
    reports=dict(result['platform_reports'])
    config=context.manifest['config']
    scheduled=[key for key,meta in reports.items()
               if key!='unassigned' and not empty_jank_scope(result['report_layout'],meta['overview'])]
    publication=SummaryPublication(context,result,rows,cancelled,total=len(scheduled))
    if not scheduled:
        return persist_analysis(context,ValidatedAnalysis(result=result,groups=[]),
            finding_reader=publication.finding_reader,cancelled=cancelled)
    publication.state['unit']='platforms'
    finished=len(publication.completed)
    with publication:
        def summarize(selected_context,cancelled):
            nonlocal finished
            check_cancelled(cancelled)
            key=selected_context.report_platform
            meta=result['platform_reports'][key]
            scoped={**result,**meta,'findings':PlatformFindings(rows,key)}
            del scoped['platform_reports']
            def refresh(current,**progress):
                with publication.lock:
                    check_cancelled(cancelled)
                    reports[key]={**meta,'overview':current['overview']}
                    snapshot=dict(result,platform_reports=dict(reports))
                    if not ordinary and not single:
                        return publication.operation_progress(snapshot,platform=key,platform_index=finished,**progress)
                    return publication.refresh(snapshot,finished=finished,frame_platform=key)
            ordinary=ordinary_trace(context.manifest,scoped)
            single=single_version(context.manifest,scoped)
            scoped=add_summaries(selected_context,scoped,cancelled=cancelled,statistics_only=ordinary,
                on_progress=refresh,resume_investigation=resume and not ordinary and not single)
            investigate=(ordinary and (resume or config.get('analysis_intensity')=='high')
                or single and (resume or (config.get('analysis_intensity')!='low' and
                                          (config.get('codrax') or {}).get('executables'))))
            groups=[]
            if investigate:
                selected=selected_operation_keys(scoped['overview'],config) if single else None
                groups=frame_groups(scoped,lambda:check_cancelled(cancelled),operation_keys=selected)
                if groups:
                    budget=publication.single_frame_budget(resume=resume,platform=key) if single else None
                    scoped=_analyze_frames(selected_context,scoped,groups,cancelled=cancelled,budget=budget,
                        on_progress=refresh,resume_investigation=resume or single)
            if single and investigate and not groups:
                scoped=finalize_version(selected_context,scoped,lambda:check_cancelled(cancelled))
            scoped=add_application_summaries(selected_context,scoped,cancelled)
            with publication.lock:
                check_cancelled(cancelled)
                reports[key]={**meta,'overview':scoped['overview']}
                finished+=1
                publication.platform_finished(key,finished)
                if finished<len(scheduled):
                    from .summary_publication import save_summary_input
                    save_summary_input(context,dict(result,platform_reports=reports),cancelled,
                                       stage='progress',completed=publication.completed)
        run_platform_summaries(context,[key for key in scheduled if key not in publication.completed],summarize,cancelled)
        result=persist_analysis(context,ValidatedAnalysis(result=dict(result,platform_reports=reports),groups=[]),
            finding_reader=publication.finding_reader,cancelled=cancelled)
        publication.state.update(finished=len(scheduled),report_available=True)
        publication.published()
        return result


def resume_frame_investigation(context,result,rows,*,cancelled):
    from .summary_publication import SummaryPublication,empty_jank_scope
    if result.get('platform_reports'):
        return _publish_platform_reports(context,result,rows,cancelled,resume=True)
    if empty_jank_scope(result.get('report_layout') or {},result['overview']):
        return publish_trace(context,result,[],cancelled=cancelled,summarize_version=False)
    from .operation_agent_summary import COMPARISON_SUMMARY_STAGES, add_summaries
    from .single_version_summary import eligible as single_version, selected_operation_keys
    from .summary_framewise import ARCHITECTURE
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
            result=_investigate_published_frames(context,result,groups,publication,cancelled,resume=True)
        result=add_application_summaries(context,result,cancelled)
        result=persist_analysis(context,ValidatedAnalysis(result=result,groups=[]),finding_reader=publication.finding_reader,cancelled=cancelled)
        publication.published()
        return result


def publish_trace(context,result,history,*,cancelled=lambda:False,summarize_version=True):
    """Persist native review receipts and publish; never recompute a review."""
    if 'effective_operation_scopes' in result:
        from dataclasses import replace
        context=replace(context,manifest=dict(context.manifest,local_scopes=result['effective_operation_scopes']))
    from .frame_card_records import SCHEMA
    if result.get('frame_card_schema')==SCHEMA:
        from .frame_card_report import CardRecords
        from .summary_publication import SummaryPublication,empty_jank_scope
        rows=result['findings']
        direct_reader=PublishedCardRows(rows) if isinstance(rows,CardRecords) else lambda:iter(rows)
        try:
            if summarize_version and result.get('platform_reports'):
                return _publish_platform_reports(context,result,rows,cancelled)
            if summarize_version and not empty_jank_scope(result.get('report_layout') or {},result.get('overview') or {}):
                from .operation_agent_summary import add_summaries,select
                from .single_version_summary import (
                    SCHEMA as SINGLE_VERSION_SCHEMA, eligible as single_version, selected_operation_keys, finalize_version)
                if single_version(context.manifest,result):
                    from perfsage.output_branding import report_path
                    from .trace_frame_analysis import frame_groups
                    config=context.manifest['config']
                    selected=selected_operation_keys(result['overview'],config)
                    total=len(selected)
                    with SummaryPublication(context,result,rows,cancelled,total=total) as summaries:
                        first_summary=result['overview'].get('agent_version_summary') or {}
                        has_first_summary=first_summary.get('schema')==SINGLE_VERSION_SCHEMA
                        if not has_first_summary:
                            result=add_summaries(context,result,cancelled=cancelled)
                            selected=selected_operation_keys(result['overview'],config)
                            summaries.state['total']=len(selected)
                        if (config.get('analysis_intensity')!='low'
                                and (config.get('codrax') or {}).get('executables')):
                            groups=frame_groups(result,lambda:check_cancelled(cancelled),operation_keys=selected)
                            if groups:
                                result=_investigate_published_frames(context,result,groups,summaries,cancelled,
                                    publish_first=not has_first_summary or not report_path(context.run).is_file())
                            else:
                                result=finalize_version(context,result,lambda:check_cancelled(cancelled))
                        result=add_application_summaries(context,result,cancelled)
                        result=persist_analysis(context,ValidatedAnalysis(result=result,groups=[]),finding_reader=summaries.finding_reader,cancelled=cancelled)
                        summaries.state.update(finished=summaries.state['total'],report_available=True)
                        summaries.published()
                        return result
                from .trace_frame_analysis import eligible as ordinary_trace,frame_groups,analyze,without_narratives
                if ordinary_trace(context.manifest,result):
                    result=without_narratives(result)
                    result=add_summaries(context,result,cancelled=cancelled,statistics_only=True)
                    if context.manifest.get('config',{}).get('analysis_intensity','medium')!='high':
                        result=add_application_summaries(context,result,cancelled)
                        return persist_analysis(context,ValidatedAnalysis(result=result,groups=[]),finding_reader=direct_reader,cancelled=cancelled)
                    groups=frame_groups(result,lambda:check_cancelled(cancelled))
                    publication=SummaryPublication(context,result,rows,cancelled,total=sum(len(g['target_ids']) for g in groups))
                    publication.state['unit']='frames'
                    with publication:
                        publication.refresh(result,finished=0)
                        result=analyze(context,result,groups,cancelled=cancelled,on_progress=publication.refresh)
                        result=add_application_summaries(context,result,cancelled)
                        result=persist_analysis(context,ValidatedAnalysis(result=result,groups=[]),finding_reader=publication.finding_reader,cancelled=cancelled)
                        publication.published()
                        return result
                from .version_summary import _eligible
                if _eligible(context.manifest,result) and context.manifest.get('config',{}).get('analysis_intensity')!='low':
                    from .summary_framewise import ARCHITECTURE
                    framewise=context.manifest.get('config',{}).get('summary_architecture')==ARCHITECTURE and result.get('kind')!='fence-gap'
                    total=len(select(result.get('overview') or {},
                        has_baseline=(result.get('report_layout') or {}).get('has_baseline') is not False,
                        intensity=context.manifest.get('config',{}).get('analysis_intensity','medium')))
                    with SummaryPublication(context,result,rows,cancelled,total=total) as summaries:
                        if not framewise:
                            summaries.refresh(result,finished=0)
                        result=add_summaries(context,result,cancelled=cancelled,on_progress=summaries.operation_progress)
                        result=add_application_summaries(context,result,cancelled)
                        result=persist_analysis(context,ValidatedAnalysis(result=result,groups=[]),finding_reader=summaries.finding_reader,cancelled=cancelled)
                        summaries.published()
                        return result
                else:result=add_summaries(context,result,cancelled=cancelled)
                result=add_application_summaries(context,result,cancelled)
            return persist_analysis(context,ValidatedAnalysis(result=result,groups=[]),finding_reader=direct_reader,cancelled=cancelled)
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
