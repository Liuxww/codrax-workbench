"""Locate Android startup milestones in text Trace without a provider.

The scanner only extracts explicit markers. Detailed scheduler, call and
dependency facts are still obtained by the shared vNext Trace engine.
"""
from pathlib import Path
import hashlib
import re

from .startup_pipeline import run_startup_analysis
from .startup_association import associate_desktop_clicks,load_association_config


_STAMP=re.compile(rb'\s(\d+\.\d{3,9}):\s+tracing_mark_write:\s+([BC])\|(\d+)\|(.+)$')
_TID=re.compile(rb'^\s*.+-(\d+)\s+(?:\([^)]*\)\s+)?\[\d+\]')
_ACTION=re.compile(rb'publishMotionEvent\(inputChannel=(.*?),\s*action=(\d+)\)')
_BUFFER=re.compile(rb'^QueuedBuffer - ([^/|#]+)')
_PROCESS=re.compile(rb'^(?:startProcess|Start proc):\s*([^\s|]+)')
_MARKER_TOKENS=(b'publishMotionEvent(',b'startActivityInner',b'startProcess:',
                b'Start proc:',b'bindApplication',b'activityStart',
                b'activityResume',b'QueuedBuffer - ',b'DispatchTouchEvent',b'startSceneFromIcon')


def scan_startups(path, side='target', application=None,association_config=None):
    """Return observed milestones; unknown presentation/completion stays unknown."""
    path=Path(path).resolve()
    if not path.is_file():raise FileNotFoundError(path)
    association_config=association_config or load_association_config()
    launches=[];requests=[];process_starts=[];lifecycles={};buffers=[]
    harmony_ups=[];desktop_pids=set()
    from .line_filter_kernel import matching_lines
    with path.open('rb',buffering=1024*1024) as stream:
        for line in matching_lines(stream,_MARKER_TOKENS):
            match=_STAMP.search(line)
            if not match:continue
            timestamp=int(float(match[1])*1_000_000)
            marker=match[4].strip();kind=match[2]
            if kind==b'B':
                motion=_ACTION.match(marker)
                if motion and motion[2]==b'1' and b'launcher' in motion[1].lower():
                    thread=_TID.match(line)
                    desktop=re.search(rb'([A-Za-z0-9_.]+)/',motion[1])
                    launches.append(dict(time_us=timestamp,process_id=int(match[3]),
                        thread_id=int(thread[1]) if thread else None,source='android_launcher_UP',
                        desktop_package=desktop[1].decode('utf-8','replace') if desktop else None))
                if b'startSceneFromIcon' in marker:desktop_pids.add(int(match[3]))
                if b'DispatchTouchEvent' in marker and re.search(rb'\btype\s*[=:]\s*1\b',marker):
                    thread=_TID.match(line)
                    harmony_ups.append(dict(time_us=timestamp,process_id=int(match[3]),
                        thread_id=int(thread[1]) if thread else None,source='harmony_desktop_UP',
                        desktop_header=bool(re.search(rb'SceneBoard|launcher',line[:match.start()],re.I))))
                if marker==b'startActivityInner':requests.append(timestamp)
                process=_PROCESS.match(marker)
                if process:process_starts.append((timestamp,process[1].decode('utf-8','replace')))
                if marker in {b'bindApplication',b'activityStart',b'activityResume'}:
                    thread=_TID.match(line)
                    if thread:
                        tid=int(thread[1]);lifecycles.setdefault(tid,[]).append(
                            (timestamp,marker.decode('ascii')))
            elif kind==b'C':
                buffer=_BUFFER.match(marker)
                if buffer:
                    thread=_TID.match(line)
                    buffers.append((timestamp,int(match[3]),buffer[1].decode('utf-8','replace'),
                                    int(thread[1]) if thread else None))
    records=[]
    for tid,events in sorted(lifecycles.items(),key=lambda pair:pair[1][0][0]):
        bind=next((stamp for stamp,name in events if name=='bindApplication'),None)
        started=next((stamp for stamp,name in events if name=='activityStart' and
                      (bind is None or stamp>=bind)),None)
        resume=next((stamp for stamp,name in events if name=='activityResume' and
                     (started is None or stamp>=started)),None)
        if started is None or resume is None:continue
        app_buffers=[(stamp,pkg,emitter) for stamp,pid,pkg,emitter in buffers
                     if pid==tid and stamp>=resume]
        if not app_buffers:continue
        first_frame,package,_=app_buffers[0]
        from .startup_identity import is_container_infrastructure
        if is_container_infrastructure(package,association_config.get('guest_desktop_names',())):
            continue
        render_threads=sorted({emitter for stamp,pkg,emitter in app_buffers
                               if pkg==package and emitter is not None and emitter!=tid})
        # Bind-to-first-buffer identifies the launch instance, not merely a
        # later Activity resume. A short rolling window prevents cross-app
        # attribution in captures with multiple launches.
        origin=bind or started
        input_up=origin
        delay=association_config['max_click_to_launch_ms']*1000
        request=next((stamp for stamp in reversed(requests) if started-delay<=stamp<=started),None)
        # Keep the request as an internal flow anchor, never as desktop
        # presentation. Missing request evidence must not drop the launch.
        response=request if request is not None else origin
        process_start=next((stamp for stamp,name in process_starts
            if name==package and response<=stamp<=origin),None)
        trace_id=hashlib.sha256(str(path).encode('utf-8')).hexdigest()[:12]
        records.append(dict(side=side,trace_id=trace_id,
            startup_id='%s-%s-%d' % (trace_id,tid,len(records)+1),
            trace_path=str(path),thread_id=tid,application_name=package,
            render_thread_ids=render_threads,
            platform='aosp',activation_us=started,
            start_us=input_up,response_us=None,response_anchor_us=response,
            first_frame_us=first_frame,
            complete_us=None,
            milestone_evidence=dict(start='application_lifecycle_start_not_input_up',
                response='desktop_presentation_not_observed',
                first_frame='application_QueuedBuffer_not_present_fence',
                complete='not_observed'),
            startup_request_us=request,process_start_us=process_start,
            android_flow_markers=[dict(time_us=stamp,name=name) for stamp,name in events
                                  if input_up<=stamp<=first_frame]))
    clicks=[c for c in harmony_ups if c['process_id'] in desktop_pids or c['desktop_header']]+launches
    if not clicks:return []
    records=associate_desktop_clicks(records,clicks,association_config)
    for row in records:
        desktop_package=row.get('desktop_application_name')
        owners={pid for stamp,pid,pkg,_ in buffers if desktop_package and pkg==desktop_package
                and row['start_us']<=stamp<=row['first_frame_us']}
        if len(owners)==1:
            row['desktop_application_process_id']=next(iter(owners))
            row['desktop_process_evidence']=dict(method='launcher_channel_to_owned_QueuedBuffer',
                package=desktop_package,process_id=row['desktop_application_process_id'])
        row['response_anchor_us']=max(row['start_us'],row['response_anchor_us'])
        markers=[(row['start_us'],'输入抬手' if row['desktop_association']['status']=='matched' else '应用启动工作开始')]
        markers += [(m['time_us'],m['name']) for m in row['android_flow_markers'] if m['time_us']>=row['start_us']]
        markers += [(row[key],label) for key,label in
                    [('startup_request_us','系统接收启动请求'),('process_start_us','创建应用进程')]
                    if row.get(key) is not None and row['start_us']<=row[key]<=row['first_frame_us']]
        markers.append((row['first_frame_us'],'应用首个 Buffer 提交'))
        markers.sort()
        row['android_flow']=[dict(group='启动过程',stage=label,start_us=a,end_us=b,duration_ms=(b-a)/1000)
            for (a,_),(b,label) in zip(markers,markers[1:]) if b>a]
    # Filter only AFTER association; hiding another app must not turn an
    # ambiguous physical click into a seemingly unique launch.
    return [r for r in records if not application or application.lower() in r['application_name'].lower()]


class _AutoProvider:
    def __init__(self,records):self.records=records
    def scan_startups(self):return self.records


def run_startup_traces(targets,output,*,baselines=(),application=None,workers=4,synthetic=False,trace_cache=None,association_config=None,
                       analysis_config=None,completed_records=None,on_record=None,cancelled=lambda:False,
                       publication_guard=None,stop_at_first_frame=False):
    """Compatibility input adapter to the complete native startup unit."""
    from contextlib import nullcontext
    from .vnext.configuration import load_configuration
    from .vnext.native_execution import run_startup_inputs
    if isinstance(workers,bool) or not isinstance(workers,int) or workers<1:
        raise ValueError('workers must be a positive integer')
    config=dict(analysis_config) if analysis_config is not None else load_configuration()
    if association_config is not None:config['startup_association']=dict(association_config)
    config['_native_startup_execution']=dict(application=application,synthetic=bool(synthetic),
        trace_cache=str(trace_cache) if trace_cache is not None else None,
        stop_at_first_frame=bool(stop_at_first_frame))
    result=run_startup_inputs(list(targets),output,baselines=list(baselines),configuration=config,
        workers=workers,cancelled=cancelled,publication_guard=publication_guard or nullcontext,
        completed_records=completed_records,on_record=on_record)
    from .output_branding import report_path
    from .native_unit import NativeUnitRejected
    summary=result.get('execution_summary')
    if not isinstance(summary,dict) or any(key not in summary for key in ('startup_count','finding_count','cache_hits')):
        raise NativeUnitRejected('native startup omitted its execution summary')
    return dict(summary,status=result['status'],report_path=str(report_path(output).resolve()),
                result_path=str((Path(output)/'analysis.json').resolve()),errors=result.get('errors',[]))


def _run_startup_traces_oracle(targets,output,*,baselines=(),application=None,workers=4,synthetic=False,trace_cache=None,association_config=None,
                       analysis_config=None,completed_records=None,on_record=None,cancelled=lambda:False,
                       publication_guard=None,stop_at_first_frame=False):
    from .startup_checkpoint import check_cancelled
    check_cancelled(cancelled)
    if isinstance(workers,bool) or not isinstance(workers,int) or workers<1:
        raise ValueError('workers must be a positive integer')
    targets=list(targets);baselines=list(baselines)
    from concurrent.futures import ThreadPoolExecutor
    from .query_runtime import bounded_results
    from .startup_pipeline import _parse_cached
    association_config=association_config or load_association_config()
    records=[];preloaded={}
    cache=Path(trace_cache) if trace_cache else Path(output)/'trace_cache'
    def parse_cached(key,windows_us=None):
        identity=(((analysis_config or {}).get('source_contexts') or {}).get(key) or {}).get('file_identity')
        options=(dict(trace_streamer_config=analysis_config['trace_streamer'])
                 if (analysis_config or {}).get('trace_streamer') is not None else {})
        if windows_us is not None:options['retain_resource_context']=True
        if identity:return _parse_cached(key,cache,windows_us,immutable_identity=identity,**options)
        return _parse_cached(key,cache,windows_us,**options)
    sys_paths=list(dict.fromkeys(str(Path(path).resolve()) for path in list(targets)+list(baselines)
                                if Path(path).suffix.lower()=='.sys'))
    if workers==1 or len(sys_paths)<2:
        for key in sys_paths:
            check_cancelled(cancelled)
            preloaded[key]=parse_cached(key)
    else:
        # Share in-process facts, not pickled multi-gigabyte worker results.
        with ThreadPoolExecutor(max_workers=min(workers,len(sys_paths))) as pool:
            def parse_source(key):return key,parse_cached(key)
            for key,value in bounded_results(pool,parse_source,sys_paths,workers):
                check_cancelled(cancelled)
                preloaded[key]=value
    for side,paths in (('target',targets),('baseline',baselines)):
        for path in paths:
            check_cancelled(cancelled)
            if Path(path).suffix.lower()=='.sys':
                from .startup_harmony import locate_startups
                key=str(Path(path).resolve())
                facts=preloaded[key][0]
                records.extend(locate_startups(facts,key,side,application))
                from .startup_guest import locate_guest_startups
                records.extend(locate_guest_startups(facts,key,side,application,association_config))
            else:
                located=scan_startups(path,side,application,association_config)
                if not located:
                    # No QueuedBuffer is not proof of no startup. Reuse the
                    # shared fact locator and retain parsed facts for analysis.
                    from .startup_guest import locate_guest_startups
                    key=str(Path(path).resolve())
                    if key not in preloaded:preloaded[key]=parse_cached(key)
                    located=locate_guest_startups(preloaded[key][0],key,side,application,association_config)
                records.extend(located)
    from .startup_platform import select_startup_platform
    records=select_startup_platform(records,(analysis_config or {}).get('frame_platform','all'))
    if not any(row['side']=='target' for row in records):
        raise ValueError('No application startup lifecycle and owning main thread were located; ordinary frame traffic is not a startup')
    if stop_at_first_frame:
        from .startup_presentation import resolve_startup_presentation
        for index,row in enumerate(records):
            check_cancelled(cancelled)
            key=str(Path(row['trace_path']).resolve())
            if key not in preloaded:
                # Match the resolver's existing upper bound for every startup
                # in this source, including cross-thread presentation links.
                windows=[(r['start_us'],r.get('complete_us') or r['first_frame_us']+2_000_000)
                         for r in records if str(Path(r['trace_path']).resolve())==key]
                preloaded[key]=parse_cached(key,windows)
            row=resolve_startup_presentation(row,preloaded[key][0])
            first=row.get('first_frame_us')
            if first is None or first<=row['start_us']:
                raise ValueError('Startup first frame is not observed; automatic analysis endpoint is unknown')
            row['complete_us']=first
            row['milestone_evidence']=dict(row.get('milestone_evidence') or {},complete='observed_first_frame')
            records[index]=row
    outcome=run_startup_analysis(_AutoProvider(records),output,workers=workers,preloaded_facts=preloaded,synthetic=synthetic,
                                trace_cache=trace_cache,analysis_config=analysis_config,completed_records=completed_records,
                                on_record=on_record,cancelled=cancelled,publication_guard=publication_guard)
    from .result_retention import clean_completed_run
    clean_completed_run(output,outcome['status'])
    return outcome
