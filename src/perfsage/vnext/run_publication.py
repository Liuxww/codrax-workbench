"""Commit native results, history receipts, reconciliation and report in one ordered publication."""
from pathlib import Path
from time import perf_counter
from .catalog import Catalog
from .run_pipeline import AnalysisContext, ValidatedAnalysis
from typing import Any, Dict
from .reconciliation import build_reconciliation
from perfsage import native_unit
from .run_store import write_json, append_event
from .report_publication import render_mode_report
from .execution_control import check_cancelled
from perfsage.report_recovery import atomic_json

def _export_reconciliation(run, result):
    """Commit the D4 review package for the current analysis generation."""
    run=Path(run);started=perf_counter()
    summary=build_reconciliation(run)
    for node in result.get('task_graph',{}).get('nodes',[]):
        if node.get('kind')=='export_reconciliation':
            node['status']='succeeded';node['artifact']=summary['output']
    from .result_writer import update_fields
    update_fields(run/'analysis.json',{'task_graph':result.get('task_graph',{})})
    elapsed=round((perf_counter()-started)*1000,3)
    Catalog(run.parent/'catalog.sqlite').stage(
        result['run_id'],'reconcile','succeeded',summary['output'],elapsed_ms=elapsed)
    append_event(run,run_id=result['run_id'],stage='reconcile',status='succeeded',
                 elapsed_ms=elapsed,artifact=summary['output'])
    return summary

def persist_analysis(context: AnalysisContext, validated: ValidatedAnalysis, *, finding_reader=None) -> Dict[str, Any]:
    """Persist terminal artifacts, reconciliation and report in the established order."""
    catalog = context.catalog
    groups = validated.groups
    manifest = context.manifest
    result = validated.result
    run = context.run
    with context.publication_guard():
        catalog.save_groups(manifest['run_id'],groups)
        if finding_reader is None:write_json(run/'analysis.json',result)
        else:
            from .result_store import write_result
            write_result(run/'analysis.json',dict(result,findings=finding_reader()))
        catalog.stage(manifest['run_id'],'analyze',result['status'],str(run/'analysis.json'),elapsed_ms=result['elapsed_ms'])
        append_event(run,run_id=manifest['run_id'],stage='analyze',status=result['status'],elapsed_ms=result['elapsed_ms'],groups=len(groups))
        _export_reconciliation(run,result)
        render_run(run)
    if finding_reader is not None:
        # Control-plane completion returns published references, not another
        # full population decoded from checkpoints that are about to be cleaned.
        from .result_store import ResultFindings
        result=dict(result,findings=ResultFindings(run/'analysis.json'))
    return result

def render_run(run_dir):
    run=Path(run_dir).resolve();started=perf_counter()
    from .result_store import ResultReader
    reader=ResultReader(run/'analysis.json')
    result=reader.read(('run_id','task_graph','coverage','status'))
    changed=False
    for node in result.get('task_graph',{}).get('nodes',[]):
        if node.get('kind')=='render' and node.get('status')!='succeeded':
            node['status']='succeeded';changed=True
    from .result_writer import update_fields
    if changed:update_fields(run/'analysis.json',{'task_graph':result.get('task_graph',{})})
    from .report_publication import render_trace_report
    path=render_trace_report(run,result)
    Catalog(run.parent/'catalog.sqlite').stage(result['run_id'],'render','succeeded',str(path),elapsed_ms=round((perf_counter()-started)*1000,3))
    Catalog(run.parent/'catalog.sqlite').stage(result['run_id'],'complete',result['status'],str(path))
    append_event(run,run_id=result['run_id'],stage='render',status='succeeded',artifact=str(path))
    return path

def publish_trace(context,result,history):
    """Persist native review receipts and publish; never recompute a review."""
    from .run_pipeline import ValidatedAnalysis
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
        return persist_analysis(context,ValidatedAnalysis(result=result,groups=result['groups']))


def publish_mode_result(run, result, kind, guard, cancelled, *, result_names):
    """Preserve each established artifact order under the owning publication gate."""
    with guard():
        check_cancelled(cancelled)
        for name in result_names:
            atomic_json(run/name,result,ensure_ascii=False,allow_nan=False)
        render_mode_report(run,result,kind)
    return result
