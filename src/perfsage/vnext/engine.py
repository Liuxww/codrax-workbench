"""Isolated vNext orchestration: import, analyze, render, resume and compare."""
from contextlib import nullcontext
from pathlib import Path
from time import perf_counter,time
from datetime import datetime
import json
import logging
import os
import uuid

from perfsage.result_retention import clean_completed_run
from .importer import digest as file_digest
from perfsage.native_library import discover_native_library
from . import ENGINE_VERSION
from ..trace_versions import TRACE_FACT_VERSION, TRACE_PARSER_VERSION, TRACE_ADAPTER_VERSION
from ..analysis.rules import INVESTIGATION_VERSION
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
from .codrax_runner import validate_config as validate_codrax_config
from .llm_runner import validate_config as validate_llm_config
from .io_converter import validate_config as validate_io_conversion_config
from .local_tools import collect as collect_local_tools, io_converter_config as local_io_converter_config
from ..trace_clock import CLOCK_ALIGNMENT_VERSION
from .trace_converter import validate_config as validate_trace_conversion_config
from .reconciliation import build_reconciliation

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


def create_run(inputs,workspace,*,baseline=None,metrics=None,refresh_hz=None,run_id=None,backend=None,workers=None,config_path=None,source_index=None,history_runs=None,jank_mode=None,jank_marker=None,tool_dir=None,analysis_config=None,resume_import=False,immutable_local=False,planned_sources=None,runtime_workers=None,source_bindings=None,acquisition_metadata=None):
    if runtime_workers is not None and (type(runtime_workers) is not int or not 1<=runtime_workers<=64):
        raise ValueError('runtime_workers must be an integer in 1..64')
    with PhaseProgress('import_prepare',run_id=run_id or 'pending',message='初始化导入任务',
                       target_inputs=len(inputs),baseline_inputs=len(baseline or [])):
        return _create_run(inputs,workspace,baseline=baseline,metrics=metrics,refresh_hz=refresh_hz,
            run_id=run_id,backend=backend,workers=workers,config_path=config_path,source_index=source_index,
            history_runs=history_runs,jank_mode=jank_mode,jank_marker=jank_marker,
            tool_dir=tool_dir,analysis_config=analysis_config,resume_import=resume_import,immutable_local=immutable_local,planned_sources=planned_sources,runtime_workers=runtime_workers,source_bindings=source_bindings,acquisition_metadata=acquisition_metadata)


def _create_run(inputs,workspace,*,baseline=None,metrics=None,refresh_hz=None,run_id=None,backend=None,workers=None,config_path=None,source_index=None,history_runs=None,jank_mode=None,jank_marker=None,tool_dir=None,analysis_config=None,resume_import=False,immutable_local=False,planned_sources=None,runtime_workers=None,source_bindings=None,acquisition_metadata=None):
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
    manifest=dict(schema='perfsage-vnext-import/1',run_id=run_id,created=time(),sources=sources,cache_scope='run',
                   metrics=metric_bundle['records'],present_fences=metric_bundle['present_fences'],
                   comparison_context=metric_bundle['comparison_context'],
                   provider_events=[],provider_jank_count=0,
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
            trace_facts=TRACE_FACT_VERSION,
            trace_parser=TRACE_PARSER_VERSION,
            trace_adapters=TRACE_ADAPTER_VERSION,
            investigation=INVESTIGATION_VERSION,
            llm=llm_runner_module.LLM_INTEGRATION_VERSION,
            codrax=codrax_runner_module.CODRAX_INTEGRATION_VERSION,
            anomaly=anomaly_module.ANOMALY_VERSION,metrics=metrics_module.METRICS_VERSION,
            jank_detection=JANK_DETECTION_VERSION,
            **({'operation_display':'all-registered-executions/2'} if manifest.get('local_scopes') else {}))))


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
    return False


def _case_memory_headroom(context):
    from ..parse_admission import settings,memory_sample
    policy=settings(context.run.parent,workers=context.workers)
    budget=policy.get('memory_bytes')
    if budget is None:return True
    used,available=memory_sample(policy.get('root_pid'))
    return available>0 and used<budget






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

