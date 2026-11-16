"""Validate and freeze run inputs and configuration; no execution or report projection."""
from pathlib import Path
import logging
from time import perf_counter, time
from datetime import datetime
import json
import uuid
from perfsage.native_library import discover_native_library
from . import ENGINE_VERSION
from .catalog import Catalog
from .configuration import load_configuration
from .contracts import stable_id, validate_constraints
from .jank_detection import validate_config as validate_jank_detection
from .importer import scan, read_metric_bundle, registered_input_path
from .function_candidate_policy import validate_function_candidate_policy
from .fence_input_policy import validate_present_fence_adapter
from .case_identity import from_trace_path, from_source
from .phase_progress import PhaseProgress
from .codrax_runner import validate_config as validate_codrax_config
from .llm_runner import validate_config as validate_llm_config
from .io_converter import validate_config as validate_io_conversion_config
from .local_tools import collect as collect_local_tools, io_converter_config as local_io_converter_config
from .trace_converter import validate_config as validate_trace_conversion_config
from .run_store import read_json, write_json, append_event
from .run_control import _raise_if_cancelled
from .source_snapshot import _validated_source
LOG=logging.getLogger("perfsage.vnext")

def _configuration(path=None):
    """Compatibility export; configuration logic lives outside orchestration."""
    return load_configuration(path, module_path=__file__)

def create_run(inputs,workspace,*,baseline=None,metrics=None,refresh_hz=None,run_id=None,backend=None,workers=None,config_path=None,source_index=None,history_runs=None,jank_mode=None,jank_marker=None,tool_dir=None,analysis_config=None,resume_import=False,immutable_local=False,planned_sources=None,runtime_workers=None,source_bindings=None,acquisition_metadata=None,registered_digests=None,runtime_storage=None):
    if runtime_workers is not None and (type(runtime_workers) is not int or not 1<=runtime_workers<=64):
        raise ValueError('runtime_workers must be an integer in 1..64')
    with PhaseProgress('import_prepare',run_id=run_id or 'pending',message='初始化导入任务',
                       target_inputs=len(inputs),baseline_inputs=len(baseline or [])):
        return _create_run(inputs,workspace,baseline=baseline,metrics=metrics,refresh_hz=refresh_hz,
            run_id=run_id,backend=backend,workers=workers,config_path=config_path,source_index=source_index,
            history_runs=history_runs,jank_mode=jank_mode,jank_marker=jank_marker,
            tool_dir=tool_dir,analysis_config=analysis_config,resume_import=resume_import,immutable_local=immutable_local,planned_sources=planned_sources,runtime_workers=runtime_workers,source_bindings=source_bindings,acquisition_metadata=acquisition_metadata,registered_digests=registered_digests,runtime_storage=runtime_storage)

def _create_run(inputs,workspace,*,baseline=None,metrics=None,refresh_hz=None,run_id=None,backend=None,workers=None,config_path=None,source_index=None,history_runs=None,jank_mode=None,jank_marker=None,tool_dir=None,analysis_config=None,resume_import=False,immutable_local=False,planned_sources=None,runtime_workers=None,source_bindings=None,acquisition_metadata=None,registered_digests=None,runtime_storage=None):
    workspace=Path(workspace).resolve();workspace.mkdir(parents=True,exist_ok=True)
    if resume_import and (analysis_config is None or run_id is None):
        raise ValueError('import resume requires an explicit run and frozen configuration')
    run_id=run_id or time_id();run=workspace/run_id
    if resume_import and (run/'import.json').exists():raise ValueError('completed import cannot be overwritten')
    run.mkdir(parents=True,exist_ok=resume_import)
    if analysis_config is not None and config_path is not None:
        raise ValueError('use frozen analysis_config or config_path, not both')
    # Task submissions already resolved configuration. Do not reload mutable
    # machine defaults underneath that snapshot; retain the CLI merge path.
    if analysis_config is not None:
        if not isinstance(analysis_config,dict):raise ValueError('analysis_config must be an object')
        config=json.loads(json.dumps(analysis_config,allow_nan=False))
    else:config=_configuration(config_path)
    from ..analysis_intensity import apply_intensity
    config=apply_intensity(config)
    config['constraints']=validate_constraints(config.get('constraints'))
    config['codrax']=validate_codrax_config(config.get('codrax'))
    config['llm']=validate_llm_config(config.get('llm'))
    if not (config.get('io_conversion') or {}).get('enabled'):
        local_io=local_io_converter_config(tool_dir)
        if local_io is not None:config['io_conversion']=local_io
    config['io_conversion']=validate_io_conversion_config(config.get('io_conversion'))
    config['trace_conversion']=validate_trace_conversion_config(config.get('trace_conversion'))
    from ..trace_streamer import validate_config as validate_streamer_config
    config['trace_streamer']=validate_streamer_config(config.get('trace_streamer'))
    config['function_candidate_policy']=validate_function_candidate_policy(
        config.get('function_candidate_policy'))
    thresholds=dict(config.get('thresholds') or {})
    jank_config=dict(config.get('jank_detection') or {})
    if jank_mode is not None:jank_config['mode']=jank_mode
    if jank_marker is not None:
        if jank_config['mode']!='trace_marker':
            raise ValueError('--jank-marker requires --jank-mode trace_marker')
        jank_config['marker']=dict(jank_config.get('marker') or {},name=jank_marker)
    for name in ('frame_duration_ms','frame_interval_ms'):
        # A configured profile threshold applies only when the task set none:
        # the task-level override must survive, and an absent profile value must
        # not erase it.
        if jank_config.get(name) is None and thresholds.get(name) is not None:
            jank_config[name]=thresholds.get(name)
    config['jank_detection']=validate_jank_detection(jank_config)
    if jank_config['mode']=='trace_marker':
        policy=dict(config['function_candidate_policy'])
        policy['tokens']=list(policy['tokens'])+[config['jank_detection']['marker']['name'].lower()]
        config['function_candidate_policy']=validate_function_candidate_policy(policy)

    policy=dict(config.get('analysis_policy') or {})
    from .platform_scope import validate_side_platforms
    if 'frame_platform_by_side' in config:validate_side_platforms(config['frame_platform_by_side'])
    for name in ('aosp_low_priority_threshold','harmony_low_priority_threshold'):
        value=thresholds.get(name,policy.get(name))
        if value is not None:
            if isinstance(value,bool) or not isinstance(value,int) or not 0<=value<=139:
                raise ValueError(name+' must be an integer from 0 to 139')
            policy[name]=value
    for name in ('supply_threshold_ms','low_priority_threshold','low_priority_min_duration_ms',
                 'low_priority_min_runnable_ratio','function_load_min_duration_ms',
                 'function_load_min_running_ratio','sleep_wakeup_min_duration_us'):
        policy[name]=thresholds.get(name)
    threshold=thresholds.get('supply_threshold_ms')
    if threshold is not None:
        if isinstance(threshold,bool) or not isinstance(threshold,(int,float)) or float(threshold)<=0:
            raise ValueError('thresholds.supply_threshold_ms must be a positive number or null')
        policy['supply_threshold_ms']=float(threshold)
    priority_threshold=thresholds.get('low_priority_threshold')
    if priority_threshold is not None:
        if isinstance(priority_threshold,bool) or not isinstance(priority_threshold,(int,float)) or not 0<=int(priority_threshold)<=139:
            raise ValueError('thresholds.low_priority_threshold must be an integer from 0 to 139 or null')
        policy['low_priority_threshold']=int(priority_threshold)
    positive_names=('low_priority_min_duration_ms','function_load_min_duration_ms',
                    'sleep_wakeup_min_duration_us')
    ratio_names=('low_priority_min_runnable_ratio','function_load_min_running_ratio',
                 'sleep_supply_ratio_threshold')
    for name in positive_names:
        value=thresholds.get(name)
        if isinstance(value,bool) or not isinstance(value,(int,float)) or float(value)<0:
            raise ValueError('thresholds.%s must be a nonnegative number' % name)
        policy[name]=float(value)
    for name in ratio_names:
        value=thresholds.get(name)
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not 0<=float(value)<=1:
            raise ValueError('thresholds.%s must be between 0 and 1' % name)
        policy[name]=float(value)
    config['thresholds']=dict(thresholds)
    # M2: the ledger mode is configuration only; Python never builds facts or
    # interprets rows. Unknown modes are rejected by the native kernel.
    ledger=config.get('presentation_ledger')
    if isinstance(ledger,dict):
        mode=ledger.get('mode','off')
        if mode not in ('off','diagnose','on'):
            raise ValueError('presentation_ledger.mode must be off, diagnose or on')
        policy['presentation_ledger']={'mode':mode}
    config['analysis_policy']=policy
    fence_config=config.setdefault('present_fence',{})
    fence_config['adapter']=validate_present_fence_adapter(fence_config.get('adapter'))
    if config['jank_detection']['mode']=='present_fence':
        config['jank_detection']['fence_refresh_hz']=fence_config.get('refresh_hz')
        config['jank_detection']['fence_period_tolerance']=fence_config.get('period_tolerance',.20)
    max_trace_bytes=int(config.get('budgets',{}).get('max_trace_bytes',256*1024*1024))
    def input_path(path):return registered_input_path(path,config,registered_digests)
    sides={str(input_path(p)):'target' for p in inputs}
    all_inputs=list(inputs)
    for path in baseline or []:sides[str(input_path(path))]='baseline';all_inputs.append(path)
    known=dict(registered_digests or {})
    if source_bindings is not None:
        from .source_bindings import validate_bindings
        validate_bindings(source_bindings,list(source_bindings) if isinstance(source_bindings,dict) else [])
        known.update({path:row['sha256'] for path,row in source_bindings.items()})
    if planned_sources is not None:
        from .source_lifecycle import validate_plan
        sources=[dict(row) for row in validate_plan(planned_sources)]
    else:
        sources=[s.to_dict() for s in scan(all_inputs,sides,
        event_names=fence_config['adapter'].get('event_names',[]),max_bytes=max_trace_bytes,
        trace_conversion=config['trace_conversion'],workers=int(config.get('workers',8)) if runtime_workers is None else runtime_workers,
        immutable_sources={path:context['file_identity'] for path,context in (config.get('source_contexts') or {}).items()
                           if context.get('file_identity')},
        prepared_formats={path:context.get('prepared_format') for path,context in (config.get('source_contexts') or {}).items()
                          if context.get('file_identity')},defer_immutable=True,immutable_local=immutable_local,verified_sha256=known)]
    if source_bindings is not None:
        from .source_bindings import apply_bindings
        apply_bindings(sources,source_bindings)
    # Exact registered Trace paths are files, not discovery roots. Do not stat
    # them again. Directory matching is O(depth) per unique parent, not O(N*M).
    immutable_contexts=config.get('source_contexts') or {}
    directory_roots={root for path in all_inputs for root in [input_path(path)]
                     if not (immutable_contexts.get(str(root)) or {}).get('file_identity') and root.is_dir()}
    data_directories={}
    for source in sources:
        trace_path=input_path(source['path'])
        case_identity=from_trace_path(trace_path)
        parent=trace_path.parent
        if parent not in data_directories:
            data_directories[parent]=next((root for root in trace_path.parents if root in directory_roots),parent)
        source['data_directory']=str(data_directories[parent])
        if case_identity:
            source.update(case_identity)
            source['data_directory']=case_identity['case_directory']
        context=(config.get('source_contexts') or {}).get(str(trace_path))
        if acquisition_metadata is not None:
            context=acquisition_metadata['source_contexts'].get(str(trace_path),context)
        if context:
            source.update({key:context[key] for key in ('data_directory','operation_files','io_map_file','io_map_files','io_map_prepared','io_map_deferred','prepared_source_id','capture_name','case_directory','business_identity_required',
                'display_execution_id','execution_label','execution_display_name','execution_display_kind') if key in context})
            if acquisition_metadata is not None:
                source.update({key:context[key] for key in ('test_case_name','test_case_execution_id') if key in context})
        # A version/shared acquisition may store the Trace under an opaque
        # local filename. Reuse the same directory identity contract as the
        # former scope matcher before handing frozen metadata to C++.
        qualified=from_source(source)
        if qualified:source.update(qualified)
    if not sources:raise ValueError('no input files found after directory filtering')
    config.update(engine=ENGINE_VERSION,
        backend=backend or config.get('backend','numpy'),
        workers=config.get('workers',8) if workers is None else workers)
    if config['workers']<1 or config['workers']>64:raise ValueError('workers must be between 1 and 64')
    if config['backend'] not in ('python','numpy','cpp'):raise ValueError('backend must be python, numpy or cpp')
    if config['backend']=='cpp':
        library=discover_native_library()
        if not library or not Path(library).is_file():
            raise RuntimeError('cpp backend requested but no readable native library was found; run scripts/build_vnext_native.py')
    elif config['backend']=='numpy':
        try:__import__('numpy')
        except ImportError as exc:raise RuntimeError('numpy backend requested but NumPy is not installed') from exc
    if refresh_hz is not None:
        config.setdefault('present_fence',{})['refresh_hz']=refresh_hz
        config['jank_detection']['refresh_hz']=float(refresh_hz)
        if config['jank_detection']['mode']=='present_fence':
            config['jank_detection']['fence_refresh_hz']=float(refresh_hz)
    if source_index is not None:config['source_index']=str(Path(source_index).resolve())
    selected_history=(config.get('history_runs') or []) if analysis_config is not None and history_runs is None else (history_runs or [])
    config['history_runs']=list(dict.fromkeys(str(value) for value in selected_history if str(value).strip()))
    metric_bundle=read_metric_bundle(metrics)
    LOG.warning('run_id=%s stage=scope_catalog status=running message=获取用例和操作 sources=%d',run_id,len(sources))
    append_event(run,run_id=run_id,stage='scope_catalog',status='running',sources=len(sources))
    scope_started=perf_counter()
    with PhaseProgress('scope_catalog',run_id=run_id,sources=len(sources),message='获取用例和操作'):
        prepared=config.get('prepared_local_tools')
        if acquisition_metadata is not None:prepared=acquisition_metadata['prepared_local_tools']
        local=collect_local_tools(run,sources,config['jank_detection']['mode'],tool_dir,workers=int(config.get('workers',8)) if runtime_workers is None else runtime_workers,
                                  **({'prepared':prepared} if prepared is not None else {}))
    scope_status=(local['status'].get('scope_catalog') or {}).get('status','not_installed')
    case_count=len({row['test_case_name'] for row in local['scopes']})
    LOG.warning('run_id=%s stage=scope_catalog status=%s cases=%d operations=%d elapsed_ms=%.3f',
                run_id,scope_status,case_count,len(local['scopes']),(perf_counter()-scope_started)*1000)
    append_event(run,run_id=run_id,stage='scope_catalog',status=scope_status,
                 cases=case_count,operations=len(local['scopes']))
    if local['jank']:
        if any(row.get('metric_kind')=='jank' for row in metric_bundle['records']):
            local['status']['external_jank']=dict(status='ignored_ambiguous',records=0)
        else:
            metric_bundle['records'].extend(local['jank'])
    from .optimization_evidence_input import freeze_sources
    evidence_contexts=dict(config.get('source_contexts') or {})
    if acquisition_metadata is not None:evidence_contexts.update(acquisition_metadata['source_contexts'])
    freeze_sources(run,sources,evidence_contexts,cancelled=lambda:(_raise_if_cancelled(run,'optimization_evidence') or False))
    manifest=dict(schema='perfsage-vnext-import/1',run_id=run_id,created=time(),sources=sources,cache_scope='run',
                   metrics=metric_bundle['records'],present_fences=metric_bundle['present_fences'],
                   comparison_context=metric_bundle['comparison_context'],
                   provider_events=[],provider_jank_count=0,
                   local_scopes=local['scopes'],local_tool_status=local['status'],
                   config=config,capability_status='unverified_input')
    if runtime_storage:manifest['_runtime_storage']=runtime_storage
    path=run/'import.json';write_json(path,manifest)
    append_event(run,run_id=run_id,stage='import',status='succeeded',sources=len(sources))
    Catalog(workspace/'catalog.sqlite').create(run_id,config,str(path))
    Catalog(workspace/'catalog.sqlite').stage(run_id,'import','succeeded',str(path),elapsed_ms=0)
    return run

def revise_run(run_dir,constraints,*,run_id=None,workers=None,backend=None):
    """Create an immutable plan revision while preserving reusable facts.

    The original run is never modified.  The new run lives in the same
    workspace so its content-addressed parse/shallow/deep caches can be reused;
    investigation cache identity includes the new constraint values.
    """
    parent=Path(run_dir).resolve();manifest=read_json(parent/'import.json')
    constraints=validate_constraints(constraints)
    workspace=parent.parent;identity=run_id or time_id();run=workspace/identity
    config=dict(manifest.get('config') or {});config['constraints']=constraints
    if workers is not None:config['workers']=int(workers)
    if backend is not None:config['backend']=backend
    if int(config.get('workers',8))<1 or int(config.get('workers',8))>64:
        raise ValueError('workers must be between 1 and 64')
    if config.get('backend','numpy') not in ('python','numpy','cpp'):
        raise ValueError('backend must be python, numpy or cpp')
    run.mkdir(parents=True,exist_ok=False)
    revised=dict(manifest,run_id=identity,created=time(),config=config,
                 parent_run_id=manifest['run_id'],revision_kind='constraint_revision',
                 revision_id=stable_id('constraints',constraints))
    path=run/'import.json';write_json(path,revised)
    append_event(run,run_id=identity,stage='import',status='succeeded',sources=len(revised['sources']),
                 parent_run_id=manifest['run_id'],revision_kind='constraint_revision')
    catalog=Catalog(workspace/'catalog.sqlite');catalog.create(identity,config,str(path))
    catalog.stage(identity,'import','succeeded',str(path),elapsed_ms=0)
    return run

def time_id():return datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]
