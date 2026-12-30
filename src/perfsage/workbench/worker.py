"""Execute service-frozen requests through public input and task interfaces."""
from .case_selection import selected_cases
from contextlib import nullcontext
import json
import hashlib
from pathlib import Path
import re
import sys
import time
from .contracts import MODES,TASK_KINDS,WorkbenchError
from .storage import Store,encode
from ..vnext import tasks
from ..failure_diagnostics import preserve_failure,secondary_failure
from .job_authority import record_engine_mapping
from .identifiers import DATED_JOB_ID


def authorized(db,job):
    projection=json.loads(job['projection'] or '{}')
    actor=projection.get('resume_actor',job['creator'])
    row=db.execute('SELECT enabled FROM users WHERE id=?',(actor,)).fetchone()
    return bool(row and row['enabled'] and db.execute('SELECT 1 FROM projects WHERE id=?',(job['project_id'],)).fetchone())


def execution_workspace(store,job,*,db=None):
    # Keep cache lease filenames within Win32 limits for the default service
    # layout; full public project IDs remain authoritative in service metadata.
    with nullcontext(db) if db is not None else store.db() as db:
        if not db.execute('SELECT 1 FROM projects WHERE id=?',(job['project_id'],)).fetchone():
            raise WorkbenchError('resource_not_found',404)
    project=hashlib.sha256(job['project_id'].encode('utf-8')).hexdigest()[:16]
    return store.root/'e'/project


def execution_run(store,job):
    from ..runtime_storage import execution_directory
    projection=json.loads(job['projection'] or '{}') if 'projection' in job.keys() else {}
    request=json.loads(job['request'] or '{}') if 'request' in job.keys() else {}
    return execution_directory(execution_workspace(store,job),job['engine_run_id'],
                               request.get('kind','trace'),projection.get('runtime_storage'))


def validate_request(job):
    """Diagnose persisted malformed requests before they reach any parser."""
    try:request=json.loads(job['request'])
    except (TypeError,ValueError):raise WorkbenchError('invalid_frozen_request')
    if not isinstance(request,dict):raise WorkbenchError('invalid_frozen_request')
    if job['kind']=='prepare':
        if not isinstance(job['dataset_id'],str) or not job['dataset_id']:raise WorkbenchError('invalid_frozen_request')
        return request
    if job['kind']!='analysis' or request.get('kind','trace') not in TASK_KINDS:
        raise WorkbenchError('invalid_frozen_request')
    selected_cases(request)
    configuration=request.get('configuration');datasets=request.get('dataset_ids')
    from ..analysis_intensity import validate_intensity
    validate_intensity(request.get('analysis_intensity','medium'))
    if not isinstance(configuration,dict) or not isinstance(datasets,list) or not datasets:
        raise WorkbenchError('invalid_frozen_request')
    if any(not isinstance(value,str) or not value for value in datasets) or len(set(datasets))!=len(datasets):
        raise WorkbenchError('invalid_frozen_request')
    if 'dataset_roles' in request:
        from .dataset_roles import validate_roles
        validate_roles(request['dataset_roles'],datasets)
    workers=configuration.get('workers',2)
    if isinstance(workers,bool) or not isinstance(workers,int) or workers<1:raise WorkbenchError('invalid_frozen_request')
    if request.get('mode') is not None and request['mode'] not in MODES:raise WorkbenchError('invalid_frozen_request')
    from ..vnext.platform_scope import PLATFORMS
    if request.get('frame_platform','all') not in PLATFORMS:raise WorkbenchError('invalid_frozen_request')
    if 'frame_platform_by_side' in request:
        from ..vnext.platform_scope import validate_side_platforms
        validate_side_platforms(request['frame_platform_by_side'])
        if request.get('kind')!='trace':raise WorkbenchError('invalid_frozen_request')
    from .contracts import analysis_threshold,duration_threshold,radar_frames_threshold
    if 'duration_threshold_ms' in request:
        if request.get('kind','trace')!='trace' or request.get('mode','frame_duration')!='frame_duration':raise WorkbenchError('invalid_frozen_request')
        duration_threshold(request['duration_threshold_ms'])
    if 'frame_interval_threshold_ms' in request:
        if request.get('kind','trace')!='trace' or request.get('mode','frame_duration')!='frame_interval':raise WorkbenchError('invalid_frozen_request')
        analysis_threshold(request['frame_interval_threshold_ms'])
    if 'radar_frames_gt' in request:
        if request.get('kind','trace')!='trace' or request.get('mode','frame_duration')!='jank_event_sync' or request.get('windows'):
            raise WorkbenchError('invalid_frozen_request')
        radar_frames_threshold(request['radar_frames_gt'])
    if 'fence_gap_threshold_ms' in request:
        if request.get('kind')!='fence-gap':raise WorkbenchError('invalid_frozen_request')
        analysis_threshold(request['fence_gap_threshold_ms'])
    windows=request.get('windows',[]);history=request.get('history_ids',[])
    if not isinstance(windows,list) or any(not isinstance(row,dict) for row in windows):raise WorkbenchError('invalid_frozen_request')
    if not isinstance(history,list) or any(not isinstance(value,str) or not value for value in history):
        raise WorkbenchError('invalid_frozen_request')
    return request


def cancellation_requested(store,job_id,attempt):
    with store.db() as db:
        job=db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
        return not job or job['attempt']!=attempt or bool(job['cancel_requested']) or not authorized(db,job)


def save_projection(store,job_id,attempt,phase,**values):
    from .job_progress import ProgressWriter
    writer=ProgressWriter(store.root,job_id,attempt)
    writer(phase,**values);writer.flush()


def reconcile_mapping(store,job):
    """The engine owns the request mapping; service stores only its projection."""
    workspace=execution_workspace(store,job)
    projection=json.loads(job['projection'] or '{}')
    request_id=projection.get('reused_engine_request_id') or job['engine_request_id']
    status=tasks.lookup_task(workspace,request_id) if request_id else None
    if projection.get('reused_engine_request_id') and status and status['run_id']!=job['engine_run_id']:
        raise WorkbenchError('invalid_reused_engine_mapping')
    if status:
        with store.db(write=True) as db:
            mapped=record_engine_mapping(db,job['id'],job['attempt'],status['run_id'])
            current=db.execute('SELECT * FROM jobs WHERE id=?',(job['id'],)).fetchone()
        if not mapped:
            # A resume still needs the engine lease observation, and a late
            # cancelled submission still needs cancellation. Neither grants
            # permission to rebind a terminal job or a replacement attempt.
            if (not current or current['attempt']!=job['attempt'] or
                    current['engine_request_id']!=job['engine_request_id']):return None
            current_request=json.loads(current['projection'] or '{}').get('reused_engine_request_id') or current['engine_request_id']
            if current_request!=request_id:return None
            if current['cancel_requested']:
                return tasks.cancel_task(workspace,status['run_id'])
            if current['status']=='queued' and current['explicit_resume']:return status
            return None
        if cancellation_requested(store,job['id'],job['attempt']):
            status=tasks.cancel_task(workspace,status['run_id'])
    return status


def frozen_inputs(store,job,request,*,auxiliary_only=False):
    cases=selected_cases(request)
    entries=[];dataset_ids=[]
    with store.db() as db:
        datasets=[(dataset_id,db.execute('SELECT * FROM datasets WHERE id=? AND project_id=?',
                  (dataset_id,job['project_id'])).fetchone()) for dataset_id in request['dataset_ids']]
        excel_windows=request.get('kind','trace')!='trace' and any(
            entry.get('kind')=='windows' for _,row in datasets if row
            for entry in json.loads(row['manifest'] or '{}').get('entries',[]))
        if cases and not auxiliary_only:
            from .case_selection import choices,common_cases
            available=common_cases((request.get('dataset_roles',{}).get(dataset_id,'target'),
                choices(json.loads(row['request']),json.loads(row['manifest'] or '{}')))
                for dataset_id,row in datasets if row)
            if not set(cases)<=set(available):
                from .contracts import WorkbenchError
                raise WorkbenchError('test_case_unavailable',409,message='所选用例不属于当前可分析范围，请重新选择数据或用例。')
        for dataset_id,row in datasets:
            if auxiliary_only and row:
                frozen=json.loads(row['request'])
                if frozen.get('version_groups'):
                    manifest=json.loads(row['manifest'] or '{}')
                    selected=[dict(entry) for entry in manifest.get('entries',[]) if entry['kind']!='trace']
                    entries.extend(selected);dataset_ids.extend([dataset_id]*len(selected));continue
            if not row or row['status']!='ready' or not row['manifest']:raise ValueError('dataset_not_ready')
            manifest=json.loads(row['manifest'])
            if not manifest.get('complete') or not manifest.get('entries'):raise ValueError('dataset_not_ready')
            selected=[dict(entry) for entry in manifest['entries']]
            from .case_selection import platform_allows_case,entry_case,asset_cases
            if cases and (not excel_windows or any(entry['kind']=='trace' for entry in selected)):
                from .case_selection import select_entries
                sides={request.get('dataset_roles',{}).get(dataset_id,entry.get('side'))
                       for entry in selected if entry['kind']=='trace'} or {None}
                required=[name for name in cases if any(platform_allows_case(request,name,side) for side in sides)]
                selected=(select_entries(selected,json.loads(row['request']),required,require_all=False) if required else
                          [entry for entry in selected if entry['kind']!='trace'])
            assets=asset_cases(json.loads(row['request']))
            selected=[entry for entry in selected if entry['kind']!='trace' or
                      platform_allows_case(request,entry_case(entry,assets),
                          request.get('dataset_roles',{}).get(dataset_id,entry.get('side')))]
            entries.extend(selected);dataset_ids.extend([dataset_id]*len(selected))
    # Recheck availability and authorization immediately before submission.
    from .inputs import validate_manifest_entry, _input_results
    from ..vnext.phase_progress import PhaseProgress
    cancelled=lambda:cancellation_requested(store,job['id'],job['attempt'])
    allocation=json.loads((job['projection'] if 'projection' in job.keys() else '{}') or '{}').get('allocated_workers',1)
    def verify(index):
        return validate_manifest_entry(store,job['project_id'],entries[index],cancelled)
    with PhaseProgress('frozen_inputs',inputs=len(entries),workers=allocation) as progress:
        for index,verified in _input_results(list(range(len(entries))),verify,allocation,cancelled):
            entry=entries[index]
            if Path(entry['path']).absolute()!=verified.absolute():raise ValueError('input_path_changed')
            entry['path']=str(verified)
            # Validate the stored asset contract first, then project its task-local role.
            from .dataset_roles import apply_role
            entries[index]=apply_role(entry,request,dataset_ids[index])
            progress.update(finished=index+1)
    return entries


def input_summary(store,request):
    with store.db() as db:
        rows=[db.execute('SELECT manifest FROM datasets WHERE id=?',(value,)).fetchone()
              for value in request['dataset_ids']]
    errors=[error for row in rows if row and row[0] for error in json.loads(row[0]).get('errors',[])]
    return dict(input_error_count=len(errors),
                input_errors=[dict(name=error.get('name'),error_code=error.get('error_code'),message=error.get('message')) for error in errors])


def analysis_failure_summary(workspace,result):
    """Project stable failure classifications, never parser text or file paths."""
    if result.get('status') not in ('failed','partial'):return {}
    summary=dict(analysis_error_code='analysis_failed')
    startup=result.get('kind')=='startup'
    name='result.json' if startup else 'analysis.json'
    path=result.get('artifacts',{}).get(name)
    root=Path(workspace).resolve()
    expected=(tasks.task_execution_directory(root,result['run_id']) if tasks.task_database_path(root).is_file()
              else root/result['run_id'] if startup else root/'e'/result['run_id'])/name
    if not path or Path(path).resolve()!=expected:return summary
    from ..vnext.result_store import read_result
    try:payload=read_result(expected,('stage_metrics','coverage','schema_version',
        'execution_status','execution_summary','errors') if startup else ('stage_metrics','coverage'))
    except (OSError,ValueError):return summary
    # Describe saved native facts only; do not change the engine's outcome or
    # reinterpret an acquisition/compute failure as missing startup evidence.
    startup_empty_errors=(payload.get('errors')==[] or
        (payload.get('schema_version')=='startup-agent-report/1' and
         all(row.get('code')=='startup_not_detected' for row in payload.get('errors',[]))))
    if (startup and result['status']=='failed' and payload.get('schema_version') in ('startup-preview-1','startup-agent-report/1')
            and payload.get('execution_status')=='succeeded' and startup_empty_errors
            and payload.get('execution_summary',{}).get('startup_count')==0):
        summary['analysis_error_code']='analysis_startup_empty'
    stages=payload.get('stage_metrics',[])
    # MemoryError often has an empty message. Its type remains authoritative;
    # sampled RSS need not reach the OS commit-memory cap before allocation fails.
    if any(row.get('error_type')=='MemoryError' for row in stages):
        summary['analysis_error_code']='analysis_memory_exhausted'
    elif any(row.get('status')=='budget_exhausted' for row in stages):
        summary['analysis_error_code']='analysis_budget_exhausted'
    coverage=payload.get('coverage',{})
    summary['analysis_coverage']={key:coverage[key] for key in
        ('sources','analyzed','failed','unsupported','budget_exhausted','observations')
        if type(coverage.get(key)) is int and coverage[key]>=0}
    return summary


def submit_analysis(store,job,request,*,planned_sources=None):
    from .case_selection import has_platform_case_filter
    cases=selected_cases(request)
    workspace=execution_workspace(store,job)
    entries=(frozen_inputs(store,job,request,auxiliary_only=True) if planned_sources is not None
             else frozen_inputs(store,job,request))
    if has_platform_case_filter(request) and ((planned_sources is not None and not planned_sources) or
        (planned_sources is None and not any(entry.get('kind') in ('trace','metrics','windows') for entry in entries))):
        return dict(status='completed',run_id=None)
    from .trace_links import save_download_links
    save_download_links(store,job,request,entries,planned_sources)
    sides=({source.get('side') for source in planned_sources} if planned_sources is not None
           else {entry.get('side') for entry in entries if entry.get('kind')=='trace'})
    if request.get('frame_platform_by_side') and not {'target','baseline'}.issubset(sides):
        raise ValueError('跨平台对比需要目标和基线 Trace')
    from ..analysis_intensity import apply_intensity
    # New tasks freeze their strength; legacy snapshots without it retain medium.
    config=apply_intensity(request['configuration'],request.get('analysis_intensity','medium'))
    from .job_names import report_version_names
    with store.db() as db:
        config['report_version_names']=report_version_names(db,job['project_id'],request)
    config.pop('report_summary_scope',None)
    if cases and request.get('kind','trace')=='trace':config['report_summary_scope']='version'
    if policy:=request.get('workbench_agent_policy'):
        config['workbench_agent_policy']=policy
        config['report_summary_scope']='version'
    if intent:=request.get('analysis_intent'):
        # Bind the run to its task without copying private text into native requests.
        config['analysis_intent_id']='focus/1:'+hashlib.sha256(intent.encode('utf8')).hexdigest()
        if parent:=request.get('analysis_parent'):
            config['analysis_parent']={k:parent[k] for k in ('job_id','report_sha256','analysis_sha256')}
            config['analysis_intent_id']='focus/2:'+hashlib.sha256((parent['analysis_sha256']+intent).encode('utf8')).hexdigest()
        config['report_summary_scope']='version'
    projection=json.loads((job['projection'] if 'projection' in job.keys() else '{}') or '{}')
    allocation=projection.get('allocated_workers')
    if allocation is not None:
        config['workers']=int(allocation)
        if projection.get('shared_compute'):
            print('分析并发：分批使用 %s 个 Trace workers 的计划，计算额度由工作台动态分配' % allocation,flush=True)
        else:print('分析并发：当前分配 %s 个 Trace workers' % allocation,flush=True)
    if 'frame_platform' in request:config['frame_platform']=request['frame_platform']
    if 'frame_platform_by_side' in request:config['frame_platform_by_side']=request['frame_platform_by_side']
    auxiliary={}
    for entry in entries:
        if entry.get('context_key'):auxiliary.setdefault(entry['context_key'],[]).append(entry)
    contexts={}
    from .prepared_metadata import contexts as auxiliary_contexts
    grouped_contexts=auxiliary_contexts(entries)
    for key,rows in auxiliary.items():
        context=grouped_contexts.get(key)
        if context is None:continue
        for row in rows:
            if row['kind']=='trace':contexts[row['path']]=dict(context,capture_name=Path(row['name']).name)
    if contexts:
        config['source_contexts']=contexts
    for entry in entries:
        if entry.get('prepared_context') and entry['kind']=='trace':
            contexts.setdefault(entry['path'],{}).update(entry['prepared_context'])
    for entry in entries:
        if entry.get('file_identity'):
            context=contexts.setdefault(str(Path(entry['path']).absolute()),{})
            context['file_identity']=entry['file_identity']
            context['prepared_format']=entry.get('format')
    if contexts:config['source_contexts']=contexts
    if planned_sources is not None:
        for source in planned_sources:
            contexts[source['path']]={key:source[key] for key in ('data_directory','operation_files','io_map_files','io_map_file','io_map_prepared','io_map_deferred','prepared_source_id','capture_name','case_directory','business_identity_required',
                'display_execution_id','execution_label','execution_display_name','execution_display_kind') if key in source}
        config['source_contexts']=contexts
    if contexts:
        with store.db() as db:provider=db.execute("SELECT value FROM settings WHERE key='version-provider'").fetchone()
        settings=json.loads(provider[0]) if provider else {}
        if settings.get('transport')=='local':config['local_tool_directory']=str(Path(settings['script']).parent)
    from .prepared_metadata import for_analysis
    prepared=for_analysis(store,request)
    registered_digests={str(Path(entry['path']).absolute()):entry['sha256'] for entry in entries
        if entry.get('kind') in ('trace','operations','io_map','metrics') and entry.get('sha256')}
    if prepared is not None:
        prepared=dict(prepared)
        registered_digests.update(prepared.pop('registered_digests',{}))
    if prepared is not None and cases:
        prepared=dict(prepared,scopes=[scope for scope in prepared.get('scopes',[]) if scope.get('test_case_name') in cases])
    if prepared is not None:
        from .case_selection import platform_allows_case
        prepared=dict(prepared,scopes=[scope for scope in prepared.get('scopes',[]) if
            platform_allows_case(request,scope.get('test_case_name'),scope.get('side'))])
        if 'coverage' in prepared:
            prepared['coverage']=[row for row in prepared['coverage'] if
                platform_allows_case(request,row.get('test_case_name'),row.get('side'))]
    if prepared is not None:config['prepared_local_tools']=prepared
    from ..vnext.io_converter import prepared_directory_config
    config['io_conversion']=prepared_directory_config(config.get('io_conversion'),contexts.values(),enable=True)
    # The service profile cannot implicitly select historical runs.
    config['history_runs']=[]
    if request.get('application_name'):
        config['application_name']=request['application_name']
    config.pop('history_result_refs',None)
    config.pop('history_comparison_pairs',None)
    if request.get('mode') and request.get('kind','trace')!='startup':
        config['jank_detection']=dict(config.get('jank_detection',{}),mode=request['mode'])
        if request['mode']!='jank_event_sync' and 'radar_frames_gt' not in request:
            config['jank_detection'].pop('radar_frames_gt',None)
    from .contracts import analysis_threshold,duration_threshold,radar_frames_threshold
    if 'duration_threshold_ms' in request:
        config['jank_detection']=dict(config.get('jank_detection',{}),frame_duration_ms=duration_threshold(request['duration_threshold_ms']))
    if 'frame_interval_threshold_ms' in request:
        config['jank_detection']=dict(config.get('jank_detection',{}),frame_interval_ms=analysis_threshold(request['frame_interval_threshold_ms']))
    if 'radar_frames_gt' in request:
        if request.get('kind','trace')!='trace' or request.get('mode','frame_duration')!='jank_event_sync' or request.get('windows') or any(entry.get('kind')=='windows' for entry in entries):
            raise WorkbenchError('invalid_radar_threshold')
        threshold=radar_frames_threshold(request['radar_frames_gt'])
        config['jank_detection']=dict(config.get('jank_detection',{}),radar_frames_gt=threshold,jank_frames_gt=threshold)
    if 'fence_gap_threshold_ms' in request:
        config['jank_detection']=dict(config.get('jank_detection',{}),fence_gap_ms=analysis_threshold(request['fence_gap_threshold_ms']))
    if request.get('history_ids'):
        history=[];result_refs={}
        with store.db() as db:
            for history_id in request['history_ids']:
                prior=db.execute("SELECT engine_run_id,status,request FROM jobs WHERE id=? AND project_id=?",(history_id,job['project_id'])).fetchone()
                if not prior or prior['status'] not in ('completed','partial') or not prior['engine_run_id']:
                    raise ValueError('history_unavailable')
                from .result_archives import summary as archive_summary
                if archive_summary(db,history_id)['state'] not in ('local','archive_failed'):
                    raise WorkbenchError('history_results_archived',409,message='引用的历史结果已归档，请先加载结果再提交分析。')
                run_id=prior['engine_run_id']
                name='analysis.json' if json.loads(prior['request']).get('kind','trace')=='trace' else 'result.json'
                artifact=db.execute("SELECT path,sha256 FROM artifacts WHERE job_id=? AND project_id=? AND name=? AND state='published'",
                    (history_id,job['project_id'],name)).fetchone()
                reference=None
                if artifact:
                    from .artifacts import _controlled
                    try:
                        reference=dict(path=str(_controlled(store,job['project_id'],artifact['path'])),sha256=artifact['sha256'])
                    except WorkbenchError as exc:
                        if exc.code!='input_unavailable' or not isinstance(exc.__cause__,FileNotFoundError):raise
                        # A deleted registered result is missing, never a path guess.
                        reference=None
                if run_id in result_refs and result_refs[run_id]!=reference:raise ValueError('history_result_reference_conflict')
                history.append(run_id);result_refs[run_id]=reference
        config['history_runs']=list(dict.fromkeys(history))
        config['history_result_refs']=result_refs
    if 'history_comparison_pairs' in request:
        from ..vnext.history_snapshots import validate_history_comparison_pairs
        config['history_comparison_pairs']=validate_history_comparison_pairs(
            request['history_comparison_pairs'],config['history_runs'])
    save_projection(store,job['id'],job['attempt'],'submit',frozen_entries=len(entries))
    if cancellation_requested(store,job['id'],job['attempt']):return None
    storage=projection.get('runtime_storage',dict(store.runtime_storage(),control=str(store.root)))
    submission=dict(storage=storage)
    if re.fullmatch(DATED_JOB_ID,job['id']):
        submission['run_id']='run-'+job['id'].removeprefix('job-')
    if planned_sources is not None:
        metrics=[entry['path'] for entry in entries if entry.get('kind')=='metrics']
        if len(metrics)>1:raise ValueError('multiple_metric_files')
        return tasks.submit_source_plan(workspace,job['engine_request_id'],planned_sources,configuration=config,
                                       metrics=metrics[0] if metrics else None,registered_digests=registered_digests,**submission)
    kind=request.get('kind','trace')
    if kind=='startup' and not request.get('windows') and not any(entry.get('kind')=='windows' for entry in entries):
        traces=[entry for entry in entries if entry.get('kind')=='trace']
        return tasks.submit_startup_task(workspace,job['engine_request_id'],
            [entry['path'] for entry in traces if entry['side']=='target'],configuration=config,
            baseline=[entry['path'] for entry in traces if entry['side']=='baseline'] or None,registered_digests=registered_digests,**submission)
    if kind=='trace':
        trace=[entry for entry in entries if entry.get('kind','trace')=='trace']
        metrics=[entry['path'] for entry in entries if entry.get('kind')=='metrics']
        if len(metrics)>1:raise ValueError('multiple_metric_files')
        return tasks.submit_trace_task(workspace,job['engine_request_id'],
            [entry['path'] for entry in trace if entry['side']=='target'],configuration=config,
            baseline=[entry['path'] for entry in trace if entry['side']=='baseline'] or None,
            metrics=metrics[0] if metrics else None,registered_digests=registered_digests,**submission)
    by_id={entry['asset_id']:entry for entry in entries}
    rows=[];unresolved=[]
    declared=request.get('windows',[])
    for window in declared:
        row=dict(window);asset=row.pop('asset_id',None)
        from .case_selection import platform_allows_case
        if (cases or has_platform_case_filter(request)) and asset not in by_id:continue
        if not platform_allows_case(request,row.get('test_case_name'),by_id.get(asset,{}).get('side')):continue
        if asset not in by_id:raise ValueError('window_asset_unavailable')
        row['trace']=by_id[asset]['path'];row['side']=by_id[asset]['side'];rows.append(row)
    if not declared:
        # Uploaded spreadsheets are decoded in this background process. Every
        # reference must resolve to one frozen trace observation, never a URL.
        from .inputs import decode_windows
        traces=[entry for entry in entries if entry.get('kind')=='trace']
        for entry in entries:
            if entry.get('kind')!='windows':continue
            for window in decode_windows(entry['path'],request.get('application_name'),allow_trace_sources=True):
                if cases and window.get('test_case_name') and window['test_case_name'] not in cases:continue
                from .case_selection import platform_allows_case
                from ..vnext.case_identity import from_trace_path
                identity=from_trace_path(window['trace']) or {}
                if not platform_allows_case(request,window.get('test_case_name') or identity.get('test_case_name'),entry.get('side')):continue
                reference=str(window['trace']).replace('\\','/')
                matches=[trace for trace in traces if reference in
                         {str(trace.get(field,'')).replace('\\','/') for field in ('path','name','relative_path')}]
                if len(matches)>1:raise ValueError('window_reference_ambiguous_or_unregistered')
                if matches:
                    if not platform_allows_case(request,window.get('test_case_name') or identity.get('test_case_name'),matches[0]['side']):continue
                    rows.append(dict(window,trace=matches[0]['path'],side=matches[0]['side']))
                else:
                    if cases:continue
                    # The workbook is the window input catalog. Delegate local
                    # paths and URL acquisition to the original window adapter.
                    from urllib.parse import urlsplit
                    location=window['trace']
                    if not urlsplit(location).scheme and not Path(location).is_absolute():
                        raise ValueError('window_reference_ambiguous_or_unregistered')
                    unresolved.append(len(rows));rows.append(dict(window))
        if unresolved:
            from .trace_links import save_window_download_links
            save_window_download_links(store,job['id'],[rows[index] for index in unresolved])
            from ..vnext.window_inputs import acquire_traces
            from .contracts import LIMITS
            with store.db() as db:
                limits=[json.loads(db.execute('SELECT request FROM datasets WHERE id=?',(value,)).fetchone()[0]).get('limits',{}) for value in request['dataset_ids']]
            max_files=min(limit.get('max_files',LIMITS['max_files']) for limit in limits)
            if len({rows[index]['trace'] for index in unresolved})>max_files:raise WorkbenchError('file_limit_exceeded')
            try:
                acquired=acquire_traces([rows[index] for index in unresolved],Path(workspace)/'excel-trace-downloads',
                    workers=config.get('workers',2),max_bytes=config.get('budgets',{}).get('max_trace_bytes',1073741824),
                    max_total_bytes=min(limit.get('max_project_bytes',LIMITS['max_project_bytes']) for limit in limits),
                    cancelled=lambda:cancellation_requested(store,job['id'],job['attempt']))
            except FileNotFoundError:
                raise WorkbenchError('window_trace_not_found') from None
            for index,row in zip(unresolved,acquired):
                if row.get('trace_sha256'):registered_digests[str(Path(row['local_trace']).resolve())]=row['trace_sha256']
                rows[index]=dict({key:value for key,value in row.items() if key not in ('download_cache_hit','local_trace','trace_sha256')},trace=row['local_trace'])
    if not rows and has_platform_case_filter(request):
        raise WorkbenchError('window_selection_empty',409,
            message='时间窗经平台和用例筛选后为空。请检查所选平台与用例名，鸿蒙应用会排除名称含 _DH 的用例。')
    return tasks.submit_window_task(workspace,job['engine_request_id'],rows,kind=kind,configuration=config,registered_digests=registered_digests,**submission)


def optional_input_summary(store,request):
    try:return input_summary(store,request)
    except Exception:
        import logging
        logging.getLogger(__name__).warning('stage=input_summary status=unavailable')
        return {'input_notice':{'statistics_unavailable':True}}


def publication_summary(store,job,request,result):
    """Use the same terminal receipt for normal publication and dispatcher recovery."""
    summary=optional_input_summary(store,request)
    status=result['status']
    if status not in ('completed','partial'):
        return status,summary
    if path:=result.get('artifacts',{}).get('analysis.json'):
        from .artifacts import _controlled
        from ..vnext.result_store import read_result
        receipt=read_result(_controlled(store,job['project_id'],path),('goal_outcome',)).get('goal_outcome')
        if receipt:
            summary['goal_outcome']=receipt
    if summary.get('input_error_count') or summary.get('goal_outcome'):
        status='partial'
    return status,summary


def application_check_summary(store,job,result):
    """Project the native check saved with this execution's result artifact."""
    from .artifacts import _controlled
    from ..vnext.result_store import read_result
    from ..vnext.application_checks import application_checks
    artifacts=result.get('artifacts',{})
    name='analysis.json' if 'analysis.json' in artifacts else 'result.json'
    if not artifacts.get(name):return []
    return application_checks(read_result(_controlled(store,job['project_id'],artifacts[name]),('frame_inventory',)))


def execute_job(store,job_id,attempt,*,summary_model=None,compute_admission=None):
    with store.db() as db:job=db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
    if not job or job['attempt']!=attempt:return
    from .input_capacity import recover_stopped_writers
    recover_stopped_writers(store,job['project_id'])
    from .job_progress import ProgressWriter
    progress=ProgressWriter(store.root,job_id,attempt)
    summary_revisions=[-1]
    def summary_observer(state):
        progress('summarizing',execution_progress=state)
        progress.flush()
        # The terminal result is registered together with the job outcome below.
        if (state.get('report_available') and not state.get('terminal_published')
                and state.get('revision',0)>summary_revisions[0]):
            from .artifacts import publish_job
            status=tasks.task_status(execution_workspace(store,job),state['run_id'])
            snapshot=dict(status,status='partial')
            if publish_job(store,job_id,snapshot,attempt=attempt,progressive=True):
                summary_revisions[0]=state['revision']
    def complete(status,error_code=None):
        progress.flush()
        finish(store,job_id,attempt,status,error_code)
    source_lifecycle=None;failure=None
    try:
        request=validate_request(job)
        error_code=None
        if cancellation_requested(store,job_id,attempt):complete('cancelled');return
        if job['kind']=='prepare':
            from .inputs import prepare_dataset
            from .input_progress import PreparationStage
            with PreparationStage('input_preparation',job_id=job_id,attempt=attempt,dataset_id=job['dataset_id']):
                progress('prepare')
                with store.db() as db:dataset_request=json.loads(db.execute('SELECT request FROM datasets WHERE id=?',(job['dataset_id'],)).fetchone()[0])
                if dataset_request.get('version_groups'):
                    from .version_downloads import prepare_version_dataset
                    with store.db(write=True) as db:db.execute("UPDATE datasets SET status='preparing',error_code=NULL WHERE id=?",(job['dataset_id'],))
                    manifest=prepare_version_dataset(store,job,lambda:cancellation_requested(store,job_id,attempt),
                        progress)
                elif dataset_request.get('download_links'):
                    from .link_inputs import prepare_link_dataset
                    manifest=prepare_link_dataset(store,job,lambda:cancellation_requested(store,job_id,attempt),
                        progress)
                else:
                    manifest=prepare_dataset(store,job['dataset_id'],lambda:cancellation_requested(store,job_id,attempt),
                        progress=progress,workers=json.loads(job['projection'] or '{}').get('allocated_workers',1))
            errors=manifest.get('errors',[])
            progress('prepare',input_error_count=len(errors),
                            input_errors=[dict(name=error.get('name'),error_code=error.get('error_code'),message=error.get('message')) for error in errors])
            metadata_ready=bool(request.get('metadata_only') and dataset_request.get('version_groups')
                                and manifest.get('complete') and manifest.get('prepared_metadata') and not errors)
            status=('cancelled' if cancellation_requested(store,job_id,attempt) else
                    'failed' if not manifest.get('entries') and not metadata_ready else 'partial' if errors else 'completed')
            if status=='failed':error_code='no_supported_inputs'
        else:
            from .worker_capacity import analysis_trace_count
            from .case_selection import has_platform_case_filter
            from .dataset_deletion import require_available
            from ..vnext.summary_publication import PUBLISHED_FRAME_RESUME
            projection=json.loads(job['projection'] or '{}')
            resume_stage=projection.get('resume_stage')
            # Permissions may have changed since admission, including mapped runs
            # which bypass submit_analysis and its per-file checks.
            published_only=bool(resume_stage==PUBLISHED_FRAME_RESUME and job['explicit_resume'] and job['engine_run_id'])
            with store.db() as db:
                require_available(db,request,allow_missing_inputs=published_only,
                    defer_files=job['explicit_resume'] and job['engine_run_id'] and request.get('kind','trace')=='trace')
            if (not job['engine_run_id'] and has_platform_case_filter(request) and
                analysis_trace_count(store,request,only_side='target')==0):
                unfiltered=dict(request,frame_platform='all',frame_platform_by_side={})
                if analysis_trace_count(store,unfiltered,only_side='target'):
                    complete('completed');return
            from .version_source_lifecycle import owns_versions,VersionSourceLifecycle
            download_admission=None
            if projection.get('shared_downloads'):
                if compute_admission is None:raise RuntimeError('version download pool missing from worker gate')
                download_admission=compute_admission.acquire_download
            status=reconcile_mapping(store,job)
            if (job['explicit_resume'] and job['engine_run_id'] and request.get('kind','trace')=='trace'
                    and (not status or status['run_id']!=job['engine_run_id'])):
                raise WorkbenchError('invalid_frozen_request',409)
            if job['explicit_resume']:
                print('stage=resume_mapping job_id=%s attempt=%s status=%s run_id=%s' %
                      (job_id,attempt,'found' if status else 'missing',status['run_id'] if status else '-'),flush=True)
            if request.get('kind','trace')=='trace' and owns_versions(store,request):
                source_lifecycle=VersionSourceLifecycle(store,job,request,
                    lambda:cancellation_requested(store,job_id,attempt),
                    progress,download_admission=download_admission,**({'mapped':True} if status else {}))
            if status is None and request.get('submission_identity')=='background-shared/1':
                progress('submit',submission_identity='background')
                from .analysis_reuse import background_shared_identity
                from ..vnext.window_tasks import _engine_revision
                previous=background_shared_identity(store,job,request,_engine_revision())
                if previous:
                    candidate=tasks.lookup_task(execution_workspace(store,job),previous['engine_request_id'])
                    if candidate and candidate['run_id']==previous['engine_run_id'] and candidate['status']=='completed' and not candidate.get('cancel_requested'):
                        # Persist the alias before publication so recovery uses
                        # the same completed engine mapping after a worker exit.
                        with store.db(write=True) as db:
                            current=db.execute('SELECT attempt,cancel_requested,projection FROM jobs WHERE id=?',(job_id,)).fetchone()
                            if not current or current['attempt']!=attempt or current['cancel_requested']:
                                raise WorkbenchError('cancelled',409)
                            projection=json.loads(current['projection'] or '{}')
                            projection.update(reused_engine_request_id=previous['engine_request_id'])
                            if not record_engine_mapping(db,job_id,attempt,candidate['run_id']):
                                raise WorkbenchError('cancelled',409)
                            db.execute('UPDATE jobs SET projection=? WHERE id=? AND attempt=?',
                                (encode(projection),job_id,attempt))
                        status=candidate
                        progress('submit',reused_job_id=previous['id'])
            if status is None:
                if source_lifecycle is not None:
                    progress.flush()
                    status=submit_analysis(store,job,request,planned_sources=source_lifecycle.sources)
                else:
                    from .version_downloads import acquire_analysis_inputs
                    acquire_analysis_inputs(store,job,request,
                        lambda:cancellation_requested(store,job_id,attempt),
                        progress,download_admission=download_admission)
                    progress.flush()
                    status=submit_analysis(store,job,request)
            if status is None:complete('cancelled');return
            if status.get('status')=='completed' and status.get('run_id') is None:
                complete('completed');return
            with store.db(write=True) as db:
                if not record_engine_mapping(db,job_id,attempt,status['run_id']):return
            workspace=execution_workspace(store,job)
            if cancellation_requested(store,job_id,attempt):
                tasks.cancel_task(workspace,status['run_id']);complete('cancelled');return
            progress('analysis')
            options=dict(source_lifecycle=source_lifecycle) if source_lifecycle is not None else {}
            if summary_model is not None:
                options['summary_model']=(dict(summary_model,analysis_intent=request['analysis_intent'])
                    if request.get('analysis_intent') else summary_model)
                if parent:=request.get('analysis_parent'):
                    options['summary_model']['previous_goals']=parent['goals']
            options['summary_observer']=summary_observer
            if compute_admission is not None:options['compute_admission']=compute_admission
            if resume_stage is not None:options['resume_stage']=resume_stage
            result=tasks.execute_task(workspace,status['run_id'],resume=bool(job['explicit_resume']),defer_retention=True,**options)
            if result['status'] in ('completed','partial','failed'):
                # The facade may return a minimal ack. Read its authoritative
                # artifacts for failures as well as for successful publication.
                result=tasks.task_status(workspace,result['run_id'])
            status=result['status']
            failure=analysis_failure_summary(workspace,result)
            if result.get('input_notice',{}).get('invalid_traces'):
                progress('analysis',input_notice=result['input_notice'])
            if failure:
                progress('analysis',**failure)
                print('stage=analysis_outcome status=%s error_code=%s' %
                    (status,failure['analysis_error_code']),flush=True)
                if status=='failed':error_code=failure['analysis_error_code']
            if cancellation_requested(store,job_id,attempt):
                tasks.cancel_task(workspace,result['run_id']);status='cancelled'
            elif status in ('completed','partial') or (status=='failed' and result.get('artifacts',{}).get('report.html')):
                from .artifacts import publish_job,uses_summary_publication
                print('报告发布：正在校验并登记分析报告',flush=True)
                progress('publication',execution_progress=dict(stage='publication',finished=0,total=1,unit='reports'))
                status,summary=publication_summary(store,job,request,result)
                if request.get('application_name'):
                    summary['application_checks']=application_check_summary(store,job,result)
                progress('publication',**summary)
                progress.flush()
                from .job_progress import read_progress
                # Persist completion with artifact registration, without announcing
                # 100% while validation/indexing is still running or may fail.
                done=dict(stage='publication',finished=1,total=1,unit='reports')
                outcome=dict(read_progress(store.root,job_id,attempt),execution_progress=done)
                # A resumed, already-finalized engine run may not invoke this
                # attempt's observer, but must still advance its stable report id.
                summary_flow=resume_stage==PUBLISHED_FRAME_RESUME or uses_summary_publication(request)
                published=publish_job(store,job_id,result,attempt=attempt,outcome_status=status,
                    outcome_progress=outcome,**(dict(progressive=True) if summary_revisions[0]>=0 or summary_flow else {}))
                if not published:raise WorkbenchError('publication_rejected')
                progress('publication',execution_progress=done)
                print('stage=report_publication status=completed analysis_status=%s' % status,flush=True)
        complete(status,error_code)
    except Exception as exc:
        failure=exc
        # Only a stable classification is public; diagnostic stack stays in registered log.
        import traceback
        with preserve_failure(exc,'worker_failure_log',job_id=job_id,attempt=attempt):traceback.print_exc()
        try:
            if job['kind']=='prepare':
                with store.db(write=True) as db:
                    current=db.execute('SELECT attempt,cancel_requested FROM jobs WHERE id=?',(job_id,)).fetchone()
                    if current and current['attempt']==attempt:
                        db.execute("UPDATE datasets SET status=?,error_code=? WHERE id=? AND status!='ready'",
                                   ('cancelled' if current['cancel_requested'] else 'failed',getattr(exc,'code','worker_failed'),job['dataset_id']))
            error_code=getattr(exc,'code','worker_failed')
            if error_code in ('lease_expired','task_heartbeat_failed'):
                print('stage=task_control status=failed job_id=%s attempt=%s error_code=%s retryable=%s reason=%s' %
                      (job_id,attempt,error_code,getattr(exc,'retryable',False),exc),flush=True)
            if isinstance(exc,MemoryError) and job['kind']=='analysis':
                error_code='analysis_memory_exhausted'
                # No returned outcome: do not invent zero/failed source counts.
                progress('analysis',analysis_error_code=error_code,
                         analysis_coverage={'statistics_unavailable':True})
            if isinstance(exc,ValueError) and str(exc)=='window_reference_ambiguous_or_unregistered':
                error_code='window_reference_ambiguous_or_unregistered'
            complete('cancelled' if cancellation_requested(store,job_id,attempt) else 'failed',error_code)
        except Exception as error:
            secondary_failure(exc,'worker_failure_registration',error,job_id=job_id,attempt=attempt)
            raise exc from error
    finally:
        if source_lifecycle is not None:
            with preserve_failure(failure,'source_lifecycle_close',job_id=job_id,attempt=attempt):source_lifecycle.close()


def finish(store,job_id,attempt,status,error_code=None):
    from .job_progress import read_progress
    from .job_authority import record_worker_outcome
    progress=read_progress(store.root,job_id,attempt)
    with store.db(write=True) as db:
        return record_worker_outcome(db,job_id,attempt,status,progress,authorized=authorized,error_code=error_code)


def main():
    workspace,job_id,number,token=sys.argv[1:]
    # All independently launched jobs share endpoint capacity. Scope this to
    # the owned worker process, not the HTTP process or callers of execute_job.
    import os
    os.environ['PERFSAGE_CODRAX_CAPACITY_DIR']=str(Path(workspace)/'codrax-capacity')
    gate=json.loads(sys.stdin.readline())
    if gate.get('gate')!=token:raise SystemExit('invalid worker launch gate')
    store=Store(workspace)
    from .job_progress import progress_directory
    attempt=int(number)
    os.environ['PERFSAGE_CODRAX_INVOCATIONS_DIR']=str(progress_directory(store.root,job_id,attempt)/'codrax')
    with store.db() as db:
        job=db.execute('SELECT projection FROM jobs WHERE id=?',(job_id,)).fetchone()
    projection=json.loads(job['projection'] or '{}') if job else {}
    admission=projection.get('parse_admission')
    if admission:os.environ['PERFSAGE_PARSE_ADMISSION']=json.dumps(admission)
    if projection.get('delivery_policy'):
        os.environ['CODRAX_DELIVERY_POLICY']=json.dumps(projection['delivery_policy'])
    else:os.environ.pop('CODRAX_DELIVERY_POLICY',None)
    options={}
    if 'compute_pool' in gate:
        from .compute_pool import ComputeClient
        address,capacity=gate['compute_pool']
        options['compute_admission']=ComputeClient(address,token,capacity)
    from .agent_activity import observe_model_calls
    with observe_model_calls(store.root,job_id,attempt,gate.get('summary_model')) as settings:
        execute_job(store,job_id,attempt,summary_model=settings,**options)


if __name__=='__main__':main()
