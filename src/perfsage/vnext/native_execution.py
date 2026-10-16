"""Native-unit orchestration: acquisition, ordered checkpoints and publication.

This module does not parse Trace events, find frames, query facts, match
operations, decide causes, validate mechanisms or calculate population impacts.
"""
from contextlib import nullcontext
from pathlib import Path
from threading import Event, Lock
from time import perf_counter
from uuid import uuid4
import hashlib
import json
import logging

from perfsage import native_unit
from perfsage.report_recovery import atomic_json
from .contracts import stable_id
from .task_publication import PublicationGate

LOG=logging.getLogger('perfsage.vnext')


def _check(cancelled):
    if cancelled(): raise native_unit.NativeUnitCancelled('native execution cancelled')


def _encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf-8')


def _document(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def _execution_status(analysis):
    return analysis.get('execution_status',analysis.get('status'))


def _sources_identity(sources):
    keys = ('source_id', 'sha256', 'side', 'file_identity', 'plan_identity',
            'test_case_name', 'test_case_execution_id')
    return [{key: row[key] for key in keys if row.get(key) is not None} for row in sources]


def _request(manifest, unit_id, fingerprint, implementation, *, kind='trace', rows=(), continuation=None):
    preparation={}
    if any(row.get('format')=='openharmony_sys' for row in manifest['sources']):
        from perfsage.trace_streamer import identity
        preparation['trace_streamer_identity']=identity(manifest['config'].get('trace_streamer'))
    return dict(schema='native-analysis-unit-request/1', unit_identity=unit_id,
                analysis_fingerprint=fingerprint, attempt=uuid4().hex, kind=kind,
                manifest=manifest, rows=list(rows), budget_receipt={},
                continuation=continuation or {}, implementation=implementation, input_assets=[],
                preparation_identity=preparation)


def _request_identity(request):
    # Attempts and task-owned staging locations do not redefine an observation.
    values={key: value for key, value in request.items()
            if key not in ('attempt', 'input_assets', 'continuation', 'budget_receipt', 'execution_slots')}
    return hashlib.sha256(_encode(values)).hexdigest()


def _save_outcome(root, request, outcome, guard, cancelled):
    expected=(request['unit_identity'], request['analysis_fingerprint'], request['attempt'])
    if outcome.get('schema') != 'native-analysis-unit-result/1' or tuple(
            outcome.get(key) for key in ('unit_identity', 'analysis_fingerprint', 'attempt')) != expected:
        raise native_unit.NativeUnitRejected('native unit returned a different request/attempt identity')
    receipt=outcome.get('receipt')
    if not isinstance(receipt, dict) or receipt.get('schema') != 'native-analysis-unit-receipt/1':
        raise native_unit.NativeUnitRejected('native unit omitted its durable receipt')
    if (receipt.get('unit_identity') != request['unit_identity'] or
            receipt.get('analysis_unit_identity',receipt.get('unit_identity')) !=
                request.get('analysis_unit_identity',request['unit_identity']) or
            receipt.get('analysis_fingerprint') != request['analysis_fingerprint'] or
            receipt.get('source_identities') != _sources_identity(request['manifest']['sources']) or
            receipt.get('kind') != request['kind'] or
            receipt.get('run_id') != request['manifest']['run_id'] or
            receipt.get('configuration') != request['manifest']['config']):
        raise native_unit.NativeUnitRejected('native receipt does not cover the frozen source identities')
    analysis=outcome.get('analysis')
    if not isinstance(analysis, dict) or not isinstance(_execution_status(analysis), str):
        raise native_unit.NativeUnitRejected('native unit omitted its business result/status')
    raw=_encode(outcome)
    destination=root/(request['unit_identity']+'.json')
    sources=analysis.get('sources')
    reusable=(all(row.get('status')=='observed' or row.get('analysis_skipped') for row in sources)
              if isinstance(sources, list) and sources else
              str(_execution_status(analysis)).lower() in ('succeeded', 'completed', 'pass'))
    reusable=reusable and str(_execution_status(analysis)).lower() not in ('partial','failed','cancelled')
    reference=dict(schema='native-analysis-unit-reference/1', path=str(destination),
                   sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw),
                   run_id=request['manifest']['run_id'],
                   unit_identity=request['unit_identity'], analysis_fingerprint=request['analysis_fingerprint'],
                   analysis_unit_identity=request.get('analysis_unit_identity',request['unit_identity']),
                   request_identity=_request_identity(request), implementation=request['implementation'],
                   source_identities=_sources_identity(request['manifest']['sources']), reusable=reusable)
    continuation=outcome.get('continuation')
    if not isinstance(continuation,dict) or not isinstance(continuation.get('investigation',{}),dict):
        raise native_unit.NativeUnitRejected('native unit omitted its continuation object')
    eligible=continuation.get('investigation',{}).get('eligible_observation_ids')
    if request['kind']=='trace' or eligible is not None:
        if (not isinstance(eligible,list) or any(not isinstance(value,str) or not value for value in eligible)
                or len(set(eligible))!=len(eligible)):
            raise native_unit.NativeUnitRejected('native unit omitted the continuation eligibility inventory')
        reference['continuation_observation_ids']=eligible
    with guard():
        _check(cancelled)
        root.mkdir(parents=True, exist_ok=True)
        from perfsage.report_recovery import atomic_text
        atomic_text(destination, raw.decode('utf-8'))
        atomic_json(destination.with_suffix('.reference.json'), reference, ensure_ascii=False)
    return reference


def _saved(root, request, *, resume):
    path=root/(request['unit_identity']+'.reference.json')
    if not resume or not path.is_file(): return None
    reference=_document(path)
    destination=root/(request['unit_identity']+'.json')
    if (reference.get('schema') != 'native-analysis-unit-reference/1' or
            reference.get('path') != str(destination) or
            reference.get('request_identity') != _request_identity(request) or
            reference.get('implementation') != request['implementation'] or
            reference.get('source_identities') != _sources_identity(request['manifest']['sources'])):
        return None
    if not destination.is_file() or destination.stat().st_size != reference.get('bytes'): return None
    # Integrity is verified while native reduction reads the immutable bytes.
    return reference


def _load_outcome(reference):
    data=Path(reference['path']).read_bytes()
    if type(reference.get('bytes')) is not int or len(data)!=reference['bytes'] or hashlib.sha256(data).hexdigest()!=reference['sha256']:
        raise native_unit.NativeUnitRejected('native checkpoint integrity check failed')
    try:value=json.loads(data.decode('utf-8'))
    except (UnicodeError,ValueError) as exc:
        raise native_unit.NativeUnitRejected('native checkpoint contains invalid UTF-8/JSON') from exc
    if not isinstance(value,dict):raise native_unit.NativeUnitRejected('native checkpoint is not an outcome object')
    receipt=value.get('receipt') or {}
    if not isinstance(receipt,dict):
        raise native_unit.NativeUnitRejected('native checkpoint receipt is not an object')
    if (value.get('schema')!='native-analysis-unit-result/1' or
            any(value.get(key)!=reference.get(key) for key in ('unit_identity','analysis_fingerprint')) or
            receipt.get('source_identities')!=reference.get('source_identities') or
            receipt.get('run_id')!=reference.get('run_id') or
            receipt.get('analysis_unit_identity',receipt.get('unit_identity'))!=
                reference.get('analysis_unit_identity',reference.get('unit_identity')) or
            not isinstance(value.get('analysis'),dict) or not isinstance(value.get('continuation'),dict)):
        raise native_unit.NativeUnitRejected('native checkpoint differs from its frozen reference')
    return value


def _resume_state(reference):
    value=_load_outcome(reference)
    return dict(previous=value.get('continuation') or {}, completed_analysis=value.get('analysis') or {})


def _prepare_assets(run, unit_id, sources, config, cancelled, lifecycle=None):
    from .case_working_set import stage_sources
    from .engine import _source_snapshot_error
    acquired=[]
    for source in sources:
        _check(cancelled)
        if source.get('acquisition_ref') and lifecycle is None:
            raise ValueError('source acquisition owner is required to restore this native unit')
        row=(lifecycle.acquire([source], lambda: _check(cancelled))[0]
             if source.get('acquisition_ref') else dict(source))
        acquired.append(row)
    staged=stage_sources(run, unit_id, acquired, _source_snapshot_error, lambda: _check(cancelled))
    assets=[]
    for row in staged:
        asset={key: row[key] for key in ('source_id', 'path', 'format', 'sha256', 'status', 'error',
                                       'error_code', 'retryable', 'acquisition_attempts',
                                       'file_identity', 'local_copy_identity') if key in row}
        asset['cache_directory']=str(run/'native-facts'/row['source_id'])
        if row.get('status') in ('observed','discovered') and row.get('format') in (
                'zip_text_ftrace','zip_html_systrace','html_systrace','gzip_text_ftrace'):
            from perfsage.trace_adapters import extract_zip_trace,extract_systrace_html
            try:
                limit=int(config['budgets']['max_trace_bytes'])
                names=(config.get('present_fence',{}).get('adapter') or {}).get('event_names',[])
                if row['format'].startswith('zip_'):
                    payload,container_format,member=extract_zip_trace(row['path'],limit,names)
                elif row['format']=='html_systrace':
                    with Path(row['path']).open('rb') as stream: data=stream.read(limit+1)
                    payload=extract_systrace_html(data,limit,names)
                    container_format,member='html_systrace',None
                else:
                    import gzip
                    with gzip.open(row['path'],'rb') as stream:payload=stream.read(limit+1)
                    if len(payload)>limit:raise ValueError('extracted trace payload budget exceeded')
                    container_format,member='gzip_text_ftrace',None
                _check(cancelled)
                directory=run/'extracted-traces'/row['source_id'];directory.mkdir(parents=True,exist_ok=True)
                target=directory/'payload.ftrace'
                temporary=directory/(uuid4().hex+'.tmp')
                try:
                    temporary.write_bytes(payload)
                    _check(cancelled)
                    temporary.replace(target)
                finally:temporary.unlink(missing_ok=True)
                asset.update(path=str(target),format='text_ftrace',archive_member=member,
                    adapter_caveats=['evidence_line_numbers_reference_extracted_trace_payload'],
                    conversion=dict(adapter='trace-container/1',source_format=container_format,
                        archive_member=member,payload_sha256=hashlib.sha256(payload).hexdigest()))
            except native_unit.NativeUnitCancelled:raise
            except (OSError,ValueError,RuntimeError) as exc:
                _check(cancelled)
                asset.update(status='failed',error=str(exc),error_code=getattr(exc,'code','trace_container_failed'))
        if row.get('status') in ('observed', 'discovered') and row.get('format')=='external_binary':
            from .trace_converter import convert
            try:
                converted=convert(row['path'], row['sha256'], config.get('trace_conversion'),
                                  run/'converted-traces', int(config['budgets']['max_trace_bytes']))
                converted=dict(converted,adapter='trace-converter/1')
                asset.update(path=converted['path'], format=converted['output_format'], conversion=converted)
            except native_unit.NativeUnitCancelled:raise
            except (OSError,ValueError,RuntimeError) as exc:
                _check(cancelled)
                asset.update(status='failed',error=str(exc),error_code='trace_conversion_failed')
        if row.get('status') in ('observed','discovered') and row.get('format')=='openharmony_sys':
            from perfsage.trace_streamer import executable,prepare,identity,TraceStreamerError
            official=config.get('trace_streamer')
            if executable(official) is not None:
                try:
                    database=prepare(row['path'],row['sha256'],run/'official-traces',official,
                                     int(config['budgets']['max_trace_bytes']))
                    asset.update(path=str(database),format='openharmony_sys_export',
                                 trace_streamer_identity=identity(official),
                                 source_supplement={key:row[key] for key in
                                     ('source_id','path','format','sha256','file_identity','local_copy_identity') if key in row})
                except TraceStreamerError as exc:
                    # Preserve the existing explicit official-export failure
                    # fallback policy. No Python facts or discovery are used.
                    asset['official_export_failure']=str(exc)
                    asset['official_export_diagnostic']=getattr(exc,'diagnostic',{})
        assets.append(asset)
    return assets, acquired


def _release_working(run, working, lifecycle):
    if working.get('released'): return
    # Never delete inputs required by a failed/cancelled unit's recovery state.
    if working.get('committed') and working.get('release_safe'):
        from .case_working_set import release_batch
        release_batch(run, working['unit_id'], working.get('sources', []), working['manifest'])
        if lifecycle is not None: lifecycle.release(working.get('sources', []))
    working['released']=True


def _execute_jobs(run,jobs,config,workers,guard,cancelled,*,resume,lifecycle=None,
                  parallel=True,can_admit=lambda:True,on_unit=None,stage_metrics=None):
    from .case_scheduler import prepared_batches
    from .engine import append_event,_source_snapshot_error
    abort=Event();root=run/'native-unit-checkpoints';references=[]
    def stopped(): return abort.is_set() or cancelled()
    def check(): _check(stopped)
    from .native_tools import ToolSession
    tools=(ToolSession(run,config,stopped,guard) if
           config.get('codrax',{}).get('enabled') or config.get('io_conversion',{}).get('enabled') else None)
    order={id(job):index for index,job in enumerate(jobs)}
    def prepare(job,slots):
        started=perf_counter()
        check();request=job['request']
        # Probe under the execution lock: another process may have committed
        # while this caller waited for the gate.
        saved=_saved(root,request,resume=resume)
        if saved and any(_source_snapshot_error(row) for row in request['manifest']['sources']): saved=None
        working=dict(unit_id=request['unit_identity'],manifest=request['manifest'],sources=[],committed=False)
        if saved and saved.get('reusable'):
            # Replay publication/checkpoint callbacks after a crash between the
            # durable native outcome and its outer task callback, without
            # re-running any native analysis or downloading the source again.
            if on_unit is not None:on_unit(job,_load_outcome(saved))
            if tools is not None:tools.skip(order[id(job)])
            return dict(working,reference=saved,committed=True,release_safe=False,
                        stage_metric=dict(stage='native_unit',cache_hit=True,cache_reason='completed_unit_checkpoint',
                            elapsed_ms=round((perf_counter()-started)*1000,3)))
        if saved: request=dict(request,continuation=_resume_state(saved))
        previous=request['continuation'].get('previous') or {}
        if previous.get('budget_receipt'):request=dict(request,budget_receipt=previous['budget_receipt'])
        recovered=previous.get('assets') or []
        needed={row['source_id'] for row in request['manifest']['sources']}
        if recovered and {row.get('source_id') for row in recovered}==needed and all(Path(row['path']).is_file() for row in recovered):
            assets,acquired=recovered,[]
        else:
            assets,acquired=_prepare_assets(run,request['unit_identity'],request['manifest']['sources'],config,stopped,lifecycle)
        working['sources']=acquired
        request=dict(request,input_assets=assets,execution_slots=slots)
        append_event(run,run_id=request['manifest']['run_id'],stage='native_unit',status='running',unit_identity=request['unit_identity'])
        LOG.warning('run_id=%s stage=native_unit status=running unit=%s sources=%d workers=%d',
            request['manifest']['run_id'],request['unit_identity'],len(request['manifest']['sources']),slots)
        try:
            outcome=native_unit.execute(request,cancelled=stopped)
        except native_unit.NativeUnitCancelled:
            raise
        except Exception as exc:
            # Preserve the exception class and checkpoint state; emit only
            # bounded identities, never another inferred analysis result.
            failed_sources=request['manifest']['sources']
            source_ids=[row.get('source_id') for row in failed_sources[:16]]
            LOG.exception('run_id=%s stage=native_unit status=failed unit=%s sources=%d source_ids=%s error_type=%s',
                request['manifest']['run_id'],request['unit_identity'],len(failed_sources),source_ids,type(exc).__name__)
            raise
        if tools is not None and request['kind']=='trace':
            outcome=tools.run(order[id(job)],outcome,assets)
        elif tools is not None:tools.skip(order[id(job)])
        inventory=outcome.get('analysis',{}).get('operation_frame_observations') or {}
        for alignment in inventory.get('alignment',[]):
            LOG.warning('run_id=%s stage=operation_alignment_execution source_id=%s side=%s '
                'observations=%s matched=%s unmatched=%s catalog_records=%s bound_records=%s '
                'eligible_records=%s clock_status=%s clock_origin=%s offset_ns=%s uncertainty_ns=%s reasons=%s',
                request['manifest']['run_id'],alignment.get('source_id'),alignment.get('side'),
                alignment.get('observed'),alignment.get('matched'),alignment.get('unmatched'),
                alignment.get('catalog_records'),alignment.get('bound_records'),alignment.get('eligible_records'),
                alignment.get('clock_status'),alignment.get('clock_origin'),alignment.get('offset_ns'),
                alignment.get('uncertainty_ns'),alignment.get('reasons'))
        diagnostics=outcome.get('diagnostics') if isinstance(outcome,dict) else None
        source_diagnostics=diagnostics.get('source_diagnostics',[]) if isinstance(diagnostics,dict) else []
        for row in source_diagnostics if isinstance(source_diagnostics,list) else []:
            if not isinstance(row,dict) or not isinstance(row.get('diagnostics'),dict):continue
            decoding=row['diagnostics'].get('event_decoding') or {}
            if not isinstance(decoding,dict):continue
            if decoding.get('status')=='measured':
                LOG.warning('run_id=%s stage=native_sys_decode source=%s mode=%s scanned=%s payload=%s header_only=%s',
                    request['manifest']['run_id'],row.get('source_id'),decoding.get('mode'),
                    decoding.get('records_scanned'),decoding.get('payload_attempts'),decoding.get('header_only_attempts'))
        reference=_save_outcome(root,request,outcome,guard,stopped)
        if on_unit is not None:on_unit(job,outcome)
        return dict(working,reference=reference,committed=True,
                    stage_metric=dict(stage='native_unit',cache_hit=False,
                        cache_reason='computed_after_incomplete_checkpoint' if saved else 'computed_after_missing_checkpoint',
                        elapsed_ms=round((perf_counter()-started)*1000,3)),
                    release_safe=str(_execution_status(outcome['analysis'])).lower() in ('succeeded','completed','pass'))
    with prepared_batches(jobs,workers,prepare,lambda value:_release_working(run,value,lifecycle),check,
            parallel=parallel,byte_capacity=lifecycle.residency_limit if lifecycle is not None else None,
            can_admit=can_admit) as completed:
        try:
            for job,working in completed:
                check();references.append(working['reference'])
                if stage_metrics is not None:stage_metrics.append(working['stage_metric'])
                append_event(run,run_id=working['manifest']['run_id'],stage='native_unit',status='completed',
                             finished=len(references),total=len(jobs),unit_identity=working['unit_id'])
                LOG.warning('run_id=%s stage=native_unit status=completed progress=%d/%d unit=%s',
                    working['manifest']['run_id'],len(references),len(jobs),working['unit_id'])
        finally:abort.set()
    _check(cancelled)
    return references


def _reduce(manifest, references, fingerprint, implementation, *, cancelled, kind='trace', excluded=(), extra=None):
    request=dict(schema='native-analysis-unit-reduce/1', receipts=references,
                 frozen_input=dict(manifest=manifest, kind=kind, analysis_fingerprint=fingerprint,
                                   implementation=implementation, excluded_sources=list(excluded)))
    if extra:request['frozen_input'].update(extra)
    result=native_unit.reduce(request, cancelled=cancelled)
    if not isinstance(result,dict):raise native_unit.NativeUnitRejected('native reduction returned a non-object calculation')
    if kind=='trace' and (result.get('run_id') != manifest['run_id'] or
                          result.get('analysis_fingerprint') != fingerprint):
        raise native_unit.NativeUnitRejected('native reduction returned another run identity')
    if kind=='trace':
        if result.get('schema')!='perfsage-vnext-analysis/1':
            raise native_unit.NativeUnitRejected('native reduction did not return the existing business result schema')
        from .native_result_projection import trace_result
        result=trace_result(result,manifest)
    else:
        from .native_result_projection import mode_result
        result=mode_result(result,manifest,kind)
    if not isinstance(result.get('status'),str):raise native_unit.NativeUnitRejected('native reduction omitted execution status')
    return result


def _history_input(context):
    selected=context.config.get('history_runs') or []
    return context.catalog.selected_problem_revisions(selected) if selected else []


def _frozen_history(context, *, require_existing=False):
    """Freeze explicitly selected revisions once; resume never reselects history."""
    selected=list(dict.fromkeys(context.config.get('history_runs') or []))
    path=context.run/'native-history-input.json'
    if path.is_file():
        saved=_document(path)
        if (not isinstance(saved,dict) or saved.get('schema')!='native-history-input/1' or saved.get('selected_runs')!=selected or
                saved.get('analysis_fingerprint')!=context.analysis_fingerprint or
                not isinstance(saved.get('revisions'),list)):
            raise native_unit.NativeUnitRejected('saved historical input differs from the frozen analysis')
        expected=stable_id('native-history-input',[context.analysis_fingerprint,selected,saved['revisions']])
        if saved.get('identity')!=expected:raise native_unit.NativeUnitRejected('saved historical input integrity check failed')
        return saved['revisions']
    if require_existing and selected:
        raise native_unit.NativeUnitRejected('native continuation has no frozen historical input; create a new analysis')
    revisions=_history_input(context) if selected else []
    value=dict(schema='native-history-input/1',selected_runs=selected,revisions=revisions,
        analysis_fingerprint=context.analysis_fingerprint,
        identity=stable_id('native-history-input',[context.analysis_fingerprint,selected,revisions]))
    with context.publication_guard():atomic_json(path,value,ensure_ascii=False)
    return revisions


def _publish_trace(context,result,history):
    """Persist native review receipts and publish; never recompute a review."""
    from .engine import _persist_run_analysis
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
        return _persist_run_analysis(context,ValidatedAnalysis(result=result,groups=result['groups']))


def run_trace(context, *, resume=False, capture_case_receipt=False):
    """One native execution per original business unit, plus native reduction."""
    from .case_batches import source_batches, batch_metrics
    from .engine import _raise_if_cancelled, _case_memory_headroom
    from .importer import partition_parse_sources
    native_unit.available_library()
    implementation=native_unit.implementation_identity()
    run=context.run; manifest=context.manifest; fingerprint=context.analysis_fingerprint
    admitted, excluded=partition_parse_sources(manifest['sources'], context.config.get('trace_conversion'))
    batches=source_batches(admitted, manifest.get('local_scopes') or [], context.config.get('trace_conversion'))
    if not any(row.get('side')=='baseline' for row in admitted):
        batches=[dict(batch, sources=batch['sources'][offset:offset+context.workers])
                 for batch in batches if not batch['case_identities']
                 for offset in range(0, len(batch['sources']), context.workers)] + [
                     batch for batch in batches if batch['case_identities']]
        order={row['source_id']: index for index, row in enumerate(admitted)}
        batches.sort(key=lambda batch: min(order[row['source_id']] for row in batch['sources']))
    def check(): _raise_if_cancelled(run, 'native_unit')
    root=run/'native-unit-checkpoints'; jobs=[]; references=[]
    history=None
    gate=PublicationGate(run.parent, run.name, filename='native-execution.lock')
    with gate.hold():
        history=_frozen_history(context)
        for batch in batches:
            unit_id=stable_id('case-batch', [fingerprint, [row['source_id'] for row in batch['sources']]])
            part=dict(manifest, sources=batch['sources'], metrics=batch_metrics(manifest.get('metrics', []), batch['sources']),
                      selected_history=history)
            request=_request(part, unit_id, fingerprint, implementation)
            jobs.append(dict(batch=batch, request=request, saved=_saved(root, request, resume=resume)))

        stage_metrics=[]
        references=_execute_jobs(run,jobs,context.config,context.workers,context.publication_guard,
            lambda: (check() or False),resume=resume,lifecycle=context.source_lifecycle,
            parallel=manifest.get('cache_scope')=='run',can_admit=lambda:_case_memory_headroom(context),stage_metrics=stage_metrics)
        check()
        with context.publication_guard():
            check()
            atomic_json(run/'native-unit-order.json', dict(schema='native-analysis-unit-order/1',
                        analysis_fingerprint=fingerprint, implementation=implementation, receipts=references), ensure_ascii=False)
            if capture_case_receipt:
                atomic_json(run/'case-receipts.json', dict(schema='native-analysis-unit-order/1',
                            analysis_fingerprint=fingerprint, implementation=implementation, receipts=references), ensure_ascii=False)
        result=_reduce(dict(manifest, selected_history=history), references, fingerprint, implementation,
                       cancelled=lambda: (check() or False), excluded=excluded)
        result['elapsed_ms']=round((perf_counter()-context.started)*1000, 3)
        result['stage_metrics']=stage_metrics
        # Publishing has no fact queries or root/statistical decisions.
        return _publish_trace(context,result,history)


def run_rows(rows, workspace, *, kind, configuration, workers, cancelled=lambda: False,
             publication_guard=nullcontext, resume=True, on_batch=None, on_result=None,
             completed_batches=None, completed_records=None, on_record=None, on_progress=None,
             download_workers=None, allow_partial=False):
    """Input acquisition is Python; all window/startup analysis is one native unit."""
    from .window_inputs import validate_window_rows, acquire_traces
    from .importer import scan
    from .configuration import load_configuration
    if kind not in ('startup','fence-gap'):raise ValueError('kind must be fence-gap or startup')
    if isinstance(workers,bool) or not isinstance(workers,int) or workers<1:
        raise ValueError('trace_workers must be a positive integer')
    if download_workers is not None and (isinstance(download_workers,bool) or
            not isinstance(download_workers,int) or download_workers<1):
        raise ValueError('download_workers must be a positive integer')
    native_unit.available_library(); implementation=native_unit.implementation_identity()
    run=Path(workspace).resolve(); run.mkdir(parents=True, exist_ok=True)
    config=dict(configuration) if configuration is not None else load_configuration()
    config['_workspace']=str(run)
    config['_native_window_execution']={'allow_partial':bool(allow_partial)}
    input_rows=validate_window_rows(rows)
    gate=PublicationGate(run.parent, run.name, filename='native-execution.lock')
    with gate.hold():
        prepared=acquire_traces(input_rows, run/'trace-downloads', workers=workers if download_workers is None else download_workers,
                                max_bytes=int(config['budgets']['max_trace_bytes']), cancelled=cancelled)
        by_path={}
        for row in prepared: by_path.setdefault(row['local_trace'], []).append(row)
        # Preserve source/input row order. Native reduction restores window order.
        sources=[row.to_dict() for row in scan(list(by_path), workers=workers,
                 max_bytes=int(config['budgets']['max_trace_bytes']), trace_conversion=config.get('trace_conversion'))]
        # Freeze the same bound rows in the aggregate manifest and per-source
        # requests; the reducer validates these identities byte-for-byte.
        identities={source['path']:source['source_id'] for source in sources}
        prepared=[dict(row,source_id=identities[row['local_trace']]) for row in prepared]
        by_path={}
        for row in prepared:by_path.setdefault(row['local_trace'],[]).append(row)
        fingerprint=stable_id('native-window-input', dict(rows=input_rows, kind=kind, configuration=config,
                             sources=_sources_identity(sources)))
        manifest=dict(run_id=run.name, sources=sources, config=config, metrics=[], local_scopes=[], window_rows=prepared)
        root=run/'native-unit-checkpoints';jobs=[]
        for source in sources:
            # Acquisition has already resolved the exact local asset. Bind its
            # frozen source identity before entering C++; display names and
            # filenames must never select a different Trace inside the kernel.
            local=by_path[source['path']]
            unit_id=stable_id('window-source', [fingerprint, source['source_id']])
            part=dict(manifest, sources=[source], window_rows=local)
            request=_request(part, unit_id, fingerprint, implementation, kind=kind, rows=local)
            legacy={}
            if completed_batches:legacy['windows']=completed_batches.get(source['path'], [])
            if completed_records:
                from perfsage.startup_checkpoint import encode_decision
                legacy['startup_decisions']={key:encode_decision(value) for key,value in completed_records.items()}
            if legacy:request['continuation']={'legacy_checkpoint':legacy}
            jobs.append(dict(batch=dict(sources=[source]),request=request,saved=_saved(root,request,resume=resume)))
        frozen_path=run/'native-mode-import.json'
        frozen=dict(schema='native-mode-import/1',kind=kind,input_rows=input_rows,manifest=manifest,
            analysis_fingerprint=fingerprint)
        if frozen_path.is_file():
            prior=_document(frozen_path)
            if prior!=frozen:
                # Older snapshots omitted only this derived source binding.
                # Upgrade it only if every other frozen field is identical;
                # an explicit foreign identity is never rewritten.
                previous=prior.get('manifest',{}) if isinstance(prior,dict) else {}
                legacy_rows=previous.get('window_rows') if isinstance(previous,dict) else None
                if isinstance(legacy_rows,list) and all(isinstance(row,dict) for row in legacy_rows):
                    rebound=[dict(row,source_id=identities[row['local_trace']])
                             if 'source_id' not in row and row.get('local_trace') in identities else row
                             for row in legacy_rows]
                    prior=dict(prior,manifest=dict(previous,window_rows=rebound))
                if prior!=frozen:
                    raise native_unit.NativeUnitRejected('window/startup workspace belongs to different frozen inputs')
                with publication_guard():atomic_json(frozen_path,frozen,ensure_ascii=False)
        else:
            with publication_guard():atomic_json(frozen_path,frozen,ensure_ascii=False)
        finished=[0];progress_lock=Lock()
        def committed(job,outcome):
            if on_batch is not None:
                from .native_result_projection import mode_result
                view=mode_result(outcome['analysis'],job['request']['manifest'],kind)
                on_batch(job['request']['manifest']['sources'][0]['path'],view['windows'])
            if on_record is not None:
                from perfsage.startup_checkpoint import decode_decision
                for item in outcome['receipt']['payload'].get('startup_decisions',[]):
                    on_record(item['record'],decode_decision(item['decision']))
            with progress_lock:
                finished[0]+=1
                if on_progress is not None:on_progress(dict(stage='native_unit',finished=finished[0],total=len(jobs),unit='traces'))
        references=_execute_jobs(run,jobs,config,workers,publication_guard,cancelled,resume=resume,on_unit=committed)
        with publication_guard():
            _check(cancelled)
            atomic_json(run/'native-unit-order.json',dict(schema='native-analysis-unit-order/1',
                analysis_fingerprint=fingerprint,implementation=implementation,receipts=references),ensure_ascii=False)
        result=_reduce(manifest, references, fingerprint, implementation, kind=kind, cancelled=cancelled)
        with publication_guard():
            _check(cancelled)
            atomic_json(run/'result.json', result, ensure_ascii=False, allow_nan=False)
            if kind=='startup': atomic_json(run/'analysis.json', result, ensure_ascii=False, allow_nan=False)
            _render_window_result(run, result, kind)
        if on_result is not None: on_result(result)
    return result


def _render_window_result(run, result, kind):
    from perfsage.output_branding import write_report
    from perfsage.report_recovery import atomic_text
    from perfsage.trace_validity import annotate_report, save_notice
    if kind=='startup':
        from perfsage.startup_report import render_startup_report
        html=render_startup_report(result)
    else:
        from .window_report import render_fence_window_report
        html=render_fence_window_report(result)
    invalid=result.get('invalid_traces', 0); save_notice(run, invalid)
    return write_report(run/'report.html', annotate_report(html, invalid), atomic_text)


def run_startup_inputs(inputs,workspace,*,baselines=(),configuration=None,workers=4,
                       cancelled=lambda:False,publication_guard=nullcontext,resume=True,
                       completed_records=None,on_record=None):
    """Automatic startup ingestion shares the same native execution boundary."""
    from .engine import create_run,read_json
    from .configuration import load_configuration
    native_unit.available_library();implementation=native_unit.implementation_identity()
    run=Path(workspace).resolve();run.mkdir(parents=True,exist_ok=True)
    configuration=configuration if configuration is not None else load_configuration()
    gate=PublicationGate(run.parent,run.name,filename='native-execution.lock')
    with gate.hold():
        imported=run/'native-startup-import'
        identity=stable_id('native-startup-import',dict(inputs=[str(value) for value in inputs],
            baselines=[str(value) for value in baselines],configuration=configuration))
        marker=run/'native-startup-import-identity.json'
        if marker.is_file():
            if _document(marker).get('identity')!=identity:raise ValueError('startup import input/configuration changed')
        elif imported.exists():
            raise ValueError('startup import has no frozen input identity')
        else:atomic_json(marker,dict(identity=identity),ensure_ascii=False)
        if not (imported/'import.json').is_file():
            # create_run performs only input discovery/configuration/local-tool IO.
            create_run(inputs,run,run_id=imported.name,baseline=list(baselines),
                       analysis_config=configuration,workers=workers,resume_import=imported.exists())
        manifest=read_json(imported/'import.json');manifest['run_id']=run.name
        config=manifest['config']
        fingerprint=stable_id('native-startup-input',manifest)
        from .case_batches import source_batches
        root=run/'native-unit-checkpoints';jobs=[]
        for batch in source_batches(manifest['sources'],manifest.get('local_scopes') or [],config.get('trace_conversion')):
            unit_id=stable_id('startup-case',[fingerprint,[source['source_id'] for source in batch['sources']]])
            request=_request(dict(manifest,sources=batch['sources']),unit_id,fingerprint,implementation,kind='startup')
            if completed_records:
                from perfsage.startup_checkpoint import encode_decision
                request['continuation']={'legacy_checkpoint':{'startup_decisions':{
                    key:encode_decision(value) for key,value in completed_records.items()}}}
            jobs.append(dict(batch=batch,request=request,saved=_saved(root,request,resume=resume)))
        def committed(job,outcome):
            if on_record is not None:
                from perfsage.startup_checkpoint import decode_decision
                for item in outcome['receipt']['payload'].get('startup_decisions',[]):
                    on_record(item['record'],decode_decision(item['decision']))
        references=_execute_jobs(run,jobs,config,workers,publication_guard,cancelled,resume=resume,on_unit=committed)
        with publication_guard():
            _check(cancelled)
            atomic_json(run/'native-unit-order.json',dict(schema='native-analysis-unit-order/1',
                analysis_fingerprint=fingerprint,implementation=implementation,receipts=references),ensure_ascii=False)
        result=_reduce(manifest,references,fingerprint,implementation,kind='startup',cancelled=cancelled)
        with publication_guard():
            _check(cancelled)
            atomic_json(run/'analysis.json',result,ensure_ascii=False,allow_nan=False)
            atomic_json(run/'result.json',result,ensure_ascii=False,allow_nan=False)
            _render_window_result(run,result,'startup')
    return result


def publish_receipts(context,receipts,batch_count,*,excluded=()):
    """Existing derived shards are data inputs to native reduction, never Python recomputation."""
    from .engine import cancellation_requested
    implementation=native_unit.implementation_identity()
    root=context.run/'native-unit-checkpoints';references=[]
    with context.publication_guard():
        root.mkdir(parents=True,exist_ok=True)
        for index,part in enumerate(receipts):
            _check(lambda:cancellation_requested(context.run))
            if part.get('schema')=='native-analysis-unit-reference/1':references.append(part);continue
            # Lossless legacy receipt codec adaptation is storage IO only. The
            # native reducer owns matching, validation and all statistical work.
            path=root/('derived-%d.json'%index);raw=_encode(part)
            from perfsage.report_recovery import atomic_text
            atomic_text(path,raw.decode('utf-8'))
            references.append(dict(schema='native-derived-receipt-reference/1',path=str(path),
                sha256=hashlib.sha256(raw).hexdigest(),bytes=len(raw),
                codec='case-checkpoint-receipt/1',analysis_fingerprint=context.analysis_fingerprint))
    lineage=[]
    for row in references:
        if row.get('schema')=='native-analysis-unit-reference/1' and row['analysis_fingerprint']!=context.analysis_fingerprint:
            if not row.get('run_id'):raise native_unit.NativeUnitRejected('native aggregate receipt has no committed run identity')
            lineage.append({key:row[key] for key in ('unit_identity','analysis_fingerprint','run_id','implementation','source_identities')})
    history=_frozen_history(context)
    result=_reduce(dict(context.manifest,selected_history=history),references,context.analysis_fingerprint,implementation,
        cancelled=lambda:cancellation_requested(context.run),excluded=excluded,
        extra=dict(receipt_lineage=lineage))
    result['elapsed_ms']=round((perf_counter()-context.started)*1000,3)
    return _publish_trace(context,result,history)


def continue_run(run,*,additional_nodes=256,observation_ids=None):
    """Dispatch only native-declared frontiers; commit a recoverable result revision."""
    from .engine import read_json,cancellation_requested,_analysis_fingerprint,append_event,render_run
    from .run_pipeline import AnalysisContext
    from .catalog import Catalog
    from .result_store import ResultReader,read_result
    from .case_batches import batch_metrics
    if isinstance(additional_nodes,bool) or not isinstance(additional_nodes,int) or additional_nodes<1:
        raise ValueError('additional_nodes must be a positive integer')
    if observation_ids is not None and (not isinstance(observation_ids,(list,tuple)) or
                                      any(not isinstance(value,str) or not value for value in observation_ids)):
        raise ValueError('observation_ids must contain non-empty identities')
    run=Path(run).resolve();native_unit.available_library();implementation=native_unit.implementation_identity()
    manifest=read_json(run/'import.json');cancelled=lambda:cancellation_requested(run)
    gate=PublicationGate(run.parent,run.name,filename='native-execution.lock')
    with gate.hold():
        _check(cancelled)
        if not (run/'analysis.json').is_file():raise ValueError('analysis.json is required before investigation continuation')
        order_path=run/'native-unit-order.json'
        if not order_path.is_file():
            raise ValueError('旧结果没有原生续查收据，不能恢复到旧 Python 求解；请创建原生分析任务')
        order=read_json(order_path);metadata=ResultReader(run/'analysis.json').read_metadata()
        fingerprint=_analysis_fingerprint(manifest,manifest['config'].get('backend','numpy'))
        context=AnalysisContext(run,manifest,manifest['config'],manifest['config'].get('workers',8),
            manifest['config'].get('backend','numpy'),fingerprint,Catalog(run.parent/'catalog.sqlite'),perf_counter())
        history=_frozen_history(context,require_existing=True)
        manifest=dict(manifest,selected_history=history)
        if order.get('analysis_fingerprint')!=fingerprint or order.get('implementation')!=implementation:
            raise ValueError('native continuation input/kernel identity changed')
        requested=list(dict.fromkeys(observation_ids or []))
        command=dict(additional_nodes=additional_nodes,observation_ids=requested)
        journal_path=run/'native-continuation-pending.json'
        if journal_path.is_file():
            journal=read_json(journal_path)
            if (journal.get('command')!=command or journal.get('implementation')!=implementation or
                    journal.get('analysis_fingerprint')!=fingerprint):
                raise ValueError('已有未完成的原生续查，请先用相同参数恢复')
            if int(metadata.get('analysis_generation',1))==journal['generation']:
                if not journal.get('receipts'):raise ValueError('native continuation commit journal is incomplete')
                atomic_json(order_path,dict(order,receipts=journal['receipts']),ensure_ascii=False)
                if not (run/'report.html').is_file():render_run(run)
                journal_path.unlink()
                return read_result(run/'analysis.json')
            if int(metadata.get('analysis_generation',1))!=journal['generation']-1:
                raise ValueError('native continuation journal/result generations disagree')
            base_refs=journal['base_receipts']
        else:
            base_refs=order['receipts']
            known={value for row in base_refs for value in row.get('continuation_observation_ids',[])}
            if requested and set(requested)-known:
                raise ValueError('requested observations have no resumable wakeup frontier: '+', '.join(sorted(set(requested)-known)))
            if not known:raise ValueError('no budget-exhausted wakeup frontier is available to continue')
            journal=dict(schema='native-continuation-commit/1',command=command,
                analysis_fingerprint=fingerprint,implementation=implementation,
                generation=int(metadata.get('analysis_generation',1))+1,base_receipts=base_refs)
            atomic_json(journal_path,journal,ensure_ascii=False)
        root=run/'native-unit-checkpoints';references=[];started=perf_counter()
        for reference in base_refs:
            eligible=reference.get('continuation_observation_ids') or []
            chosen=[value for value in eligible if not requested or value in requested]
            if not chosen:references.append(reference);continue
            identities={value['source_id'] for value in reference['source_identities']}
            sources=[source for source in manifest['sources'] if source['source_id'] in identities]
            part=dict(manifest,sources=sources,metrics=batch_metrics(manifest.get('metrics',[]),sources))
            unit_id=stable_id('native-continuation',[reference['unit_identity'],journal['generation'],command])
            request=_request(part,unit_id,fingerprint,implementation,
                             continuation=_resume_state(reference))
            request['analysis_unit_identity']=reference.get('analysis_unit_identity',reference['unit_identity'])
            request['continuation_request']=dict(command,observation_ids=chosen,generation=journal['generation'])
            job=dict(batch=dict(sources=sources),request=request,saved=_saved(root,request,resume=True))
            references.extend(_execute_jobs(run,[job],manifest['config'],manifest['config'].get('workers',8),
                nullcontext,cancelled,resume=True))
        journal['receipts']=references
        atomic_json(journal_path,journal,ensure_ascii=False)
        result=_reduce(manifest,references,fingerprint,implementation,cancelled=cancelled,
            extra=dict(continuation_request=dict(command,generation=journal['generation']),prior_result=metadata))
        if result.get('analysis_generation')!=journal['generation']:
            raise native_unit.NativeUnitRejected('native continuation omitted its result generation')
        context=AnalysisContext(run,manifest,manifest['config'],manifest['config'].get('workers',8),
            manifest['config'].get('backend','numpy'),fingerprint,Catalog(run.parent/'catalog.sqlite'),started)
        result['elapsed_ms']=round((perf_counter()-started)*1000,3)
        result=_publish_trace(context,result,history)
        _check(cancelled)
        atomic_json(order_path,dict(order,receipts=references),ensure_ascii=False)
        journal_path.unlink()
        append_event(run,run_id=manifest['run_id'],stage='continue_investigation',status=result['status'],generation=journal['generation'])
        return result
