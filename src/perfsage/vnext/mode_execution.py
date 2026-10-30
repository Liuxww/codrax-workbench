"""Window and startup application orchestration over the shared native executor."""
from contextlib import nullcontext
from hashlib import sha256
from pathlib import Path
from threading import Lock
from perfsage import native_unit
from perfsage.report_recovery import atomic_json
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
    policy=delivery_policy()
    acquire_check=computation_check(lambda:_check(cancelled),run,workers,policy)
    gate=PublicationGate(run.parent, run.name, filename='native-execution.lock')
    with gate.hold(timeout_seconds=0):
        prepared=acquire_traces(input_rows, run/'trace-downloads', workers=workers if download_workers is None else download_workers,
                                max_bytes=int(config['budgets']['max_trace_bytes']),
                                cancelled=(lambda:(acquire_check() or False)) if allow_partial else cancelled,
                                allow_partial=allow_partial)
        aliases=_window_source_aliases(input_rows,prepared)
        by_path={}
        for row in prepared: by_path.setdefault(row['local_trace'], []).append(row)
        # Preserve source/input row order. Native reduction restores window order.
        failures={row['local_trace']:row for row in prepared if row.get('acquisition_error')}
        valid_paths=[path for path in by_path if path not in failures]
        sources=([row.to_dict() for row in scan(valid_paths, workers=workers,
                 max_bytes=int(config['budgets']['max_trace_bytes']), trace_conversion=config.get('trace_conversion'))]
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
        by_path={}
        for row in prepared:by_path.setdefault(row['local_trace'],[]).append(row)
        from .optimization_evidence_input import freeze_sources,evidence_identities
        freeze_sources(run,sources,config.get('source_contexts'),cancelled=cancelled,
            aliases=aliases)
        evidence=evidence_identities(sources)
        fingerprint=stable_id('native-window-input', dict(rows=input_rows, kind=kind, configuration=config,
                             **({'optimization_evidence':evidence} if evidence else {}),
                             sources=_sources_identity(sources)))
        manifest=dict(run_id=run.name, sources=sources, config=config, metrics=[], local_scopes=[], window_rows=prepared)
        history_input=_freeze_mode_history(run,manifest,fingerprint,publication_guard)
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
            if on_batch is not None and on_batch_checkpoint is None:
                from .native_result_projection import mode_result
                view=mode_result(outcome['analysis'],job['request']['manifest'],kind)
                on_batch(job['request']['manifest']['sources'][0]['path'],view['windows'])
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
                on_checkpoint=committed_checkpoint,checkpoint_stream=True)
        except DeliveryCutoffReached as stop:
            _check(cancelled)
            references,delivery_excluded=recover_committed(root,jobs,manifest['sources'],reason=stop.reason)
        with publication_guard():
            _check(cancelled)
            atomic_json(run/'native-unit-order.json',dict(schema='native-analysis-unit-order/1',
                analysis_fingerprint=fingerprint,implementation=implementation,receipts=references,
                **history_order_identity(history_input)),ensure_ascii=False)
        result=_reduce(manifest, references, fingerprint, implementation, kind=kind, cancelled=cancelled,workers=workers,workspace=run,streamed=True,excluded=delivery_excluded,
            **({'history_summary':history_input['history_summary_input']} if history_input else {}))
        publish_mode_result(run,result,kind,publication_guard,cancelled,result_names=('result.json','analysis.json') if kind=='startup' else ('result.json',))
        if on_result is not None: on_result(result)
    return result

def run_startup_inputs(inputs,workspace,*,baselines=(),configuration=None,workers=4,
                       cancelled=lambda:False,publication_guard=nullcontext,resume=True,
                       completed_records=None,on_record=None):
    """Automatic startup ingestion shares the same native execution boundary."""
    from .configuration import load_configuration
    native_unit.available_library();implementation=native_unit.implementation_identity()
    run=Path(workspace).resolve();run.mkdir(parents=True,exist_ok=True)
    configuration=configuration if configuration is not None else load_configuration()
    gate=PublicationGate(run.parent,run.name,filename='native-execution.lock')
    with gate.hold(timeout_seconds=0):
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
        history_input=_freeze_mode_history(run,manifest,fingerprint,publication_guard)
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
        policy=delivery_policy();delivery_excluded=[]
        compute_check=computation_check(lambda:_check(cancelled),run,workers,policy)
        def compute_cancelled():
            compute_check();return False
        try:
            references=_execute_jobs(run,jobs,config,workers,publication_guard,compute_cancelled,
                resume=resume,on_unit=committed,checkpoint_stream=True)
        except DeliveryCutoffReached as stop:
            _check(cancelled)
            references,delivery_excluded=recover_committed(root,jobs,manifest['sources'],reason=stop.reason)
        with publication_guard():
            _check(cancelled)
            atomic_json(run/'native-unit-order.json',dict(schema='native-analysis-unit-order/1',
                analysis_fingerprint=fingerprint,implementation=implementation,receipts=references,
                **history_order_identity(history_input)),ensure_ascii=False)
        result=_reduce(manifest,references,fingerprint,implementation,kind='startup',cancelled=cancelled,workers=workers,workspace=run,streamed=True,excluded=delivery_excluded,
            **({'history_summary':history_input['history_summary_input']} if history_input else {}))
        publish_mode_result(run,result,'startup',publication_guard,cancelled,result_names=('analysis.json','result.json'))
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
