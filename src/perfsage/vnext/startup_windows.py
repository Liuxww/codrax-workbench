"""Locate application startups in externally supplied intervals."""
from collections import defaultdict
from pathlib import Path
import json
import re
from contextlib import nullcontext
from concurrent.futures import ThreadPoolExecutor
from perfsage.analysis_progress import AnalysisProgress
from perfsage.query_runtime import bounded_completed_results
from perfsage.startup_checkpoint import check_cancelled
from perfsage.report_recovery import atomic_text

from perfsage.startup_auto import scan_startups
from perfsage.startup_pipeline import _parse_cached, run_startup_analysis
from perfsage.startup_association import load_association_config
from perfsage.startup_identity import is_shell_assistant,is_binder_worker,is_guest_desktop

from .window_inputs import acquire_traces, read_windows


class _WindowStartupProvider:
    def __init__(self, records):
        self.records = records

    def scan_startups(self):
        return self.records


def _match_launch(window, launches):
    """Select by input time, never by a coincidentally similar frame cost."""
    start = window['start_ms'] * 1000
    end = window['end_ms'] * 1000
    eligible = [row for row in launches
                if not is_shell_assistant(row.get('application_name','')) and
                start <= row['start_us'] < end and
                row.get('first_frame_us') is not None and
                row['start_us'] < row['first_frame_us'] <= end and
                (row.get('response_us') is None or start <= row['response_us'] < row['first_frame_us'])]
    return min(eligible, key=lambda row: abs(row['start_us'] - start)) if eligible else None


_FRAME = re.compile(r'(?:Choreographer[#.]doFrame|OnVsyncEvent)', re.I)
_SUBMIT = re.compile(r'(?:egl)?swapBuffers|QueuedBuffer|MarshRSTransactionData', re.I)
_LIFECYCLE = re.compile(r'bindApplication|activityStart|activityResume|HandleLaunchApplication|JsAbilityStage::(?:LoadModule|OnCreate)|JsUIAbility::(?:Init|OnStart|OnSceneCreated|OnForeground)', re.I)
_REQUEST = re.compile(r'startActivityInner|startActivity|StartAbility|AbilityManager', re.I)
_SYSTEM_THREAD = re.compile(r'^(?:system_server|surfaceflinger|launcher|render_service|rsmain)', re.I)


def _discover_in_window(window, facts, path, association_config=None, frame_platform='all'):
    """Find the launching process from Trace work within this Excel interval.

    A display name is deliberately not equated with a package or thread name.
    The returned milestones are Trace-observed proxies, with their provenance
    attached; no input-down/up marker is required inside the supplied range.
    """
    start,end=window['start_ms']*1000,window['end_ms']*1000
    spans=[span for span in facts.get('slices') or []
           if span['start_us']<end and span['end_us']>start]
    if not spans:return None,'no Trace function slices in the supplied interval'
    processes=facts.get('thread_process_ids') or {}
    names=facts.get('thread_names') or {}
    by_pid=defaultdict(list)
    by_tid=defaultdict(list)
    for span in spans:
        tid=int(span['thread_id']);pid=int(processes.get(tid,tid))
        by_pid[pid].append(span)
        by_tid[tid].append(span)
    ranked=[]
    for tid,own in by_tid.items():
        pid=int(processes.get(tid,tid))
        items=by_pid[pid]
        main=names.get(tid,'')
        if is_shell_assistant(main) or any(is_shell_assistant(item['name']) for item in items
                                          if 'HandleLaunchAbility' in item['name']):continue
        if (_SYSTEM_THREAD.search(str(main)) or is_binder_worker(main) or
            is_guest_desktop(main,(association_config or {}).get('guest_desktop_names',[]))):continue
        focus=[item for item in own if 'MSG_WINDOW_FOCUS_CHANGED' in item['name'] and
               not re.search(r'(?:hasFocus|focused|focus)\s*[=:]\s*(?:false|0)\b',item['name'],re.I)]
        lifecycle=[item for item in own if _LIFECYCLE.search(item['name'])]
        frame=[item for item in own if _FRAME.search(item['name'])]
        android=bool(focus or any(re.search(r'bindApplication|activityStart|activityResume|Choreographer[#.]doFrame',item['name'],re.I) for item in lifecycle+frame))
        if frame_platform=='harmony' and android:continue
        if frame_platform in ('aosp','guest') and not android:continue
        submit=[item for item in items if _SUBMIT.search(item['name']) and
                (item['thread_id']!=tid or
                 'MarshRSTransactionData' in item['name'])]
        if not lifecycle and not frame and not focus:continue
        # Lifecycle is much stronger evidence of a launch than ordinary
        # frame traffic from an already-running background application.
        score=(int(bool(focus)),int(bool(lifecycle)),len(lifecycle),int(bool(frame and submit)),
               len(frame),-min(item['start_us'] for item in own))
        ranked.append((score,tid,items,lifecycle,frame,submit,focus))
    if not ranked:return None,'no application main thread with launch or frame/submission evidence'
    ranked.sort(key=lambda row:row[0],reverse=True)
    if len(ranked)>1 and ranked[0][0][:-1]==ranked[1][0][:-1]:
        return None,'multiple application processes have equally strong launch evidence (%s, %s)' % (
            ranked[0][1],ranked[1][1])
    _,tid,items,lifecycle,frames,submits,focus=ranked[0]
    pid=processes.get(tid)
    submissions=sorted((item for item in submits if start<=item['end_us']<=end),
                       key=lambda item:item['end_us'])
    first=submissions[0]['end_us'] if submissions else None
    requests=sorted((item for item in spans if _REQUEST.search(item['name'])
                     and start<=item['start_us']<=(first or end)),key=lambda item:item['start_us'])
    main_work=sorted((item for item in lifecycle+frames+focus if
                      start<=item['start_us']<=(first or end)),key=lambda item:item['start_us'])
    response=(requests[0]['start_us'] if requests else
              main_work[0]['start_us'] if main_work else None)
    if response is None or not start<=response<=(first or end):
        return None,'application main thread TID %s found, but response/startup-work marker is missing' % pid
    # Input discovery supplies only ownership and milestones. Official flow
    # stages and interactive charts are built by the common startup analyzer.
    harmony=Path(path).suffix.lower()=='.sys' and not focus and not any(
        re.search(r'bindApplication|activityStart|activityResume|Choreographer[#.]doFrame',item['name'],re.I)
        for item in lifecycle+frames)
    return dict(side='target',platform='harmony' if harmony else 'aosp',trace_id=Path(path).stem,
        startup_id='Excel row %d' % window['row'],trace_path=str(path),
        thread_id=tid,application_process_id=pid,
        main_thread_evidence=dict(method='MSG_WINDOW_FOCUS_CHANGED' if focus else 'window_lifecycle_or_frame',
            thread_id=tid,process_id=pid,event_id=(focus[0] if focus else main_work[0]).get('id') if focus or main_work else None),
        render_thread_ids=sorted({item['thread_id'] for item in submits
                                                if item['thread_id']!=tid and not is_binder_worker(names.get(item['thread_id'],''))}),
        application_name=window['application_name'],
        # Excel defines the observation start. Moving it to lifecycle/focus
        # work hides the earlier desktop frame from the shared resolver.
        start_us=start,response_us=None,response_anchor_us=response,
        activation_us=min((item['start_us'] for item in lifecycle),default=start),
        first_frame_us=first,
        complete_us=end,test_case_name=window.get('test_case_name',''),
        operation_name=window.get('operation_name',''),trace_url=window.get('trace_url',''),
        milestone_evidence=dict(start='external_Excel_interval_start',
            response='desktop_presentation_not_observed',
            first_frame=('application_RS_transaction_not_present_fence' if harmony else
                         'application_QueuedBuffer_not_present_fence') if first else 'not_observed',
            complete='external_Excel_interval_end')),None


def run_startup_workbook(workbook_path, workspace, *, download_workers=4,
                         trace_workers=2, config_path=None, app_name=None, trace_root=None):
    """Run the existing startup analyzer on Trace-confirmed Excel launches."""
    return run_startup_rows(read_windows(workbook_path,default_application=app_name,trace_root=trace_root),
        workspace,download_workers=download_workers,trace_workers=trace_workers,config_path=config_path)


def _prepare_source(path, windows, workspace, config, association_config, cancelled):
    """Own one parser and locator per source; share facts with later analysis."""
    from .case_working_set import staged_trace
    with staged_trace(workspace,path,config,cancelled) as staged:
        return _prepare_staged_source(path,windows,workspace,config,association_config,cancelled,staged)


def _prepare_staged_source(path, windows, workspace, config, association_config, cancelled, staged):
    check_cancelled(cancelled)
    launches=[]
    if Path(path).suffix.lower() in ('.ftrace','.systrace','.trace'):
        try:launches=scan_startups(staged['path'],association_config=association_config)
        except (OSError,ValueError):pass
    for launch in launches:launch['trace_path']=str(path)
    identity=((config.get('source_contexts') or {}).get(str(Path(path).resolve())) or {}).get('file_identity')
    options=dict(trace_streamer_config=config.get('trace_streamer'),prepared_source=staged)
    if identity:options['immutable_identity']=identity
    try:
        parsed=_parse_cached(path,workspace/'trace_cache',
            [(row['start_ms']*1000,row['end_ms']*1000) for row in windows],**options)
    except (OSError,ValueError) as exc:
        from ..trace_validity import InvalidTraceError
        return path,None,launches,[],exc if isinstance(exc,InvalidTraceError) else str(exc)
    check_cancelled(cancelled)
    from perfsage.startup_guest import locate_guest_startups
    parsed[0]['_analysis_platform']=config.get('frame_platform','all')
    guests=locate_guest_startups(parsed[0],path,association_config=association_config)
    return path,parsed,launches,guests,None


def _locate_window(item, path, facts, launches, guests, parse_error, association_config, cancelled, frame_platform='all'):
    check_cancelled(cancelled)
    from ..trace_validity import InvalidTraceError
    if isinstance(parse_error,InvalidTraceError):
        return None,None,dict(window=item,status='skipped_invalid',skipped_invalid=True)
    from perfsage.startup_platform import select_startup_platform
    launches=select_startup_platform(launches,frame_platform)
    guests=select_startup_platform(guests,frame_platform)
    found=_match_launch(item,launches)
    if found is None:
        if parse_error is not None:reason='Trace parsing failed: '+parse_error
        else:
            found=_match_launch(item,guests)
            if found is None:found,reason=_discover_in_window(item,facts,path,association_config,frame_platform)
            if found is not None:found=select_startup_platform([found],frame_platform)[0]
        if found is None:
            error=dict(startup_id='Excel row %d' % item['row'],error='STARTUP_APPLICATION_UNRESOLVED: '+reason)
            return None,error,dict(window=item,status='application_unresolved')
    side=item.get('side','target')
    if side not in ('target','baseline'):
        raise ValueError('startup window side must be target or baseline')
    record=dict(found,side=side,startup_id='Excel row %d' % item['row'],start_us=found['start_us'],
        complete_us=item['end_ms']*1000,application_name=item['application_name'],
        test_case_name=item.get('test_case_name',''),operation_name=item.get('operation_name',''),
        trace_url=item.get('trace_url',''),milestone_evidence=dict(found['milestone_evidence'],
            start=found['milestone_evidence'].get('start','Trace_launch_in_Excel_interval'),
            complete='external_Excel_interval_end'))
    if record['milestone_evidence'].get('start') in (
            'application_lifecycle_start_not_input_up','Trace_launch_work_in_Excel_interval'):
        record['start_us']=item['start_ms']*1000
        record['milestone_evidence']['start']='external_Excel_interval_start'
    return record,None,dict(window=item,status='matched',startup_id=record['startup_id'],
                           first_frame_observed=record.get('first_frame_us') is not None)


def run_startup_rows(input_rows, workspace, *, download_workers=4,trace_workers=2,config_path=None,analysis_config=None,
                     completed_records=None,on_record=None,cancelled=lambda:False,publication_guard=None,on_progress=None):
    """Compatibility entry: input rows to one native unit, no Python discovery."""
    from contextlib import nullcontext
    from .configuration import load_configuration
    from .native_execution import run_rows
    from perfsage.output_branding import report_path
    config=dict(analysis_config) if analysis_config is not None else load_configuration(config_path)
    run_rows(input_rows,workspace,kind='startup',configuration=config,workers=trace_workers,
        cancelled=cancelled,publication_guard=publication_guard or nullcontext,
        completed_records=completed_records,on_record=on_record,on_progress=on_progress,
        download_workers=download_workers)
    return report_path(workspace)


def _run_startup_rows_oracle(input_rows, workspace, *, download_workers=4,trace_workers=2,config_path=None,analysis_config=None,
                     completed_records=None,on_record=None,cancelled=lambda:False,publication_guard=None,on_progress=None):
    from .window_inputs import validate_window_rows
    from ..trace_validity import InvalidTraceError
    workspace = Path(workspace).resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    from .configuration import load_configuration
    config = dict(analysis_config) if analysis_config is not None else load_configuration(config_path)
    if isinstance(trace_workers,bool) or not isinstance(trace_workers,int) or trace_workers<1:
        raise ValueError('trace_workers must be a positive integer')
    association_config=load_association_config(config_path) if analysis_config is None else dict(config.get('startup_association') or {})
    check_cancelled(cancelled)
    windows = acquire_traces(validate_window_rows(input_rows),
                             workspace / 'trace-downloads', workers=download_workers,
                             max_bytes=int(config['budgets']['max_trace_bytes']))
    by_trace = defaultdict(list)
    for window in windows:
        by_trace[window['local_trace']].append(window)
    records, errors = [], []
    window_results = {}
    preloaded={};sources={}
    parse_progress=AnalysisProgress('startup_trace_progress',len(by_trace),on_progress=on_progress)
    with ThreadPoolExecutor(max_workers=trace_workers) as pool:
        def prepare(pair):return _prepare_source(pair[0],pair[1],workspace,config,association_config,cancelled)
        for path,parsed,launches,guests,error in bounded_completed_results(
                pool,prepare,by_trace.items(),trace_workers,check=lambda:check_cancelled(cancelled)):
            if parsed is not None:preloaded[str(Path(path).resolve())]=parsed
            sources[path]=(parsed[0] if parsed else None,launches,guests,error)
            parse_progress.advance(failed=parsed is None and not isinstance(error,InvalidTraceError))
    discovery_progress=AnalysisProgress('startup_discovery_progress',len(windows),on_progress=on_progress)
    located={}
    with ThreadPoolExecutor(max_workers=trace_workers) as pool:
        def locate(item):
            path=item['local_trace']
            return item['row'],_locate_window(item,path,*sources[path],association_config,cancelled,config.get('frame_platform','all'))
        for row,value in bounded_completed_results(pool,locate,windows,trace_workers,
                check=lambda:check_cancelled(cancelled)):
            located[row]=value
            discovery_progress.advance(failed=value[0] is None)
    # Publication and checkpoint identities retain Excel input order, even
    # when independent sources/windows finish in another order.
    for item in windows:
        record,error,projection=located[item['row']]
        if record is not None:records.append(record)
        if error is not None:errors.append(error)
        window_results[item['row']]=projection
    outcome = run_startup_analysis(_WindowStartupProvider(records), workspace,
        workers=trace_workers,analysis_config=config,completed_records=completed_records,
        on_record=on_record,cancelled=cancelled,publication_guard=publication_guard,
        preloaded_facts=preloaded,on_progress=on_progress,
        skipped_invalid_traces=sum(isinstance(value[-1],InvalidTraceError) for value in sources.values()))
    analysis_path = workspace / 'analysis.json'
    from .result_store import read_result
    result = read_result(analysis_path)
    result['windows'] = [window_results[item['row']] for item in windows]
    if errors:
        result['errors'].extend(errors)
        result['status'] = 'PARTIAL' if records else 'FAIL'
        from perfsage.startup_report import render_startup_report
        from ..trace_validity import annotate_report
        html=annotate_report(render_startup_report(result),result.get('invalid_traces',0))
    payload=json.dumps(result, ensure_ascii=False, indent=2,allow_nan=False)
    check_cancelled(cancelled)
    with (publication_guard or nullcontext)():
        if errors:
            atomic_text(analysis_path,payload)
            from ..output_branding import write_report
            write_report(workspace/'report.html',html,atomic_text)
        atomic_text(workspace/'result.json',payload)
    from ..result_retention import clean_completed_run
    clean_completed_run(workspace,result['status'])
    from ..output_branding import report_path
    return report_path(workspace)
