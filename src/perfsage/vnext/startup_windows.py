"""Locate application startups in externally supplied intervals."""
from collections import defaultdict
from pathlib import Path
import json
import re
from contextlib import nullcontext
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


def _discover_in_window(window, facts, path, association_config=None):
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


def run_startup_rows(input_rows, workspace, *, download_workers=4,trace_workers=2,config_path=None,analysis_config=None,
                     completed_records=None,on_record=None,cancelled=lambda:False,publication_guard=None):
    from .window_inputs import validate_window_rows
    workspace = Path(workspace).resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    from .configuration import load_configuration
    config = dict(analysis_config) if analysis_config is not None else load_configuration(config_path)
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
    for path, trace_windows in by_trace.items():
        check_cancelled(cancelled)
        launches=[]
        if Path(path).suffix.lower() in ('.ftrace', '.systrace', '.trace'):
            try:launches=scan_startups(path,association_config=association_config)
            except (OSError,ValueError):pass  # unified Trace facts remain usable
        facts=None;parse_error=None
        for item in trace_windows:
            check_cancelled(cancelled)
            found = _match_launch(item, launches)
            if found is None:
                if facts is None and parse_error is None:
                    try:
                        facts,_=_parse_cached(path,workspace/'trace_cache',
                            [(row['start_ms']*1000,row['end_ms']*1000)
                             for row in trace_windows],trace_streamer_config=config.get('trace_streamer'))
                    except (OSError,ValueError) as exc:parse_error=str(exc)
                if parse_error is None:
                    from perfsage.startup_guest import locate_guest_startups
                    guest_launches=locate_guest_startups(facts,path,association_config=association_config)
                    found=_match_launch(item,guest_launches)
                    if found is None:found,reason=_discover_in_window(item,facts,path,association_config)
                else:reason='Trace parsing failed: '+parse_error
                if found is None:
                    errors.append(dict(startup_id='Excel row %d' % item['row'],
                        error='STARTUP_APPLICATION_UNRESOLVED: '+reason))
                    window_results[item['row']]=dict(window=item,status='application_unresolved')
                    continue
            record = dict(found, startup_id='Excel row %d' % item['row'],
                          start_us=found['start_us'],
                          complete_us=item['end_ms'] * 1000,
                          application_name=item['application_name'],
                          test_case_name=item.get('test_case_name', ''),
                          operation_name=item.get('operation_name', ''),
                          trace_url=item.get('trace_url', ''),
                          milestone_evidence=dict(found['milestone_evidence'],
                              start=found['milestone_evidence'].get('start','Trace_launch_in_Excel_interval'),
                              complete='external_Excel_interval_end'))
            # Automatic discovery can identify an application without finding
            # its input-UP. Keep its ownership/flow anchors, but use the supplied
            # window start so desktop response evidence remains queryable.
            if record['milestone_evidence'].get('start') in (
                    'application_lifecycle_start_not_input_up',
                    'Trace_launch_work_in_Excel_interval'):
                record['start_us']=item['start_ms']*1000
                record['milestone_evidence']['start']='external_Excel_interval_start'
            records.append(record)
            window_results[item['row']] = dict(window=item, status='matched',
                                               startup_id=record['startup_id'],
                                               first_frame_observed=record.get('first_frame_us') is not None)
    outcome = run_startup_analysis(_WindowStartupProvider(records), workspace,
        workers=trace_workers,analysis_config=config,completed_records=completed_records,
        on_record=on_record,cancelled=cancelled,publication_guard=publication_guard)
    analysis_path = workspace / 'analysis.json'
    result = json.loads(analysis_path.read_text(encoding='utf-8'))
    result['windows'] = [window_results[item['row']] for item in windows]
    if errors:
        result['errors'].extend(errors)
        result['status'] = 'PARTIAL' if records else 'FAIL'
        from perfsage.startup_report import render_startup_report
        html=render_startup_report(result)
    payload=json.dumps(result, ensure_ascii=False, indent=2,allow_nan=False)
    check_cancelled(cancelled)
    with (publication_guard or nullcontext)():
        if errors:
            atomic_text(analysis_path,payload)
            atomic_text(workspace/'report.html',html)
        atomic_text(workspace/'result.json',payload)
    from ..result_retention import clean_completed_run
    clean_completed_run(workspace,result['status'])
    return workspace / 'report.html'
