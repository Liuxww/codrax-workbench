"""Native-unit orchestration: acquisition, ordered checkpoints and publication.

This module does not parse Trace events, find frames, query facts, match
operations, decide causes, validate mechanisms or calculate population impacts.
"""
from pathlib import Path
from contextlib import ExitStack,nullcontext
from threading import Event,Lock
from time import perf_counter
from uuid import uuid4
import hashlib
import logging

from perfsage import native_unit
from perfsage.report_recovery import atomic_json,prepared_json,fenced_json
from .contracts import stable_id
from .task_publication import PublicationGate
from .native_checkpoints import _document, _encode, _execution_status, _save_outcome, _saved, _load_outcome, _resume_state, durable_outcome, _save_native_checkpoint
from .source_preparation import prepare_sources, release_sources, native_raw_format
from .source_snapshot import _source_snapshot_error
from .run_store import append_event
from .run_control import _raise_if_cancelled, cancellation_requested, sample_memory_headroom, admission_memory_status
from .execution_control import check_cancelled as _check
from .history_snapshots import freeze_marker_history, record_marker_profiles,prepare_marker_profiles
from .frame_card_report import compose as compose_frame_report
from .phase_progress import PhaseProgress

LOG=logging.getLogger('perfsage.vnext')


def _supports_frame_fact_windows(request,assets):
    """Select native SYS/text frame acquisition; other task contracts stay intact."""
    return (request.get('kind')=='trace' and not request.get('planning_mode')
        and bool(assets) and all(native_raw_format(asset) in ('openharmony_sys','text_ftrace') for asset in assets))


def _request(manifest, unit_id, fingerprint, implementation, *, kind='trace', rows=(), continuation=None, output_profile=None):
    from ..runtime_storage import analysis_manifest
    manifest=analysis_manifest(manifest)
    preparation={}
    if any(row.get('format')=='openharmony_sys' for row in manifest['sources']):
        from perfsage.trace_streamer import identity
        preparation['trace_streamer_identity']=identity(manifest['config'].get('trace_streamer'))
    request=dict(schema='native-analysis-unit-request/1', unit_identity=unit_id,
                analysis_fingerprint=fingerprint, attempt=uuid4().hex, kind=kind,
                manifest=manifest, rows=list(rows), budget_receipt={},
                continuation=continuation or {}, implementation=implementation, input_assets=[],
                preparation_identity=preparation)
    if output_profile is not None:request['output_profile']=output_profile
    return request


def _execute_jobs(run,jobs,config,workers,guard,cancelled,*,resume,lifecycle=None,
                  parallel=True,can_admit=None,on_unit=None,on_checkpoint=None,stage_metrics=None,checkpoint_stream=False,marker_profiles=None,
                  compute_admission=None,forecast=None):
    from .case_scheduler import prepared_batches
    from ..runtime_storage import run_storage
    # Operator-owned IO concurrency, independent of CPU/download leases.
    # Old frozen runs without this field retain their original preparation cap.
    input_workers=run_storage(run).get('unit_prepare_workers',min(workers,8)) if parallel else 1
    completion_limit=config.get('completed_frame_workers',8)
    if type(completion_limit) is not int or not 2<=completion_limit<=8:
        raise ValueError('completed_frame_workers must be an integer in 2..8')
    window=config.get('frame_fact_window_ms')
    for job in jobs:
        request=job['request']
        # Freeze the derived field after all other request fields, before
        # lookup. Preserve the identity/order of existing late-bound saves.
        if window is not None and _supports_frame_fact_windows(request,request['manifest']['sources']):
            request['frame_fact_window_ms']=window
    direct=bool(jobs) and all(job['request'].get('final_frame_results') for job in jobs)
    from ..runtime_storage import artifact_directory
    abort=Event();root=artifact_directory(run,'native-unit-checkpoints');references=[]
    stage='fragment_inventory' if jobs and all(job['request'].get('planning_mode') for job in jobs) else 'native_unit'
    if stage=='fragment_inventory':root=artifact_directory(run,'native-planning-results')
    def stopped(): return abort.is_set() or cancelled()
    def check(): _check(stopped)
    from .native_tools import ToolSession
    trace_jobs=[job for job in jobs if job['request'].get('kind')=='trace' and not job['request'].get('planning_mode')]
    from .io_converter import prepared_directory_config
    io_config=prepared_directory_config(config.get('io_conversion',{}),
        (source for job in trace_jobs for source in job['request']['manifest']['sources']))
    deferred_io=any(source.get('io_map_deferred') or source.get('io_map_prepared') for job in trace_jobs for source in job['request']['manifest']['sources'])
    directory_io=not deferred_io and bool(trace_jobs and io_config.get('enabled') and io_config.get('mode')=='directory_map')
    maps=None
    def check_compute_wait():
        if not parallel:
            check()
        elif abort.is_set():
            raise native_unit.NativeUnitCancelled('analysis stopped while waiting for compute')
    def compute(required):
        # The parallel case consumer already checks deadlines and task
        # authority. Waiting unit threads observe its abort without polling SQL.
        permit=compute_admission.acquire(required,check_compute_wait) if compute_admission is not None else nullcontext(required)
        return timing.compute(permit,required)
    compute_workers=min(64,compute_admission.capacity) if compute_admission is not None else workers
    tools=(ToolSession(run,codrax=config.get('codrax',{}),io_conversion=({} if deferred_io else config.get('io_conversion',{})),cancelled=stopped,guard=guard,compute=compute) if
           trace_jobs and (config.get('codrax',{}).get('enabled') or
                          (io_config.get('enabled') and not directory_io and not deferred_io)) else None)
    postprocess=bool(tools is not None or directory_io)
    order={id(job):index for index,job in enumerate(jobs)}
    from .execution_timing import ExecutionTiming
    timing=ExecutionTiming(run.name,workers,jobs=jobs,execution_pass=stage)
    shared_prefetch=None
    window_reservations={};single_source_sizes={};window_capacity=None
    retain_inventory=False
    def discard_input(prepared):
        prepared.pop('window_inputs',None)
        lease=prepared.pop('window_lease',None)
        if lease is not None:lease.close()

    # Only small references survive prefetch planning, never the frame payloads.
    verified_replays={}
    if direct and resume and on_unit is None and jobs[0]['request'].get('frame_cards_only'):
        from . import completed_frames as frame_store
        from .native_checkpoints import _ENCODER
        from concurrent.futures import ThreadPoolExecutor
        from ..query_runtime import bounded_results
        # Frozen marker history is shared by all batches of this run. Preserve
        # the exact request bytes without walking that tree for every lookup.
        first=jobs[0]['request']['manifest']
        encoded={id(first[k]):_ENCODER.encode(first[k]) for k in ('frame_marker_history','frame_marker_batches') if k in first}
        def replay(job):
            return frame_store.committed_reference(run,job['request'],encoded=encoded,require_complete=True)
        lanes=min(input_workers,len(jobs))
        with PhaseProgress('resume_batches',total=len(jobs),workers=lanes) as progress, ThreadPoolExecutor(max_workers=lanes) as pool:
            for index,ref in enumerate(bounded_results(pool,replay,jobs,lanes,check)):
                if ref:verified_replays[id(jobs[index])]=ref
                progress.update(finished=index+1,reused=len(verified_replays),pending=index+1-len(verified_replays))
    def prepare_input_state(job,input_resources):
        started=perf_counter()
        check();request=job['request']
        cached_outcome=None;completed_frames=[]
        saved=verified_replays.pop(id(job),None)
        if direct and resume:
            from . import completed_frames as frame_store
            if saved is not None:
                # A committed header alone cannot prove that all frames completed.
                # Use it only to confirm the already verified unit under the run lock.
                current=frame_store.committed_reference(run,request,identity=saved['request_identity'])
                if current is None or any(current[k]!=saved[k] for k in ('request_identity','path','header_sha256')):
                    saved=None
            if saved is None:
                cached_outcome,completed_frames=frame_store.load(run,request,tokens='partial')
                if cached_outcome is not None:saved=frame_store.reference(run,request,cached_outcome)
        elif not direct:
            saved=_saved(root,request,resume=resume)
        if saved and not direct and stage!='fragment_inventory' and any(_source_snapshot_error(row) for row in request['manifest']['sources']):
            saved=None;completed_frames=[];cached_outcome=None
        working=dict(unit_id=request['unit_identity'],manifest=request['manifest'],sources=[],committed=False)
        if saved and saved.get('reusable'):
            return dict(started=started,request=request,working=working,saved=saved,
                        cached=cached_outcome if on_unit is not None else None)
        if direct and completed_frames:request=dict(request,completed_frame_results=completed_frames)
        if saved: request=dict(request,continuation=_resume_state(saved))
        previous=request['continuation'].get('previous') or {}
        if previous.get('budget_receipt'):request=dict(request,budget_receipt=previous['budget_receipt'])
        recovered=previous.get('assets') or []
        needed={row['source_id'] for row in request['manifest']['sources']}
        window_inputs=buffered_sources=None
        reservation=window_reservations.get(id(job),0)
        def reserve_input():
            if compute_admission is None:return reservation
            # Each grant is all-or-nothing. A pair can still keep one side
            # off disk when the process-wide pool cannot fit both.
            for size in (reservation,*single_source_sizes.get(id(job),())):
                granted=input_resources.enter_context(compute_admission.reserve_input(size,check))
                if granted:return granted
                input_resources.close()  # Release the declined pool connection before a smaller request.
            LOG.info('stage=window_input_read status=mapped_fallback unit=%s reason=shared_input_budget requested_bytes=%d',
                request['unit_identity'],reservation)
            return 0
        if recovered and {row.get('source_id') for row in recovered}==needed and all(Path(row['path']).is_file() for row in recovered):
            assets,acquired=recovered,[]
        else:
            if 'inventory_inputs' in job:
                window_inputs=[]
                buffered_sources=[dict(source) for source in request['manifest']['sources']]
                for row,owner in zip(buffered_sources,job.pop('inventory_inputs')):
                    check()
                    buf,lease=owner.pop('inventory_input')
                    input_resources.enter_context(lease)
                    with shared_prefetch._read_slot(row):
                        error=_source_snapshot_error(row)
                    if error:row.update(status='failed',error=error,snapshot_validation='changed_or_missing')
                    window_inputs.append(None if error else buf)
                LOG.info('stage=window_input_reuse unit=%s sources=%d',request['unit_identity'],len(window_inputs))
            elif shared_prefetch is not None and id(job) in shared_prefetch.buffer_candidates:
                granted=reserve_input()
                if granted:
                    with timing.phase('window_input_read',request['unit_identity'],0,len(needed)):
                        buffered_sources,window_inputs=shared_prefetch.read_buffers(job,reservation=granted,
                            max_trace_bytes=config['budgets']['max_trace_bytes'],cancelled=stopped,stream_lease=input_resources)
                    if buffered_sources is None:input_resources.close()
                reservation=0  # On refusal or overflow use the isolated mapped copy.
            with timing.phase('source_prepare',request['unit_identity'],0,len(request['manifest']['sources'])):
                staged_options={}
                if buffered_sources is not None:
                    staged_options['staged_sources']=buffered_sources
                elif shared_prefetch is not None and shared_prefetch.contains_job(job):
                    staged_options['staged_sources']=shared_prefetch.acquired_job(job)
                elif (direct and request.get('frame_fact_window_ms') and tools is None and not saved
                      and _supports_frame_fact_windows(request,request['manifest']['sources'])):
                    staged_options['borrow_local']=True
                assets,acquired=prepare_sources(run,request['unit_identity'],request['manifest']['sources'],max_trace_bytes=config['budgets']['max_trace_bytes'],event_names=(config.get('present_fence',{}).get('adapter') or {}).get('event_names',[]),trace_conversion=config.get('trace_conversion'),trace_streamer=config.get('trace_streamer'),cancelled=stopped,lifecycle=lifecycle,**staged_options)
        working['sources']=acquired
        if reservation and _supports_frame_fact_windows(request,assets):
            from .source_preparation import read_window_inputs
            if reserve_input():
                with timing.phase('window_input_read',request['unit_identity'],0,len(assets)):
                    buffers=read_window_inputs(request['manifest']['sources'],assets,reservation=reservation,
                        max_trace_bytes=config['budgets']['max_trace_bytes'],cancelled=stopped)
                if any(buffer is not None for buffer in buffers):
                    window_inputs=buffers
        if window_inputs is not None:
            resident=[len(buf) for buf in window_inputs if buf is not None and not isinstance(buf,(native_unit.BlockInput,native_unit.Snapshot))]
            LOG.warning('stage=window_input_read unit=%s resident_sources=%d source_count=%d resident_bytes=%d shared_buffer=%s sequential_sources=%d snapshots=%d',
                request['unit_identity'],len(resident),len(assets),sum(resident),buffered_sources is not None,
                sum(isinstance(buf,native_unit.BlockInput) for buf in window_inputs),
                sum(isinstance(buf,native_unit.Snapshot) for buf in window_inputs))
        if (direct and request.get('frame_fact_window_ms')
                and _supports_frame_fact_windows(request,assets)):
            # The isolated copy already read the source and wrote every page.
            # Only borrowed files still need the cold-input preparation pass.
            mapped=[asset for asset in assets if not asset.get('local_copy_identity')]
            if window_inputs is not None:
                buffered={s['source_id'] for s,buf in zip(request['manifest']['sources'],window_inputs) if buf is not None}
                mapped=[asset for asset in mapped if asset['source_id'] not in buffered]
            if mapped:
                from .source_preparation import warm_mapped_inputs
                with timing.phase('window_input_read',request['unit_identity'],0,len(mapped)):
                    warm_mapped_inputs(mapped,max_trace_bytes=config['budgets']['max_trace_bytes'],cancelled=stopped)
        mixed_copy=buffered_sources is not None and any(buf is None for buf in window_inputs)
        return dict(started=started,request=request,working=working,saved=saved,assets=assets,cached=cached_outcome,
                    shared_buffer=buffered_sources is not None and not mixed_copy,mixed_copy=mixed_copy,
                    window_inputs=window_inputs,
                    window_lease=input_resources.pop_all() if window_inputs is not None else None)
    def prepare_input(job):
        try:
            with getattr(guard,'lease_reads',nullcontext)(),ExitStack() as resources:
                return prepare_input_state(job,resources)
        except BaseException:
            timing.start_unit(job);timing.finish_unit(job,failed=True)
            raise
    def prepare_impl(job,slots,memory,complete_compute,resources,prepared):
        check()
        started=prepared['started'];request=prepared['request'];working=prepared['working']
        saved=prepared['saved'];cached_outcome=prepared['cached']
        completion_workers=1 if parallel and compute_workers>1 else slots
        if saved and saved.get('reusable'):
            # Frame results and fragment inventories are self-contained. Other
            # checkpoint kinds still depend on their prepared source assets.
            if not direct and stage!='fragment_inventory' and any(_source_snapshot_error(row) for row in request['manifest']['sources']):
                raise native_unit.NativeUnitRejected('source changed after checkpoint preparation')
            complete_compute()
            if on_unit is not None:
                with timing.phase('completed_frames_replay' if direct else 'checkpoint_replay',request['unit_identity'],completion_workers,len(request['manifest']['sources'])):
                    on_unit(job,durable_outcome(cached_outcome if direct else _load_outcome(saved,cancelled=stopped)))
            if on_checkpoint is not None:
                with timing.phase('checkpoint_callback',request['unit_identity'],completion_workers,len(request['manifest']['sources'])):
                    on_checkpoint(job,saved)
            if tools is not None:tools.skip(order[id(job)])
            return dict(working,reference=saved,committed=True,release_safe=False,
                        stage_metric=dict(stage=stage,cache_hit=True,cache_reason='completed_frames' if direct else 'completed_unit_checkpoint',
                            elapsed_ms=round((perf_counter()-started)*1000,3)))
        assets=prepared['assets']
        request=dict(request,input_assets=assets)
        if direct and request.get('frame_cards_only'):
            native_unit.require_marker_learning_transport()
            if postprocess or deferred_io:
                request['marker_learning_transport']='native-frame-card-projection/1'
            else:
                # No tool or IO planner can consume the full findings now.
                from .frame_card_records import AUDIT_FIELDS, FUNCTION_MEASUREMENTS
                request['marker_learning_transport']='native-frame-card-projection/2'
                request['frame_page_columns']=dict(audit=AUDIT_FIELDS,functions=FUNCTION_MEASUREMENTS)
        if config.get('frame_fact_window_ms') is not None and _supports_frame_fact_windows(request,assets):
            request['frame_fact_window_ms']=config['frame_fact_window_ms']
        LOG.warning('stage=frame_fact_route unit=%s kind=%s mode=%s window_ms=%s assets=%d local_copy_assets=%d formats=%s',
            request['unit_identity'],request['kind'],(config.get('jank_detection') or {}).get('mode'),
            request.get('frame_fact_window_ms'),len(assets),sum(bool(row.get('local_copy_identity')) for row in assets),
            ','.join(sorted({str(row.get('format') or 'unknown') for row in assets})))
        append_event(run,run_id=request['manifest']['run_id'],stage=stage,status='running',unit_identity=request['unit_identity'])
        streamed_reference=None
        # Only the input worker's private buffers can be consumed during the call.
        # Keep the input reservation until compute finishes so freeing bytes
        # during investigation does not immediately trigger another prefetch.
        native_options={}
        release_after_analysis=(direct and shared_prefetch is not None and shared_prefetch.contains_job(job)
                and not saved and not deferred_io and _supports_frame_fact_windows(request,assets)
                and (prepared['mixed_copy'] or all(asset.get('local_copy_identity') for asset in assets)))
        # Even a single unit otherwise walks the entire decoded result to
        # estimate its queue weight. Encoded cards get the existing exclusive
        # allowance and expand once, after admission. Immediate readers still
        # need their decoded outcome before the handoff.
        if (direct and request.get('frame_cards_only')
                and not postprocess and not deferred_io and not release_after_analysis):
            native_options['defer_card_decode']=True
        if prepared.get('window_inputs') is not None:
            if retain_inventory and prepared['shared_buffer'] and prepared['window_inputs'][0] is not None:
                # Only the bytes survive the call. The share's read slot was
                # returned when the immutable input finished loading.
                job['inventory_input']=(prepared['window_inputs'][0],prepared.pop('window_lease'))
            native_options['window_inputs']=native_unit.ConsumableInputs(prepared.pop('window_inputs'))
        try:
            with compute(slots) as active_slots, timing.phase('native_execute',request['unit_identity'],active_slots,len(request['manifest']['sources'])):
                request['execution_slots']=active_slots
                LOG.warning('run_id=%s stage=%s status=running unit=%s sources=%d workers=%d',
                    request['manifest']['run_id'],stage,request['unit_identity'],len(request['manifest']['sources']),active_slots)
                if direct:
                    native_request=request
                    if request.get('frame_cards_only'):
                        # Admission bound the contexts and prepared catalogues.
                        # Even nonmatching local_scopes affect operation binding.
                        # Keep the full manifest for checkpoint identity and publication.
                        manifest=request['manifest']
                        policy=native_unit.bound_source_config(manifest['config'])
                        native_manifest=dict(manifest,config=policy)
                        native_manifest.pop('local_tool_status',None)
                        native_request=dict(request,manifest=native_manifest)
                    if postprocess:
                        deferred=dict(native_request,defer_frame_explanations=True)
                        outcome=resources.enter_context(native_unit.execute_owned(deferred,cancelled=stopped,**native_options))
                    else:outcome=native_unit.execute(native_request,cancelled=stopped,**native_options)
                elif checkpoint_stream and not postprocess and not request.get('planning_mode'):
                    outcome=resources.enter_context(native_unit.execute_owned(request,cancelled=stopped,**native_options))
                elif checkpoint_stream and postprocess and not request.get('planning_mode'):
                    outcome=resources.enter_context(native_unit.execute_owned(request,cancelled=stopped,**native_options))
                else:outcome=native_unit.execute(request,cancelled=stopped,**native_options)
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
        finally:
            native_options.clear()
            discard_input(prepared)
        complete_compute()
        if prepared['shared_buffer']:
            # The native call consumed the private bytes. Later IO and frame
            # writers use only the outcome, so refill the copy frontier now.
            shared_prefetch.release_copy(job)
        io_plan=None;io_replies=None;pending_io=[]
        if deferred_io and request['kind']=='trace' and not request.get('planning_mode'):
            from .native_tools import _native
            with compute(1):
                pending_io=_native('io_plan',outcome,stopped)['io']['records']
        if maps is not None and request['kind']=='trace' and not request.get('planning_mode'):
            from .native_io_mapping import resolve
            with timing.phase('io_mapping',request['unit_identity'],completion_workers,len(request['manifest']['sources'])):
                io_plan,io_replies=resolve(outcome,maps,stopped,compute=compute)
        if tools is not None and request['kind']=='trace' and not request.get('planning_mode'):
            def resolve_tool_asset(source_id):
                source=next((row for row in request['manifest']['sources'] if row['source_id']==source_id),None)
                if source is None:raise native_unit.NativeUnitRejected('tool source is outside the native analysis unit')
                prepared,owned=prepare_sources(run,request['unit_identity'],[source],
                    max_trace_bytes=config['budgets']['max_trace_bytes'],
                    event_names=(config.get('present_fence',{}).get('adapter') or {}).get('event_names',[]),
                    trace_conversion=config.get('trace_conversion'),trace_streamer=config.get('trace_streamer'),
                    cancelled=stopped,lifecycle=lifecycle)
                working['sources'].extend(owned)
                return prepared[0]
            with timing.phase('tool_transport',request['unit_identity'],completion_workers,len(request['manifest']['sources'])):
                outcome=tools.run(order[id(job)],outcome,assets,resolve_asset=resolve_tool_asset,io_replies=io_replies)
        elif tools is not None:tools.skip(order[id(job)])
        elif io_plan is not None:
            from .native_tools import _native
            with compute(1), timing.phase('io_mapping_apply',request['unit_identity'],completion_workers,len(request['manifest']['sources'])):
                outcome=_native('apply',outcome,stopped,plan=io_plan,
                    replies=dict(plan_identity=io_plan['plan_identity'],codrax=[],io=io_replies))
        # The durable result owns the applied fields; do not retain a second
        # IO occurrence plan while writing a potentially large checkpoint.
        io_plan=None;io_replies=None
        if direct and isinstance(outcome,native_unit.NativeOwnedOutcome):
            reacquire=getattr(complete_compute,'reacquire',None)
            with reacquire() if reacquire is not None else nullcontext(min(completion_workers,completion_limit)) as local_slots:
                with compute(local_slots) as final_slots, timing.phase('finalize_frame_results',request['unit_identity'],final_slots,len(request['manifest']['sources'])):
                    outcome=outcome.finalize_frames(native_request['manifest'],stopped,
                        card_projection=bool(request.get('frame_cards_only')),execution_slots=final_slots)
        if release_after_analysis and str(_execution_status(outcome['analysis'])).lower() in ('succeeded','completed','pass'):
            check()
            with timing.phase('shared_copy_release',request['unit_identity'],0,len(assets)):
                shared_prefetch.release_copy(job)
        diagnostics=outcome.get('diagnostics') if isinstance(outcome,(dict,native_unit.NativeOwnedOutcome)) else None
        source_diagnostics=diagnostics.get('source_diagnostics',[]) if isinstance(diagnostics,dict) else []
        for row in source_diagnostics if isinstance(source_diagnostics,list) else []:
            if not isinstance(row,dict) or not isinstance(row.get('diagnostics'),dict):continue
            decoding=row['diagnostics'].get('event_decoding') or {}
            if not isinstance(decoding,dict):continue
            if decoding.get('status')=='measured':
                LOG.warning('run_id=%s stage=native_sys_decode source=%s mode=%s scanned=%s payload=%s header_only=%s',
                    request['manifest']['run_id'],row.get('source_id'),decoding.get('mode'),
                    decoding.get('records_scanned'),decoding.get('payload_attempts'),decoding.get('header_only_attempts'))
        owned_resources=resources.pop_all()
        def persist():
            nonlocal outcome,pending_io
            # The writer runs on a different thread. Share its connection across
            # cancellation checks, keeping a fresh lease SELECT for every check.
            with owned_resources,getattr(guard,'lease_reads',nullcontext)():
                from .io_writers import disk_writer
                target=artifact_directory(run,'completed-frames',unit=request['unit_identity']) if direct else root
                if direct and request.get('frame_cards_only'):
                    from .frame_card_records import prepare
                    reacquire=getattr(complete_compute,'reacquire',None)
                    if isinstance(outcome,bytes):
                        check()
                        with reacquire(maximum=1) if reacquire is not None else nullcontext(1) as decode_slots:
                            with compute(decode_slots), timing.phase('frame_card_decode',request['unit_identity'],decode_slots,len(request['manifest']['sources'])):
                                # Replace the queue reference before json.loads
                                # expands the text into the live finding tree.
                                outcome=native_unit.frame_card_text(outcome)
                                outcome=native_unit.decode_frame_cards(outcome,stopped)
                    if '_native_marker_learning' not in outcome:
                        raise native_unit.NativeUnitRejected('native marker learning transport missing from completed unit')
                    prepared=outcome.pop('_native_marker_learning')
                    with disk_writer(run,run,stopped):
                        (marker_profiles or record_marker_profiles)(dict(outcome['analysis'],_native_marker_learning=prepared))
                    del prepared
                    # Python projection is serial. It must neither hold a disk
                    # writer turn nor reserve the unit's original source grant.
                    with reacquire(maximum=1) if reacquire is not None else nullcontext(1) as projection_slots:
                        with compute(projection_slots), timing.phase('frame_card_projection',request['unit_identity'],projection_slots,len(request['manifest']['sources'])):
                            outcome=prepare(outcome,request['manifest'])
                            if forecast is not None:
                                working['forecast_rows']=forecast.project(outcome['analysis'])
                            # Path-only version plans have no digest. Publish the original download
                            # receipt with the source, leaving the frozen plan and checkpoint key intact.
                            downloads={s['source_id']:s['sha256'] for s in working['sources']
                                       if s.get('acquired_ref') and s.get('sha256')}
                            if downloads:
                                for source in outcome['analysis']['sources']:
                                    if not source.get('sha256') and source['source_id'] in downloads:
                                        source['sha256']=downloads[source['source_id']]
                with disk_writer(run,target,stopped,request['unit_identity']):
                    if direct:
                        from . import completed_frames as frame_store
                        if pending_io:
                            by_observation={}
                            for item in pending_io:
                                if str(item['raw_identity']['dev'])=='0:0':continue
                                slim=dict(source_id=item['source_id'],raw_identity=item['raw_identity'])
                                for occurrence in item.get('occurrences',[]):
                                    by_observation.setdefault(occurrence['observation_id'],{})[item['conversion_id']]=slim
                            for row in outcome['analysis']['findings']:
                                row['io_path_requests']=list(by_observation.get(row['observation_id'],{}).values())
                            pending_io=None
                        with timing.phase('completed_frames_write',request['unit_identity'],0,len(request['manifest']['sources'])):
                            reference=frame_store.save(run,request,outcome,guard,stopped)
                    elif streamed_reference is None:
                        with timing.phase('checkpoint_write',request['unit_identity'],0,len(request['manifest']['sources'])):
                            if isinstance(outcome,native_unit.NativeOwnedOutcome):
                                owned=outcome
                                reference,outcome=_save_native_checkpoint(root,request,guard,stopped,producer=owned.write_checkpoint)
                                owned.close()
                            else:reference=_save_outcome(root,request,outcome,guard,stopped)
                    else:reference=streamed_reference
                    memory.mark("result_saved_result_retained")
                    return dict(working,reference=reference,committed=True,
                                stage_metric=dict(stage=stage,cache_hit=False,
                                    cache_reason='computed_after_incomplete_checkpoint' if saved else 'computed_after_missing_checkpoint',
                                    elapsed_ms=round((perf_counter()-started)*1000,3)),
                                release_safe=str(_execution_status(outcome['analysis'])).lower() in ('succeeded','completed','pass'))
        try:pending=writers.submit(outcome,persist,unit=request['unit_identity'])
        except BaseException:
            owned_resources.close();raise
        if on_unit is None and on_checkpoint is None:return pending
        # Ordered callbacks may wait for a predecessor. Never run them on a
        # bounded writer pool or while holding its device slot: later callbacks
        # could otherwise prevent that predecessor from being written at all.
        from concurrent.futures import wait
        try:
            while not pending.done():wait([pending],timeout=.1);check()
            result=pending.result()
        except BaseException as error:
            from ..failure_diagnostics import preserve_failure
            with preserve_failure(error,'completion_writer_drain'):pending.result()
            raise
        check()
        reference=result['reference']
        if on_unit is not None:
            on_unit(job,durable_outcome(_load_outcome(reference,cancelled=stopped) if checkpoint_stream and not direct else outcome))
        if on_checkpoint is not None:
            with timing.phase('checkpoint_callback',request['unit_identity'],completion_workers,len(request['manifest']['sources'])):
                on_checkpoint(job,reference)
        result['stage_metric']['elapsed_ms']=round((perf_counter()-started)*1000,3)
        return result
    def prepare(job,slots,complete_compute,prepared):
        from ..memory_observation import MemoryObservation
        memory=MemoryObservation('native_job',job['request']['unit_identity'])
        memory.mark('before_prepare')
        timing.start_unit(job)
        try:
            with getattr(guard,'lease_reads',nullcontext)(),ExitStack() as resources:
                result=prepare_impl(job,slots,memory,complete_compute,resources,prepared)
        except BaseException:
            timing.finish_unit(job,failed=True)
            memory.mark('job_scope_failed')
            raise
        finally:
            discard_input(prepared)
        memory.mark('job_locals_released')
        def completed(future):
            timing.finish_unit(job,failed=future.exception() is not None)
        if hasattr(result,'add_done_callback'):result.add_done_callback(completed)
        else:timing.finish_unit(job)
        return result
    def release(value):
        from ..memory_observation import MemoryObservation
        memory=MemoryObservation('native_job',value.get('unit_id'))
        memory.mark('before_source_release')
        try:
            return release_sources(run,value,lifecycle)
        finally:
            memory.mark('source_release_finished')
    def needs_preparation(job):
        request=job['request']
        if direct and resume:
            if id(job) in verified_replays:return False
            from . import completed_frames as frame_store
            completed,_=frame_store.load(run,request,tokens='none')
            if completed is not None:
                if on_unit is None:
                    verified_replays[id(job)]=frame_store.reference(run,request,completed)
                return False
        saved=None if direct else _saved(root,request,resume=resume)
        if saved and (stage=='fragment_inventory' or not any(_source_snapshot_error(row) for row in request['manifest']['sources'])):
            # Recovery resolves its own durable assets once inside prepare.
            # Do not decode a large checkpoint again merely to speculate IO.
            return False
        previous=request.get('continuation',{}).get('previous') or {}
        recovered=previous.get('assets') or []
        needed={row['source_id'] for row in request['manifest']['sources']}
        return not (recovered and {row.get('source_id') for row in recovered}==needed and
                    all(Path(row['path']).is_file() for row in recovered))
    from .io_writers import CompletionWriters
    with timing,ExitStack() as stack:
        writers=stack.enter_context(CompletionWriters(run,stopped))
        if directory_io:
            from .io_converter import DirectoryMaps
            native_unit.require_io_mapping()
            sources=[source for job in trace_jobs if id(job) not in verified_replays
                     for source in job['request']['manifest']['sources']]
            with timing.phase('io_map_load','run',1,len(sources)):
                maps=DirectoryMaps(run,sources,io_config,cancelled=stopped)
            LOG.warning('stage=io_map_load status=completed run_id=%s directories=%d errors=%d',
                run.name,len(maps.maps),len(maps.errors))
        prefetch_factory=getattr(lifecycle,'prefetch',None)
        acquisition_needed={id(job):any(row.get('acquisition_ref') for row in job['request']['manifest']['sources']) and needs_preparation(job) for job in jobs} if prefetch_factory else {}
        prefetch=(stack.enter_context(prefetch_factory(jobs,workers,check,lambda job:acquisition_needed[id(job)]))
                  if prefetch_factory is not None else None)
        ordered_followup=tools is not None or on_unit is not None or on_checkpoint is not None
        def raw_result_job(job):
            sources=job['batch']['sources']
            return (tools is None and (direct or stage=='fragment_inventory') and sources
                    and all(row.get('size_bytes') and native_raw_format(row) in ('openharmony_sys','text_ftrace')
                            for row in sources))
        def prepare_private_input(job):
            sources=job['batch']['sources']
            return (not any(row.get('acquisition_ref') for row in sources)
                    and (raw_result_job(job) or any((row.get('file_identity') or {}).get('kind')=='immutable_shared/1'
                                                   for row in sources)))
        if lifecycle is None and any(map(prepare_private_input,jobs)):
            from .case_working_set import WorkingSetPrefetch
            shared_prefetch=WorkingSetPrefetch(
                run,jobs,workers if parallel else 1,check,lambda job:prepare_private_input(job) and needs_preparation(job),
                ordered=not parallel or workers==1 or ordered_followup)
            window_jobs=[job for job in jobs if shared_prefetch.contains_job(job)
                         and (job['request'].get('frame_fact_window_ms') or raw_result_job(job))]
            if window_jobs and run_storage(run).get('window_input_mode')=='mapped':
                LOG.warning('stage=window_input_admission mode=mapped buffered_units=0 mapped_units=%d',len(window_jobs))
            elif window_jobs:
                observed=admission_memory_status(run,workers)
                available=observed['available_bytes']
                if observed['budget_bytes'] is not None and observed['memory_sample_complete']:
                    available=min(available,observed['budget_bytes']-observed['uss_bytes'])
                # Reserve half the observed headroom for indexes, facts and computation.
                window_capacity=max(0,available//2)
                maximum=config['budgets']['max_trace_bytes']
                from perfsage.trace_streamer import executable
                for job in window_jobs:
                    if 'inventory_inputs' in job:
                        shared_prefetch.prefer_buffer(job)
                        continue
                    sources=job['batch']['sources']
                    sizes=[row.get('size_bytes') for row in sources]
                    weight=sum(size for size in sizes if size is not None and 0<size<=maximum)
                    buffered=(raw_result_job(job) and all(size and 0<size<=maximum for size in sizes)
                              and (not any(row.get('format')=='openharmony_sys' for row in sources)
                                   or executable(config.get('trace_streamer')) is None))
                    if (buffered and direct and job['request'].get('frame_fact_window_ms') and len(sources)==2
                            and all((row.get('file_identity') or {}).get('kind')=='immutable_shared/1' for row in sources)):
                        options=sorted({n for n in sizes if n<=window_capacity},reverse=True)
                        if weight>window_capacity and options:weight=options.pop(0)
                        single_source_sizes[id(job)]=options
                    if 0<weight<=window_capacity:
                        window_reservations[id(job)]=weight
                        if buffered:shared_prefetch.prefer_buffer(job)
                # Keep at most one already admitted wave. Large inventories
                # must not grow a run-wide Trace cache while planning.
                retain_inventory=(stage=='fragment_inventory' and jobs[0].get('reuse_inventory',False)
                    and len(shared_prefetch.buffer_candidates)==len(jobs)
                    and sum(window_reservations.values())<=window_capacity)
                LOG.warning('stage=window_input_admission capacity_bytes=%d buffered_units=%d mapped_units=%d',
                    window_capacity,len(window_reservations),len(window_jobs)-len(window_reservations))
            stack.enter_context(shared_prefetch)
        def sources_ready(job):
            return ((prefetch is None or prefetch.ready(job))
                    and (shared_prefetch is None or shared_prefetch.ready(job)))
        def retire_sources(job):
            if prefetch is not None:prefetch.release(job)
            if shared_prefetch is not None and shared_prefetch.contains_job(job):shared_prefetch.release(job)
            if forecast is not None and 'forecast_result' in job:
                forecast.completed(order[id(job)],*job.pop('forecast_result'))
        # Spend a bulk lease on independent units before nested source loading.
        # Most unit stages run on the calling thread; reserving four workers
        # throughout execute limited a 32-worker batch to eight such stages.
        # Pass the same allowance to C++ so its inner pools cannot oversubscribe.
        # With ready backlog, reserve one slot per eight sources (at most four)
        # before distributing spare permits. This admits more independent
        # units without flattening large and small units to the same minimum.
        # The existing ready-first allocator still fills up to eight slots
        # when the tail has room. Running grants never change or exceed the lease.
        minimums={id(job):min(compute_workers,4,max(1,(len(job['batch']['sources'])+7)//8))
                  if parallel else 1 for job in jobs}
        slot_limits={id(job):min(compute_workers,8,max(1,len(job['batch']['sources']))) if parallel else min(compute_workers,8) for job in jobs}
        job_slots=max(slot_limits.values(),default=1 if parallel else 4)
        completed=stack.enter_context(prepared_batches(jobs,compute_workers,prepare,release,check,
            parallel=parallel,byte_capacity=lifecycle.residency_limit if lifecycle is not None else window_capacity,
            prepared_weight=(lambda job:window_reservations.get(id(job),0)) if window_capacity is not None else None,
            max_job_slots=job_slots,completion_slots=1,can_admit=can_admit,run_id=run.name,
            completion_slot_limit=completion_limit,
            memory_status=lambda:admission_memory_status(run,workers),
            slot_limit=lambda job:slot_limits[id(job)],
            minimum_slots=lambda job:minimums[id(job)],deferred_completion=True,
            input_prepare=prepare_input,input_workers=input_workers,discard_input=discard_input,
            ready_slots=parallel,share_pending=parallel and direct,
            # Computing ready successors does not reorder tool budget grants.
            # Reserve the missing head's permits, prepare thread and raw bytes.
            ready_bypass=parallel and compute_workers>1,
            ordered_followup=ordered_followup,
            ready=sources_ready,retire=retire_sources,ordered=False))
        completed_references={};completed_metrics={}
        try:
            for job,working in completed:
                check();completed_references[order[id(job)]]=working['reference']
                if forecast is not None:
                    # The scheduler retires the source lease after yielding this result.
                    job['forecast_result']=(working['reference'],working.get('forecast_rows'))
                if stage_metrics is not None:completed_metrics[order[id(job)]]=working['stage_metric']
                append_event(run,run_id=working['manifest']['run_id'],stage=stage,status='completed',
                             finished=len(completed_references),total=len(jobs),unit_identity=working['unit_id'])
                LOG.warning('run_id=%s stage=native_unit status=completed progress=%d/%d unit=%s',
                    working['manifest']['run_id'],len(completed_references),len(jobs),working['unit_id'])
            references=[completed_references[index] for index in range(len(jobs))]
        finally:
            abort.set()
            if stage_metrics is not None:stage_metrics.extend(completed_metrics[index] for index in sorted(completed_metrics))
            if prefetch is not None:prefetch.stop.set()
            if shared_prefetch is not None:shared_prefetch.stop.set()
    _check(cancelled)
    return references


def _reduce(manifest, references, fingerprint, implementation, *, cancelled, kind='trace', excluded=(), extra=None, history_summary=None, workers=1, workspace=None,streamed=False,output_profile=None,compute_admission=None):
    from ..runtime_storage import analysis_manifest
    manifest=analysis_manifest(manifest)
    from ..memory_observation import MemoryObservation
    memory=MemoryObservation('native_reduce',manifest['run_id'])
    memory.mark('before_reduce')
    # Runtime stage allocation, within the existing lease. Preserve invalid
    # values for the native lease validator rather than silently accepting them.
    slots=min(workers,2) if type(workers) is int and 0<workers<2**63 else workers
    if compute_admission is not None:slots=min(slots,compute_admission.capacity)
    request=dict(schema='native-analysis-unit-reduce/1', receipts=references, execution_slots=slots,
                 frozen_input=dict(manifest=manifest, kind=kind, analysis_fingerprint=fingerprint,
                                   implementation=implementation, excluded_sources=list(excluded)))
    if output_profile is not None:request['frozen_input']['output_profile']=output_profile
    if workspace is not None:request['reduction_workspace']=str(Path(workspace).resolve())
    if extra:request['frozen_input'].update(extra)
    if history_summary is not None:request['frozen_input']['history_summary_input']=history_summary
    from .phase_progress import PhaseProgress
    checkpoint_bytes=sum(row['bytes'] for row in references if type(row.get('bytes')) is int and row['bytes']>=0)
    total_traces=len({row['source_id'] for row in manifest.get('sources',[])})
    completed_traces=len({row['source_id'] for ref in references for row in ref.get('source_identities',[])})
    from .native_preview_projection import PreviewRows
    rows=PreviewRows(directory=workspace) if streamed and kind=='trace' else None
    try:
        with PhaseProgress('native_reduce',heartbeat_seconds=None,run_id=manifest['run_id'],
                stage_index=2,stage_total=3,units=len(references),checkpoint_bytes=checkpoint_bytes,
                completed_units=len(references),completed_traces=completed_traces,total_traces=total_traces,
                verified_units=0,reduced_units=0,total_units=len(references)) as progress:
            def permit():
                return compute_admission.acquire(slots,lambda:_check(cancelled)) if compute_admission is not None else nullcontext(slots)
            if streamed:
                options={'findings':rows} if rows is not None else {}
                if compute_admission is not None:options['compute']=permit
                result=native_unit.reduce_streamed(request,workspace=workspace,cancelled=cancelled,progress=progress.observe,**options)
            else:
                with permit() as granted:
                    request['execution_slots']=granted
                    result=native_unit.reduce(request,cancelled=cancelled,progress=progress.observe)
        memory.mark('reduction_returned')
        if not isinstance(result,dict):raise native_unit.NativeUnitRejected('native reduction returned a non-object calculation')
        if rows is not None and result.get('findings') is not rows:rows.close()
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
        memory.mark('result_projection_complete')
        return result
    except BaseException:
        if rows is not None:rows.close()
        raise


def _close_findings(result):
    rows=result.get('findings')
    close=getattr(rows,'close',None)
    if close:close()


def run_trace(context, *, load_history, publish, resume=False, capture_case_receipt=False,cancelled=None,forecast=None):
    """Finalize each case natively, then publish its completed frame records."""
    from .case_batches import source_batches, batch_metrics
    from .importer import partition_parse_sources
    native_unit.available_library()
    implementation=native_unit.implementation_identity()
    run=context.run; manifest=context.manifest; fingerprint=context.analysis_fingerprint
    admitted, excluded=partition_parse_sources(manifest['sources'], context.config.get('trace_conversion'))
    batches=source_batches(admitted, manifest.get('local_scopes') or [], context.config.get('trace_conversion'))
    # One immutable metric-location index per run: every per-source and per-batch
    # lookup below reuses it instead of rebuilding the metric catalog per unit.
    from .metric_locations import MetricLocationIndex
    metric_records=manifest.get('metrics',[])
    metric_index=MetricLocationIndex(metric_records)
    # Unlabelled MAD selection and its representative budget are run-wide.
    # Inventory and global planning precede the original bounded case units;
    # never keep every Trace's parsed Store alive to calculate a threshold.
    unlabelled=(context.config.get('jank_detection',{}).get('mode')=='external' and
                context.config.get('inputs',{}).get('unlabelled_fallback') is not False and
                any(not batch_metrics(metric_records,[source],index=metric_index) for source in admitted))
    has_baseline=any(row.get('side')=='baseline' for row in admitted)
    if not has_baseline:
        batches=[dict(batch, sources=batch['sources'][offset:offset+context.workers])
                 for batch in batches if not batch['case_identities']
                 for offset in range(0, len(batch['sources']), context.workers)] + [
                     batch for batch in batches if batch['case_identities']]
        order={row['source_id']: index for index, row in enumerate(admitted)}
        batches.sort(key=lambda batch: min(order[row['source_id']] for row in batch['sources']))
    from .delivery_control import delivery_policy,computation_check,DeliveryCutoffReached,recover_committed
    policy=delivery_policy();delivery_excluded=[];stop_reason=None
    def check():
        if cancelled is not None and cancelled():
            raise native_unit.NativeUnitCancelled('task cancelled or lease no longer owned')
        _raise_if_cancelled(run, 'native_unit')
    check_compute=computation_check(check,run,context.workers,policy)
    admission=getattr(context,'compute_admission',None)
    compute_options=dict(compute_admission=admission) if admission is not None else {}
    if context.source_lifecycle is not None:
        from .case_scheduler import resident_batch_bytes
        for batch in batches:
            check()
            resident_batch_bytes(batch['sources'],context.source_lifecycle.residency_limit)
    jobs=[]; references=[];marker_counts={};marker_mutex=Lock()
    def collect_markers(analysis):
        prepared=prepare_marker_profiles(analysis)
        with marker_mutex:
            for row in prepared:marker_counts[row[0]]=row
    gate=PublicationGate(run.parent, run.name, filename='native-execution.lock')
    with gate.hold(timeout_seconds=0),check_compute:
        marker_history=freeze_marker_history(run)
        fragment_plan=None;planning_assets={};planning_metrics=[];stage_metrics=[]
        inventory_jobs=[]
        try:
            check_compute()
            if unlabelled:
                reuse_inventory=(not resume and context.source_lifecycle is None
                    and len(admitted)<=context.workers and context.config.get('frame_fact_window_ms') is not None
                    and all((source.get('file_identity') or {}).get('kind')=='immutable_shared/1' for source in admitted))
                for source in admitted:
                    part=dict(manifest,sources=[source],metrics=batch_metrics(metric_records,[source],index=metric_index))
                    identity=stable_id('fragment-inventory',[fingerprint,source['source_id']])
                    request=_request(part,identity,fingerprint,implementation,output_profile='report')
                    request['planning_mode']='fragment_inventory'
                    inventory_jobs.append(dict(batch=dict(sources=[source]),request=request,reuse_inventory=reuse_inventory))
                catalogues=_execute_jobs(run,inventory_jobs,context.config,context.workers,
                    context.publication_guard,lambda:(check_compute() or False),resume=resume,
                     lifecycle=context.source_lifecycle,can_admit=lambda:sample_memory_headroom(context.run,context.workers),stage_metrics=planning_metrics,**compute_options)
                check_compute()
                planning_started=perf_counter()
                with admission.acquire(1,check_compute) if admission is not None else nullcontext():
                    fragment_plan=native_unit.plan_fragments(dict(schema='native-fragment-plan-request/1',
                        catalog_refs=catalogues,budgets=context.config['budgets'],
                        work_directory=str(run/'native-fragment-planning')),cancelled=lambda:(check_compute() or False))
                planning_metrics.append(dict(stage='fragment_global_plan',
                    elapsed_ms=round((perf_counter()-planning_started)*1000,3),cache_hit=False))
                if fragment_plan.get('schema')!='native-fragment-plan/1':
                    raise native_unit.NativeUnitRejected('native fragment planner omitted its plan identity')
                fenced_json(run/'native-fragment-plan.json',fragment_plan,context.publication_guard,check_compute,ensure_ascii=False)
                for reference in catalogues:
                    for asset in _load_outcome(reference)['continuation'].get('assets',[]):
                        planning_assets[asset['source_id']]=asset
            retained={job['batch']['sources'][0]['source_id']:job for job in inventory_jobs if 'inventory_input' in job}
            for batch in batches:
                unit_id=stable_id('case-batch', [fingerprint, [row['source_id'] for row in batch['sources']]])
                part=dict(manifest, sources=batch['sources'], metrics=batch_metrics(metric_records, batch['sources'], index=metric_index),
                          **marker_history)
                if fragment_plan is not None:part['fragment_plan']=fragment_plan
                request=_request(part, unit_id, fingerprint, implementation,output_profile='report')
                if (has_baseline and context.config.get('frame_platform')=='auto' and
                        len({source['side'] for source in batch['sources']})==1):
                    request['unpaired_execution']=1
                # Each bounded case finishes native producers before its
                # completed frame records are transported and published.
                request['final_frame_results']=True
                request['frame_cards_only']=True
                assets=[planning_assets[source['source_id']] for source in batch['sources']
                        if source['source_id'] in planning_assets]
                # Inventory can return native_facts. A frame-window job requires
                # the original SYS/text sources for its native catalogue scan.
                windowed=(context.config.get('frame_fact_window_ms') is not None
                          and _supports_frame_fact_windows(request,batch['sources']))
                if len(assets)==len(batch['sources']) and (not windowed or _supports_frame_fact_windows(request,assets)):
                    request['continuation']=dict(previous=dict(assets=assets))
                job=dict(batch=batch,request=request)
                if windowed and not assets and retained and all(source['source_id'] in retained for source in batch['sources']):
                    job['inventory_inputs']=[retained[source['source_id']] for source in batch['sources']]
                jobs.append(job)

            stage_metrics=list(planning_metrics)
            predicting=forecast is not None and forecast.start(batches,implementation)
            references=_execute_jobs(run,jobs,context.config,context.workers,context.publication_guard,
                lambda: (check_compute() or False),resume=resume,lifecycle=context.source_lifecycle,
                parallel=manifest.get('cache_scope')=='run',can_admit=lambda:sample_memory_headroom(context.run,context.workers),stage_metrics=stage_metrics,checkpoint_stream=True,marker_profiles=collect_markers,
                **({'forecast':forecast} if predicting else {}),**compute_options)
            if predicting:
                forecast.end_preanalysis()
            check_compute.finish()
        except DeliveryCutoffReached as stop:
            check()
            stop_reason=stop.reason
            from . import completed_frames as frame_store
            references,delivery_excluded=recover_committed(run,jobs,admitted,reason=stop.reason,
                load_reference=frame_store.committed_reference)
            excluded=list(excluded)+delivery_excluded
            LOG.warning('run_id=%s stage=delivery_cutoff completed_units=%d unprocessed_sources=%d',
                run.name,len(references),len(delivery_excluded))
        finally:
            for job in jobs:job.pop('inventory_inputs',None)
            for job in inventory_jobs:
                if 'inventory_input' in job:job.pop('inventory_input')[1].close()
            check_compute.close()
        check()
        with PhaseProgress('analysis_finalize',heartbeat_seconds=None,run_id=run.name,
                phase='publication_guard',units=len(references)) as progress,ExitStack() as staged:
            check()
            progress.observe(dict(phase='write_unit_order'))
            commits=[staged.enter_context(prepared_json(run/'native-unit-order.json', dict(schema='native-analysis-unit-order/1',
                        analysis_fingerprint=fingerprint, implementation=implementation, receipts=references,
                        marker_history_sha256=hashlib.sha256(_encode(marker_history)).hexdigest(),
                        fragment_plan_sha256=(hashlib.sha256(_encode(fragment_plan)).hexdigest()
                                              if fragment_plan is not None else None)),check,ensure_ascii=False))]
            if capture_case_receipt:
                progress.observe(dict(phase='write_case_receipts'))
                commits.append(staged.enter_context(prepared_json(run/'case-receipts.json', dict(schema='native-analysis-unit-order/1',
                            analysis_fingerprint=fingerprint, implementation=implementation, receipts=references),check,ensure_ascii=False)))
            with context.publication_guard():
                check()
                for commit_index in commits:commit_index()
        from .frame_card_records import SCHEMA
        reduction_manifest=dict(manifest,frame_card_schema=SCHEMA,**marker_history)
        if fragment_plan is not None:reduction_manifest['fragment_plan']=fragment_plan
        result=compose_frame_report(reduction_manifest, references, fingerprint, implementation,
                       lease_reads=getattr(context.publication_guard,'lease_reads',nullcontext),
                       cancelled=lambda: (check() or False), excluded=excluded,workers=context.workers,**compute_options)
        try:
            result['elapsed_ms']=round((perf_counter()-context.started)*1000, 3)
            result['stage_metrics']=stage_metrics
            if policy or delivery_excluded:result['delivery']=dict(policy,completed_units=len(references),
                unprocessed_sources=len(delivery_excluded),cutoff_reached=stop_reason=='delivery_deadline',stop_reason=stop_reason)
            result['case_batch_execution']=dict(batches=len(jobs),completed=len(references),
                boundary='test_case_name+test_case_execution_id',external_inputs_deleted=False)
            with PhaseProgress('analysis_publish',heartbeat_seconds=None,run_id=run.name,
                    phase='marker_profiles') as progress:
                record_marker_profiles(result)
                progress.observe(dict(phase='marker_statistics'))
                from perfsage.frame_marker_statistics import FrameMarkerStatistics,default_statistics_path
                FrameMarkerStatistics(default_statistics_path()).observe_prepared(list(marker_counts.values()))
                # Embedded callbacks may retain the independently owned rows. The
                # formal publisher replaces them with saved references and closes.
                progress.observe(dict(phase='publish_report'))
                return publish(result,None)
        except BaseException:
            _close_findings(result)
            raise


def publish_receipts(context,receipts,batch_count,*,load_history,publish,excluded=()):

    """Existing derived shards are data inputs to native reduction, never Python recomputation."""


    implementation=native_unit.implementation_identity()
    references=list(receipts)
    if any(row.get('schema')!='completed-frame-result-reference/1' for row in references):
        raise native_unit.NativeUnitRejected('batch publication requires completed frame results; legacy unit checkpoints must be recomputed')
    result=compose_frame_report(context.manifest,references,context.analysis_fingerprint,implementation,
        cancelled=lambda:cancellation_requested(context.run),excluded=excluded,workers=context.workers)

    try:
        result['elapsed_ms']=round((perf_counter()-context.started)*1000,3)
        result['case_batch_execution']=dict(batches=batch_count,completed=len(references),
            boundary='test_case_name+test_case_execution_id',external_inputs_deleted=False)
        return publish(result,None)
    except BaseException:
        _close_findings(result)
        raise


