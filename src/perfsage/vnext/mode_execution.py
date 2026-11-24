"""Window and startup application orchestration over the shared native executor."""
from contextlib import nullcontext
from hashlib import sha256
from pathlib import Path
from threading import Lock
from perfsage import native_unit
from perfsage.report_recovery import atomic_json,fenced_json
from .contracts import stable_id
from .task_publication import PublicationGate
from .execution_control import check_cancelled as _check
from .native_checkpoints import _document, _saved, _sources_identity
from .native_execution import _request, _execute_jobs, _reduce
from .run_store import read_json
from .run_admission import create_run
from .run_publication import publish_mode_result
from .history_snapshots import freeze_history, history_reduction_input, history_order_identity
from .delivery_control import delivery_policy,computation_check,DeliveryCutoffReached,recover_committed


def _window_source_aliases(input_rows, prepared):
    """Bind acquired assets to validated original locations, never guessed names."""
    originals = {row['row']: row['trace'] for row in input_rows}
    keys = {trace: sha256(trace.encode('utf8')).hexdigest()[:16]
            for trace in dict.fromkeys(originals.values())}
    aliases = {}; acquired = {}; seen = set()
    for row in prepared:
        identity = row.get('row')
        trace = originals.get(identity)
        path = row.get('local_trace')
        if (trace is None or identity in seen or row.get('trace_key') != keys[trace]
                or not isinstance(path, str) or not path
                or (trace in acquired and acquired[trace] != path)):
            raise native_unit.NativeUnitRejected('window acquisition source mapping is missing or ambiguous')
        seen.add(identity); acquired[trace] = path
        locations = aliases.setdefault(path, {})
        locations[trace] = None
    if seen != originals.keys():
        raise native_unit.NativeUnitRejected('window acquisition source mapping is missing or ambiguous')
    return {path: list(locations) for path, locations in aliases.items()}


def run_rows(rows, workspace, *, kind, configuration, workers, cancelled=lambda: False,
             publication_guard=nullcontext, resume=True, on_batch=None, on_batch_checkpoint=None,on_result=None,
             completed_batches=None, completed_records=None, on_record=None, on_progress=None,
             download_workers=None, allow_partial=False,summary_model=None,legacy_startup_agent=False,registered_digests=None,runtime_storage=None,compute_admission=None):
    """Acquire and freeze inputs before running the selected analysis policy."""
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
    policy=delivery_policy()
    acquire_check=computation_check(lambda:_check(cancelled),run,workers,policy)
    gate=PublicationGate(run.parent, run.name, filename='native-execution.lock')
    with gate.hold(timeout_seconds=0):
        prepared=acquire_traces(input_rows, run/'trace-downloads', workers=workers if download_workers is None else download_workers,
                                max_bytes=int(config['budgets']['max_trace_bytes']),
                                cancelled=(lambda:(acquire_check() or False)) if allow_partial else cancelled,
                                allow_partial=allow_partial)
        aliases=_window_source_aliases(input_rows,prepared)
        known=dict(registered_digests or {})
        for row in prepared:
            checksum=row.pop('trace_sha256',None)
            if checksum:known[row['local_trace']]=checksum
        by_path={}
        for row in prepared: by_path.setdefault(row['local_trace'], []).append(row)
        # Preserve source/input row order. Native reduction restores window order.
        failures={row['local_trace']:row for row in prepared if row.get('acquisition_error')}
        valid_paths=[path for path in by_path if path not in failures]
        frozen_path=run/'native-mode-import.json'
        prior=_document(frozen_path) if frozen_path.is_file() else None
        # Older window tasks registered shared-file keys but froze content
        # digests at import. Reuse those saved identities on recovery.
        known.update({source['path']:source['sha256'] for source in
            (prior or {}).get('manifest',{}).get('sources',[]) if source.get('sha256')})
        sources=([row.to_dict() for row in scan(valid_paths, workers=workers,
                 max_bytes=int(config['budgets']['max_trace_bytes']), trace_conversion=config.get('trace_conversion'),
                 verified_sha256=known)]
                 if valid_paths else [])
        sources.extend(dict(source_id=stable_id('unavailable-window-source',path),path=path,format='text_ftrace',
            side='target',status='failed',error=row['acquisition_error'],error_code=row['acquisition_error_code'])
            for path,row in failures.items())
        source_order={path:index for index,path in enumerate(by_path)}
        sources.sort(key=lambda source:source_order[source['path']])
        # Freeze the same bound rows in the aggregate manifest and per-source
        # requests; the reducer validates these identities byte-for-byte.
        identities={source['path']:source['source_id'] for source in sources}
        prepared=[dict(row,source_id=identities[row['local_trace']]) for row in prepared]
        from .optimization_evidence_input import freeze_sources,evidence_identities
        freeze_sources(run,sources,config.get('source_contexts'),cancelled=cancelled,
            aliases=aliases)
        evidence=evidence_identities(sources)
        fingerprint=stable_id('native-window-input', dict(rows=input_rows, kind=kind, configuration=config,
                             **({'frame_end_admission':'exclude-earlier-source-window-half-open/1'} if kind=='fence-gap' else {}),
                             **({'optimization_evidence':evidence} if evidence else {}),
                             sources=_sources_identity(sources)))
        manifest=dict(run_id=run.name, sources=sources, config=config, metrics=[], local_scopes=[], window_rows=prepared)
        if runtime_storage:manifest['_runtime_storage']=runtime_storage
        def freeze_inputs():
            _freeze_mode_inputs(run,kind,input_rows,manifest,fingerprint,identities,publication_guard,prior)
        if kind=='startup' and (legacy_startup_agent or config.get('analysis_intensity')=='high'):
            freeze_inputs()
            from .startup_agent import analyze
            result=analyze(manifest,run,workers=workers,cancelled=cancelled,
                publication_guard=publication_guard,resume=resume,legacy=legacy_startup_agent,compute_admission=compute_admission)
        else:
            result=_run_native_mode(run,manifest,fingerprint,implementation,kind,workers,cancelled,
                publication_guard,resume,on_batch=on_batch,on_batch_checkpoint=on_batch_checkpoint,
                completed_batches=completed_batches,completed_records=completed_records,
                on_record=on_record,on_progress=on_progress,summary_model=summary_model,freeze_inputs=freeze_inputs,compute_admission=compute_admission)
        publish_mode_result(run,result,kind,publication_guard,cancelled,
            result_names=('analysis.json','result.json') if kind=='startup' else ('result.json',))
        if on_result is not None:on_result(result)
    return result


def _run_native_mode(run,manifest,fingerprint,implementation,kind,workers,cancelled,publication_guard,resume,
                     *,on_batch=None,on_batch_checkpoint=None,completed_batches=None,completed_records=None,
                     on_record=None,on_progress=None,summary_model=None,freeze_inputs=None,compute_admission=None):
    followup_manifest=None
    if kind=='startup' and manifest['config'].get('analysis_intensity')=='medium':
        from ..analysis_intensity import apply_intensity
        followup_manifest=manifest
        manifest=dict(manifest,config=apply_intensity(manifest['config'],'low'))
    config=manifest['config'];sources=manifest['sources'];prepared=manifest.get('window_rows',[])
    by_source={}
    for row in prepared:by_source.setdefault(row['source_id'],[]).append(row)
    history_input=_freeze_mode_history(run,manifest,fingerprint,publication_guard)
    from ..runtime_storage import artifact_directory
    root=artifact_directory(run,'native-unit-checkpoints');jobs=[]
    if kind=='startup' and 'window_rows' not in manifest:
        from .case_batches import source_batches
        batches=source_batches(sources,manifest.get('local_scopes') or [],config.get('trace_conversion'))
    else:
        batches=[dict(sources=[source]) for source in sources]
    for batch in batches:
        # Acquisition has already resolved the exact local asset. Bind its
        # frozen source identity before entering C++; display names and
        # filenames must never select a different Trace inside the kernel.
        source=batch['sources'][0]
        if 'window_rows' in manifest:
            local=by_source.get(source['source_id'],[])
            unit_id=stable_id('window-source', [fingerprint, source['source_id']])
            part=dict(manifest, sources=batch['sources'], window_rows=local)
        else:
            local=[]
            unit_id=stable_id('startup-case',[fingerprint,[item['source_id'] for item in batch['sources']]])
            part=dict(manifest,sources=batch['sources'])
        request=_request(part, unit_id, fingerprint, implementation, kind=kind, rows=local)
        legacy={}
        if completed_batches:legacy['windows']=completed_batches.get(source['path'], [])
        if completed_records:
            from perfsage.startup_checkpoint import encode_decision
            legacy['startup_decisions']={key:encode_decision(value) for key,value in completed_records.items()}
        if legacy:request['continuation']={'legacy_checkpoint':legacy}
        jobs.append(dict(batch=batch,request=request,saved=_saved(root,request,resume=resume)))
    if freeze_inputs is not None:freeze_inputs()
    finished=[0];progress_lock=Lock()
    def committed(job,outcome):
        if on_batch is not None and on_batch_checkpoint is None:
            from .native_result_projection import mode_result
            view=mode_result(outcome['analysis'],job['request']['manifest'],kind)
            on_batch(job['request']['manifest']['sources'][0]['path'],view.get('windows',[]))
        if on_record is not None:
            from perfsage.startup_checkpoint import decode_decision
            for item in outcome['receipt']['payload'].get('startup_decisions',[]):
                on_record(item['record'],decode_decision(item['decision']))
    def committed_checkpoint(job,reference):
        if on_batch_checkpoint is not None:
            on_batch_checkpoint(job['request']['manifest']['sources'][0]['path'],reference)
        with progress_lock:
            finished[0]+=1
            if on_progress is not None:on_progress(dict(stage='native_unit',finished=finished[0],total=len(jobs),unit='traces'))
    policy=delivery_policy();delivery_excluded=[]
    compute_check=computation_check(lambda:_check(cancelled),run,workers,policy)
    def compute_cancelled():
        compute_check();return False
    try:
        references=_execute_jobs(run,jobs,config,workers,publication_guard,compute_cancelled,
            resume=resume,on_unit=committed if on_record is not None or (on_batch is not None and on_batch_checkpoint is None) else None,
            on_checkpoint=committed_checkpoint,checkpoint_stream=True,compute_admission=compute_admission)
    except DeliveryCutoffReached as stop:
        _check(cancelled)
        references,delivery_excluded=recover_committed(root,jobs,manifest['sources'],reason=stop.reason)
    fenced_json(run/'native-unit-order.json',dict(schema='native-analysis-unit-order/1',
        analysis_fingerprint=fingerprint,implementation=implementation,receipts=references,
        **history_order_identity(history_input)),publication_guard,lambda:_check(cancelled),ensure_ascii=False)
    result=_reduce(manifest, references, fingerprint, implementation, kind=kind, cancelled=cancelled,workers=workers,workspace=run,streamed=True,excluded=delivery_excluded,
        compute_admission=compute_admission,**({'history_summary':history_input['history_summary_input']} if history_input else {}))
    if followup_manifest is not None:
        from .startup_agent import supplement
        result=supplement(result,followup_manifest,run,cancelled,publication_guard,resume,workers,compute_admission=compute_admission)
    if kind=='fence-gap':
        from types import SimpleNamespace
        from .version_summary import add_summary
        result=add_summary(SimpleNamespace(run=run,manifest=manifest,analysis_fingerprint=fingerprint,
            publication_guard=publication_guard,summary_model=summary_model,compute_admission=compute_admission),result,cancelled=cancelled)
    return result


def run_startup_inputs(inputs,workspace,*,baselines=(),configuration=None,workers=4,
                       cancelled=lambda:False,publication_guard=nullcontext,resume=True,
                       completed_records=None,on_record=None,legacy_startup_agent=False,registered_digests=None,runtime_storage=None,compute_admission=None):
    """Run startup analysis on Trace files with frozen source identities."""
    from .configuration import load_configuration
    from .startup_agent import analyze_inputs
    result=analyze_inputs(inputs,workspace,baselines=baselines,
        configuration=configuration if configuration is not None else load_configuration(),workers=workers,
        cancelled=cancelled,publication_guard=publication_guard,resume=resume,
        completed_records=completed_records,on_record=on_record,legacy=legacy_startup_agent,
        registered_digests=registered_digests,runtime_storage=runtime_storage,compute_admission=compute_admission)
    return result


def _freeze_mode_history(run, manifest, fingerprint, guard):
    selected=manifest['config'].get('history_runs') or []
    if not selected:return {}
    from .catalog import Catalog
    catalog=Catalog(run.parent/'catalog.sqlite')
    history=freeze_history(run,fingerprint,selected,catalog.selected_problem_revisions,
        guard,result_refs=manifest['config'].get('history_result_refs'),
        read_revision_catalog=catalog.selected_problem_revision_snapshot,
        comparison_pairs=manifest['config'].get('history_comparison_pairs'))
    order=run/'native-unit-order.json'
    frozen=history_reduction_input(run,selected,_document(order) if order.is_file() else None)
    if history or 'selected_history_catalog' in frozen:manifest['selected_history']=history
    if 'selected_history_catalog' in frozen:manifest['selected_history_catalog']=frozen['selected_history_catalog']
    return frozen


def _freeze_mode_inputs(run,kind,input_rows,manifest,fingerprint,identities,publication_guard,prior):
    frozen_path=run/'native-mode-import.json'
    frozen=dict(schema='native-mode-import/1',kind=kind,input_rows=input_rows,manifest=manifest,
        analysis_fingerprint=fingerprint)
    if frozen_path.is_file():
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
            fenced_json(frozen_path,frozen,publication_guard,ensure_ascii=False)
    else:
        fenced_json(frozen_path,frozen,publication_guard,ensure_ascii=False)
