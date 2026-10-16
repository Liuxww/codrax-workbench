"""Isolated vNext orchestration: import, analyze, render, resume and compare."""
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed, wait, FIRST_COMPLETED
from concurrent.futures.process import BrokenProcessPool
from dataclasses import replace
from contextlib import nullcontext
from pathlib import Path
from time import perf_counter,time
from datetime import datetime
from statistics import median
import json
import logging
import os
import multiprocessing
import tempfile
import uuid
import sqlite3

from perfsage.stage_cache_vnext import StageCache
from perfsage.result_retention import cache_home, source_cache_root, source_cache_path, clean_completed_run
from perfsage.query_runtime import SourceQueryRuntime, SourceQueryJob
from perfsage.fact_query_index import FactQueryIndex
from perfsage.fact_record_store import SnapshotReference, write_snapshot
from perfsage.interval_ops import StateDurationOperator
from perfsage.trace_pipeline_vnext import file_digest,snapshot,query_snapshot
from perfsage.provider_v2 import ProviderSession
from perfsage import trace_pipeline_vnext as trace_pipeline_module
from perfsage import native_trace
from perfsage.platform_knowledge import OPENHARMONY_DFX_TAGS, required_trace_tags
from perfsage.native_library import discover_native_library
from perfsage import trace_adapters as trace_adapters_module
from . import ENGINE_VERSION, REPORT_VERSION
from . import investigation as investigation_module
from . import anomaly as anomaly_module
from . import metrics as metrics_module
from . import codrax_runner as codrax_runner_module
from . import llm_runner as llm_runner_module
from .catalog import Catalog
from .configuration import load_configuration
from .run_pipeline import (AnalysisContext, ParsedSources, PreparedFacts, DeepEvidence,
                           InvestigationResults, ValidatedAnalysis, ContinuedEvidence,
                           MetricAuthority, SourceFactInventory, ShallowQueryJobs, BatchStageCache,
                           PopulationValidation, GroupedFindings, RunAssessment, DeepQueryPlan, RootCalculations)
from typing import Any, Dict
from .contracts import stable_id,validate_constraints
from .jank_detection import (validate_config as validate_jank_detection, detect as detect_jank,
                             excluded_jank_thread,JANK_DETECTION_VERSION,frame_markers,DO_FRAME)
from .importer import scan,read_metric_bundle
from .case_identity import from_trace_path,from_source
from .phase_progress import PhaseProgress
from .investigation import (group_findings,attach_counterexamples,
                            invalidate_optimizations_from_group_validation)
from ..analysis.pipeline import analyze_observation, plan_evidence_query, analysis_policy
from .anomaly import select as select_anomalies, normalize_name, plan_unlabelled_fragments
from .metrics import comparison_contract,single_dataset_contract,ledgers,mechanism_ledger
from .task_graph import build as build_task_graph
from .source_review import load_index,review as review_source
from .aggregation import build_scope_views
from .metric_locations import MetricLocationIndex
from .cross_frame import discover as discover_cross_frame_patterns,hypothesis_signature
from .cross_frame_anomaly import discover as discover_cross_frame_anomalies
from .representative_selection import select as select_representatives
from .population_discovery import discover as discover_population_anomalies
from .hypothesis_validation import validate as validate_hypotheses
from .impact_attribution import build as build_impact_attribution,build_pattern_attribution
from .external_frames import resolve as resolve_external_frames
from .application_scope import infer as infer_application_scope,build_resource_lenses,recover_frame_thread_names
from .codrax_runner import delegate as delegate_codrax,validate_config as validate_codrax_config
from .llm_runner import resolve_frames as resolve_llm_frames,validate_config as validate_llm_config
from .io_converter import enrich as enrich_io,validate_config as validate_io_conversion_config
from .local_tools import (collect as collect_local_tools,apply_scopes as apply_local_scopes,
                          io_converter_config as local_io_converter_config)
from ..trace_clock import source_clock_alignment, CLOCK_ALIGNMENT_VERSION
from .fact_model import load_facts
from .trace_converter import (convert as convert_trace,validate_config as validate_trace_conversion_config,
                              TRACE_CONVERTER_VERSION)
from .reconciliation import build_reconciliation
from .legacy_frame_matching import plan as plan_frame_matches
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


def _continuation_protocol(observation,source,query,result,generation=1):
    """Describe exactly what a bounded deep query completed and can resume."""
    graph=result.get('wakeup_source_graph') or {}
    query_identity=[observation.get('observation_id'),query.get('thread_id'),
        query.get('start_time_us'),query.get('end_time_us'),query.get('investigation_profile')]
    if 'investigation_profiles' in query:query_identity.append(query['investigation_profiles'])
    query_id=stable_id('query',query_identity)
    dependency_fingerprint=stable_id('query-dependencies',{
        'source_id':source.get('source_id'),'source_sha256':source.get('sha256'),
        'metric_id':observation.get('metric_id'),'sample_id':observation.get('sample_id'),
        'engine':ENGINE_VERSION})
    frontier=list(graph.get('frontier') or [])
    reasons=[]
    if graph.get('status')=='budget_exhausted':
        reasons.append(dict(code='wakeup_node_budget_exhausted',
            scope={'thread_id':query.get('thread_id'),'frontier':frontier}))
    requested_scope=dict(thread_id=query.get('thread_id'),
        start_ns=int(query.get('start_time_us',0))*1000,
        end_ns=int(query.get('end_time_us',0))*1000,
        event_families=list((observation.get('investigation_plan') or {}).get('fact_families') or []))
    quality=result.get('quality') or {}
    gaps=[]
    if isinstance(quality,dict):
        for item in quality.get('gaps',[]) or quality.get('quality_gaps',[]):
            gaps.append(item if isinstance(item,dict) else {'code':str(item)})
    elif isinstance(quality,list):
        for item in quality:
            if isinstance(item,dict):
                gaps.append(dict(item,code=str(item.get('reason') or item.get('code') or 'trace_quality_gap')))
            else:gaps.append({'code':str(item)})
    if int(result.get('unknown_ns') or 0)>0:
        gaps.append({'code':'scheduler_coverage_incomplete','unknown_ns':int(result['unknown_ns']),
                     'scope':{'thread_id':query.get('thread_id'),
                              'start_ns':int(query.get('start_time_us',0))*1000,
                              'end_ns':int(query.get('end_time_us',0))*1000}})
    for gap in gaps:
        reasons.append(dict(code='source_quality_gap',scope=gap.get('scope') or requested_scope,
                            detail=gap))
    completed_coverage=dict(time_range_complete=True,thread_scope_complete=True,
        event_families_complete=not bool(gaps),wakeup_graph_nodes=len(graph.get('nodes') or []),
        wakeup_graph_edges=len(graph.get('edges') or []),wakeup_frontier_count=len(frontier))
    token_payload=[query_id,dependency_fingerprint,generation,frontier,
                   len(graph.get('nodes') or []),len(graph.get('edges') or [])]
    return dict(schema='perfsage-vnext-continuation/1',query_id=query_id,
        semantic_version='deep-query/1',dependency_fingerprint=dependency_fingerprint,
        source_snapshot={'source_id':source.get('source_id'),'sha256':source.get('sha256')},
        business_snapshot={'metric_id':observation.get('metric_id'),'sample_id':observation.get('sample_id')},
        requested_scope=requested_scope,completed_coverage=completed_coverage,
        quality_gaps=gaps,partial_reasons=reasons,
        effective_budget={'max_wakeup_nodes':query.get('max_wakeup_nodes'),
                          'max_wakeup_depth':query.get('max_wakeup_depth')},
        committed_shard_ids=[source.get('sha256')] if source.get('sha256') else [],
        generation=generation,continuation_token=stable_id('continuation-token',token_payload) if frontier else None,
        stop_reason=('budget_exhausted' if frontier else
                     'completed_no_wakeup_source' if graph.get('status')=='no_observed_wakeup_source'
                     else 'completed'))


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
    """Read-only format/capability probe. It never creates analysis claims."""
    probe_started=perf_counter()
    config=_configuration(config_path);fence_config=config.setdefault('present_fence',{})
    config['trace_conversion']=validate_trace_conversion_config(config.get('trace_conversion'))
    from ..trace_streamer import validate_config as validate_streamer_config
    config['trace_streamer']=validate_streamer_config(config.get('trace_streamer'))
    adapter=native_trace.validate_present_fence_adapter(fence_config.get('adapter'))
    budgets=config.get('budgets',{})
    limits=dict(max_bytes=int(budgets.get('max_trace_bytes',256*1024*1024)),
                max_events=int(budgets.get('max_events_per_trace',1000000)),
                compact_direct_max_bytes=int(budgets.get('compact_direct_max_bytes',8*1024*1024)),
                present_fence_adapter=adapter,trace_conversion=config['trace_conversion'],
                trace_streamer=config.get('trace_streamer'),
                function_candidate_policy=config.get('function_candidate_policy'))
    scan_started=perf_counter()
    scanned=scan(inputs,event_names=adapter.get('event_names',[]),max_bytes=limits['max_bytes'],
                 trace_conversion=config['trace_conversion'],workers=int(config.get('workers',8)))
    scan_elapsed=round((perf_counter()-scan_started)*1000,3)
    rows=[];parse_elapsed=0
    from .evidence_capabilities import source_capabilities
    known_capabilities=('scheduler_intervals','synchronous_markers','asynchronous_markers',
        'wakeup_sources','binder_endpoints_partial','typed_block_io_pairs','kernel_blocked_reasons',
        'cpu_frequency_points','cpu_idle_intervals','explicit_present_signals')
    with tempfile.TemporaryDirectory(prefix='perfsage-vnext-probe-') as probe_directory:
      for source in scanned:
        item=source.to_dict();item['capabilities']=[]
        if source.status=='observed':
            try:
                source_started=perf_counter()
                raw=_snapshot_source(item,Path(probe_directory)/'probe.sqlite',limits)
                elapsed=round((perf_counter()-source_started)*1000,3);parse_elapsed+=elapsed
                quality_status='partial' if raw['quality_issue_count'] else 'observed'
                lifecycle_rows=[entry for values in raw.get('thread_lifecycles',{}).values() for entry in values]
                identity_issues=[row for row in raw.get('quality',[]) if 'lifecycle' in row.get('reason','')]
                item.update(event_count=raw['event_count'],quality_issue_count=raw['quality_issue_count'],
                    quality=dict(status=quality_status,issues=raw.get('quality',[]),
                                 issue_count=raw['quality_issue_count'],open_markers=raw.get('open_markers',0)),
                    clock=dict(domain='trace-local',unit='ns',first_ns=raw.get('first_ns'),last_ns=raw.get('last_ns'),
                               duration_ns=(raw['last_ns']-raw['first_ns']) if raw.get('first_ns') is not None and raw.get('last_ns') is not None else None,
                               per_cpu_monotonic=True,cross_cpu_total_order='not_proven'),
                    identity=dict(thread_count=len(raw.get('thread_names',{})),
                                  lifecycle_count=len(lifecycle_rows),
                                  open_lifecycles=sum(row.get('end_ns') is None for row in lifecycle_rows),
                                  anomalies=identity_issues),
                    extractor_backend=raw.get('extractor_backend'),scheduler_backend=raw.get('scheduler_backend'),
                    marker_backend=raw.get('marker_backend'),elapsed_ms=elapsed)
                if raw.get('source_conversion'):
                    item['conversion']={key:raw['source_conversion'].get(key) for key in
                        ('adapter','semantic_version','output_format','sha256','size_bytes','cache_hit','elapsed_ms')}
                capabilities=fact_capabilities(raw)
                if capabilities['scheduler_intervals']['count']:item['capabilities'].append('scheduler_intervals')
                if capabilities['function_intervals']['count']:item['capabilities'].append('synchronous_markers')
                if any(row.get('async_marker') for rows in raw['functions'].values() for row in rows):
                    item['capabilities'].append('asynchronous_markers')
                if capabilities['wakeup_events']['count']:item['capabilities'].append('wakeup_sources')
                if capabilities['binder_endpoint_events']['count'] or raw.get('binder_events'):
                    item['capabilities'].append('binder_endpoints_partial')
                if raw.get('io_intervals'):item['capabilities'].append('typed_block_io_pairs')
                if capabilities['blocked_reason_events']['count']:item['capabilities'].append('kernel_blocked_reasons')
                if capabilities['cpu_frequency_events']['count']:item['capabilities'].append('cpu_frequency_points')
                if raw.get('cpu_idle_intervals'):item['capabilities'].append('cpu_idle_intervals')
                if raw.get('present_signals'):item['capabilities'].append('explicit_present_signals')
                item['unavailable_capabilities']=[name for name in known_capabilities if name not in item['capabilities']]
                item['evidence_capabilities']=source_capabilities(item,raw)
            except Exception as exc:
                item.update(status='failed',error=str(exc),error_type=type(exc).__name__)
        if 'evidence_capabilities' not in item:item['evidence_capabilities']=source_capabilities(item)
        rows.append(item)
    metric_error=None;metric_bundle=dict(records=[],present_fences=[],comparison_context={})
    if metrics:
        try:metric_bundle=read_metric_bundle(metrics)
        except Exception as exc:metric_error=dict(error_type=type(exc).__name__,error=str(exc))
    associations=metric_associations(metric_bundle['records'],rows) if not metric_error else []
    association_summary=dict(records=len(metric_bundle['records']),
        matched=sum(row['status']=='matched' for row in associations),
        unresolved=sum(row['status']!='matched' for row in associations),error=metric_error)
    result=dict(schema='perfsage-vnext-probe/1',engine=ENGINE_VERSION,sources=rows,
        metric_associations=associations,metric_probe=association_summary,
        stage_metrics=[dict(stage='scan',status='succeeded',elapsed_ms=scan_elapsed,items=len(scanned)),
                       dict(stage='parse_probe',status='partial' if any(r['status']!='observed' for r in rows) else 'succeeded',
                            elapsed_ms=round(parse_elapsed,3),items=len(rows))],
        summary=dict(total=len(rows),supported=sum(r['status']=='observed' for r in rows),
                      failed=sum(r['status']=='failed' for r in rows),
                      unsupported=sum(r['status']=='unsupported' for r in rows),
                      quality_partial=sum(r.get('quality',{}).get('status')=='partial' for r in rows),
                      metric_records=len(metric_bundle['records']),matched_metrics=association_summary['matched'],
                      unresolved_metrics=association_summary['unresolved'],
                      elapsed_ms=round((perf_counter()-probe_started)*1000,3)))
    if output:write_json(output,result)
    return result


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


def _without_excluded_jank_threads(metrics,parsed):
    """Exclude non-application AOSP frame roots before counts and investigation."""
    from ..aosp_frame_identity import application_frame_thread_name, DO_FRAME as AOSP_FRAME
    by_trace={}
    aosp_threads={}
    for source,raw,_ in parsed:
        if raw is None:continue
        path=Path(source['path'])
        frame_threads={int(tid) for tid,spans in (raw.get('functions') or {}).items()
                       if any(AOSP_FRAME.match(str(span.get('name') or '')) for span in spans)}
        for alias in (source['source_id'],str(path),str(path.resolve()),path.name,path.stem):
            by_trace.setdefault((source['side'],str(alias)),[]).append(raw.get('thread_names') or {})
            aosp_threads.setdefault((source['side'],str(alias)),set()).update(
                frame_threads)
    kept=[];excluded=[]
    for record in metrics:
        if record.get('metric_kind')!='jank':
            kept.append(record);continue
        scope=record.get('scope') or {}
        # A qualifying radar event and its observed frame identity are the
        # authority; package-shaped comm names are only a heuristic for other
        # detectors. Preserve explicit exclusions for radar as well.
        radar=(record.get('snapshot_id')=='trace-derived' and
               record.get('metric_definition_id')=='jank_event_sync' and
               record.get('authority')=='trace_marker' and scope.get('detector')=='jank_event_sync')
        reject=excluded_jank_thread(record.get('thread_name')) or excluded_jank_thread(scope.get('thread_name'))
        for location in record.get('locations') or []:
            if reject:break
            if excluded_jank_thread(location.get('thread_name')):
                reject=True;break
            identities=(location.get('thread_id'),location.get('provider_thread_id'),
                        scope.get('provider_thread_id'))
            for names in by_trace.get((record.get('side'),str(location.get('trace_id'))),[]):
                if any(tid is not None and excluded_jank_thread(names.get(str(tid))) for tid in identities):
                    reject=True;break
                candidates=aosp_threads.get((record.get('side'),str(location.get('trace_id'))),set())
                if not radar and any(tid is not None and (int(tid) in candidates or scope.get('platform') in ('aosp','android'))
                       and not application_frame_thread_name(names.get(str(tid),names.get(int(tid))))
                       for tid in identities):
                    reject=True;break
            if reject:break
        (excluded if reject else kept).append(record)
    return kept,excluded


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


def _unlabelled_candidates(raw):
    candidates=[]
    for tid,rows in raw['functions'].items():
        if excluded_jank_thread((raw.get('thread_names') or {}).get(str(tid))):
            continue
        for row in rows:
            if trace_pipeline_module.is_frame_like_span(row['name']):candidates.append((int(tid),row))
    if not candidates:
        candidates=sorted([(int(tid),row) for tid,rows in raw['functions'].items()
                           if not excluded_jank_thread((raw.get('thread_names') or {}).get(str(tid)))
                           for row in rows],
                          key=lambda p:p[1]['end_ns']-p[1]['start_ns'],reverse=True)[:20]
    return candidates


def _aggregate_thread_signals(raw):
    """Build non-causal thread hints from the bounded native summary.

    These hints may prioritize materialization when the observation budget is
    tight.  They never replace per-window evidence or become a root cause.
    """
    output={}
    for row in (raw.get('aggregate_facts') or {}).get('thread_states',[]):
        states={name:float(row.get(field) or 0)
                for name,field in (('running','running_time_ms'),('runnable','runnable_time_ms'),
                                   ('sleep','sleep_time_ms'),('d','uninterruptible_sleep_time_ms'))}
        dominant=max(states,key=states.get) if any(states.values()) else None
        pressure=states['running']+states['runnable']+states['d']
        output[int(row['thread_id'])]=dict(dominant_state=dominant,state_time_ms=states,
            pressure_time_ms=pressure,interval_count=int(row.get('interval_count') or 0),
            scope='whole_trace_non_causal_hint')
    return output


def derive_observations(source,raw,metrics,backend,max_threads=32,max_wakeup_nodes=256,max_wakeup_depth=8,
                        analysis_depth='deep',candidate_plan=None,defer_query=False,query_facts=None):
    pending=[]
    locations=_locations_for(metrics,source)
    if locations:
        rank_windows=sorted({window for _,location,_ in locations if not location.get('thread_id')
                             for window in [_window(location)] if window})
        rankings={window:[] for window in rank_windows}
        if rank_windows:
            for thread,rows in raw['states'].items():
                measured=StateDurationOperator(rows,trace_pipeline_module.STATES).query(rank_windows,backend)
                for window,values in zip(rank_windows,measured):
                    overlap=sum(int(value) for value in values[:-1])
                    if overlap:rankings[window].append((overlap,int(thread)))
            for window in rank_windows:rankings[window].sort(key=lambda x:(-x[0],x[1]))
        for record,location,location_index in locations:
            window=_window(location)
            if not window:continue
            if location.get('thread_id'):
                tids=[location.get('thread_id')];thread_total=1
            else:
                ranked=list(rankings.get(window,[]))
                if not ranked:ranked=[(0,int(t)) for t in raw['functions']]
                thread_total=len(ranked)
                tids=[thread for _,thread in ranked[:max_threads]]
            if not tids:tids=[int(t) for t in raw['functions']]
            for tid in tids:
                query=dict(thread_id=int(tid),start_time_us=window[0]//1000,end_time_us=max(window[0]//1000+1,window[1]//1000),
                           max_wakeup_nodes=max_wakeup_nodes,max_wakeup_depth=max_wakeup_depth,
                           analysis_depth=analysis_depth)
                if record['metric_kind'] in ('jank','jank_reference'):
                    query.update(include_scheduler_transitions=True,include_frame_trace=True,frame_start_ns=window[0],frame_end_ns=window[1])
                    query['frame_vsync_id']=(record.get('scope') or {}).get('do_frame_vsync_id')
                scope=dict(record.get('scope',{}))
                if record.get('startup_type') is not None:scope.setdefault('startup_type',record['startup_type'])
                if location.get('phase') is not None:scope['startup_phase']=location['phase']
                pending.append((query,dict(observation_id=stable_id('observation',[record['metric_id'],source['source_id'],
                    location_index,window[0],window[1],tid]),
                    source_id=source['source_id'],trace_id=Path(source['path']).stem,side=source['side'],thread_id=tid,
                    metric_id=record['metric_id'],metric_kind=record['metric_kind'],count=record['count'],scope=scope,
                    sample_id=record.get('sample_id'),metric_definition_id=record.get('metric_definition_id'),
                    definition_revision=record.get('definition_revision'),
                    startup_type=record.get('startup_type'),startup_phase=location.get('phase'),
                    measurement=record.get('measurement'),
                    analysis_depth=analysis_depth,
                    start_ns=window[0],end_ns=window[1],evidence_refs=[source.get('original_path',source['path']),location],
                    thread_selection=dict(total=thread_total,selected=len(tids),truncated=thread_total>len(tids),
                                          reason='location_thread' if location.get('thread_id') else 'top_observed_coverage'))))
    else:
        candidates=_unlabelled_candidates(raw)
        for tid,row in candidates:
            plan_key='%s:%s' % (tid,row['id'])
            if candidate_plan is not None and plan_key not in candidate_plan:continue
            phase=trace_pipeline_module.frame_phase(row['name'])
            role=trace_pipeline_module.frame_role(row['name'],phase)
            query=dict(thread_id=tid,start_time_us=row['start_ns']//1000,end_time_us=max(row['start_ns']//1000+1,row['end_ns']//1000),
                       max_wakeup_nodes=max_wakeup_nodes,max_wakeup_depth=max_wakeup_depth,
                       analysis_depth=analysis_depth)
            pending.append((query,dict(observation_id=stable_id('observation',[source['source_id'],tid,row['id']]),
                source_id=source['source_id'],trace_id=Path(source['path']).stem,side=source['side'],thread_id=tid,
                metric_id=None,metric_kind='basic_investigation',count=0,
                scope={'frame_phase':phase,'frame_role':role},start_ns=row['start_ns'],end_ns=row['end_ns'],
                evidence_refs=[source.get('original_path',source['path']),row['source_lines']],analysis_depth=analysis_depth,
                selection_hint=(candidate_plan.get(plan_key) if candidate_plan is not None else None))))
    if defer_query:return pending
    return _materialize_observations(pending,(query_snapshot if query_facts is None else query_facts)(raw,[query for query,_ in pending],backend)
                                     if pending else [])


def _materialize_observations(pending,results):
    if len(pending)!=len(results):raise ValueError('observation query result count mismatch')
    observations=[]
    for (_,observation),result in zip(pending,results):
        observation['result']=result;observations.append(observation)
    return observations


def derive_normal_frame_controls(source,raw,metrics,backend,max_controls=64,defer_query=False,query_facts=None):
    """Materialize bounded controls; an absent anomaly label is not normality."""
    if source.get('side')!='target' or max_controls<1:return []
    metric_windows=[];metric_threads=set()
    for _,location,_ in _locations_for(metrics,source):
        window=_window(location)
        if window:metric_windows.append(window)
        if location.get('thread_id') is not None:metric_threads.add(int(location['thread_id']))
    candidates=[]
    for tid,row in _unlabelled_candidates(raw):
        if metric_threads and int(tid) not in metric_threads:continue
        start=int(row.get('start_ns') or 0);end=int(row.get('end_ns') or 0)
        if end<=start:continue
        if any(start<right and end>left for left,right in metric_windows):continue
        candidates.append((tid,row))
    candidates.sort(key=lambda item:(int(item[1].get('start_ns') or 0),int(item[0]),int(item[1].get('id') or 0)))
    if len(candidates)>max_controls:
        # Deterministic, time-uniform sampling avoids over-representing the
        # beginning of a trace while keeping extraction cost strictly bounded.
        positions=sorted({round(index*(len(candidates)-1)/max(1,max_controls-1))
                          for index in range(max_controls)})
        candidates=[candidates[index] for index in positions]
    pending=[]
    duration_metrics=[m for m in metrics if m.get('metric_kind')=='jank']
    thresholds={m.get('threshold_ns') for m in duration_metrics}
    normal_threshold=(next(iter(thresholds)) if len(thresholds)==1 and None not in thresholds
                      and all(m.get('metric_definition_id')=='frame_duration' for m in duration_metrics) else None)
    for tid,row in candidates:
        start=int(row['start_ns']);end=int(row['end_ns'])
        phase=trace_pipeline_module.frame_phase(row['name'])
        role=trace_pipeline_module.frame_role(row['name'],phase)
        query=dict(thread_id=int(tid),start_time_us=start//1000,end_time_us=max(start//1000+1,end//1000),
                   analysis_depth='shallow')
        pending.append((query,dict(observation_id=stable_id('normal-frame-control',[
            source['source_id'],tid,row['id'],start,end]),source_id=source['source_id'],
            trace_id=Path(source['path']).stem,side='target',thread_id=int(tid),metric_id=None,
            metric_kind='jank_control',count=0,scope={'frame_phase':phase,'frame_role':role},
            control_status=('normal_verified' if normal_threshold is not None and
                            row.get('marker_complete') is True and end-start<=normal_threshold else 'unlabelled'),
            start_ns=start,end_ns=end,evidence_refs=[source.get('original_path',source['path']),row.get('source_lines')],
            analysis_depth='shallow',selection_hint={'selected':False,'kind':'normal_frame_control',
                'reason':'bounded_same_trace_control; outcome_requires_proof'})))
    if defer_query:return pending
    return _materialize_observations(pending,(query_snapshot if query_facts is None else query_facts)(raw,[query for query,_ in pending],backend)
                                     if pending else [])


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


from ..analysis.paired_facts import (
    fact_summaries, _resource_summary_delta,
    _attach_pair_comparison,
)


def _comparison_pairs(contract):
    if not contract:return []
    if contract.get('method')=='multiple_metric_kinds':
        return [pair for child in contract.get('by_metric_kind',{}).values()
                for pair in _comparison_pairs(child)]
    return list(contract.get('matched_pairs') or [])




def attach_comparisons(observations,contract=None):
    """Attach only ComparisonContract pairs; never infer pairing by time."""
    paired=[];by_metric={}
    for row in observations:
        if row.get('metric_id'):by_metric.setdefault((row['side'],row['metric_id']),[]).append(row)
    for pair in _comparison_pairs(contract):
        target=by_metric.get(('target',pair.get('target_metric_id')),[])
        baseline=by_metric.get(('baseline',pair.get('baseline_metric_id')),[])
        if target and baseline:paired.append(dict(target=target,baseline=baseline))
    # Direct callers without a ComparisonContract retain the conservative old
    # inference: exact same sample, metric definition and scope only.
    if contract is None:
        buckets={}
        for row in observations:
            sample=row.get('sample_id')
            if not sample:continue
            key=(row.get('metric_kind'),row.get('metric_definition_id'),
                 json.dumps(row.get('scope',{}),sort_keys=True,ensure_ascii=False),sample)
            buckets.setdefault(key,{}).setdefault(row['side'],[]).append(row)
        paired.extend(dict(target=sides['target'],baseline=sides['baseline'])
                      for sides in buckets.values() if set(sides)==set(('target','baseline')))
    by_observation={row['observation_id']:row for row in observations}
    for pair in (contract or {}).get('frame_matches',[]):
        target=by_observation.get(pair.get('target_observation_id'))
        baseline=by_observation.get(pair.get('baseline_observation_id'))
        if target and baseline:paired.append(dict(target=[target],baseline=[baseline],frame_match=pair))
    for sides in paired:
        targets=sorted(sides['target'],key=lambda x:(x.get('thread_id',0),x['observation_id']))
        baselines=sorted(sides['baseline'],key=lambda x:(x.get('thread_id',0),x['observation_id']))
        for target,baseline in zip(targets,baselines):
            _attach_pair_comparison(target,baseline)
            frame_match=sides.get('frame_match')
            if frame_match:
                target['comparison'].update(frame_match_status=frame_match.get('status'),
                    frame_match_score=frame_match.get('score'),frame_match_quality=frame_match.get('quality'),
                    frame_match_reasons=list(frame_match.get('reasons') or []),
                    frame_match_reason_summary=frame_match.get('reason_summary'),
                    pair_difference=frame_match.get('pair_difference'),
                    frame_match_alternatives=list(frame_match.get('equivalent_baseline_frame_keys') or []),
                    frame_matching_algorithm=((contract or {}).get('frame_matching') or {}).get('algorithm','dual_route_frame_correspondence/1'))
    # Startup samples are often repeated without a trustworthy one-to-one ID.
    # Compare cohort medians without inventing individual pairs or W/I/P moves.
    cohorts={}
    for row in observations:
        if row.get('metric_kind')!='startup' or row.get('comparison',{}).get('status')=='paired':continue
        key=(row.get('metric_definition_id'),json.dumps(row.get('scope',{}),sort_keys=True,ensure_ascii=False))
        cohorts.setdefault(key,{}).setdefault(row['side'],[]).append(row)
    for sides in cohorts.values():
        if not sides.get('target') or not sides.get('baseline'):continue
        def cohort(rows):
            states={}
            for name in sorted({name for row in rows for name in row['result'].get('states_ns',{})}):
                states[name]=median([row['result'].get('states_ns',{}).get(name,0) for row in rows])
            summaries,raw_resources=fact_summaries(row['result'] for row in rows)
            functions={}
            for name in sorted({name for summary in summaries for name in summary}):
                functions[name]={field:median([summary.get(name,{}).get(field,0) for summary in summaries])
                                 for field in ('calls','running_ns','wall_ns','exclusive_running_ns','exclusive_wall_ns')}
            frequencies=[row['median_cpu_frequency'] for row in raw_resources
                         if row['median_cpu_frequency'] is not None]
            def median_map(name):
                keys=sorted({key for row in raw_resources for key in row[name]})
                return {key:median([row[name].get(key,0) for row in raw_resources]) for key in keys}
            resources=dict(median_cpu_frequency=median(frequencies) if frequencies else None,
                median_cpu_max_limit=(median([row['median_cpu_max_limit'] for row in raw_resources
                    if row.get('median_cpu_max_limit') is not None]) if any(
                        row.get('median_cpu_max_limit') is not None for row in raw_resources) else None),
                competing_running_ns=median_map('competing_running_ns'),
                interrupt_ns=median_map('interrupt_ns'),
                cpu_idle_ns=median_map('cpu_idle_ns'),
                io_duration_ns=median([row['io_duration_ns'] for row in raw_resources]),
                blocked_callers=median_map('blocked_callers'),
                binder_pair_count=median([row['binder_pair_count'] for row in raw_resources]))
            return dict(states=states,functions=functions,resources=resources,
                        duration_ns=median([row['end_ns']-row['start_ns'] for row in rows]))
        target_summary=cohort(sides['target']);baseline_summary=cohort(sides['baseline'])
        functions=[]
        for name in sorted(set(target_summary['functions'])|set(baseline_summary['functions'])):
            t=target_summary['functions'].get(name,{});b=baseline_summary['functions'].get(name,{})
            functions.append(dict(function=name,target_calls=t.get('calls',0),baseline_calls=b.get('calls',0),
                call_delta=t.get('calls',0)-b.get('calls',0),target_running_ns=t.get('running_ns',0),
                baseline_running_ns=b.get('running_ns',0),running_delta_ns=t.get('running_ns',0)-b.get('running_ns',0),
                target_wall_ns=t.get('wall_ns',0),baseline_wall_ns=b.get('wall_ns',0),
                wall_delta_ns=t.get('wall_ns',0)-b.get('wall_ns',0),
                target_exclusive_running_ns=t.get('exclusive_running_ns',0),
                baseline_exclusive_running_ns=b.get('exclusive_running_ns',0),
                exclusive_running_delta_ns=t.get('exclusive_running_ns',0)-b.get('exclusive_running_ns',0)))
        comparison=dict(status='cohort',basis='median_unpaired_startup_samples',
            target_sample_count=len(sides['target']),baseline_sample_count=len(sides['baseline']),
            baseline_observation_ids=sorted(row['observation_id'] for row in sides['baseline']),
            duration_delta_ns=target_summary['duration_ns']-baseline_summary['duration_ns'],
            metric_delta=((median([row['measurement']['value'] for row in sides['target'] if row.get('measurement')])-
                           median([row['measurement']['value'] for row in sides['baseline'] if row.get('measurement')]))
                          if all(any(row.get('measurement') for row in sides[side]) for side in ('target','baseline')) else None),
            state_delta_ns={name:target_summary['states'].get(name,0)-baseline_summary['states'].get(name,0)
                            for name in sorted(set(target_summary['states'])|set(baseline_summary['states']))},
            function_deltas=sorted(functions,key=lambda x:(-max(x['running_delta_ns'],x['wall_delta_ns']),x['function'])),
            resource_delta=_resource_summary_delta(target_summary['resources'],baseline_summary['resources']))
        for target in sides['target']:target['comparison']=comparison
        for baseline in sides['baseline']:
            baseline['comparison']=dict(status='cohort_reference',basis='median_unpaired_startup_samples')
    for row in observations:row.setdefault('comparison',dict(status='unpaired'))
    return observations


def comparison_highlight(comparison):
    if comparison.get('status') not in ('paired','cohort'):return None
    resource=comparison.get('resource_delta',{})
    limit=resource.get('median_cpu_max_limit_delta')
    if limit is not None and limit<0:
        return dict(kind='resource',name='CPU最高频率约束',metric='cpu_frequency_limit',delta=limit,unit='trace_frequency_unit')
    competitors=[(name,value) for name,value in resource.get('competing_running_delta_ns',{}).items() if value>0]
    if competitors:
        name,value=max(competitors,key=lambda item:item[1])
        return dict(kind='resource',name=name,metric='competing_running',delta=value,unit='ns')
    frequency=resource.get('median_cpu_frequency_delta')
    if frequency is not None and frequency<0:
        return dict(kind='resource',name='CPU中位频率',metric='cpu_frequency',delta=frequency,unit='trace_frequency_unit')
    io_delta=resource.get('io_duration_delta_ns',0)
    if io_delta>0:return dict(kind='resource',name='块IO请求',metric='io_duration',delta=io_delta,unit='ns')
    interrupts=[(name,value) for name,value in resource.get('interrupt_delta_ns',{}).items() if value>0]
    if interrupts:
        name,value=max(interrupts,key=lambda item:item[1])
        return dict(kind='resource',name=name,metric='interrupt',delta=value,unit='ns')
    functions=[row for row in comparison.get('function_deltas',[])
               if row['running_delta_ns']>0 or row['wall_delta_ns']>0 or row['call_delta']>0]
    if functions:
        row=functions[0]
        return dict(kind='function',name=row['function'],running_delta_ns=row['running_delta_ns'],
                    wall_delta_ns=row['wall_delta_ns'],call_delta=row['call_delta'])
    states=[(name,value) for name,value in comparison.get('state_delta_ns',{}).items() if value>0]
    if states:
        name,value=max(states,key=lambda x:x[1]);return dict(kind='state',name=name,delta_ns=value)
    return dict(kind='none')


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
        if (not snapshot_errors and existing.get('analysis_fingerprint')==analysis_fingerprint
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


def _analyze_run_oracle_context(context,*,resume=False,capture_case_receipt=False):
    """Explicit migration oracle; production entry points must never call this."""
    manifest=context.manifest;config=context.config;run=context.run;workers=context.workers
    source_lifecycle=context.source_lifecycle
    from .case_batches import source_batches
    from .importer import partition_parse_sources
    admitted,excluded=partition_parse_sources(manifest['sources'],config.get('trace_conversion'))
    batches=source_batches(admitted,manifest.get('local_scopes') or [],config.get('trace_conversion'))
    # Independent captures need no task-wide raw working set. Keep comparison
    # groups intact: arbitrary chunks must never redefine baseline candidates.
    if not any(row.get('side')=='baseline' for row in admitted):
        batches=[dict(batch,sources=batch['sources'][offset:offset+workers])
            for batch in batches for offset in range(0,len(batch['sources']),workers)
            if not batch['case_identities']] + [batch for batch in batches if batch['case_identities']]
        order={row['source_id']:index for index,row in enumerate(admitted)}
        batches.sort(key=lambda batch:min(order[row['source_id']] for row in batch['sources']))
    if source_lifecycle is not None or any(batch['case_identities'] for batch in batches) or len(batches)>1:
        return _analyze_case_batches(context,batches,excluded,resume=resume,capture_case_receipt=capture_case_receipt)
    # Unidentified captures cannot be split by execution, but still must not
    # be parsed in-place on a shared directory.
    from .case_working_set import restore_sources
    parsed_sources = _parse_run_sources(context)
    with SourceQueryRuntime(workers,query_snapshot,
                            lambda: _raise_if_cancelled(run,'fact_query')) as runtime:
        context=replace(context,query_runtime=runtime)
        facts = _prepare_run_facts(context, parsed_sources)
        evidence = _extract_run_evidence(context, parsed_sources, facts)
        runtime.release_idle()
        investigation = _investigate_run_evidence(context, facts)
        validated = _validate_run_findings(context, parsed_sources, investigation, facts, evidence)
        restore_sources(facts.sources)
    # Parsing/query ownership ends before publication. The result already owns
    # every required derived fact and operation timeline; no Trace is reopened.
    if capture_case_receipt:
        from .case_checkpoint import pack,write_checkpoint
        batch_id=stable_id('case-batch',[context.analysis_fingerprint,
            [row['source_id'] for row in context.manifest['sources']]])
        checkpoint=dict(schema='case-checkpoint/1',batch_id=batch_id,fingerprint=context.analysis_fingerprint,
            receipt=pack(parsed_sources,facts,evidence,investigation,validated.result),
            reusable=all(row.get('status')=='observed' or row.get('analysis_skipped') for row in facts.sources))
        checkpoint['candidate_facts']=codrax_runner_module.delegation_candidate_facts(investigation.findings,context.config.get('codrax'))
        with context.publication_guard():
            _raise_if_cancelled(run,'case_checkpoint')
            write_checkpoint(run/'case-checkpoints'/(batch_id+'.json'),checkpoint)
        del checkpoint
    del parsed_sources,facts,evidence,investigation
    return _persist_run_analysis(replace(context,query_runtime=None),validated)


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


def _prepare_case_execution(context,job,workers):
    """Parse/query one execution; leave ordered root decisions to the consumer."""
    batch=job['batch'];manifest=context.manifest
    metrics=job['metrics']
    comparison_context=dict(manifest.get('comparison_context') or {})
    if comparison_context.get('matched_pairs'):
        samples={side:{row.get('sample_id') for row in metrics if row.get('side')==side}
                 for side in ('target','baseline')}
        comparison_context['matched_pairs']=[row for row in comparison_context['matched_pairs']
            if row.get('target_sample_id') in samples['target'] and
               row.get('baseline_sample_id') in samples['baseline']]
    batch_manifest=dict(manifest,sources=batch['sources'],metrics=metrics,
                        comparison_context=comparison_context)
    if manifest.get('cache_scope')=='run':
        batch_manifest['_case_cache_namespace']=job['batch_id'].rsplit('-',1)[-1]
    batch_context=replace(context,manifest=batch_manifest,workers=workers)
    payload=dict(job['payload'],workers=workers)
    _log_current_case_batch(manifest['run_id'],'running',payload)
    append_event(context.run,run_id=manifest['run_id'],stage='case_batch',status='running',
                 **payload)
    result=dict(context=batch_context,runtime=None)
    if job['saved']:
        # A prefetched resume receipt must still match inputs at admission,
        # not merely at the earlier whole-task planning snapshot.
        if not any(_source_snapshot_error(row) for row in batch['sources']):
            return result
        job['saved']=None
    if context.source_lifecycle is not None:
        context.source_lifecycle.validate(batch['sources'])
    parsed=_parse_problem_sources(batch_context)
    actual={row[0]['source_id']:row[0] for row in parsed.parsed}
    batch_manifest=dict(batch_manifest,sources=[actual.get(row['source_id'],row) for row in batch_manifest['sources']])
    batch_context=replace(batch_context,manifest=batch_manifest)
    runtime=SourceQueryRuntime(workers,query_snapshot,
        lambda:_raise_if_cancelled(context.run,'fact_query'))
    runtime.__enter__()
    try:
        batch_context=replace(batch_context,query_runtime=runtime)
        facts=_prepare_run_facts(batch_context,parsed)
        evidence=_extract_run_evidence(batch_context,parsed,facts)
        runtime.release_idle()
        roots=_calculate_run_roots(batch_context,facts)
        return dict(context=replace(batch_context,root_calculations=roots),runtime=runtime,parsed=parsed,facts=facts,evidence=evidence)
    except BaseException:
        runtime.__exit__(None,None,None)
        raise


def _close_case_execution(prepared):
    if prepared['runtime'] is not None:
        prepared['runtime'].__exit__(None,None,None)
        prepared['runtime']=None


def _case_memory_headroom(context):
    from ..parse_admission import settings,memory_sample
    policy=settings(context.run.parent,workers=context.workers)
    budget=policy.get('memory_bytes')
    if budget is None:return True
    used,available=memory_sample(policy.get('root_pid'))
    return available>0 and used<budget


def _analyze_case_batches(context,batches,excluded,*,resume=False,capture_case_receipt=False):
    """Prefetch within Trace slots; publish ordered independent checkpoints."""
    from .case_checkpoint import (pack,ReceiptReference,
                                  write_checkpoint,read_checkpoint_header)
    from .case_working_set import release_batch,restore_sources
    from .case_scheduler import prepared_batches
    from .case_batches import batch_metrics
    from .metric_locations import MetricLocationIndex
    receipts=[];manifest=context.manifest
    from .delegation_history import DelegationHistory
    delegation_history=DelegationHistory()
    LOG.warning('run_id=%s stage=case_batch status=planned cases=%d executions=%d batches=%d traces=%d',
        manifest['run_id'],len({name for batch in batches for name in batch['cases']}),
        sum(len(batch['case_identities']) for batch in batches),len(batches),
        sum(len(batch['sources']) for batch in batches))
    jobs=[];metric_index=MetricLocationIndex(manifest.get('metrics',[]))
    for position,batch in enumerate(batches,1):
        _raise_if_cancelled(context.run,'case_batch')
        batch_id=stable_id('case-batch',[context.analysis_fingerprint,
            [row['source_id'] for row in batch['sources']]])
        checkpoint=context.run/'case-checkpoints'/(batch_id+'.json')
        payload=dict(batch=position,batches=len(batches),cases=len(batch['cases']),
            executions=len(batch['case_identities']),ownership=batch['ownership'],sources=len(batch['sources']),
            **(batch['case_identities'][0] if len(batch['case_identities'])==1 else {}))
        saved=read_checkpoint_header(checkpoint,include_metadata=False) if resume and checkpoint.is_file() else None
        reusable=(saved and saved.get('fingerprint')==context.analysis_fingerprint and saved.get('batch_id')==batch_id
                  and saved.get('reusable') and not any(_source_snapshot_error(row) for row in batch['sources']))
        if reusable:
            reference=ReceiptReference.from_header(checkpoint,saved)
            saved['receipt_reference']=reference
        jobs.append(dict(batch=batch,batch_id=batch_id,checkpoint=checkpoint,payload=payload,
                         metrics=batch_metrics(manifest.get('metrics',[]),batch['sources'],index=metric_index),
                         saved=saved if reusable else None))
    # Legacy shared-cache runs retain their layout and serial cleanup contract.
    from .investigation_runtime import InvestigationRuntime
    # Own one spawn pool before starting preparation threads. Cases borrow
    # submissions under their existing slot leases, never create nested pools.
    parser_pool=(ProcessPoolExecutor(max_workers=context.workers,
        mp_context=multiprocessing.get_context('spawn')) if context.workers>1 else nullcontext(None))
    with parser_pool as parse_executor, ThreadPoolExecutor(max_workers=context.workers,thread_name_prefix='case-roots') as root_executor, prepared_batches(jobs,context.workers,
            lambda job,slots:_prepare_case_execution(replace(context,parse_executor=parse_executor,
                investigation_runtime=InvestigationRuntime(slots,lambda:_raise_if_cancelled(context.run,'investigate'),
                    str(context.run/CANCEL_FILE),executor=root_executor)),job,slots),_close_case_execution,
            lambda:_raise_if_cancelled(context.run,'case_batch'),
            parallel=manifest.get('cache_scope')=='run',
            byte_capacity=context.source_lifecycle.residency_limit if context.source_lifecycle is not None else None,
            can_admit=lambda:_case_memory_headroom(context)) as prepared, InvestigationRuntime(
                context.workers,lambda:_raise_if_cancelled(context.run,'investigate'),
                str(context.run/CANCEL_FILE)) as root_runtime:
        for job,working in prepared:
            batch=job['batch'];batch_id=job['batch_id']
            payload=dict(job['payload'],workers=working['context'].workers)
            batch_context=working['context']
            if job['saved']:
                receipts.append(job['saved']['receipt_reference'])
            else:
                # Task-wide budget survives execution boundaries and resume receipts.
                batch_config=dict(context.config,codrax=dict(context.config.get('codrax') or {},
                    _prior_delegation=delegation_history.snapshot()))
                batch_context=replace(batch_context,config=batch_config,investigation_runtime=root_runtime)
                parsed=working['parsed'];facts=working['facts'];evidence=working['evidence']
                investigation=_investigate_run_evidence(batch_context,facts)
                validated=_validate_run_findings(batch_context,parsed,investigation,facts,evidence)
                restore_sources(facts.sources)
                receipt=pack(parsed,facts,evidence,investigation,validated.result)
                checkpoint=dict(schema='case-checkpoint/1',batch_id=batch_id,
                    fingerprint=context.analysis_fingerprint,receipt=receipt,
                    reusable=all(row.get('status')=='observed' or row.get('analysis_skipped') for row in facts.sources))
                if capture_case_receipt:
                    checkpoint['candidate_facts']=codrax_runner_module.delegation_candidate_facts(investigation.findings,context.config.get('codrax'))
                with context.publication_guard():
                    _raise_if_cancelled(context.run,'case_checkpoint')
                    write_checkpoint(job['checkpoint'],checkpoint)
                receipts.append(ReceiptReference.from_checkpoint(job['checkpoint'],checkpoint))
                del receipt,checkpoint
                del parsed,facts,evidence,investigation,validated
            delegation_history.record(receipts[-1].delegation)
            _close_case_execution(working)
            release_batch(context.run,batch_id,batch['sources'],batch_context.manifest)
            if context.source_lifecycle is not None:
                context.source_lifecycle.release(batch_context.manifest['sources'])
            working.clear();working['runtime']=None
            _log_current_case_batch(manifest['run_id'],'completed',payload)
            append_event(context.run,run_id=manifest['run_id'],stage='case_batch',status='completed',
                         finished=len(receipts),total=len(batches),**payload)
    # Global groups and ledgers are rebuilt from all findings/metrics, never TOP lists.
    if capture_case_receipt:
        index=dict(schema='case-receipt-order/1',fingerprint=context.analysis_fingerprint,
            receipts=[dict(filename=reference.path.name,batch_id=reference.batch_id) for reference in receipts])
        with context.publication_guard():
            _raise_if_cancelled(context.run,'case_checkpoint')
            write_json(context.run/'case-receipts.json',index)
    return _publish_case_receipts_oracle(context,(reference.load() for reference in receipts),len(batches),excluded=excluded)


def publish_case_receipts(context,receipts,batch_count,*,excluded=()):
    """Publication entry consumes derived data; all reduction is native."""
    from .native_execution import publish_receipts
    return publish_receipts(context,receipts,batch_count,excluded=excluded)


def _publish_case_receipts_oracle(context,receipts,batch_count,*,excluded=()):
    """Shared derived-population publication; no parser or root investigation."""
    from .case_checkpoint import combine,operation_frames
    manifest=context.manifest
    supplements=[]
    def receipt_rows():
        for part in receipts:
            supplements.append({key:part.get(key) for key in
                ('cross_frame_patterns','history_reviews','operation_frames')})
            supplements[-1]['contract']=part['facts']['contract']
            yield part
    from .population_evidence import PopulationEvidence
    with PopulationEvidence(context.run) as population_evidence:
        parsed,facts,evidence,investigation=combine(receipt_rows(),manifest,list(excluded),
            finding_projector=population_evidence.add)
        frames=operation_frames(supplements,sources=facts.sources)
        validated=_validate_run_findings(context,parsed,investigation,facts,evidence,
            cross_frame_patterns=[row for part in supplements for row in part['cross_frame_patterns']],
            saved_history=[part['history_reviews'] for part in supplements if part.get('history_reviews')],
            prepared_operation_frames=frames)
        validated.result['case_batch_execution']=dict(batches=batch_count,completed=len(supplements),
            boundary='test_case_name+test_case_execution_id',external_inputs_deleted=False)
        validated.result['case_comparison_contracts']=[part['contract'] for part in supplements]
        del parsed,facts,evidence,investigation
        return _persist_run_analysis(context,validated,finding_reader=population_evidence.iter_expanded)


def publish_derived_run(manifest,run,receipts,batch_count,*,workers):
    """Application facade for committed immutable case shards only."""
    run=Path(run).resolve();run.mkdir(parents=True,exist_ok=False)
    config=manifest['config'];catalog=Catalog(run.parent/'catalog.sqlite')
    catalog.create(manifest['run_id'],config,str(run/'import.json'))
    write_json(run/'import.json',manifest)
    context=AnalysisContext(run,manifest,config,workers,config.get('backend','numpy'),
        _analysis_fingerprint(manifest,config.get('backend','numpy')),catalog,perf_counter())
    return publish_case_receipts(context,receipts,batch_count)


def _parse_run_sources(context: AnalysisContext) -> ParsedSources:
    """Complete one business source batch before admitting the next."""
    from .case_batches import source_batches
    from .importer import partition_parse_sources
    manifest=context.manifest
    sources,excluded=partition_parse_sources(manifest['sources'],context.config.get('trace_conversion'))
    if excluded:
        LOG.warning('run_id=%s stage=parse_admission status=completed traces=%d excluded=%d',
                    manifest['run_id'],len(sources),len(excluded))
        append_event(context.run,run_id=manifest['run_id'],stage='parse_admission',status='completed',
                     traces=len(sources),excluded=len(excluded))
    parse_context=replace(context,manifest=dict(manifest,sources=sources)) if excluded else context
    if not manifest.get('local_scopes') or not sources:
        result=_parse_problem_sources(parse_context)
        if not excluded:return result
        order={row['source_id']:index for index,row in enumerate(manifest['sources'])}
        rows=result.parsed+[(s,None,dict(stage='import_filter',status=s['status'],elapsed_ms=0)) for s in excluded]
        return replace(result,parsed=sorted(rows,key=lambda row:order[row[0]['source_id']]))
    batches=source_batches(sources,manifest['local_scopes'],context.config.get('trace_conversion'))
    LOG.warning('run_id=%s stage=case_batch status=planned cases=%d executions=%d batches=%d traces=%d',
                manifest['run_id'],len({name for batch in batches for name in batch['cases']}),
                sum(len(batch['case_identities']) for batch in batches),len(batches),len(sources))
    # Splitting admission must not accidentally switch a large SYS run back
    # to retaining every full snapshot merely because each case is small.
    force_records=sum(Path(row.get('path','')).suffix.lower()=='.sys' and
                      row.get('status') in ('observed','discovered')
                      for row in sources)>context.workers
    parsed=[];result=None
    for position,batch in enumerate(batches,1):
        _raise_if_cancelled(context.run,'case_batch')
        current=batch['case_identities'][0] if len(batch['case_identities'])==1 else {}
        payload=dict(batch=position,batches=len(batches),cases=len(batch['cases']),
                     executions=len(batch['case_identities']),ownership=batch['ownership'],
                     sources=len(batch['sources']),**current)
        _log_current_case_batch(manifest['run_id'],'running',payload)
        append_event(context.run,run_id=manifest['run_id'],stage='case_batch',status='running',**payload)
        result=_parse_source_batch(replace(context,manifest=dict(manifest,sources=batch['sources'])),
                                   force_records=force_records)
        parsed.extend(result.parsed)
        append_event(context.run,run_id=manifest['run_id'],stage='case_batch',status='completed',**payload)
        _log_current_case_batch(manifest['run_id'],'completed',payload)
        LOG.warning('run_id=%s stage=parse progress=%d/%d status=%s',manifest['run_id'],
                    len(parsed),len(sources),'completed' if position==len(batches) else 'running')
        append_event(context.run,run_id=manifest['run_id'],stage='parse',
                     status='completed' if position==len(batches) else 'running',
                     finished=len(parsed),total=len(sources))
    parsed.extend((s,None,dict(stage='import_filter',status=s['status'],elapsed_ms=0)) for s in excluded)
    order={row['source_id']:index for index,row in enumerate(manifest['sources'])}
    parsed.sort(key=lambda row:order[row[0]['source_id']])
    return replace(result,parsed=parsed)


def _log_current_case_batch(run_id,status,payload):
    """Show the active identity, never expand a shared batch into a catalog."""
    LOG.warning('run_id=%s stage=case_batch status=%s batch=%d/%d test_case_name=%s test_case_execution_id=%s cases=%d executions=%d ownership=%s sources=%d%s',
                run_id,status,payload['batch'],payload['batches'],
                json.dumps(payload.get('test_case_name',''),ensure_ascii=False),
                json.dumps(payload.get('test_case_execution_id',''),ensure_ascii=False),
                payload['cases'],payload['executions'],payload['ownership'],payload['sources'],
                ' workers=%d'%payload['workers'] if 'workers' in payload else '')


def _parse_problem_sources(context):
    """Measure both populations; prune only healthy target root work."""
    from .target_admission import enabled, plan
    manifest=context.manifest
    targets=[row for row in manifest['sources'] if row.get('side')=='target']
    if not targets or not enabled(context.config,manifest.get('metrics',[])):
        return _parse_source_batch(context)
    target_manifest=dict(manifest,sources=targets,
        metrics=[row for row in manifest.get('metrics',[]) if row.get('side')=='target'])
    target_context=replace(context,manifest=target_manifest)
    with PhaseProgress('target_jank_detection',run_id=manifest['run_id'],sources=len(targets),
                       step='trace_copy_and_parse') as progress:
        parsed=_parse_source_batch(target_context)
        from .platform_scope import source_platform
        for source,raw,_ in parsed.parsed:
            source['analysis_platform']=source_platform(context.config,source)
        progress.update(step='jank_detection')
        authority=_resolve_run_metric_authority(target_manifest,context.config,parsed.parsed,workers=context.workers)
        progress.update(step='baseline_selection')
        admission=plan(parsed.parsed,authority.metrics,manifest['sources'],
                       manifest.get('local_scopes') or [],authority.jank_config['mode'])
    rows=[]
    for source,raw,measurement in parsed.parsed:
        source['target_detection_status']=('complete' if source['source_id'] in admission['complete_targets']
                                           else 'unconfirmed')
        if source['source_id'] in admission['empty_targets']:
            source['analysis_skipped']='target_no_jank'
            # No root queries are planned without target jank metrics. Keep
            # parsed frame facts until operation projection and batch release.
            if not manifest.get('local_scopes'):raw=None
        rows.append((source,raw,measurement))
    metrics=list(authority.metrics)
    if admission['needed_baselines']:
        baseline_manifest=dict(manifest,sources=admission['needed_baselines'],
            metrics=[row for row in manifest.get('metrics',[]) if row.get('side')=='baseline'])
        baseline=_parse_source_batch(replace(context,manifest=baseline_manifest))
        # Detection counters are cheap support statistics, not independent
        # baseline root investigations. Deep evidence remains match-driven.
        baseline_authority=_resolve_run_metric_authority(baseline_manifest,context.config,baseline.parsed,workers=context.workers)
        for source,raw,measurement in baseline.parsed:
            source['analysis_role']='baseline_support'
            if raw is not None:
                source['clock_alignment']=source_clock_alignment(source.get('capture_name') or source['path'],raw)
            rows.append((source,raw,measurement))
        # Every baseline metric is a population measurement, even when the
        # target has no problem in that operation. Do not prune statistics to
        # the target-side deep investigation scope.
        metrics.extend(baseline_authority.metrics)
    order={row['source_id']:index for index,row in enumerate(manifest['sources'])}
    rows.sort(key=lambda row:order[row[0]['source_id']])
    summary=dict(targets=len(targets),empty_targets=len(admission['empty_targets']),
        baseline_admitted=len(admission['needed_baselines']),baseline_skipped=len(admission['skipped_baselines']),
        problem_operations=len(admission['problem_operations']))
    LOG.warning('run_id=%s stage=target_admission status=completed targets=%d empty_targets=%d '
                'baseline_admitted=%d baseline_skipped=%d problem_operations=%d',manifest['run_id'],
                summary['targets'],summary['empty_targets'],summary['baseline_admitted'],
                summary['baseline_skipped'],summary['problem_operations'])
    append_event(context.run,run_id=manifest['run_id'],stage='target_admission',status='completed',**summary)
    return replace(parsed,parsed=rows,metric_authority=replace(authority,metrics=metrics))


def _parse_pipelined_sources(context,force_records):
    """Each completed copy/parse releases a slot for the next source."""
    from .case_working_set import stage_sources,remove_owned,restore_sources
    from ..query_runtime import bounded_completed_results
    sources=context.manifest['sources'];results=[];last=None
    workers=min(context.workers,len(sources))
    executor=(nullcontext(context.parse_executor) if context.parse_executor is not None else
        ProcessPoolExecutor(max_workers=workers,mp_context=multiprocessing.get_context('spawn')) if workers>1 else nullcontext(None))
    with executor as parse_executor, ThreadPoolExecutor(max_workers=workers,thread_name_prefix='trace-stage') as staging:
        def execute(source):
            _raise_if_cancelled(context.run,'trace_copy')
            if source.get('acquisition_ref'):
                source=context.source_lifecycle.acquire([source],lambda:_raise_if_cancelled(context.run,'source_acquisition'))[0]
            batch_id=stable_id('copy-batch',[context.analysis_fingerprint,[source['source_id']]])
            try:
                with PhaseProgress('trace_copy',run_id=context.manifest['run_id'],sources=1,current_file=Path(source['path']).name):
                    staged=stage_sources(context.run,batch_id,[source],_source_snapshot_error,
                        lambda:_raise_if_cancelled(context.run,'trace_copy'))
                batch_context=replace(context,workers=1,parse_executor=parse_executor,
                    manifest=dict(context.manifest,sources=staged,_parse_progress_quiet=True))
                parsed=_parse_staged_source_batch(batch_context,force_records=force_records)
                restore_sources([row[0] for row in parsed.parsed])
                return parsed
            finally:remove_owned(context.run,context.run/'case-inputs'/batch_id)
        for last in bounded_completed_results(staging,execute,sources,workers,
                lambda:_raise_if_cancelled(context.run,'parse')):
            results.extend(last.parsed)
            append_event(context.run,run_id=context.manifest['run_id'],stage='parse',
                status='completed' if len(results)==len(sources) else 'running',finished=len(results),total=len(sources))
    order={source['source_id']:i for i,source in enumerate(sources)}
    results.sort(key=lambda row:order[row[0]['source_id']])
    return replace(last,parsed=results)


def _parse_source_batch(context: AnalysisContext, *, force_records=False) -> ParsedSources:
    """Bound raw local residency by worker slots, without splitting comparison scope."""
    from .case_working_set import stage_sources,remove_owned,restore_sources
    sources=context.manifest['sources'];results=[];last=None
    if sources and (context.workers>1 or any(row.get('acquisition_ref') for row in sources)):
        return _parse_pipelined_sources(context,force_records)
    from ..parse_admission import settings
    chunk_size=context.workers
    if any(Path(row.get('path','')).suffix.lower()=='.sys' for row in sources):
        chunk_size=min(chunk_size,settings(context.run.parent,workers=context.workers).get('slots',context.workers))
    force_records=force_records or sum(Path(row.get('path','')).suffix.lower()=='.sys'
                                     for row in sources)>chunk_size
    for offset in range(0,len(sources),chunk_size):
        _raise_if_cancelled(context.run,'trace_copy')
        batch_id=stable_id('copy-batch',[context.analysis_fingerprint,
            [row['source_id'] for row in sources[offset:offset+chunk_size]]])
        try:
            with PhaseProgress('trace_copy',run_id=context.manifest['run_id'],
                               sources=len(sources[offset:offset+chunk_size])):
                staged=stage_sources(context.run,batch_id,sources[offset:offset+chunk_size],
                    _source_snapshot_error,lambda:_raise_if_cancelled(context.run,'trace_copy'))
            last=_parse_staged_source_batch(replace(context,
                manifest=dict(context.manifest,sources=staged,_parse_progress_offset=offset,
                    _parse_progress_total=len(sources))),force_records=force_records)
            restore_sources([row[0] for row in last.parsed])
            results.extend(last.parsed)
        finally:
            # Parsed indexes/DBs remain until evidence consumers finish. Only
            # task-owned raw copies are released, never external originals.
            remove_owned(context.run,context.run/'case-inputs'/batch_id)
        append_event(context.run,run_id=context.manifest['run_id'],stage='parse',
            status='completed' if offset+chunk_size>=len(sources) else 'running',
            finished=len(results),total=len(sources))
    if last is None:return _parse_staged_source_batch(context,force_records=force_records)
    return replace(last,parsed=results)


def _parse_staged_source_batch(context: AnalysisContext, *, force_records=False) -> ParsedSources:
    """Parse each content digest once; preserve ordered aliases and pool retry behavior."""
    backend = context.backend
    config = context.config
    manifest = context.manifest
    run = context.run
    workers = context.workers
    # One database per content digest avoids cross-process SQLite writer
    # contention while reusing parsing across both sides of this task.
    cache_root=source_cache_root(run,manifest)
    cache_root.mkdir(parents=True,exist_ok=True)
    budgets=config.get('budgets',{})
    native_path=discover_native_library()
    lexer_backend='cpp' if native_path and backend!='python' else 'python'
    limits=dict(max_bytes=int(budgets.get('max_trace_bytes',256*1024*1024)),
                max_events=int(budgets.get('max_events_per_trace',1000000)),lexer_backend=lexer_backend,
                compact_direct_max_bytes=int(budgets.get('compact_direct_max_bytes',8*1024*1024)),
                present_fence_adapter=config.get('present_fence',{}).get('adapter'),
                trace_conversion=config.get('trace_conversion'),
                trace_streamer=config.get('trace_streamer'),
                function_candidate_policy=config.get('function_candidate_policy'))
    from ..parse_admission import settings
    admission=settings(run.parent,workers=workers)
    limits['_parse_admission']=dict(admission,cancel_path=str(run/CANCEL_FILE))
    max_threads_per_metric=int(budgets.get('max_threads_per_metric',32))
    if max_threads_per_metric<1:raise ValueError('max_threads_per_metric must be positive')
    analysis_sources=[_validated_source(source) for source in manifest['sources']]
    inactive=[(s,None,dict(stage='import_filter',status=s['status'],elapsed_ms=0))
              for s in analysis_sources if s.get('status') not in ('observed','discovered')]
    tasks=[(s,str(source_cache_path(run,s,manifest)),limits)
           for s in analysis_sources if s.get('status') in ('observed','discovered')]
    # Warm cache hits can create separate mappings for content aliases, so
    # count source entries rather than only distinct content digests.
    record_sources=[s for s in analysis_sources
                    if (s.get('format')=='openharmony_sys' and s.get('status')=='observed') or
                       (s.get('status')=='discovered' and Path(s['path']).suffix.lower()=='.sys')]
    # Process-local small batches can retain facts within the residency bound.
    # Shared process submissions must return SYS store references even for a
    # one-source case; never pickle a full Trace into the run-owned queue.
    use_records=force_records or len(record_sources)>workers or (
        context.parse_executor is not None and bool(record_sources))
    parse_source=_parse_source_for_worker if use_records else _parse_source
    parsed=[];pending=[];pending_hashes=set()
    for task in tasks:
        cached=_parse_cache_hit(task)
        if cached is None:
            content=task[0].get('sha256') or task[0]['source_id']
            if content not in pending_hashes:
                pending.append(task);pending_hashes.add(content)
        else:
            parsed.append(_open_parse_result(task, _reference_parse_result(task, cached))
                          if use_records else cached)
    ordered={source['source_id']:position for position,source in enumerate(analysis_sources)}
    def publish_parse(finished,status='running',**extra):
        if manifest.get('_parse_progress_quiet'):return
        finished+=manifest.get('_parse_progress_offset',0)
        total=manifest.get('_parse_progress_total',len(tasks))
        if status=='completed' and finished<total:status='running'
        LOG.warning('run_id=%s stage=parse progress=%d/%d status=%s',manifest['run_id'],finished,total,status)
        append_event(run,run_id=manifest['run_id'],stage='parse',status=status,finished=finished,total=total,**extra)
    publish_parse(len(parsed),cache_hits=len(parsed))
    if pending and workers==1 and context.parse_executor is None:
        for position,task in enumerate(pending,len(parsed)+1):
            _raise_if_cancelled(run,'parse')
            parsed.append(_open_parse_result(task, parse_source(task)))
            publish_parse(position)
    elif pending:
        completed=list(parsed)
        retry=[]
        parse_workers=min(workers,len(pending))
        if record_sources:parse_workers=min(parse_workers,admission.get('slots',workers))
        try:
            executor=(nullcontext(context.parse_executor) if context.parse_executor is not None else
                ProcessPoolExecutor(max_workers=parse_workers,mp_context=multiprocessing.get_context('spawn')))
            with executor as pool:
                queued=iter(pending)
                futures={}
                submitted_at={}
                def submit_next():
                    _raise_if_cancelled(run,'parse')
                    task=next(queued,None)
                    if task is not None:
                        future=pool.submit(parse_source,task)
                        futures[future]=task
                        submitted_at[future]=perf_counter()
                for _ in range(parse_workers):submit_next()
                position=len(completed)
                while futures:
                    ready,_=wait(futures,timeout=10,return_when=FIRST_COMPLETED)
                    _raise_if_cancelled(run,'parse')
                    if not ready:
                        oldest=min(futures,key=lambda item:submitted_at[item])
                        source=futures[oldest][0]
                        details=dict(event='heartbeat',in_flight=len(futures),
                            queued=len(pending)-(position-len(parsed))-len(futures),
                            current_file=Path(source.get('original_path') or source['path']).name,
                            source_id=source['source_id'],
                            wait_elapsed_s=round(perf_counter()-submitted_at[oldest],1))
                        LOG.warning('stage=parse status=waiting progress=%d/%d in_flight=%d queued=%d current_file=%s wait_elapsed_s=%.1f',
                            position+manifest.get('_parse_progress_offset',0),
                            manifest.get('_parse_progress_total',len(tasks)),details['in_flight'],
                            details['queued'],details['current_file'],details['wait_elapsed_s'])
                        publish_parse(position,**details)
                        continue
                    future=next(as_completed({item:futures[item] for item in futures if item in ready}))
                    submitted_at.pop(future)
                    task=futures.pop(future)
                    position+=1
                    _raise_if_cancelled(run,'parse')
                    try:completed.append(_open_parse_result(task, future.result()))
                    except BrokenProcessPool:
                        retry.append(task);raise
                    except Exception as exc:
                        source=task[0];failed=dict(source,status='failed',error=str(exc))
                        completed.append((failed,None,dict(stage='parse',status='failed',error_type=type(exc).__name__,error=str(exc))))
                    publish_parse(position)
                    submit_next()
        except BrokenProcessPool as exc:
            finished={row[0]['source_id'] for row in completed}
            retry=[task for task in pending if task[0]['source_id'] not in finished]
            LOG.error('run_id=%s stage=parse status=worker_pool_failed retry_mode=sequential pending=%d error=%s',
                      manifest['run_id'],len(retry),exc)
            append_event(run,run_id=manifest['run_id'],stage='parse',status='worker_pool_failed',pending=len(retry),error=str(exc))
            for task in retry:
                _raise_if_cancelled(run,'parse_retry')
                completed.append(_open_parse_result(task, parse_source(task)))
                publish_parse(len(completed),'retrying')
        parsed=completed
    parsed_ids={row[0]['source_id'] for row in parsed}
    by_hash={row[0].get('sha256'):row for row in parsed if row[0].get('sha256')}
    for source in (task[0] for task in tasks):
        if source['source_id'] in parsed_ids:continue
        representative=by_hash.get(source.get('sha256'))
        if representative:
            original,raw,measurement=representative
            alias=dict(source)
            if source.get('status')=='discovered':
                alias.update(status=original['status'],format=original['format'],error=original.get('error'))
            if original.get('status')=='failed':alias.update(status='failed',error=original.get('error'))
            if original.get('skipped_invalid'):alias.update(status=original['status'],skipped_invalid=True,error=original.get('error'))
            if original.get('conversion'):alias['conversion']=dict(original['conversion'],cache_hit=True)
            parsed.append((alias,raw,dict(measurement,cache_hit=True,shared_content=True,
                                          cache_reason='shared_content_identity')))
    parsed=sorted(parsed,key=lambda row:ordered[row[0]['source_id']])
    if len(parsed)!=len(tasks):
        raise RuntimeError('internal parse accounting mismatch: %d/%d sources' % (len(parsed),len(tasks)))
    if tasks:
        publish_parse(len(parsed),'completed')
    parsed.extend(inactive)
    parsed.sort(key=lambda row:ordered[row[0]['source_id']])
    return ParsedSources(
        budgets=budgets,
        max_threads_per_metric=max_threads_per_metric,
        parsed=parsed,
    )


def _resolve_run_metric_authority(manifest, config, parsed, *, workers=1):
    """Choose the sole jank authority and resolve/exclude external frame identities."""
    metrics=list(manifest['metrics'])
    jank_config=validate_jank_detection(config.get('jank_detection'))
    config['jank_detection']=jank_config
    if jank_config['mode']=='external':
        definitions={(row.get('metric_definition_id'),row.get('definition_revision'))
                     for row in metrics if row.get('metric_kind')=='jank'}
        if len(definitions)>1:
            raise ValueError('external jank mode requires one metric definition per run; found: '+
                             ', '.join('%s@%s' % item for item in sorted(definitions)))
        if not definitions:
            LOG.warning('run_id=%s stage=jank_detection status=no_external_jank_records '
                        'mode=external parsed_sources=%d',manifest['run_id'],
                        sum(raw is not None for _,raw,_ in parsed))
    else:
        metrics=[row for row in metrics if row['metric_kind']!='jank']
        from ..query_runtime import bounded_results
        valid=[(source,raw) for source,raw,_ in parsed if raw is not None]
        def detect_one(item):
            source,raw=item;details={}
            with PhaseProgress('jank_detection',run_id=manifest['run_id'],
                               current_file=Path(source['path']).name,source_id=source['source_id']):
                detected=detect_jank(raw,source,jank_config,diagnostics=details)
            return source,detected,details
        pool=ThreadPoolExecutor(max_workers=min(workers,len(valid))) if workers>1 and len(valid)>1 else None
        try:
            detections=(bounded_results(pool,detect_one,valid,workers,source_key=lambda item:id(item[1]))
                        if pool is not None else map(detect_one,valid))
            for source,detected,detection_details in detections:
                metrics.extend(detected)
                if jank_config['mode'] in ('present_fence','trace_marker','jank_event_sync'):
                    source['jank_detection']=dict(mode=jank_config['mode'],detected_frames=len(detected),
                                                  **detection_details)
                if not detected:
                    if jank_config['mode']=='present_fence':
                        reason=('no_completed_present_fence_waits' if not detection_details['signal_count']
                                else 'no_continuous_present_fence_pairs' if not detection_details['continuous_pairs']
                                else 'no_gap_misses_more_than_two' if not detection_details['qualifying_gaps']
                                else 'no_unique_application_frame_in_qualifying_gap')
                    else:
                        reason='no_matching_jank_events'
                    source.setdefault('jank_detection',{}).update(mode=jank_config['mode'],
                                                                   detected_frames=0,reason=reason)
                    if jank_config['mode'] in ('trace_marker','jank_event_sync'):
                        source['jank_detection'].update(detection_details)
                    LOG.warning('run_id=%s stage=jank_detection status=%s path=%s mode=%s details=%s',
                                manifest['run_id'],reason,source['path'],jank_config['mode'],detection_details)
        finally:
            if pool is not None:pool.shutdown(wait=True)
    metrics,excluded_jank=_without_excluded_jank_threads(metrics,parsed)
    external_frame_resolution=(resolve_external_frames(metrics,parsed)
                               if jank_config['mode']=='external' else [])
    # Resolution may identify a Trace thread that the external row did not
    # name, so apply the same exclusion once more before creating observations.
    metrics,late_exclusions=_without_excluded_jank_threads(metrics,parsed)
    excluded_jank.extend(late_exclusions)
    from .platform_scope import select_platform_metrics,source_platform
    platforms={source['source_id']:source_platform(config,source) for source,_,_ in parsed}
    metrics,platform_scopes=select_platform_metrics(metrics,config.get('frame_platform','all'),source_platforms=platforms)
    if config.get('frame_platform','all')!='all' or config.get('frame_platform_by_side'):
        selected_ids={row.get('metric_id') for row in metrics}
        external_frame_resolution=[row for row in external_frame_resolution if row.get('metric_id') in selected_ids]
    for source,_,_ in parsed:
        if source['source_id'] in platform_scopes:
            source['analysis_platform_scope']=platform_scopes[source['source_id']]
    if excluded_jank:
        LOG.warning('run_id=%s stage=jank_detection status=excluded_non_application_thread '
                    'records=%d',manifest['run_id'],len(excluded_jank))
    return MetricAuthority(metrics, jank_config, external_frame_resolution)


def _prepare_source_fact_inventory(parsed, metrics, backend, max_threads_per_metric,
                                   allow_unlabelled=True):
    """Annotate source capabilities and collect only source-local cache dependencies."""
    sources=[];stage_metrics=[];raw_by_source={};source_by_id={}
    shallow_entries=[]
    metric_locations = MetricLocationIndex(metrics)
    for source,raw,measurement in parsed:
        source=dict(source)
        if source.get('format')=='openharmony_sys':
            # Acquisition requirements are advisory metadata, not evidence
            # that these tags were actually enabled in this capture.
            source['dfx_evidence_requirements']={family:required_trace_tags('openharmony',family)
                for family in OPENHARMONY_DFX_TAGS}
        if raw is not None:
            # Parsing has completed: this engine owns an immutable fact
            # generation, including noncompact .sys facts. Caller-owned
            # query_snapshot inputs retain their fresh-per-batch behavior.
            raw['_query_index_owned']=True
            if '_fact_query_index' not in raw:
                raw['_fact_query_index']=FactQueryIndex()
            source['fact_capabilities']=fact_capabilities(raw)
            source['clock_alignment']=source_clock_alignment(source.get('capture_name') or source['path'],raw)
            conversion=(raw.get('source_conversion') or {})
            if conversion.get('output_format')=='text_ftrace' and conversion.get('path'):
                source['codrax_trace_path']=conversion['path']
            source['extractor_backend']=raw.get('extractor_backend','unknown')
            source['scheduler_backend']=raw.get('scheduler_backend','unknown')
            source['marker_backend']=raw.get('marker_backend','unknown')
            source['adapter_caveats']=raw.get('adapter_caveats',[])
            source['archive_member']=raw.get('archive_member')
        sources.append(source);source_by_id[source['source_id']]=source;stage_metrics.append(measurement)
        if raw is not None:
            raw_by_source[source['source_id']]=raw
            # A source-level shallow observation depends only on business
            # records that actually locate into this source.  Using every
            # record on the same side made one unrelated metric revision
            # invalidate the shallow cache for every Trace in a large batch.
            relevant = metric_locations.records_for(source)
            inputs=dict(source_id=source['source_id'],sha256=source.get('sha256'),side=source.get('side'),
                        metrics=relevant,backend=backend,max_threads=max_threads_per_metric,
                        analysis_platform=source.get('analysis_platform','all'))
            if not allow_unlabelled:inputs['unlabelled_fallback']=False
            if any(row.get('metric_kind') in ('jank','jank_reference') for row in relevant):
                inputs['frame_trace_schema']='whole-frame-evidence/1'
            shallow_entries.append((source,raw,relevant,inputs))
    return SourceFactInventory(sources, stage_metrics, raw_by_source, source_by_id, shallow_entries)


def _plan_run_fragments(shallow_entries, budgets):
    """Inventory unlabelled fragments before materializing bounded representatives."""
    # Unlabelled directories can contain hundreds of thousands of frame-like
    # spans.  Build a compact global inventory first, then expand only robust
    # anomalies and bounded normal/reference representatives into full facts.
    fragment_candidates=[]
    for source,raw,relevant,inputs in shallow_entries:
        if relevant or inputs.get('unlabelled_fallback') is False:continue
        thread_signals=_aggregate_thread_signals(raw)
        for tid,row in _unlabelled_candidates(raw):
            fragment_candidates.append(dict(source_id=source['source_id'],side=source.get('side','target'),
                thread_id=tid,row_id=row['id'],key='%s:%s' % (tid,row['id']),name=row['name'],
                duration_ns=max(0,row['end_ns']-row['start_ns']),
                aggregate_signal=thread_signals.get(tid)))
    fragment_plan=plan_unlabelled_fragments(fragment_candidates,
        int(budgets.get('max_unlabelled_observations',2000))) if fragment_candidates else dict(
            by_source={},inventory=dict(status='not_applicable',candidate_fragments=0,candidate_sources=0,
                cohorts=[],planned_fragments=0,materialized_fragments=0,summarized_only_fragments=0,
                normal_fragments_not_planned=0,omitted_planned_fragments=0,
                selected_anomaly_fragments=0,materialized_anomaly_fragments=0,omitted_anomaly_fragments=0,
                materialized_sources=0,omitted_sources=0,budget=int(budgets.get('max_unlabelled_observations',2000))))
    return fragment_plan


def _plan_shallow_query_jobs(shallow_entries, fragment_plan, budgets, iterative_config,
                             backend, max_threads_per_metric, query_facts=None,
                             include_normal_controls=True):
    """Plan shallow observations and independent normal controls without querying."""
    planned_entries=[]
    for source,raw,relevant,inputs in shallow_entries:
        candidate_plan=None if relevant else fragment_plan['by_source'].get(source['source_id'],{})
        planned_inputs=dict(inputs,candidate_plan=candidate_plan)
        planned_entries.append((source,raw,relevant,candidate_plan,planned_inputs))
    shallow_jobs=[(inputs,SourceQueryJob(id(raw),lambda source=source,raw=raw,relevant=relevant,candidate_plan=candidate_plan:derive_observations(source,raw,relevant,backend,
        max_threads=max_threads_per_metric,max_wakeup_nodes=int(budgets.get('max_investigation_nodes',256)),
        max_wakeup_depth=int(budgets.get('max_wakeup_depth',8)),analysis_depth='shallow',candidate_plan=candidate_plan,
        query_facts=query_facts)))
        for source,raw,relevant,candidate_plan,inputs in planned_entries]
    max_controls=int(iterative_config.get('max_normal_control_frames_per_source',16))
    if max_controls<0:raise ValueError('max_normal_control_frames_per_source must be non-negative')
    control_jobs=[];control_entries=[]
    for source,raw,relevant,_ in shallow_entries:
        if not include_normal_controls:continue
        if source.get('side')!='target' or not any(row.get('metric_kind')=='jank' for row in relevant):continue
        inputs=dict(source_id=source['source_id'],sha256=source.get('sha256'),backend=backend,
                    metric_ids=sorted(str(row.get('metric_id')) for row in relevant
                                      if row.get('metric_kind')=='jank'),max_controls=max_controls,
                    control_schema='normal-frame-control/2')
        control_jobs.append((inputs,SourceQueryJob(id(raw),lambda source=source,raw=raw,relevant=relevant:
            derive_normal_frame_controls(source,raw,relevant,backend,max_controls,query_facts=query_facts))))
        control_entries.append((source,raw,relevant))
    return ShallowQueryJobs(planned_entries, shallow_jobs, control_entries, control_jobs, max_controls)


def _coalesce_compact_query_jobs(plan: ShallowQueryJobs, fact_query_cache: BatchStageCache,
                                 fact_query_version, backend, budgets, max_threads_per_metric, query):
    """Combine cold compact windows while retaining independent cache records."""
    planned_entries = plan.planned_entries
    shallow_jobs = plan.shallow_jobs
    control_entries = plan.control_entries
    control_jobs = plan.control_jobs
    max_controls = plan.max_controls
    # Both shallow and normal-control queries may need the same compact Trace.
    # For cold cache misses, plan both sets of windows and hydrate them in one
    # index pass. Keep the two stage-cache records independent so a warm run
    # can reuse either result without materializing its counterpart.
    if control_jobs:
        shallow_hits=fact_query_cache.lookup_many('shallow_observations',fact_query_version,
            [inputs for inputs,_ in shallow_jobs])
        control_hits=fact_query_cache.lookup_many('normal_frame_controls',fact_query_version,
            [inputs for inputs,_ in control_jobs])
        shallow_positions={entry[0]['source_id']:position for position,entry in enumerate(planned_entries)}
        for control_position,(source,raw,relevant) in enumerate(control_entries):
            shallow_position=shallow_positions[source['source_id']]
            if (shallow_hits[shallow_position] is not None or control_hits[control_position] is not None
                    or not raw.get('_compact_index_path') or raw.get('_compact_hydrated')):continue
            _,_,_,candidate_plan,_=planned_entries[shallow_position]
            shallow_pending=derive_observations(source,raw,relevant,backend,
                max_threads=max_threads_per_metric,
                max_wakeup_nodes=int(budgets.get('max_investigation_nodes',256)),
                max_wakeup_depth=int(budgets.get('max_wakeup_depth',8)),
                analysis_depth='shallow',candidate_plan=candidate_plan,defer_query=True)
            control_pending=derive_normal_frame_controls(source,raw,relevant,backend,max_controls,
                defer_query=True)
            if not shallow_pending or not control_pending:continue
            shared={}
            def shared_result(kind,raw=raw,shallow_pending=shallow_pending,
                              control_pending=control_pending,shared=shared):
                if not shared:
                    pending=shallow_pending+control_pending
                    results=query(raw,[query for query,_ in pending],backend)
                    boundary=len(shallow_pending)
                    shared['shallow']=_materialize_observations(shallow_pending,results[:boundary])
                    shared['control']=_materialize_observations(control_pending,results[boundary:])
                return shared[kind]
            shallow_inputs,_=shallow_jobs[shallow_position]
            control_inputs,_=control_jobs[control_position]
            shallow_jobs[shallow_position]=(shallow_inputs,
                SourceQueryJob(id(raw),lambda shared_result=shared_result:shared_result('shallow')))
            control_jobs[control_position]=(control_inputs,
                SourceQueryJob(id(raw),lambda shared_result=shared_result:shared_result('control')))

def _query_run_shallow_facts(plan: ShallowQueryJobs, fact_query_cache: BatchStageCache,
                             fact_query_version):
    """Execute the two ordered cache batches and return concrete observations."""
    observations = []
    for shallow in fact_query_cache.run_many('shallow_observations', fact_query_version, plan.shallow_jobs):
        observations.extend(shallow.value)
    for controls in fact_query_cache.run_many('normal_frame_controls', fact_query_version, plan.control_jobs):
        observations.extend(controls.value)
    return observations


def _attach_baseline_frame_references(observations, raw_by_source, source_by_id,
                                      contract, provider_events, backend, query):
    """Resolve matched baseline references and hydrate only available source facts."""
    frame_matching=plan_frame_matches(
        observations,raw_by_source,source_by_id,contract,
        provider_events=provider_events)
    references=list(frame_matching.pop('baseline_references',[]))
    references_by_source={}
    for reference in references:
        references_by_source.setdefault(reference['source_id'],[]).append(reference)
    for source_id,rows in references_by_source.items():
        raw=raw_by_source.get(source_id)
        if raw is None:continue
        queries=[dict(thread_id=int(row['thread_id']),start_time_us=int(row['start_ns'])//1000,
                      end_time_us=max(int(row['start_ns'])//1000+1,int(row['end_ns'])//1000),
                      analysis_depth='shallow',include_frame_trace=True,
                      frame_start_ns=int(row['start_ns']),frame_end_ns=int(row['end_ns'])) for row in rows]
        for reference,facts in zip(rows,query(raw,queries,backend)):
            reference['result']=facts
            observations.append(reference)
    available={row['observation_id'] for row in observations}
    contract['frame_matches']=[dict(row) for row in frame_matching['rows']
        if row.get('baseline_observation_id') in available]
    contract['frame_matching']=frame_matching
    attach_comparisons(observations,contract)

def _prepare_run_facts(
        context: AnalysisContext, parsed_sources: ParsedSources) -> PreparedFacts:
    """Compose metric authority, source facts, shallow queries and comparisons."""
    backend = context.backend
    budgets = parsed_sources.budgets
    config = context.config
    manifest = context.manifest
    if config.get('frame_platform_by_side') and not {'target','baseline'}.issubset(
            {source.get('side') for source,_,_ in parsed_sources.parsed}):
        raise ValueError('cross-platform comparison requires target and baseline Trace sources')
    max_threads_per_metric = parsed_sources.max_threads_per_metric
    runtime=context.query_runtime
    query_facts=query_snapshot if runtime is None else runtime.query
    fact_query_cache = StageCache(cache_home(context.run,manifest)/'fact-query-cache.sqlite',
        **({'compute_many':runtime.compute_many} if runtime is not None else {}))
    fact_query_version = [trace_pipeline_module.TRACE_QUERY_VERSION,
                          trace_pipeline_module.TRACE_FACT_VERSION]
    from ..evolution.runtime import query_identity
    fact_query_version=query_identity(fact_query_version)
    for source,raw,_ in parsed_sources.parsed:
        if raw is not None:
            from .platform_scope import source_platform
            raw['_analysis_platform']=source_platform(config,source)
            source['analysis_platform']=raw['_analysis_platform']
            recover_frame_thread_names(raw,source.get('path'))
    authority = parsed_sources.metric_authority or _resolve_run_metric_authority(manifest, config, parsed_sources.parsed,workers=context.workers)
    metrics = authority.metrics
    jank_config = authority.jank_config
    if jank_config['mode']!='external':
        for source,raw,_ in parsed_sources.parsed:
            if raw is None:continue
            platform=source_platform(config,source)
            if platform=='guest':platform='aosp'
            names=set()
            for tid,frame in frame_markers(raw):
                actual='aosp' if DO_FRAME.match(frame.get('name','')) else 'harmony'
                name=(raw.get('thread_names') or {}).get(str(tid),'')
                if platform in ('all',actual) and name and not excluded_jank_thread(name):names.add(name)
            source['frame_applications']=sorted(names)
    external_frame_resolution = authority.external_frame_resolution
    fence_quality = []
    inventory = _prepare_source_fact_inventory(
        parsed_sources.parsed, metrics, backend, max_threads_per_metric,
        allow_unlabelled=jank_config['mode']=='external')
    sources = inventory.sources
    stage_metrics = inventory.stage_metrics
    raw_by_source = inventory.raw_by_source
    source_by_id = inventory.source_by_id
    fragment_plan = _plan_run_fragments(inventory.shallow_entries, budgets)
    iterative_config = config.get('iterative_analysis') or {}
    # Whole-Trace jank-only input has no business cohort to investigate.
    # Do not hydrate/control-analyze ordinary target frames in that mode.
    scope_rows=[row.get('scope') or {} for row in metrics]
    scope_rows.extend(manifest.get('local_scopes') or [])
    business_keys=('test_case','case','test_scene_name','case_name','test_case_name',
                   'operation','operation_name','atom_scene_operation')
    include_normal_controls=any(scope.get(key) not in (None,'')
                                for scope in scope_rows for key in business_keys)
    if parsed_sources.metric_authority is not None:
        include_normal_controls=False
    plan = _plan_shallow_query_jobs(inventory.shallow_entries, fragment_plan, budgets,
                                   iterative_config, backend, max_threads_per_metric,query_facts,
                                   include_normal_controls=include_normal_controls)
    _coalesce_compact_query_jobs(plan, fact_query_cache, fact_query_version, backend,
                                 budgets, max_threads_per_metric, query_facts)
    try:
        observations = _query_run_shallow_facts(plan, fact_query_cache, fact_query_version)
    finally:
        if runtime is not None:fact_query_cache.compute_many=None
    apply_local_scopes(observations, sources, manifest.get('local_scopes') or [],
                       include_bounds=True)
    for observation in observations:
        result=observation.get('result') or {}
        if str(result.get('thread_name') or '').strip() in ('','<...>'):
            names=(raw_by_source.get(observation.get('source_id')) or {}).get('thread_names') or {}
            name=names.get(str(observation.get('thread_id')))
            if name and name!='<...>':result['thread_name']=name
    infer_application_scope(observations)
    has_baseline = any(row.get('side') == 'baseline' for row in manifest.get('sources', [])) or any(
        row.get('side') == 'baseline' for row in manifest.get('metrics', []))
    contract = (comparison_contract(metrics, manifest.get('comparison_context')) if has_baseline
                else single_dataset_contract(metrics))
    if has_baseline:
        from .frame_comparison_scope import explicit_source_pairs, operation_source_pairs, operation_populations
        contract['frame_operation_populations']=operation_populations(sources,manifest.get('local_scopes') or [])
        contract['frame_source_pairs']=explicit_source_pairs(sources,scope_rows)
        contract['frame_source_pairs'].extend(operation_source_pairs(sources,
            manifest.get('local_scopes') or [],observations,populations=contract['frame_operation_populations']))
        _attach_baseline_frame_references(observations, raw_by_source, source_by_id,
            contract, manifest.get('provider_events'), backend, query_facts)
    # Cross-frame output is built only after concrete per-frame hypotheses are
    # available. Shallow states guide investigation but are not report findings.
    return PreparedFacts(
        contract=contract,
        external_frame_resolution=external_frame_resolution,
        fact_query_cache=fact_query_cache,
        fact_query_version=fact_query_version,
        fence_quality=fence_quality,
        fragment_plan=fragment_plan,
        has_baseline=has_baseline,
        iterative_config=iterative_config,
        jank_config=jank_config,
        metrics=metrics,
        observations=observations,
        raw_by_source=raw_by_source,
        source_by_id=source_by_id,
        sources=sources,
        stage_metrics=stage_metrics,
    )


def _plan_deep_investigation(observations, population_discovery, constraints):
    """Select target profiles and the trusted baseline references they require."""
    # Full-batch shallow facts decide what deserves investigation.  Deep facts
    # are then fetched only for selected targets and the baseline observations
    # required by their trusted pair/cohort comparison.
    by_observation={row['observation_id']:row for row in observations};deep_plan={};reference_ids={}
    investigation_population=set(population_discovery.get('investigate_observation_ids') or [])
    for observation in observations:
        if observation.get('side')!='target' or not observation.get('selection',{}).get('selected'):continue
        if observation.get('observation_id') not in investigation_population:continue
        plan=plan_evidence_query(observation,constraints);observation['investigation_plan']=plan
        profile=plan['profile'];comparison=observation.get('comparison',{})
        if profile=='none':continue
        profiles=plan.get('profiles') or [profile]
        deep_plan.setdefault(observation['observation_id'],set()).update(profiles)
        baseline_ids=[]
        if comparison.get('baseline_observation_id'):baseline_ids.append(comparison['baseline_observation_id'])
        baseline_ids.extend(comparison.get('baseline_observation_ids',[]))
        reference_ids[observation['observation_id']]=set(baseline_ids)
        for identity in baseline_ids:
            deep_plan.setdefault(identity,set()).update(profiles)
            if identity in by_observation:
                by_observation[identity].setdefault('investigation_plan',dict(plan,reason='baseline_reference_for_'+plan['reason']))
    return DeepQueryPlan(by_observation,deep_plan,reference_ids,investigation_population)


def _query_deep_source(rows, raw, source, deep_plan, budgets, policy, backend,
                       fact_query_cache: BatchStageCache, fact_query_version, materialized_deep, query_facts,
                       progress=None):
    """Batch only cache misses, then attach continuation facts in observation order."""
    prepared=[]
    for observation in rows:
        profiles=deep_plan.get(observation['observation_id'],set())
        profile=next(iter(profiles)) if len(profiles)==1 else 'all'
        query=dict(thread_id=int(observation['thread_id']),start_time_us=observation['start_ns']//1000,
            end_time_us=max(observation['start_ns']//1000+1,observation['end_ns']//1000),analysis_depth='deep',
            investigation_profile=profile,
            max_wakeup_nodes=int(budgets.get('max_investigation_nodes',256)),
            max_wakeup_depth=int(budgets.get('max_wakeup_depth',8)),
            sleep_wakeup_min_duration_us=float(
                policy.get('sleep_wakeup_min_duration_us',100)))
        if len(profiles)>1 and 'all' not in profiles:
            query['investigation_profiles']=sorted(profiles)
        if observation.get('metric_kind') in ('jank','jank_reference'):
            query.update(include_scheduler_transitions=True,include_frame_trace=True,frame_start_ns=observation['start_ns'],
                         frame_end_ns=observation['end_ns'])
            query['frame_vsync_id']=(observation.get('scope') or {}).get('do_frame_vsync_id')
        inputs=dict(sha256=source.get('sha256'),query=query,backend=backend,
                    analysis_platform=source.get('analysis_platform','all'))
        prepared.append((observation,query,inputs))
    started=perf_counter()
    report=progress or (lambda **payload:None)
    report(phase='cache_lookup',total=len(prepared),status='running')
    hits=fact_query_cache.lookup_many('deep_query',fact_query_version,[item[2] for item in prepared])
    misses=[query for (_,query,_),hit in zip(prepared,hits) if hit is None]
    report(phase='fact_query',total=len(prepared),cache_hits=len(prepared)-len(misses),
           query_count=len(misses),elapsed_ms=round((perf_counter()-started)*1000,3),status='running')
    query_started=perf_counter()
    # Coalesce equal factual requests before expensive graph/collector work,
    # not just later at cache publication. Observation identity and its
    # continuation remain separately owned even for one shared fact window.
    unique={}
    miss_keys=[]
    for query in misses:
        key=json.dumps(query,sort_keys=True,separators=(',',':'))
        unique.setdefault(key,query);miss_keys.append(key)
    computed_values=list(query_facts(raw,list(unique.values()),backend)) if unique else []
    if len(computed_values)!=len(unique):raise ValueError('deep query result count mismatch')
    by_query=dict(zip(unique,computed_values))
    computed=iter(by_query[key] for key in miss_keys)
    query_elapsed_ms=round((perf_counter()-query_started)*1000,3)
    report(phase='cache_publish',total=len(prepared),query_count=len(misses),
           elapsed_ms=query_elapsed_ms,query_elapsed_ms=query_elapsed_ms,status='running')
    jobs=[]
    for (_,_,inputs),hit in zip(prepared,hits):
        if hit is None:
            value=next(computed)
            jobs.append((inputs,lambda value=value:value))
    # Verified hits are already loaded/checksummed. Do not deserialize and
    # checksum their potentially large wake graphs a second time.
    publish_started=perf_counter()
    published=iter(fact_query_cache.run_many('deep_query',fact_query_version,jobs))
    cache_publish_elapsed_ms=round((perf_counter()-publish_started)*1000,3)
    results=[hit if hit is not None else next(published) for hit in hits]
    finished = 0
    attached=set()
    for (observation,query,_),deep in zip(prepared,results):
        result=deep.value
        if id(result) in attached:
            from copy import deepcopy
            result=deepcopy(result)
        attached.add(id(result))
        result['continuation']=_continuation_protocol(observation,source,query,result,generation=1)
        observation['result']=result;observation['analysis_depth']='deep'
        materialized_deep.add(observation['observation_id'])
        finished += 1
    report(phase='source_complete',total=finished,elapsed_ms=round((perf_counter()-started)*1000,3),
           query_elapsed_ms=query_elapsed_ms,cache_publish_elapsed_ms=cache_publish_elapsed_ms,
           status='completed')
    return finished



def _expand_deep_investigation(plan: DeepQueryPlan, representative_plan, materialized_deep,
                                iterative_config, make_analyzer, materialize_deep):
    """Expand supported mechanisms and bounded residual representatives through query ports."""
    by_observation=plan.by_observation;deep_plan=plan.profiles
    reference_ids=plan.reference_ids;investigation_population=plan.population
    seed_targets={identity for identity in representative_plan.get('representative_observation_ids',[])
                  if identity in deep_plan}
    seed_ids=set(seed_targets)
    for identity in seed_targets:seed_ids.update(reference_ids.get(identity,set()))
    materialize_deep(seed_ids,'deep_representatives')

    # A representative discovers a concrete mechanism.  That mechanism is
    # then checked against every target frame in the applicable scheduler
    # branch, not merely against the original similarity cluster.  Clusters
    # without a root cause receive new representatives in bounded rounds.
    mechanism_profiles={
        'function_load':{'running'},'cpu_supply':{'running'},'interrupt_pressure':{'running'},
        'priority_insufficiency':{'runnable'},'cpu_scheduling_delay':{'runnable'},'sleep_dependency':{'sleep'},
        'lock_contention':{'d'},'io_blocking':{'io'}}
    supported_seed_ids=set();preliminary={};validation_targets=set();extraction_rounds=[]
    analyze = make_analyzer()
    max_rounds=int(iterative_config.get('max_rounds',3))
    residual_per_group=int(iterative_config.get('max_residual_representatives_per_branch',3))
    for round_index in range(1,max_rounds+1):
        for identity in sorted(materialized_deep&investigation_population):
            if identity in preliminary:continue
            observation=by_observation[identity]
            preliminary[identity]=analyze(observation)
        supported_seed_ids={identity for identity,hypotheses in preliminary.items()
                            if any(row.get('status')=='supported' for row in hypotheses)}
        supported_profiles=set()
        for hypotheses in preliminary.values():
            for hypothesis in hypotheses:
                if hypothesis.get('status')=='supported':
                    supported_profiles.update(mechanism_profiles.get(hypothesis.get('mechanism'),set()))
        applicable={identity for identity in investigation_population
                    if (by_observation.get(identity,{}).get('investigation_plan') or {}).get('profile')
                    in supported_profiles}
        validation_targets.update(applicable)
        residual_seeds=set()
        for group in representative_plan.get('groups',[]):
            members=[identity for identity in group.get('member_observation_ids') or []
                     if identity in investigation_population]
            if any(identity in supported_seed_ids for identity in members):continue
            remaining=[identity for identity in members if identity not in materialized_deep]
            residual_seeds.update(remaining[:residual_per_group])
        requested_targets=(applicable|residual_seeds)-materialized_deep
        requested_ids=set(requested_targets)
        for identity in requested_targets:requested_ids.update(reference_ids.get(identity,set()))
        extraction_rounds.append(dict(round=round_index,
            supported_profiles=sorted(supported_profiles),
            supported_observation_ids=sorted(supported_seed_ids),
            validation_target_ids=sorted(applicable),residual_seed_ids=sorted(residual_seeds),
            requested_fact_ids=sorted(requested_ids-materialized_deep)))
        if not requested_ids-materialized_deep:break
        materialize_deep(requested_ids,'deep_population_validation_round_%d' % round_index)
    deep_ids=set(materialized_deep)
    deep_investigation_plan=dict(schema='deep-investigation-plan/1',
        representative_target_ids=sorted(seed_targets),representative_fact_ids=sorted(seed_ids),
        supported_representative_ids=sorted(supported_seed_ids),
        validation_target_ids=sorted(validation_targets),materialized_fact_ids=sorted(deep_ids),
        deferred_target_ids=sorted(investigation_population-materialized_deep),rounds=extraction_rounds)
    return deep_ids,deep_investigation_plan


def _extract_run_evidence(
        context: AnalysisContext, parsed_sources: ParsedSources,
        facts: PreparedFacts) -> DeepEvidence:
    """Compose population planning, bounded materialization and IO enrichment."""
    backend = context.backend
    budgets = parsed_sources.budgets
    config = context.config
    contract = facts.contract
    fact_query_cache = facts.fact_query_cache
    fact_query_version = facts.fact_query_version
    has_baseline = facts.has_baseline
    iterative_config = facts.iterative_config
    manifest = context.manifest
    observations = facts.observations
    raw_by_source = facts.raw_by_source
    run = context.run
    source_by_id = facts.source_by_id
    sources = facts.sources
    select_anomalies(observations)
    population_discovery=discover_population_anomalies(observations)
    representative_plan=select_representatives(
        observations,int(iterative_config.get('max_representatives_per_group',3)),
        population_discovery.get('investigate_observation_ids'))
    plan=_plan_deep_investigation(observations,population_discovery,config.get('constraints',{}))
    by_observation=plan.by_observation;deep_plan=plan.profiles
    materialized_deep=set()
    runtime=context.query_runtime
    query_facts=query_snapshot if runtime is None else runtime.query
    def materialize_deep(identities,stage):
        pending=sorted(set(identities)-materialized_deep)
        by_source={}
        for identity in pending:
            observation=by_observation.get(identity)
            if observation:by_source.setdefault(observation['source_id'],[]).append(observation)
        finished=0
        LOG.warning('run_id=%s stage=%s progress=0/%d status=running',manifest['run_id'],stage,len(pending))
        append_event(run,run_id=manifest['run_id'],stage=stage,status='running',finished=0,total=len(pending))
        def extract_source(source_id,rows):
            _raise_if_cancelled(run,stage)
            raw=raw_by_source[source_id];source=source_by_id[source_id];prepared=[]
            def progress(**payload):
                LOG.warning('run_id=%s stage=%s source_id=%s phase=%s count=%s cache_hits=%s query_count=%s elapsed_ms=%s query_elapsed_ms=%s cache_publish_elapsed_ms=%s status=%s',
                    manifest['run_id'],stage,source_id,payload.get('phase'),payload.get('total'),
                    payload.get('cache_hits'),payload.get('query_count'),payload.get('elapsed_ms'),
                    payload.get('query_elapsed_ms'),payload.get('cache_publish_elapsed_ms'),payload.get('status'))
                append_event(run,run_id=manifest['run_id'],stage=stage,source_id=source_id,
                    source_progress=payload,status='running',finished=finished,total=len(pending))
            return _query_deep_source(
                rows,raw,source,deep_plan,budgets,config.get('analysis_policy') or {},
                backend,fact_query_cache,fact_query_version,materialized_deep,query_facts,progress)
        jobs=[SourceQueryJob(id(raw_by_source[source_id]),
                            lambda source_id=source_id,rows=rows:extract_source(source_id,rows))
              for source_id,rows in sorted(by_source.items())]
        # Source observations own their output; completion order only advances
        # progress counts. Do not idle free workers behind a slow first source.
        dispatch=getattr(runtime,'compute_completed',None) or getattr(runtime,'compute_many',None)
        results=dispatch(jobs) if dispatch is not None else (job() for job in jobs)
        for count in results:
            finished += count
            LOG.warning('run_id=%s stage=%s progress=%d/%d status=running',
                        manifest['run_id'],stage,finished,len(pending))
            append_event(run,run_id=manifest['run_id'],stage=stage,status='running',
                         finished=finished,total=len(pending))
        append_event(run,run_id=manifest['run_id'],stage=stage,status='completed',
                     finished=finished,total=len(pending))

    def make_analyzer():
        constraints = config.get('constraints', {})
        resolved_policy = analysis_policy(config)
        return lambda observation: analyze_observation(
            observation, observation, constraints, resolved_policy)[0]
    deep_ids,deep_investigation_plan=_expand_deep_investigation(
        plan,representative_plan,materialized_deep,iterative_config,
        make_analyzer,
        materialize_deep)
    io_conversion=enrich_io(run,observations,sources,config.get('io_conversion'))
    if io_conversion.get('enabled') or io_conversion.get('requested'):
        LOG.warning('run_id=%s stage=io_conversion progress=%d/%d status=%s',manifest['run_id'],
                    io_conversion.get('mapped',0),io_conversion.get('requested',0),io_conversion.get('status'))
    append_event(run,run_id=manifest['run_id'],stage='io_conversion',status=io_conversion.get('status'),
                 finished=io_conversion.get('mapped',0),total=io_conversion.get('requested',0),
                 unresolved=io_conversion.get('unresolved',0),ambiguous=io_conversion.get('ambiguous',0),
                 failed=io_conversion.get('failed',0))
    if has_baseline:attach_comparisons(observations,contract)
    select_anomalies(observations)
    return DeepEvidence(
        deep_ids=deep_ids,
        deep_investigation_plan=deep_investigation_plan,
        io_conversion=io_conversion,
        population_discovery=population_discovery,
        representative_plan=representative_plan,
    )


def _observation_hypotheses(observation, constraints, policy):
    """Build relative and absolute hypotheses through the same root-rule entry."""
    from ..analysis.pipeline import observation_hypotheses
    return observation_hypotheses(observation,constraints,policy)


def _calculate_run_roots(context, facts):
    """Pure per-case calculations; external budgets and publication stay ordered."""
    config=context.config;manifest=context.manifest;run=context.run
    observations=facts.observations;sources=facts.sources
    investigation_cache=StageCache(cache_home(run,manifest)/'analysis-cache.sqlite')
    investigation_version=[investigation_module.INVESTIGATION_VERSION,'absolute-validation-hypotheses/1']
    # Matched baseline frames are comparison evidence, not independent issues.
    # Keep them available to reports and target-side deltas without generating
    # decisions, mechanisms, Codrax tasks or standalone findings for them.
    support_ids={row['source_id'] for row in sources if row.get('analysis_role')=='baseline_support'}
    investigation_observations=[row for row in observations if row.get('metric_kind')!='jank_reference'
                               and row.get('source_id') not in support_ids]
    total_observations=len(investigation_observations);progress_step=max(1,(total_observations+9)//10) if total_observations else 1
    LOG.warning('run_id=%s stage=investigate progress=0/%d status=running',manifest['run_id'],total_observations)
    append_event(run,run_id=manifest['run_id'],stage='investigate',status='running',finished=0,total=total_observations)
    constraints=config.get('constraints',{});resolved_policy=analysis_policy(config)
    from ..analysis.paired import attach_pair_investigations
    from .investigation_runtime import InvestigationJob, InvestigationRuntime
    investigation_jobs=[]
    for observation in investigation_observations:
        inputs=dict(observation=observation,constraints=constraints,analysis_policy=resolved_policy)
        investigation_jobs.append((inputs,InvestigationJob(observation,constraints,resolved_policy)))
    manager=(nullcontext(context.investigation_runtime) if context.investigation_runtime is not None
             else InvestigationRuntime(context.workers,lambda:_raise_if_cancelled(run,'investigate'),str(run/CANCEL_FILE)))
    with manager as runtime, runtime.capacity(context.workers):
        with PhaseProgress('root_calculation',run_id=manifest['run_id'],workers=context.workers,
                           sources=len({row['source_id'] for row in investigation_observations}),
                           observations=total_observations):
            attach_pair_investigations(observations,constraints=constraints,policy=resolved_policy,
                check_cancel=lambda:_raise_if_cancelled(run,'paired_investigation'),compute_pairs=runtime.pairs)
            investigation_cache.compute_many=runtime.compute_many
            try:
                investigation_results=investigation_cache.run_many('investigate',investigation_version,investigation_jobs)
            finally:investigation_cache.compute_many=None
    return RootCalculations(investigation_observations,investigation_results,investigation_cache,resolved_policy,support_ids)


def _investigate_run_evidence(context: AnalysisContext, facts: PreparedFacts) -> InvestigationResults:
    """Apply shared root rules and optional external explanations to concrete facts."""
    config = context.config
    contract = facts.contract
    manifest = context.manifest
    observations = facts.observations
    run = context.run
    sources = facts.sources
    findings=[];decisions=[];optimizations=[]
    calculations=context.root_calculations or _calculate_run_roots(context,facts)
    investigation_observations=calculations.observations;investigation_results=calculations.results
    investigation_cache=calculations.cache;resolved_policy=calculations.policy;support_ids=calculations.support_source_ids
    total_observations=len(investigation_observations)
    progress_step=max(1,(total_observations+9)//10) if total_observations else 1
    constraints=config.get('constraints',{});source_index=load_index(config.get('source_index'))
    for position,(observation,cached) in enumerate(zip(investigation_observations,investigation_results),1):
        _raise_if_cancelled(run,'investigate')
        hypotheses=cached.value['hypotheses'];records=cached.value['records'];candidate=cached.value['candidate']
        functions=observation['result'].get('functions',[])
        leaf_functions=investigation_module._exclusive_function_load(
            functions,(observation['result'].get('resource_context') or {}).get('target_running_intervals'))
        finding=dict(observation,
                     analysis_purpose=('frame_root_cause' if observation.get('metric_kind')=='jank'
                                       else 'metric_investigation'),
                     hypotheses=hypotheses,decision_ids=[r['id'] for r in records],
                     validation_hypotheses=cached.value.get('validation_hypotheses') or [],
                     comparison_contract_id=contract['id'],
                     top_function=leaf_functions[0]['name'] if leaf_functions else None,
                     causal_function=normalize_name(hypotheses[0].get('function')) if hypotheses[0].get('function') else None,
                     comparison_highlight=comparison_highlight(observation.get('comparison',{})))
        if constraints:finding['constraints']=dict(constraints)
        if resolved_policy.get('big_core_max_frequency') is not None:
            finding['frequency_policy']={'big_core_max_frequency':resolved_policy['big_core_max_frequency']}
        supplementary_policy={key:resolved_policy[key] for key in (
            'big_core_max_frequency','mechanism_min_impact_ms','mechanism_min_impact_ratio') if key in resolved_policy}
        if supplementary_policy:finding['supplementary_policy']=supplementary_policy
        findings.append(finding);decisions.extend(records)
        if candidate and observation.get('selection',{}).get('selected'):
            optimizations.append(review_source(candidate,source_index))
        if position==total_observations or position%progress_step==0:
            LOG.warning('run_id=%s stage=investigate progress=%d/%d status=running',manifest['run_id'],position,total_observations)
            append_event(run,run_id=manifest['run_id'],stage='investigate',status='running',finished=position,total=total_observations)
    for reference in (row for row in observations if row.get('metric_kind')=='jank_reference'
                      or row.get('source_id') in support_ids):
        findings.append(dict(reference,hypotheses=[],decision_ids=[],validation_hypotheses=[],
            comparison_contract_id=contract['id'],top_function=None,causal_function=None,
            comparison_highlight=None,analysis_purpose='baseline_frame_reference'))
    _apply_investigation_decisions(run,findings,config,context.catalog,facts.raw_by_source,
        facts.source_by_id,facts.fact_query_cache,resolved_policy,decisions,optimizations,source_index,contract)
    _raise_if_cancelled(run,'investigation_decision')
    llm_summary=resolve_llm_frames(findings,config.get('llm'))
    LOG.warning('run_id=%s stage=llm_single_frame progress=%d/%d answered=%d',
                manifest['run_id'],llm_summary['submitted'],llm_summary['eligible'],llm_summary['answered'])
    _raise_if_cancelled(run,'codrax_single_frame')
    try:
        codrax_summary,codrax_decisions=delegate_codrax(
            run,findings,sources,config.get('codrax'),cancel_check=lambda:cancellation_requested(run),
            total_target_jank=sum(float(row.get('count') or 0) for row in facts.metrics
                                  if row.get('side')=='target' and row.get('metric_kind')=='jank'))
    except codrax_runner_module.CodraxCancelled as exc:
        raise AnalysisCancelled(str(exc)) from exc
    decisions.extend(codrax_decisions)
    return InvestigationResults(
        codrax_summary=codrax_summary,
        decisions=decisions,
        findings=findings,
        investigation_cache=investigation_cache,
        llm_summary=llm_summary,
        optimizations=optimizations,
    )


def _sort_cross_frame_patterns(patterns):
    """Keep the same impact/title ordering for ordinary and continued analysis."""
    patterns.sort(key=lambda row:(-int(row.get('affected_frames') or 0),
        -int((row.get('impact_attribution') or {}).get('exclusive_frames') or 0),
        row.get('title',''),row['id']))


def _select_target_findings(findings):
    """Keep selected target findings in their existing count/duration/id order."""
    selected = [row for row in findings if row.get('side') == 'target'
                and row.get('selection', {}).get('selected')]
    selected.sort(key=lambda row:(-float(row.get('count',0)),
        -max(0,row.get('end_ns',0)-row.get('start_ns',0)),row['observation_id']))
    return selected


def _complete_validation_hypotheses(hypothesis_validation):
    """Retain only complete hypotheses without mutating candidate validation."""
    complete=[row for row in hypothesis_validation.get('hypotheses',[]) if row.get('validation_complete')]
    return complete,{row['id'] for row in complete},{row.get('signature_key') for row in complete}


def _project_formal_validation(findings, hypothesis_validation, complete_hypotheses, complete_hypothesis_ids):
    """Retain candidate diagnostics and publish coverage from complete hypotheses."""
    formal_matrix=[row for row in hypothesis_validation.get('matrix',[])
                   if row.get('hypothesis_id') in complete_hypothesis_ids]
    target_ids={row['observation_id'] for row in findings if row.get('side')=='target'
                and row.get('metric_kind')=='jank' and (row.get('selection') or {}).get('selected')}
    formally_explained={row['observation_id'] for row in formal_matrix
                        if row.get('side')=='target' and row.get('status')=='supported'
                        and row['observation_id'] in target_ids}
    hypothesis_validation['candidate_explained_target_frames']=hypothesis_validation.get('explained_target_frames',0)
    hypothesis_validation['candidate_unexplained_target_observation_ids']=list(
        hypothesis_validation.get('unexplained_target_observation_ids') or [])
    hypothesis_validation['explained_target_frames']=len(formally_explained)
    hypothesis_validation['unexplained_target_observation_ids']=sorted(target_ids-formally_explained)
    hypothesis_validation['coverage_ratio']=round(len(formally_explained)/max(1,len(target_ids)),4)
    formal_validation=dict(hypothesis_validation,hypotheses=complete_hypotheses,matrix=formal_matrix)
    return formal_validation


def _validate_population_findings(findings, representative_plan, iterative_config, has_baseline,
                                  cross_frame_patterns=None):
    """Validate hypotheses before deriving formal impact and cross-frame patterns."""
    discover_patterns=cross_frame_patterns is None
    if discover_patterns:cross_frame_patterns=discover_cross_frame_patterns(findings,has_baseline)
    hypothesis_validation=validate_hypotheses(
        findings,representative_plan,int(iterative_config.get('max_rounds',3)),
        int(iterative_config.get('max_residual_representatives_per_branch',3)))
    complete_hypotheses,complete_hypothesis_ids,validated_signatures=_complete_validation_hypotheses(hypothesis_validation)
    if discover_patterns:
        cross_frame_patterns=[row for row in cross_frame_patterns
                              if (row.get('evidence') or {}).get('signature_key') in validated_signatures]
        cross_frame_patterns.extend(discover_cross_frame_anomalies(
            findings,has_baseline,(iterative_config.get('cross_frame_validation') or {})))
    pattern_impact_attribution=build_pattern_attribution(cross_frame_patterns,findings)
    _sort_cross_frame_patterns(cross_frame_patterns)
    formal_validation=_project_formal_validation(
        findings,hypothesis_validation,complete_hypotheses,complete_hypothesis_ids)
    impact_attribution=build_impact_attribution(findings,formal_validation)
    return PopulationValidation(hypothesis_validation,validated_signatures,cross_frame_patterns,
                                impact_attribution,pattern_impact_attribution)


def _group_validated_findings(findings, validated_signatures, budgets, optimizations):
    """Keep every selected target finding; formal coverage remains a separate projection."""
    # Baseline observations remain in the mechanism ledger and paired evidence,
    # but the issue list is target-facing.
    selected_findings = _select_target_findings(findings)
    # Grouping is a linear fold and must not silently remove target anomalies.
    # The configured value is retained as a diagnostic batch-size hint, not a
    # correctness cap. Deep investigation is bounded earlier per observation.
    group_batch_size=int(budgets.get('max_group_candidates',10000))
    if group_batch_size<1:raise ValueError('max_group_candidates must be positive')
    formal_grouped_findings=[]
    for finding in selected_findings:
        formal_hypotheses=[row for row in finding.get('hypotheses',[])
                           if repr(hypothesis_signature(row)) in validated_signatures]
        if not formal_hypotheses:continue
        formal_grouped_findings.append(dict(finding,hypotheses=formal_hypotheses,
            validation_hypotheses=[row for row in finding.get('validation_hypotheses',[])
                                   if repr(hypothesis_signature(row)) in validated_signatures]))
    grouped_findings=selected_findings
    grouping_coverage=dict(selected=len(selected_findings),grouped=len(grouped_findings),deferred=0,
                           formally_validated=len(formal_grouped_findings),
                           pending_validation=len(selected_findings)-len(formal_grouped_findings),
                           batch_size_hint=group_batch_size)
    groups=group_findings(grouped_findings)
    formal_groups=group_findings(formal_grouped_findings)
    attach_counterexamples(groups,findings)
    invalidate_optimizations_from_group_validation(groups,optimizations)
    scope_views=build_scope_views(groups,findings)
    return GroupedFindings(groups,formal_groups,scope_views,grouping_coverage)


def _assess_run_status(sources, metrics, associations, contract, fence_quality, io_conversion):
    """Assess input/result completeness without changing findings or root causes."""
    observed_count=sum(s['status']=='observed' for s in sources)
    unresolved_metrics=sum(row['status']!='matched' for row in associations)
    unresolved_fences=sum(row.get('status')!='observed' for row in fence_quality)
    io_conversion_incomplete=(io_conversion.get('enabled') and io_conversion.get('requested',0)>0 and
                              io_conversion.get('status')!='succeeded')
    active_sources=[source for source in sources if not source.get('skipped_invalid') and
                    not source.get('analysis_skipped')]
    run_status=('failed' if active_sources and observed_count==0 else 'partial'
                if any(s['status']!='observed' for s in active_sources) or unresolved_metrics or
                   unresolved_fences or io_conversion_incomplete else 'succeeded')
    contract_comparable=(contract['method'] in ('single_dataset','paired','stratified_normalized','raw_counts_only') and all(
        item.get('method')!='not_comparable' for item in contract.get('by_metric_kind',{}).values()))
    acceptance_status=('analysis_reconciled' if metrics and not unresolved_metrics and contract_comparable
                       else 'probe_passed' if sources and observed_count==len(sources)
                       else 'synthetic_only' if not sources else 'unverified_input')
    return RunAssessment(run_status,acceptance_status,observed_count,unresolved_metrics,unresolved_fences)


def _project_analysis_limitations(config, jank_config, fence_quality, fragment_inventory,
                                  observations, io_conversion):
    """Project the ordered existing limitations without performing investigations."""
    limitations=['text_ftrace_subset','frame_identity_partial','binder_pairing_partial',
                 'lock_owner_not_supported','io_typed_block_events_only']
    if not io_conversion.get('enabled'):
        limitations.append('io_file_identity_conversion_not_configured')
    elif io_conversion.get('status')!='succeeded':
        limitations.append('io_file_identity_conversion_'+str(io_conversion.get('status') or 'partial'))
    adapter_enabled=bool(config.get('present_fence',{}).get('adapter',{}).get('event_names'))
    if not adapter_enabled and jank_config['mode']!='present_fence':
        limitations.append('present_fence_direct_trace_detection_not_configured')
    elif any(row.get('status')!='observed' for row in fence_quality):
        limitations.append('present_fence_trace_adapter_partial')
    if fragment_inventory.get('status')=='budget_exhausted':
        limitations.append('unlabelled_fragment_materialization_budget_exhausted')
    if any(row.get('thread_selection',{}).get('truncated') for row in observations):
        limitations.append('metric_thread_investigation_budget_truncated')
    if any(row.get('result',{}).get('wakeup_source_graph',{}).get('status')=='budget_exhausted' for row in observations):
        limitations.append('wakeup_graph_budget_exhausted_frontier_saved')
    return limitations


def _project_run_coverage(sources, metrics, associations, observations, deep_ids, fragment_inventory, status):
    """Count primary observations, baseline references and materialization gaps separately."""
    observed_count=status.observed_count;unresolved_metrics=status.unresolved_metrics
    unresolved_fences=status.unresolved_fences
    primary_observations=[row for row in observations if row.get('metric_kind')!='jank_reference']
    return dict(sources=len(sources),analyzed=observed_count,
            invalid_traces=sum(bool(s.get('skipped_invalid')) for s in sources),
            baseline_not_analyzed=sum(s.get('side')=='baseline' and bool(s.get('analysis_skipped')) for s in sources),
            failed=sum(s['status']=='failed' for s in sources),unsupported=sum(s['status']=='unsupported' and not s.get('skipped_invalid') for s in sources),
            budget_exhausted=sum(s['status']=='budget_exhausted' for s in sources),
            metrics=len(metrics),matched_metrics=sum(r['status']=='matched' for r in associations),unresolved_metrics=unresolved_metrics,
            unresolved_fence_groups=unresolved_fences,observations=len(primary_observations),
            deep_observations=len(deep_ids),
            shallow_only_observations=max(0,len(primary_observations)-len(deep_ids)),
            baseline_reference_observations=len(observations)-len(primary_observations),
            normal_control_observations=sum(row.get('metric_kind')=='jank_control' for row in observations),
            fragment_candidates=fragment_inventory.get('candidate_fragments',0),
            materialized_fragments=fragment_inventory.get('materialized_fragments',0),
            omitted_fragments=fragment_inventory.get('summarized_only_fragments',0),
            budget_omitted_fragments=fragment_inventory.get('omitted_planned_fragments',0),
            omitted_anomaly_fragments=fragment_inventory.get('omitted_anomaly_fragments',0))


def _assemble_run_analysis(context, facts, evidence, investigation, population, grouping,
                            status, associations, books, task_graph, application_resource_lenses, *, prepared_operation_frames=None):
    """Assemble the existing analysis schema from computed projections, with no IO."""
    analysis_fingerprint = context.analysis_fingerprint
    codrax_summary = investigation.codrax_summary
    config = context.config
    contract = facts.contract
    decisions = investigation.decisions
    deep_ids = evidence.deep_ids
    deep_investigation_plan = evidence.deep_investigation_plan
    external_frame_resolution = facts.external_frame_resolution
    fact_query_cache = facts.fact_query_cache
    fence_quality = facts.fence_quality
    findings = investigation.findings
    fragment_plan = facts.fragment_plan
    has_baseline = facts.has_baseline
    investigation_cache = investigation.investigation_cache
    io_conversion = evidence.io_conversion
    jank_config = facts.jank_config
    llm_summary = investigation.llm_summary
    manifest = context.manifest
    metrics = facts.metrics
    observations = facts.observations
    optimizations = investigation.optimizations
    population_discovery = evidence.population_discovery
    representative_plan = evidence.representative_plan
    sources = facts.sources
    stage_metrics = facts.stage_metrics
    started = context.started
    cross_frame_patterns=population.cross_frame_patterns
    hypothesis_validation=population.hypothesis_validation
    impact_attribution=population.impact_attribution
    pattern_impact_attribution=population.pattern_impact_attribution
    groups = grouping.groups
    formal_groups = grouping.formal_groups
    scope_views = grouping.scope_views
    grouping_coverage = grouping.grouping_coverage
    run_status=status.run_status;acceptance_status=status.acceptance_status
    limitations=_project_analysis_limitations(config,jank_config,fence_quality,
        fragment_plan['inventory'],observations,io_conversion)
    result=dict(schema='perfsage-vnext-analysis/1',engine=ENGINE_VERSION,report_contract=REPORT_VERSION,
        problem_aggregation_version='supported-mechanism-overview/1',
        run_id=manifest['run_id'],status=run_status,analysis_fingerprint=analysis_fingerprint,
        analysis_mode='comparison' if has_baseline else 'single_dataset',
        jank_detection=dict(jank_config),
        acceptance_status=acceptance_status,
        constraint_revision=dict(id=stable_id('constraints',config.get('constraints',{})),
                                 values=config.get('constraints',{}),source='immutable_run_config'),
        sources=sources,metrics=metrics,metric_associations=associations,comparison_contract=contract,ledgers=books,findings=findings,groups=groups,
        formal_groups=formal_groups,
        scope_views=scope_views,cross_frame_patterns=cross_frame_patterns,
        population_discovery=population_discovery,
        deep_investigation_plan=deep_investigation_plan,
        representative_plan=representative_plan,hypothesis_validation=hypothesis_validation,
        impact_attribution=impact_attribution,
        pattern_impact_attribution=pattern_impact_attribution,
        application_resource_lenses=application_resource_lenses,
        external_frame_resolution=external_frame_resolution,fragment_inventory=fragment_plan['inventory'],
        decisions=decisions,optimizations=optimizations,llm=llm_summary,codrax=codrax_summary,io_conversion=io_conversion,
        task_graph=task_graph,coverage=_project_run_coverage(
            sources,metrics,associations,observations,deep_ids,fragment_plan['inventory'],status),
        stage_metrics=stage_metrics+fact_query_cache.metrics+investigation_cache.metrics,present_fence_quality=fence_quality,
        grouping_coverage=grouping_coverage,
        elapsed_ms=round((perf_counter()-started)*1000,3),limitations=limitations)
    from .operation_report import project_frames
    from .target_admission import summary as pruning_summary, operation_key
    if any(s.get('target_detection_status') for s in sources):
        result['analysis_pruning']=pruning_summary(sources)
        if result['analysis_pruning']['baseline_statistics_scope']!='complete':
            # Counts describe observed subsets; they cannot support a whole
            # version delta or an exposure-normalized rate comparison.
            result['ledgers']['overall']['delta']=None
            result['ledgers']['overall']['statistics_scope']='target_problem_scopes'
            for ledger in result['ledgers'].get('by_metric_kind',{}).values():
                ledger['delta']=None;ledger['statistics_scope']='target_problem_scopes'
            result['ledgers']['normalized']=None
            result['ledgers']['normalized_by_metric_kind']={}
    operation_frames=prepared_operation_frames
    if operation_frames is None:
        operation_frames=project_frames(facts.raw_by_source,sources,manifest.get('local_scopes') or [],metrics,
                                       jank_config.get('mode'))
    if operation_frames is not None:result['operation_frame_observations']=operation_frames
    return ValidatedAnalysis(result=result,groups=groups)



def _validate_run_findings(
        context: AnalysisContext, parsed_sources: ParsedSources,
        investigation: InvestigationResults, facts: PreparedFacts,
        evidence: DeepEvidence, *, cross_frame_patterns=None, saved_history=None, prepared_operation_frames=None) -> ValidatedAnalysis:
    """Compose population validation, groups, status and the unchanged result schema."""
    budgets = parsed_sources.budgets
    catalog = context.catalog
    codrax_summary = investigation.codrax_summary
    config = context.config
    contract = facts.contract
    decisions = investigation.decisions
    deep_investigation_plan = evidence.deep_investigation_plan
    fence_quality = facts.fence_quality
    findings = investigation.findings
    fragment_plan = facts.fragment_plan
    has_baseline = facts.has_baseline
    io_conversion = evidence.io_conversion
    iterative_config = facts.iterative_config
    llm_summary = investigation.llm_summary
    manifest = context.manifest
    metrics = facts.metrics
    observations = facts.observations
    optimizations = investigation.optimizations
    population_discovery = evidence.population_discovery
    representative_plan = evidence.representative_plan
    run = context.run
    sources = facts.sources
    population=_validate_population_findings(findings,representative_plan,iterative_config,has_baseline)
    cross_frame_patterns=population.cross_frame_patterns
    hypothesis_validation=population.hypothesis_validation
    validated_signatures=population.validated_signatures
    impact_attribution=population.impact_attribution
    LOG.warning('run_id=%s stage=cross_frame_discovery progress=%d/%d status=completed',
                manifest['run_id'],len(cross_frame_patterns),len(cross_frame_patterns))
    append_event(run,run_id=manifest['run_id'],stage='cross_frame_discovery',status='completed',
                 finished=len(cross_frame_patterns),total=len(cross_frame_patterns))
    application_resource_lenses=build_resource_lenses(findings,has_baseline)
    LOG.warning('run_id=%s stage=codrax_single_frame progress=%d/%d status=%s',manifest['run_id'],
                codrax_summary.get('submitted',0),codrax_summary.get('eligible',0),
                'partial' if codrax_summary.get('failed') else 'succeeded')
    append_event(run,run_id=manifest['run_id'],stage='codrax_single_frame',
                 status='partial' if codrax_summary.get('failed') else 'succeeded',
                 finished=codrax_summary.get('submitted',0),total=codrax_summary.get('eligible',0))
    associations=metric_associations(metrics,sources)
    books=ledgers(metrics,contract)
    grouping=_group_validated_findings(findings,validated_signatures,budgets,optimizations)
    groups = grouping.groups
    catalog.annotate_history(manifest['run_id'],groups,config.get('history_runs'),findings=findings)
    books['mechanisms'],books['mechanism_coverage_on_worsened']=mechanism_ledger(
        findings,books.get('transitions',{}))
    task_graph=build_task_graph(sources,observations,decisions,groups,optimizations,config.get('constraints',{}),codrax_summary,
                                fragment_plan['inventory'],io_conversion,patterns=cross_frame_patterns,
                                representative_plan=representative_plan,
                                hypothesis_validation=hypothesis_validation,
                                impact_attribution=impact_attribution,
                                population_discovery=population_discovery,
                                deep_investigation_plan=deep_investigation_plan,llm=llm_summary)
    status=_assess_run_status(sources,metrics,associations,contract,fence_quality,io_conversion)
    validated=_assemble_run_analysis(context,facts,evidence,investigation,population,grouping,
                                     status,associations,books,task_graph,application_resource_lenses,
                                     prepared_operation_frames=prepared_operation_frames)
    from .behavior_patterns import retrieve as retrieve_behavior_patterns
    behavior=retrieve_behavior_patterns(findings,int(budgets.get('max_behavior_candidates',128)))
    if behavior['patterns']:validated.result['behavior_analysis']=behavior
    if saved_history is not None:
        from .case_checkpoint import merge_diagnostics
        if saved_history:validated.result['history_reviews']=merge_diagnostics(saved_history)
    elif config.get('history_runs'):
        from .history_review import review_selected
        def query_history(row):
            source=facts.source_by_id[row['source_id']];raw=facts.raw_by_source[row['source_id']]
            allowed=(config.get('constraints') or {}).get('allowed_thread_ids')
            if allowed is not None and row['thread_id'] not in allowed:
                raise ValueError('historical query thread excluded')
            query=dict(thread_id=row['thread_id'],start_time_us=row['start_ns']//1000,
                end_time_us=(row['end_ns']+999)//1000,analysis_depth='deep',investigation_profile='all',
                include_frame_trace=True,include_trace_window=False,
                max_wakeup_nodes=int(budgets.get('max_investigation_nodes',256)),
                max_wakeup_depth=int(budgets.get('max_wakeup_depth',8)))
            identity=dict(source=source['sha256'],query=query,backend=context.backend)
            hit=facts.fact_query_cache.run('history-query',facts.fact_query_version,identity,
                lambda:query_snapshot(raw,[query],context.backend)[0])
            fresh=dict(row,result=hit.value,analysis_depth='deep')
            payload=_observation_hypotheses(fresh,config.get('constraints',{}),analysis_policy(config))
            fresh['hypotheses']=payload['hypotheses']
            checked=group_findings([fresh])
            for group in checked:
                group['history_identity']=dict(platform=(row.get('scope') or {}).get('platform'),
                    application=(row.get('scope') or {}).get('application'),object=group.get('function') or group.get('cause'),
                    metric_definition=dict(id=row.get('metric_definition_id'),revision=row.get('definition_revision')),
                    rule_version=group.get('revision'))
            return dict(groups=checked,evidence_refs=[stable_id('history-query',identity)])
        validated.result['history_reviews']=review_selected(catalog,manifest['run_id'],config['history_runs'],
            findings,query=query_history,context=dict(evidence_snapshot=context.analysis_fingerprint,
            constraints=config.get('constraints',{})),max_queries=int(budgets.get('max_history_queries',8)),
            cancelled=lambda:cancellation_requested(run))
    return validated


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


def _select_continuation_candidates(findings, observation_ids):
    """Select only saved exhausted frontiers, preserving finding order."""
    requested = set(observation_ids or [])
    candidates = []
    for finding in findings:
        graph = finding.get('result', {}).get('wakeup_source_graph', {})
        if graph.get('status') != 'budget_exhausted' or not graph.get('frontier'):
            continue
        if requested and finding.get('observation_id') not in requested:
            continue
        candidates.append(finding)
    if requested:
        known = {row.get('observation_id') for row in candidates}
        missing = sorted(requested - known)
        if missing:
            raise ValueError('requested observations have no resumable wakeup frontier: '
                             + ', '.join(missing))
    if not candidates:
        raise ValueError('no budget-exhausted wakeup frontier is available to continue')
    return candidates


def _resume_investigation_frontiers(run, manifest, result, candidates, additional_nodes):
    """Validate immutable sources/tokens and query each saved frontier."""
    config=manifest.get('config',{})
    budgets=config.get('budgets',{});limits=dict(
        max_bytes=int(budgets.get('max_trace_bytes',256*1024*1024)),
        max_events=int(budgets.get('max_events_per_trace',1000000)),
        compact_direct_max_bytes=int(budgets.get('compact_direct_max_bytes',8*1024*1024)),
        trace_conversion=config.get('trace_conversion'),
        trace_streamer=config.get('trace_streamer'),
        function_candidate_policy=config.get('function_candidate_policy'))
    cache_root=source_cache_root(run,manifest);cache_root.mkdir(parents=True,exist_ok=True)
    source_by_id={row['source_id']:row for row in manifest.get('sources',[])};raw_by_source={}
    fact_cache=StageCache(cache_home(run,manifest)/'fact-query-cache.sqlite')
    fact_version=['continuation/2',trace_pipeline_module.TRACE_QUERY_VERSION,
                  trace_pipeline_module.TRACE_FACT_VERSION]
    from ..evolution.runtime import query_identity
    fact_version=query_identity(fact_version)
    started=perf_counter();continued=[]
    LOG.warning('run_id=%s stage=continue_investigation progress=0/%d status=running',result['run_id'],len(candidates))
    append_event(run,run_id=result['run_id'],stage='continue_investigation',status='running',finished=0,total=len(candidates))
    for position,finding in enumerate(candidates,1):
        _raise_if_cancelled(run,'continue_investigation')
        source_id=finding['source_id'];source=source_by_id.get(source_id)
        if source is None:raise ValueError('source not found for observation '+finding['observation_id'])
        snapshot_error=_source_snapshot_error(source)
        if snapshot_error:
            raise ValueError('continuation token rejected because source snapshot changed: '+snapshot_error)
        if source_id not in raw_by_source:
            cache=str(source_cache_path(run,source,manifest))
            parsed=_parse_cache_hit((source,cache,limits)) or _parse_source((source,cache,limits))
            parsed_source,raw,_=parsed
            if raw is None:raise ValueError('source facts unavailable for continuation: '+str(parsed_source.get('error') or source_id))
            raw_by_source[source_id]=raw
        prior=finding['result']['wakeup_source_graph'];total_nodes=len(prior.get('nodes',[]))+additional_nodes
        prior_protocol=finding['result'].get('continuation') or {}
        query=dict(thread_id=int(finding['thread_id']),start_time_us=finding['start_ns']//1000,
            end_time_us=max(finding['start_ns']//1000+1,finding['end_ns']//1000),analysis_depth='deep',
            investigation_profile=(finding.get('investigation_plan') or {}).get('profile','sleep'),
            max_wakeup_nodes=total_nodes,max_wakeup_depth=int(budgets.get('max_wakeup_depth',8)),
            resume_wakeup_graph=prior)
        if 'investigation_profiles' in finding['result']:
            query['investigation_profiles']=list(finding['result']['investigation_profiles'])
        expected_protocol=_continuation_protocol(finding,source,query,finding['result'],
            generation=int(result.get('analysis_generation',1)))
        if (prior_protocol.get('continuation_token') and
                prior_protocol.get('dependency_fingerprint')!=expected_protocol.get('dependency_fingerprint')):
            raise ValueError('continuation token rejected because dependency fingerprint changed')
        if (prior_protocol.get('continuation_token') and
                prior_protocol.get('continuation_token')!=expected_protocol.get('continuation_token')):
            raise ValueError('continuation token rejected because token integrity check failed')
        continued_fact=fact_cache.run('deep_query_continue',fact_version,
            dict(sha256=source.get('sha256'),observation_id=finding['observation_id'],
                 prior_graph=prior,additional_nodes=additional_nodes,backend=config.get('backend','numpy')),
            lambda raw=raw_by_source[source_id],query=query:query_snapshot(raw,[query],config.get('backend','numpy'))[0])
        next_generation=int(result.get('analysis_generation',1))+1
        continued_fact.value['continuation']=_continuation_protocol(
            finding,source,query,continued_fact.value,generation=next_generation)
        finding['result']=continued_fact.value;finding['analysis_depth']='deep'
        continued.append(dict(observation_id=finding['observation_id'],prior_nodes=len(prior.get('nodes',[])),
            current_nodes=len(continued_fact.value.get('wakeup_source_graph',{}).get('nodes',[])),
            remaining_frontier=len(continued_fact.value.get('wakeup_source_graph',{}).get('frontier',[]))))
        LOG.warning('run_id=%s stage=continue_investigation progress=%d/%d status=running',result['run_id'],position,len(candidates))
        append_event(run,run_id=result['run_id'],stage='continue_investigation',status='running',finished=position,total=len(candidates))

    return ContinuedEvidence(started, continued, fact_cache.metrics)


def _apply_investigation_decisions(run,findings,config,catalog,raw_by_source,source_by_id,
                                  fact_cache,policy,decisions,optimizations,source_index,contract=None):
    from .decision_lane import run_lane
    changed=run_lane(run,findings,config,catalog,raw_by_source,source_by_id,fact_cache,
                     query_snapshot,_observation_hypotheses,policy,lambda:cancellation_requested(run),
                     query_identity=(trace_pipeline_module.TRACE_QUERY_VERSION,trace_pipeline_module.TRACE_FACT_VERSION))
    if changed:
        attach_comparisons(findings,contract)
        from ..analysis.paired import attach_pair_investigations
        attach_pair_investigations(findings,constraints=config.get('constraints'),policy=policy,
            check_cancel=lambda:_raise_if_cancelled(run,'paired_investigation'))
    for finding,payload in changed:
        payload=_observation_hypotheses(finding,config.get('constraints',{}),policy)
        finding['hypotheses']=payload['hypotheses'];finding['validation_hypotheses']=payload['validation_hypotheses']
        finding['decision_ids']=[row['id'] for row in payload['records']]
        finding['causal_function']=normalize_name(payload['hypotheses'][0].get('function')) if payload['hypotheses'] else None
        invalid=[dict(old,recommendation_status='stale') for old in optimizations
                 if old.get('observation_id')==finding['observation_id']]
        finding.setdefault('invalidated_recommendations',[]).extend(invalid)
        optimizations[:]=[old for old in optimizations if old.get('observation_id')!=finding['observation_id']]
        decisions.extend(payload['records'])
        if payload['candidate']:optimizations.append(review_source(payload['candidate'],source_index))


def _recompute_continuation_findings(run, result, config):
    """Apply the shared root rules and replace generation-dependent explanations."""
    findings=result.get('findings',[])
    attach_comparisons(findings,result.get('comparison_contract'))
    from ..analysis.paired import attach_pair_investigations
    attach_pair_investigations(findings,constraints=config.get('constraints'),policy=analysis_policy(config),
        check_cancel=lambda:_raise_if_cancelled(run,'paired_investigation'))
    select_anomalies(findings)
    decisions=[];optimizations=[];source_index=load_index(config.get('source_index'))
    for finding in findings:
        _raise_if_cancelled(run,'continue_investigation_recompute')
        finding.pop('llm_resolution',None)
        finding.pop('llm_candidates',None)
        payload=_observation_hypotheses(
            finding,config.get('constraints',{}),analysis_policy(config))
        hypotheses=payload['hypotheses'];records=payload['records'];candidate=payload['candidate']
        finding['hypotheses']=hypotheses;finding['decision_ids']=[row['id'] for row in records]
        finding['validation_hypotheses']=payload['validation_hypotheses']
        functions=finding.get('result',{}).get('functions',[])
        leaf_functions=investigation_module._exclusive_function_load(
            functions,(finding.get('result',{}).get('resource_context') or {}).get('target_running_intervals'))
        finding['top_function']=leaf_functions[0]['name'] if leaf_functions else None
        finding['causal_function']=normalize_name(hypotheses[0].get('function')) if hypotheses[0].get('function') else None
        finding['comparison_highlight']=comparison_highlight(finding.get('comparison',{}));decisions.extend(records)
        if candidate and finding.get('selection',{}).get('selected'):optimizations.append(review_source(candidate,source_index))
    selected = _select_target_findings(findings)
    result['decisions']=decisions;result['optimizations']=optimizations
    if (config.get('investigation') or {}).get('policy')=='hybrid':
        manifest=read_json(run/'import.json')
        sources={row['source_id']:row for row in manifest.get('sources',[])};raws={}
        for finding in selected:
            sid=finding['source_id']
            if sid in raws or sid not in sources:continue
            source=sources[sid]
            if _source_snapshot_error(source):raise ValueError('decision source snapshot changed')
            cache=str(source_cache_path(run,source,manifest))
            limits=dict(max_bytes=int(config.get('budgets',{}).get('max_trace_bytes',256*1024*1024)),
                        max_events=int(config.get('budgets',{}).get('max_events_per_trace',1000000)),
                        trace_conversion=config.get('trace_conversion'),
                        trace_streamer=config.get('trace_streamer'),
                        function_candidate_policy=config.get('function_candidate_policy'))
            parsed=_parse_cache_hit((source,cache,limits)) or _parse_source((source,cache,limits))
            if parsed[1] is not None:raws[sid]=parsed[1]
        _apply_investigation_decisions(run,findings,config,Catalog(run.parent/'catalog.sqlite'),raws,sources,
            StageCache(cache_home(run,manifest)/'fact-query-cache.sqlite'),analysis_policy(config),decisions,optimizations,source_index,
            result.get('comparison_contract'))
    llm_summary=resolve_llm_frames(findings,config.get('llm'))
    result['llm']=llm_summary
    try:
        codrax_summary,codrax_decisions=delegate_codrax(
            run,findings,result.get('sources',[]),config.get('codrax'),
            cancel_check=lambda:cancellation_requested(run),
            total_target_jank=sum(float(row.get('count') or 0) for row in result.get('metrics',[])
                                  if row.get('side')=='target' and row.get('metric_kind')=='jank'))
    except codrax_runner_module.CodraxCancelled as exc:
        raise AnalysisCancelled(str(exc)) from exc
    decisions.extend(codrax_decisions);result['decisions']=decisions;result['codrax']=codrax_summary
    return selected


def _rebuild_continuation_aggregates(run, result, config, selected):
    """Rebuild validation, groups and statistics from the updated findings."""
    findings=result.get('findings',[])
    decisions=result['decisions'];optimizations=result['optimizations']
    codrax_summary=result['codrax'];llm_summary=result['llm']
    groups=group_findings(selected);attach_counterexamples(groups,findings)
    invalidate_optimizations_from_group_validation(groups,optimizations)
    Catalog(run.parent/'catalog.sqlite').annotate_history(result['run_id'],groups,config.get('history_runs'),findings=findings)
    iterative_config=config.get('iterative_analysis') or {}
    representative_plan=select_representatives(
        findings,int(iterative_config.get('max_representatives_per_group',3)))
    has_baseline=result.get('analysis_mode')!='single_dataset'
    population=_validate_population_findings(findings,representative_plan,iterative_config,has_baseline)
    hypothesis_validation=population.hypothesis_validation
    impact_attribution=population.impact_attribution
    cross_frame_patterns=population.cross_frame_patterns
    pattern_impact_attribution=population.pattern_impact_attribution
    result.update(groups=groups,scope_views=build_scope_views(groups,findings),
        representative_plan=representative_plan,hypothesis_validation=hypothesis_validation,
        impact_attribution=impact_attribution,pattern_impact_attribution=pattern_impact_attribution,
        cross_frame_patterns=cross_frame_patterns,
        application_resource_lenses=build_resource_lenses(
            findings,result.get('analysis_mode')!='single_dataset'))
    result['task_graph']=build_task_graph(result.get('sources',[]),findings,decisions,groups,optimizations,
        config.get('constraints',{}),codrax_summary,result.get('fragment_inventory'),
        patterns=cross_frame_patterns,representative_plan=representative_plan,
        hypothesis_validation=hypothesis_validation,impact_attribution=impact_attribution,
        population_discovery=result.get('population_discovery'),
        deep_investigation_plan=result.get('deep_investigation_plan'),llm=llm_summary)
    books=result.setdefault('ledgers',{})
    books['mechanisms'],books['mechanism_coverage_on_worsened']=mechanism_ledger(
        findings,books.get('transitions',{}))
    result['limitations']=[row for row in result.get('limitations',[]) if row!='wakeup_graph_budget_exhausted_frontier_saved']
    if any(row.get('result',{}).get('wakeup_source_graph',{}).get('status')=='budget_exhausted' for row in findings):
        result['limitations'].append('wakeup_graph_budget_exhausted_frontier_saved')


def _persist_continuation(run, result, evidence: ContinuedEvidence, additional_nodes, candidate_count):
    """Publish the new generation before reconciliation and repairable rendering."""
    generation = int(result.get('analysis_generation', 1)) + 1
    result['analysis_generation'] = generation
    continuation = dict(
        id=stable_id('continuation', [result['run_id'], generation,
                                     evidence.observations, additional_nodes]),
        generation=generation, additional_nodes=additional_nodes,
        observations=evidence.observations,
        elapsed_ms=round((perf_counter() - evidence.started) * 1000, 3),
        status='partial' if any(row['remaining_frontier'] for row in evidence.observations)
        else 'succeeded')
    result.setdefault('continuations', []).append(continuation)
    result.setdefault('stage_metrics', []).extend(evidence.stage_metrics)
    Catalog(run.parent/'catalog.sqlite').save_groups(result['run_id'], result['groups'])
    write_json(run/'analysis.json', result)
    append_event(run, run_id=result['run_id'], stage='continue_investigation',
                 status=continuation['status'], generation=generation,
                 finished=candidate_count, total=candidate_count)
    _export_reconciliation(run, result)
    render_run(run)
    return result

def _continue_investigation(run_dir, *, additional_nodes=256, observation_ids=None):
    from .native_execution import continue_run
    from perfsage.native_unit import NativeUnitCancelled
    try:
        return continue_run(run_dir,additional_nodes=additional_nodes,observation_ids=observation_ids)
    except NativeUnitCancelled as exc:
        raise AnalysisCancelled(str(exc)) from exc


def _continue_investigation_oracle(run_dir, *, additional_nodes=256, observation_ids=None):
    """Continue saved frontiers as a new generation of immutable inputs.

    Ordinary resume repairs an interrupted run; continuation expands the
    investigation budget and recomputes dependent conclusions and aggregates.
    """
    run = Path(run_dir).resolve()
    manifest = read_json(run/'import.json')
    _raise_if_cancelled(run, 'continue_investigation_start')
    path = run/'analysis.json'
    if not path.is_file():
        raise ValueError('analysis.json is required before investigation continuation')
    if isinstance(additional_nodes, bool) or int(additional_nodes) < 1:
        raise ValueError('additional_nodes must be a positive integer')
    additional_nodes = int(additional_nodes)
    result = read_json(path)
    config = manifest.get('config', {})
    candidates = _select_continuation_candidates(result.get('findings', []), observation_ids)
    evidence = _resume_investigation_frontiers(run, manifest, result, candidates, additional_nodes)
    selected = _recompute_continuation_findings(run, result, config)
    _rebuild_continuation_aggregates(run, result, config, selected)
    return _persist_continuation(run, result, evidence, additional_nodes, len(candidates))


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
    analysis=read_result(run/'analysis.json',('stage_metrics','analysis_fingerprint','sources','constraint_revision')) if (run/'analysis.json').is_file() else {}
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
        execution_backend=dict(interval=manifest.get('config',{}).get('backend','unknown'),
                               trace_extractors=extractor_backends,
                               scheduler_semantics=scheduler_backends,
                               marker_semantics=marker_backends,
                               trace_conversions=trace_conversions),
        cache=dict(hits=sum(item['hits'] for item in by_stage.values()),
                   misses=sum(item['misses'] for item in by_stage.values()),by_stage=by_stage,
                   analysis_fingerprint=analysis.get('analysis_fingerprint'),
                   reuse_rule='same content/parser version reuses parse, shallow and deep facts; same observation/constraints/rule digest reuses investigation; failed stages never count as success'),
        artifacts={name:str(run/name) for name in ('import.json','analysis.json','analysis-frame-explanations.json','reconciliation.json','report.html','events.jsonl') if (run/name).is_file()})
