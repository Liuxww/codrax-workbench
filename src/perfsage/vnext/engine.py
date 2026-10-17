"""Isolated vNext orchestration: import, analyze, render, resume and compare."""
from contextlib import nullcontext
from pathlib import Path
from time import perf_counter,time
from datetime import datetime
import json
import logging
import os
import uuid
import sqlite3

from perfsage.stage_cache_vnext import StageCache
from perfsage.result_retention import clean_completed_run
from perfsage.fact_record_store import SnapshotReference, write_snapshot
from perfsage.trace_pipeline_vnext import file_digest, snapshot
from perfsage.provider_v2 import ProviderSession
from perfsage import trace_pipeline_vnext as trace_pipeline_module
from perfsage import native_trace
from perfsage.native_library import discover_native_library
from perfsage import trace_adapters as trace_adapters_module
from . import ENGINE_VERSION
from . import investigation as investigation_module
from . import anomaly as anomaly_module
from . import metrics as metrics_module
from . import codrax_runner as codrax_runner_module
from . import llm_runner as llm_runner_module
from .catalog import Catalog
from .configuration import load_configuration
from .run_pipeline import AnalysisContext, ValidatedAnalysis
from typing import Any, Dict
from .contracts import stable_id,validate_constraints
from .jank_detection import validate_config as validate_jank_detection, JANK_DETECTION_VERSION
from .importer import scan,read_metric_bundle
from .case_identity import from_trace_path,from_source
from .phase_progress import PhaseProgress
from .task_graph import build as build_task_graph
from .metric_locations import MetricLocationIndex
from .codrax_runner import validate_config as validate_codrax_config
from .llm_runner import validate_config as validate_llm_config
from .io_converter import validate_config as validate_io_conversion_config
from .local_tools import collect as collect_local_tools, io_converter_config as local_io_converter_config
from ..trace_clock import CLOCK_ALIGNMENT_VERSION
from .fact_model import load_facts
from .trace_converter import (convert as convert_trace,validate_config as validate_trace_conversion_config,
                              TRACE_CONVERTER_VERSION)
from .reconciliation import build_reconciliation
from .provider_jank import metrics as provider_jank_metrics

LOG=logging.getLogger('perfsage.vnext')
CANCEL_FILE='cancel.request.json'


class AnalysisCancelled(RuntimeError):
    """A durable, user-requested stop that can later be resumed."""


def write_json(path,value):
    if Path(path).name=='analysis.json' and isinstance(value,dict):
        from .result_store import write_result
        return write_result(path,value)
    from .artifact_io import write_json as publish_json
    publish_json(path,value)


def write_text(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix(path.suffix+'.tmp')
    temporary.write_text(value,encoding='utf-8')
    os.replace(str(temporary),str(path))


def read_json(path):
    from .result_store import read_result
    return read_result(path)


def _source_snapshot_error(source):
    """Verify that a mutable external path still matches its imported snapshot."""
    if source.get('status') not in ('observed','discovered'):return None
    if source.get('acquisition_ref'):return None  # Validated frozen plan; checked bytes at batch admission.
    path=Path(source.get('path',''))
    if not path.is_file():return 'imported source is no longer available: '+str(path)
    if source.get('local_copy_identity'):
        from ..source_identity import validate_identity
        try:validate_identity(path,source['local_copy_identity'])
        except (ValueError,OSError):return 'task-owned Trace copy changed: '+str(path)
        return None
    if source.get('file_identity'):
        from ..source_identity import validate_identity
        try:
            if validate_identity(path,source['file_identity'])!=source.get('sha256'):
                return 'imported immutable source identity key mismatch'
        except (ValueError,OSError):return 'imported immutable source attributes changed: '+str(path)
        return None
    actual=file_digest(path)
    expected=source.get('sha256')
    if expected and actual!=expected:
        return 'imported source content changed: expected %s, got %s' % (expected,actual)
    return None


def _validated_source(source):
    error=_source_snapshot_error(source)
    if error is None:return source
    row=dict(source);row.update(status='failed',error=error,snapshot_validation='changed_or_missing')
    return row




def append_event(run, **payload):
    row=dict(timestamp=time(),engine=ENGINE_VERSION,**payload)
    with (Path(run)/'events.jsonl').open('a',encoding='utf-8',newline='\n') as stream:
        stream.write(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n')


def _cancel_path(run):return Path(run)/CANCEL_FILE


def cancellation_requested(run):return _cancel_path(run).is_file()


def request_cancel(run_dir,reason='user_requested'):
    """Persist a cooperative cancellation request for an active vNext run."""
    run=Path(run_dir).resolve();manifest=read_json(run/'import.json')
    payload=dict(schema='perfsage-vnext-cancel/1',run_id=manifest['run_id'],requested_at=time(),
                 reason=str(reason or 'user_requested'))
    write_json(_cancel_path(run),payload)
    append_event(run,run_id=manifest['run_id'],stage='cancel',status='requested',reason=payload['reason'])
    Catalog(run.parent/'catalog.sqlite').stage(manifest['run_id'],'cancel','requested',str(_cancel_path(run)))
    return payload


def _raise_if_cancelled(run,stage):
    path=_cancel_path(run)
    if not path.is_file():return
    try:request=read_json(path)
    except Exception:request={'reason':'cancel_request_unreadable'}
    raise AnalysisCancelled('%s during %s' % (request.get('reason') or 'user_requested',stage))


def _clear_cancellation(run,run_id):
    path=_cancel_path(run)
    if not path.exists():return False
    path.unlink()
    append_event(run,run_id=run_id,stage='resume',status='cancel_request_cleared')
    return True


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


def _configuration(path=None):
    """Compatibility export; configuration logic lives outside orchestration."""
    return load_configuration(path, module_path=__file__)


def create_run(inputs,workspace,*,baseline=None,metrics=None,refresh_hz=None,run_id=None,backend=None,workers=None,config_path=None,source_index=None,history_runs=None,jank_mode=None,jank_marker=None,provider=None,tool_dir=None,analysis_config=None,resume_import=False,immutable_local=False,planned_sources=None,runtime_workers=None,source_bindings=None,acquisition_metadata=None):
    if runtime_workers is not None and (type(runtime_workers) is not int or not 1<=runtime_workers<=64):
        raise ValueError('runtime_workers must be an integer in 1..64')
    with PhaseProgress('import_prepare',run_id=run_id or 'pending',message='初始化导入任务',
                       target_inputs=len(inputs),baseline_inputs=len(baseline or [])):
        return _create_run(inputs,workspace,baseline=baseline,metrics=metrics,refresh_hz=refresh_hz,
            run_id=run_id,backend=backend,workers=workers,config_path=config_path,source_index=source_index,
            history_runs=history_runs,jank_mode=jank_mode,jank_marker=jank_marker,provider=provider,
            tool_dir=tool_dir,analysis_config=analysis_config,resume_import=resume_import,immutable_local=immutable_local,planned_sources=planned_sources,runtime_workers=runtime_workers,source_bindings=source_bindings,acquisition_metadata=acquisition_metadata)


def _create_run(inputs,workspace,*,baseline=None,metrics=None,refresh_hz=None,run_id=None,backend=None,workers=None,config_path=None,source_index=None,history_runs=None,jank_mode=None,jank_marker=None,provider=None,tool_dir=None,analysis_config=None,resume_import=False,immutable_local=False,planned_sources=None,runtime_workers=None,source_bindings=None,acquisition_metadata=None):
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
    config['function_candidate_policy']=trace_pipeline_module.validate_function_candidate_policy(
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
        config['function_candidate_policy']=trace_pipeline_module.validate_function_candidate_policy(policy)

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
    config['analysis_policy']=policy
    fence_config=config.setdefault('present_fence',{})
    fence_config['adapter']=native_trace.validate_present_fence_adapter(fence_config.get('adapter'))
    if config['jank_detection']['mode']=='present_fence':
        config['jank_detection']['fence_refresh_hz']=fence_config.get('refresh_hz')
        config['jank_detection']['fence_period_tolerance']=fence_config.get('period_tolerance',.20)
    max_trace_bytes=int(config.get('budgets',{}).get('max_trace_bytes',256*1024*1024))
    sides={str(Path(p).resolve()):'target' for p in inputs}
    all_inputs=list(inputs)
    for path in baseline or []:sides[str(Path(path).resolve())]='baseline';all_inputs.append(path)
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
                          if context.get('file_identity')},defer_immutable=True,immutable_local=immutable_local)]
    if source_bindings is not None:
        from .source_bindings import apply_bindings
        apply_bindings(sources,source_bindings)
    input_roots=[Path(path).resolve() for path in all_inputs]
    directory_roots=[root for root in input_roots if root.is_dir()]
    for source in sources:
        trace_path=Path(source['path']).resolve()
        case_identity=from_trace_path(trace_path)
        directories=[root for root in directory_roots if root in trace_path.parents]
        source['data_directory']=str(max(directories,key=lambda root:len(root.parts))
                                     if directories else trace_path.parent)
        if case_identity:
            source.update(case_identity)
            source['data_directory']=case_identity['case_directory']
        context=(config.get('source_contexts') or {}).get(str(trace_path))
        if acquisition_metadata is not None:
            context=acquisition_metadata['source_contexts'].get(str(trace_path),context)
        if context:
            source.update({key:context[key] for key in ('data_directory','operation_files','io_map_file','io_map_files','io_map_prepared','prepared_source_id','capture_name','case_directory','business_identity_required') if key in context})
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
    provider_session=ProviderSession(provider) if provider is not None else None
    provider_events=provider_session.load_event_catalog() if provider_session is not None else []
    provider_jank=[]
    if provider_session is not None and config['jank_detection']['mode']=='external':
        supplied=[row for row in metric_bundle['records'] if row.get('metric_kind')=='jank']
        if supplied:
            raise ValueError('external jank authority is ambiguous: use provider load_jank_frames '
                             'or --metrics jank records, not both')
        provider_rows=provider_session.load_jank_frame_catalog(
            ('target','baseline') if baseline else ('target',))
        provider_jank=provider_jank_metrics(provider_rows)
        metric_bundle['records'].extend(provider_jank)
    manifest=dict(schema='perfsage-vnext-import/1',run_id=run_id,created=time(),sources=sources,cache_scope='run',
                   metrics=metric_bundle['records'],present_fences=metric_bundle['present_fences'],
                   comparison_context=metric_bundle['comparison_context'],
                   provider_events=provider_events,provider_jank_count=len(provider_jank),
                   local_scopes=local['scopes'],local_tool_status=local['status'],
                   config=config,capability_status='unverified_input')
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


def probe_inputs(inputs, output=None, config_path=None, metrics=None):
    """Read-only native capability probe; no Python parsing or root decisions."""
    from .native_probe import probe_inputs as native_probe_inputs
    return native_probe_inputs(inputs,output=output,config_path=config_path,metrics=metrics)


def _parse_source(args):
    source,cache,limits=args
    limits=dict(limits);admission=limits.pop('_parse_admission',None)
    started=perf_counter()
    if source['status'] not in ('observed','discovered'):return source,None,dict(stage='parse',status=source['status'],elapsed_ms=0)
    try:
        if source['status']=='discovered':
            from ..source_identity import validate_identity
            from .importer import detect,SUPPORTED_FORMATS
            identity=source.get('local_copy_identity') or source['file_identity']
            expected=identity['key'] if source.get('local_copy_identity') else source['sha256']
            if validate_identity(source['path'],identity)!=expected:
                raise ValueError('immutable identity key mismatch')
            fmt=detect(source['path'],(limits.get('present_fence_adapter') or {}).get('event_names',[]),limits['max_bytes'])
            if fmt in ('binary_unsupported','openharmony_sys_invalid','unknown_text','gzip_unsupported_payload','zip_unsupported_payload'):
                from .trace_converter import supports
                if supports(source['path'],limits.get('trace_conversion')):fmt='external_binary'
            source=dict(source,format=fmt,status='observed')
            if fmt not in SUPPORTED_FORMATS:
                source.update(status='unsupported',error='unsupported trace format: '+fmt)
                return source,None,dict(stage='parse',status='unsupported',elapsed_ms=round((perf_counter()-started)*1000,3))
        from ..trace_streamer import cached_snapshot_valid
        if source.get('format')!='openharmony_sys':
            limits=dict(limits);limits.pop('trace_streamer',None)
        validation=dict(value_validator=cached_snapshot_valid) if source.get('format')=='openharmony_sys' else {}
        path=Path(source['path']);stage=StageCache(cache,**validation)
        version=_parse_version(limits,source.get('format'))
        progress=None
        def snapshot():
            options=limits
            if admission and source.get('format')=='openharmony_sys':
                from ..parse_admission import admit
                if progress is not None:progress.update(step='parser_admission')
                options=dict(limits,trace_streamer=dict(limits.get('trace_streamer') or {},
                                                       _parse_admission=dict(admission,_held=True)))
                with admit(source['path'],admission):
                    if progress is not None:progress.update(step='snapshot')
                    raw=_snapshot_source(source,cache,options)
            else:
                if progress is not None:progress.update(step='snapshot')
                raw=_snapshot_source(source,cache,options)
            if progress is not None:progress.update(step='cache_store')
            return raw
        telemetry=(PhaseProgress('sys_parse',current_file=path.name,worker_pid=os.getpid(),
                   step='cache_lookup_or_lease') if source.get('format')=='openharmony_sys' else nullcontext())
        with telemetry as progress:
            fact=stage.run('parse',version,dict(sha256=source['sha256'],format=source['format'],limits=limits),snapshot)
        parsed_source=_source_with_conversion(source,fact.value)
        fact.value['_evolution_source_key']=source['sha256']
        return parsed_source,fact.value,dict(stage='parse',status='succeeded',cache_hit=fact.cache_hit,
            cache_reason=fact.cache_reason,elapsed_ms=round((perf_counter()-started)*1000,3))
    except Exception as exc:
        from ..trace_validity import InvalidTraceError
        invalid=isinstance(exc,InvalidTraceError)
        status='unsupported' if invalid else 'budget_exhausted' if 'budget exceeded' in str(exc).lower() else 'failed'
        failed=dict(source);failed.update(status=status,error=str(exc))
        if invalid:failed['skipped_invalid']=True
        return failed,None,dict(stage='parse',status=status,error_type=type(exc).__name__,error=str(exc),elapsed_ms=round((perf_counter()-started)*1000,3))


def _parse_cache_hit(args):
    source,cache,limits=args
    limits=dict(limits);limits.pop('_parse_admission',None)
    if source['status']=='discovered':return None
    if source['status']!='observed':return source,None,dict(stage='parse',status=source['status'],elapsed_ms=0)
    from ..trace_streamer import cached_snapshot_valid
    if source.get('format')!='openharmony_sys':
        limits=dict(limits);limits.pop('trace_streamer',None)
    validation=dict(value_validator=cached_snapshot_valid) if source.get('format')=='openharmony_sys' else {}
    version=_parse_version(limits,source.get('format'))
    hit=StageCache(cache,**validation).lookup('parse',version,dict(sha256=source['sha256'],format=source['format'],limits=limits))
    if hit is None:return None
    hit.value['_evolution_source_key']=source['sha256']
    result = (_source_with_conversion(source,hit.value,cache_hit=True),hit.value,
              dict(stage='parse',status='succeeded',cache_hit=True,
                   cache_reason=hit.cache_reason,elapsed_ms=round(hit.elapsed_ms,3)))
    return result


def _reference_parse_result(args, result):
    """Compose a derived storage locator after the original cache verification."""
    source, raw, measurement = result
    if raw is None or source.get('format') != 'openharmony_sys' or raw.get('_fact_index_kind')=='trace_streamer':
        return result
    _, cache, limits = args
    limits=dict(limits);limits.pop('_parse_admission',None)
    try:
        identity = StageCache(cache).stored_identity('parse', _parse_version(limits,source.get('format')),
            dict(sha256=source['sha256'], format=source['format'], limits=limits))
        if identity is None:
            return result
        key, checksum = identity
        representation = 'warm' if measurement.get('cache_hit') else 'cold'
        # The semantic key already includes source and budgets. Avoid nesting
        # two full digests: SQLite on Windows cannot open long temp paths.
        path = Path(cache).parent/'fact-records'/(key+'.'+representation+'.sqlite')
        with PhaseProgress('fact_records',current_file=Path(source['path']).name,worker_pid=os.getpid()):
            return source, write_snapshot(path, raw, checksum), measurement
    except (OSError, ValueError, TypeError, KeyError, OverflowError, sqlite3.Error) as exc:
        LOG.warning('stage=fact_records status=fallback reason=%s', type(exc).__name__)
        return result


def _parse_source_for_worker(args):
    return _reference_parse_result(args, _parse_source(args))


def _open_parse_result(args, result):
    source, raw, measurement = result
    if not isinstance(raw, SnapshotReference):
        return result
    try:
        return source, raw.open(), measurement
    except (OSError, ValueError, sqlite3.Error):
        # Derived storage is disposable. The original parse cache retains
        # verification, budgets and recovery responsibility.
        recovered_source, recovered, recovered_measurement = _parse_source(args)
        if recovered is None:
            return recovered_source, recovered, recovered_measurement
        return recovered_source, recovered, measurement


def _parse_version(limits=None,source_format=None):
    lexer_backend=(limits or {}).get('lexer_backend','python')
    native_identity=None
    if lexer_backend=='cpp':
        library=discover_native_library()
        native_identity=file_digest(library) if library and Path(library).is_file() else 'missing'
    conversion=(limits or {}).get('trace_conversion') or {}
    candidate_policy=trace_pipeline_module.validate_function_candidate_policy(
        (limits or {}).get('function_candidate_policy'))
    version=[trace_pipeline_module.TRACE_FACT_VERSION,native_trace.TRACE_PARSER_VERSION,
            trace_adapters_module.TRACE_ADAPTER_VERSION,lexer_backend,native_identity,
            TRACE_CONVERTER_VERSION,conversion.get('semantic_version','unconfigured'),candidate_policy]
    from ..trace_streamer import identity
    official=identity((limits or {}).get('trace_streamer')) if source_format=='openharmony_sys' else None
    return version+[official,'native-fallback/2-empty-export'] if official else version


def _snapshot_source(source,cache,limits):
    """Resolve an optional converted artifact and parse it with one fact model."""
    identity=source.get('local_copy_identity') or source.get('file_identity')
    if identity:
        from ..source_identity import validate_identity
        if validate_identity(source['path'],identity)!=(identity['key'] if source.get('local_copy_identity') else source['sha256']):
            raise ValueError('immutable identity key mismatch')
    parse_limits=dict(limits or {});conversion=parse_limits.pop('trace_conversion',None)
    official_config=parse_limits.pop('trace_streamer',None)
    compact_index_enabled=parse_limits.pop('compact_index',True)
    compact_direct_max_bytes=parse_limits.pop('compact_direct_max_bytes',64*1024*1024)
    compact_windowed_large=parse_limits.pop('compact_windowed_large',True)
    candidate_policy=trace_pipeline_module.validate_function_candidate_policy(
        parse_limits.pop('function_candidate_policy',None))
    path=Path(source['path']);digest=source['sha256'];metadata=None
    if source.get('format')=='openharmony_sys':
        from ..trace_streamer import executable,prepare,discovery,TraceStreamerError
        if executable(official_config) is not None:
            try:
                with PhaseProgress('official_prepare',current_file=path.name,worker_pid=os.getpid()):
                    database=prepare(path,digest,Path(cache).resolve().parent/'official-traces',
                                     official_config,parse_limits.get('max_bytes',256*1024*1024))
                try:
                    with PhaseProgress('official_discovery',current_file=path.name,worker_pid=os.getpid()):
                        raw=discovery(database,candidate_policy)
                except (ValueError, sqlite3.Error) as exc:
                    raise TraceStreamerError('Trace Streamer fact discovery failed') from exc
            except TraceStreamerError as exc:
                LOG.warning('stage=parse backend=trace_streamer status=fallback next_backend=perfsage_native reason=%s',exc)
            else:
                if raw['event_count']>parse_limits.get('max_events',1000000):
                    raise ValueError('trace event budget exceeded (official received events)')
                if identity:validate_identity(source['path'],identity)
                return raw
    if source.get('format')=='openharmony_sys':
        LOG.warning('stage=parse backend=perfsage_native status=running current_file=%s worker_pid=%d',path.name,os.getpid())
    if source.get('format')=='external_binary':
        root=Path(cache).resolve().parent/'converted-traces'
        metadata=convert_trace(path,digest,conversion,root,parse_limits.get('max_bytes',256*1024*1024))
        path=Path(metadata['path']);digest=metadata['sha256']
    if metadata and metadata.get('output_format')=='normalized_facts_json':
        raw=load_facts(path,parse_limits.get('max_bytes',256*1024*1024))
    else:
        compact=None
        present_adapter=parse_limits.get('present_fence_adapter') or {}
        compact_eligible=not present_adapter.get('event_names')
        # Direct or converted plain-text sources transparently prepare the
        # content/version-keyed sidecar. Container formats keep their existing
        # adapter path until the extracted payload has a stable file identity.
        if ((source.get('format')=='text_ftrace' or
             (metadata and metadata.get('output_format')=='text_ftrace')) and
                native_trace.discover_trace_lexer_library() is not None and
                compact_index_enabled and compact_eligible):
            max_bytes=parse_limits.get('max_bytes',256*1024*1024)
            if path.stat().st_size>max_bytes:raise ValueError('trace byte budget exceeded')
            compact=native_trace.ensure_compact_trace_index(path,
                Path(cache).resolve().parent/'compact-indices',source_sha256=digest,
                max_line_bytes=parse_limits.get('max_line_bytes',65536))
        if compact is not None and (path.stat().st_size<=compact_direct_max_bytes or compact_windowed_large):
            try:
                max_events=parse_limits.get('max_events',1000000)
                if compact.parsed_events>max_events:raise ValueError('trace event budget exceeded')
                if path.stat().st_size<=compact_direct_max_bytes:
                    raw=trace_pipeline_module.compact_snapshot(compact,source_format='text_ftrace')
                else:
                    raw=trace_pipeline_module.compact_discovery_snapshot(compact,source_format='text_ftrace',
                        candidate_policy=candidate_policy)
                raw['compact_index']=dict(path=str(compact.path),**compact.metadata)
            finally:compact.close()
        else:
            compact_metadata=None
            if compact is not None:
                compact_metadata=dict(path=str(compact.path),**compact.metadata);compact.close()
            if identity and metadata is None:
                raw=snapshot(path,identity['key'],parse_limits,immutable_identity=identity)
            else:raw=snapshot(path,digest,parse_limits)
            if compact_metadata is not None:raw['compact_index']=compact_metadata
    if metadata:
        raw['source_conversion']=dict(metadata,original_path=source['path'],
            original_sha256=source['sha256'],adapter=TRACE_CONVERTER_VERSION)
    if identity:validate_identity(source['path'],identity)
    from ..trace_validity import require_native_events
    require_native_events(raw)
    return raw


def trace_snapshot_cache_version(limits=None,source_format=None):
    """Public cache identity for consumers sharing the vNext Trace engine."""
    return _parse_version(limits,source_format)


def load_trace_snapshot(source,cache,limits):
    """Public source-to-fact entry used by frame and startup workflows."""
    raw=_snapshot_source(source,cache,limits)
    raw['_evolution_source_key']=source['sha256']
    return raw


def _source_with_conversion(source,raw,cache_hit=None):
    metadata=(raw or {}).get('source_conversion')
    if not metadata:return source
    row=dict(source);row['conversion']={key:metadata.get(key) for key in
        ('adapter','semantic_version','output_format','sha256','size_bytes','cache_hit','elapsed_ms')}
    if cache_hit is not None:row['conversion']['cache_hit']=bool(cache_hit)
    return row


def _analysis_fingerprint(manifest,backend):
    from ..evolution.runtime import analysis_identity
    evolution=analysis_identity()
    from .target_admission import VERSION as target_admission_version
    from ..analysis.public_mechanisms import baseline as public_mechanism_baseline
    from ..analysis.fence_chain import ASSOCIATION_VERSION
    return stable_id('analysis-fingerprint',dict(engine=ENGINE_VERSION,backend=backend,
        sources=[(row.get('source_id'),row.get('sha256'),row.get('side'),row.get('status')) for row in manifest['sources']],
        metrics=manifest.get('metrics',[]),present_fences=manifest.get('present_fences',[]),
        provider_events=manifest.get('provider_events',[]),
        local_scopes=manifest.get('local_scopes',[]),
        comparison_context=manifest.get('comparison_context',{}),config=manifest.get('config',{}),
        implementation=dict(engine=ENGINE_VERSION,
            clock_alignment=CLOCK_ALIGNMENT_VERSION,
            frame_comparison_scope='exact-operation-population/3',
            case_execution_pipeline='local-working-set/1',
            target_admission=target_admission_version,
            public_mechanisms=public_mechanism_baseline()['version'],
            fence_association=ASSOCIATION_VERSION,
            **({'capability_snapshot':evolution} if evolution is not None else {}),
            trace_facts=trace_pipeline_module.TRACE_FACT_VERSION,
            trace_parser=native_trace.TRACE_PARSER_VERSION,
            trace_adapters=trace_adapters_module.TRACE_ADAPTER_VERSION,
            investigation=investigation_module.INVESTIGATION_VERSION,
            llm=llm_runner_module.LLM_INTEGRATION_VERSION,
            codrax=codrax_runner_module.CODRAX_INTEGRATION_VERSION,
            anomaly=anomaly_module.ANOMALY_VERSION,metrics=metrics_module.METRICS_VERSION,
            jank_detection=JANK_DETECTION_VERSION,
            **({'operation_display':'all-registered-executions/2'} if manifest.get('local_scopes') else {}))))


def _locations_for(metrics,source):
    return MetricLocationIndex(metrics).locations_for(source)




def _window(location):
    if location.get('start') is None or location.get('end') is None:return None
    factor={'ns':1,'us':1000,'ms':1000000}.get(location.get('unit','us'))
    if factor is None:return None
    return int(location['start']*factor),int(location['end']*factor)


def metric_associations(metrics,sources):
    available={side:set() for side in ('target','baseline')}
    for source in sources:
        if source.get('status')!='observed':continue
        path=Path(source['path'])
        available.setdefault(source['side'],set()).update((source['source_id'],path.name,path.stem))
    output=[]
    for record in metrics:
        locations=[]
        for location in record.get('locations',[]):
            trace_id=str(location.get('trace_id',''))
            if trace_id not in available.get(record['side'],set()):status='missing_trace'
            elif _window(location) is None:status='missing_range'
            else:status='matched'
            locations.append(dict(trace_id=trace_id,status=status))
        if not locations:status='unlocalized_aggregate'
        elif all(x['status']=='matched' for x in locations):status='matched'
        elif any(x['status']=='matched' for x in locations):status='partial'
        else:status=locations[0]['status']
        output.append(dict(metric_id=record['metric_id'],side=record['side'],status=status,locations=locations))
    return output












def fact_capabilities(raw):
    """Inventory extracted fact families without converting absence to zero evidence."""
    aggregate=raw.get('aggregate_facts') or {}
    indexed=raw.get('compact_index') or {}
    event_counts=aggregate.get('resource_event_counts') or {}
    families={
        'scheduler_intervals':max(sum(len(rows) for rows in raw.get('states',{}).values()),
                                  int(indexed.get('states') or 0),
                                  sum(int(row.get('interval_count') or 0)
                                      for row in aggregate.get('thread_states',[]))),
        'function_intervals':max(sum(len(rows) for rows in raw.get('functions',{}).values()),
                                 int(indexed.get('functions') or 0)),
        'wakeup_events':max(sum(len(rows) for rows in raw.get('wakes',{}).values()),
                            int(indexed.get('wakes') or 0)),
        'priority_events':max(sum(len(rows) for rows in raw.get('priorities',{}).values()),
                              int(event_counts.get('__sched_priority',0))+
                              int(event_counts.get('sched_pi_setprio',0))),
        'cpu_frequency_events':max(sum(len(rows) for rows in raw.get('cpu_frequencies',{}).values()),
                                   int(event_counts.get('cpu_frequency',0))),
        'cpu_frequency_limit_events':max(sum(len(rows) for rows in raw.get('cpu_frequency_limits',{}).values()),
                                         int(event_counts.get('cpu_frequency_limits',0))),
        'blocked_reason_events':max(sum(len(rows) for rows in raw.get('blocked_reasons',{}).values()),
                                    int(event_counts.get('sched_blocked_reason',0))),
        'binder_endpoint_pairs':len(raw.get('binder_pairs',{}).get('pairs',[])),
        'block_io_intervals':len(raw.get('io_intervals',[])),
        'interrupt_intervals':len(raw.get('interrupt_intervals',[])),
        'cpu_idle_intervals':len(raw.get('cpu_idle_intervals',[])),
        'present_signal_events':len(raw.get('present_signals',[])),
        'binder_endpoint_events':int(event_counts.get('binder_transaction',0))+
                                 int(event_counts.get('binder_transaction_received',0)),
        'block_io_events':sum(int(event_counts.get(name,0)) for name in
                              ('block_rq_issue','block_rq_insert','block_rq_complete')),
        'interrupt_events':sum(int(event_counts.get(name,0)) for name in
                               ('irq_handler_entry','irq_handler_exit','softirq_entry','softirq_exit',
                                'ipi_entry','ipi_exit')),
        'cpu_idle_events':int(event_counts.get('cpu_idle',0)),
        'filemap_events':int(event_counts.get('mm_filemap_add_to_page_cache',0)),
    }
    return {name:dict(status='observed' if count else 'unavailable',count=count)
            for name,count in families.items()}










def _analyze_run(run_dir,*,workers=None,backend=None,resume=False,publication_guard=nullcontext,source_lifecycle=None,capture_case_receipt=False):
    if type(capture_case_receipt) is not bool:raise ValueError('derived receipt request must be boolean')
    run=Path(run_dir).resolve();manifest=read_json(run/'import.json');config=manifest['config']
    _raise_if_cancelled(run,'analysis_start')
    workers=config.get('workers',8) if workers is None else workers;backend=backend or config.get('backend','numpy')
    if workers<1 or workers>64:raise ValueError('workers must be between 1 and 64')
    if any(row.get('acquisition_ref') for row in manifest['sources']):
        if source_lifecycle is None:raise ValueError('deferred sources require their acquisition owner')
        source_lifecycle.validate(manifest['sources'])
    analysis_fingerprint=_analysis_fingerprint(manifest,backend)
    snapshot_errors={}
    with PhaseProgress('source_validation',run_id=manifest['run_id'],finished=0,total=len(manifest.get('sources',[]))) as progress:
        for position,row in enumerate(manifest.get('sources',[]),1):
            progress.update(side=row.get('side'),current=row.get('path'))
            snapshot_errors[row['source_id']]=_source_snapshot_error(row)
            progress.update(finished=position)
    snapshot_errors={key:value for key,value in snapshot_errors.items() if value}
    existing_path=run/'analysis.json'
    if resume and existing_path.is_file():
        existing=read_json(existing_path)
        from .native_execution import completed_kernel_matches
        if (not snapshot_errors and existing.get('analysis_fingerprint')==analysis_fingerprint
                and completed_kernel_matches(run)
                and existing.get('status')=='succeeded' and (not capture_case_receipt
                    or _has_single_case_receipt(run,analysis_fingerprint))):
            LOG.warning('run_id=%s stage=resume status=reused reason=successful_analysis_fingerprint_match',manifest['run_id'])
            append_event(run,run_id=manifest['run_id'],stage='resume',status='reused',reason='successful_analysis_fingerprint_match')
            with publication_guard():
                if not (run/'reconciliation.json').is_file():
                    existing['task_graph']=build_task_graph(
                        existing.get('sources',[]),existing.get('findings',[]),existing.get('decisions',[]),
                        existing.get('groups',[]),existing.get('optimizations',[]),
                        config.get('constraints',{}),existing.get('codrax'),
                        population_discovery=existing.get('population_discovery'),
                        deep_investigation_plan=existing.get('deep_investigation_plan'),
                        llm=existing.get('llm'))
                    write_json(existing_path,existing)
                    _export_reconciliation(run,existing)
                if not (run/'report.html').is_file():render_run(run)
            return existing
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
    )
    LOG.warning('run_id=%s stage=scope_catalog status=loaded cases=%d operations=%d origin=import_snapshot',
                manifest['run_id'],len({row.get('test_case_name') for row in manifest.get('local_scopes') or []}),
                len(manifest.get('local_scopes') or []))
    from .native_execution import run_trace
    from perfsage.native_unit import NativeUnitCancelled
    try:
        return run_trace(context,resume=resume,capture_case_receipt=capture_case_receipt)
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
    from .case_checkpoint import read_checkpoint_header
    paths=list((run/'case-checkpoints').glob('*.json'))
    if len(paths)!=1:return False
    header=read_checkpoint_header(paths[0],include_metadata=False)
    return header.get('schema')=='case-checkpoint/1' and header.get('fingerprint')==fingerprint


def _case_memory_headroom(context):
    from ..parse_admission import settings,memory_sample
    policy=settings(context.run.parent,workers=context.workers)
    budget=policy.get('memory_bytes')
    if budget is None:return True
    used,available=memory_sample(policy.get('root_pid'))
    return available>0 and used<budget


def publish_case_receipts(context,receipts,batch_count,*,excluded=()):
    """Publication entry consumes derived data; all reduction is native."""
    from .native_execution import publish_receipts
    return publish_receipts(context,receipts,batch_count,excluded=excluded)


def publish_derived_run(manifest,run,receipts,batch_count,*,workers):
    """Application facade for committed immutable case shards only."""
    run=Path(run).resolve();run.mkdir(parents=True,exist_ok=False)
    config=manifest['config'];catalog=Catalog(run.parent/'catalog.sqlite')
    catalog.create(manifest['run_id'],config,str(run/'import.json'))
    write_json(run/'import.json',manifest)
    context=AnalysisContext(run,manifest,config,workers,config.get('backend','numpy'),
        _analysis_fingerprint(manifest,config.get('backend','numpy')),catalog,perf_counter())
    return publish_case_receipts(context,receipts,batch_count)






















































def _persist_run_analysis(context: AnalysisContext, validated: ValidatedAnalysis, *, finding_reader=None) -> Dict[str, Any]:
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


def analyze_run(run_dir,*,workers=None,backend=None,resume=False,publication_guard=nullcontext,source_lifecycle=None,capture_case_receipt=False):
    """Run analysis and durably record terminal failures without caching them."""
    run=Path(run_dir).resolve();manifest=read_json(run/'import.json')
    catalog=Catalog(run.parent/'catalog.sqlite')
    if resume:_clear_cancellation(run,manifest['run_id'])
    try:
        result=_analyze_run(run,workers=workers,backend=backend,resume=resume,publication_guard=publication_guard,source_lifecycle=source_lifecycle,
            capture_case_receipt=capture_case_receipt)
        clean_completed_run(run,result['status'])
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
    from .native_execution import continue_run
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


def render_run(run_dir):
    run=Path(run_dir).resolve();started=perf_counter()
    from .result_store import ResultReader
    reader=ResultReader(run/'analysis.json')
    result=reader.read_metadata()
    changed=False
    for node in result.get('task_graph',{}).get('nodes',[]):
        if node.get('kind')=='render' and node.get('status')!='succeeded':
            node['status']='succeeded';changed=True
    from .result_writer import update_fields
    if changed:update_fields(run/'analysis.json',{'task_graph':result.get('task_graph',{})})
    from .frame_explanation_assets import prepare
    from ..output_branding import write_report
    from ..trace_validity import annotate_report,save_notice
    invalid=result.get('coverage',{}).get('invalid_traces',0)
    save_notice(run,invalid)
    from .artifact_io import write_text_chunks
    from .report import render_saved_chunks
    from .prepared_report_frames import PreparedReportFrames
    with PreparedReportFrames(run) as frame_rows:
        prepare(run/'analysis.json',frame_rows=frame_rows)
        path=write_report(run/'report.html',lambda:render_saved_chunks(run/'analysis.json',
            transform=lambda html:annotate_report(html,invalid),frame_rows=frame_rows),write_text_chunks)
    Catalog(run.parent/'catalog.sqlite').stage(result['run_id'],'render','succeeded',str(path),elapsed_ms=round((perf_counter()-started)*1000,3))
    Catalog(run.parent/'catalog.sqlite').stage(result['run_id'],'complete',result['status'],str(path))
    append_event(run,run_id=result['run_id'],stage='render',status='succeeded',artifact=str(path))
    return path


def compare_results(left,right):
    def artifact(value):
        path=Path(value)
        return path/'analysis.json' if path.is_dir() else path
    a,b=read_json(artifact(left)),read_json(artifact(right))
    def summary(x):return dict(status=x['status'],sources=x['coverage'],groups=len(x['groups']),findings=len(x['findings']),ledger=x['ledgers']['overall'])
    ga={g['id']:g for g in a['groups']};gb={g['id']:g for g in b['groups']}
    common=sorted(set(ga)&set(gb))
    changed=[dict(group_id=identity,left_status=ga[identity].get('status'),right_status=gb[identity].get('status'),
                  left_impact=ga[identity].get('affected_metric_count'),right_impact=gb[identity].get('affected_metric_count'))
             for identity in common if (ga[identity].get('status'),ga[identity].get('affected_metric_count'))!=
                                         (gb[identity].get('status'),gb[identity].get('affected_metric_count'))]
    return dict(left=summary(a),right=summary(b),group_ids_added=sorted(set(gb)-set(ga)),
                group_ids_removed=sorted(set(ga)-set(gb)),group_changes=changed,
                unchanged_group_count=len(common)-len(changed))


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
        artifacts={name:str(run/name) for name in ('import.json','analysis.json','analysis-frame-explanations.json','reconciliation.json','report.html','events.jsonl') if (run/name).is_file()})
