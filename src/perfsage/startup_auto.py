"""Locate Android startup milestones in text Trace without a provider.

The scanner only extracts explicit markers. Detailed scheduler, call and
dependency facts are still obtained by the shared vNext Trace engine.
"""
from pathlib import Path
import hashlib
import re

from .startup_pipeline import run_startup_analysis


_STAMP=re.compile(rb'\s(\d+\.\d{3,9}):\s+tracing_mark_write:\s+([BC])\|(\d+)\|(.+)$')
_TID=re.compile(rb'^\s*.+-(\d+)\s+(?:\([^)]*\)\s+)?\[\d+\]')
_ACTION=re.compile(rb'publishMotionEvent\(inputChannel=(.*?),\s*action=(\d+)\)')
_BUFFER=re.compile(rb'^QueuedBuffer - ([^/|#]+)')
_PROCESS=re.compile(rb'^(?:startProcess|Start proc):\s*([^\s|]+)')


def scan_startups(path, side='target', application=None):
    """Return observed milestones; unknown presentation/completion stays unknown."""
    path=Path(path).resolve()
    if not path.is_file():raise FileNotFoundError(path)
    launches=[];requests=[];process_starts=[];lifecycles={};buffers=[]
    with path.open('rb',buffering=1024*1024) as stream:
        for line in stream:
            if not any(token in line for token in
                    (b'publishMotionEvent(',b'startActivityInner',b'startProcess:',
                     b'Start proc:',b'bindApplication',b'activityStart',
                     b'activityResume',b'QueuedBuffer - ')):
                continue
            match=_STAMP.search(line)
            if not match:continue
            timestamp=int(float(match[1])*1_000_000)
            marker=match[4].strip();kind=match[2]
            if kind==b'B':
                motion=_ACTION.match(marker)
                if motion and motion[2]==b'1' and b'launcher' in motion[1].lower():
                    launches.append(timestamp)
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
        render_threads=sorted({emitter for stamp,pkg,emitter in app_buffers
                               if pkg==package and emitter is not None and emitter!=tid})
        if application and application.lower() not in package.lower():continue
        # Bind-to-first-buffer identifies the launch instance, not merely a
        # later Activity resume. A short rolling window prevents cross-app
        # attribution in captures with multiple launches.
        origin=bind or started
        nearby=[stamp for stamp in launches if origin-3_000_000<=stamp<=origin]
        if not nearby:continue
        input_up=nearby[-1]
        response=next((stamp for stamp in requests if input_up<=stamp<=origin),None)
        if response is None:continue
        process_start=next((stamp for stamp,name in process_starts
            if name==package and response<=stamp<=origin),None)
        boundaries=[('输入抬手',input_up),('系统接收启动请求',response)]
        if process_start is not None:boundaries.append(('创建应用进程',process_start))
        if bind is not None:boundaries.append(('绑定应用',bind))
        boundaries.extend([('启动 Activity',started),('恢复 Activity',resume),
                           ('应用首个 Buffer 提交',first_frame)])
        boundaries.sort(key=lambda item:item[1])
        android_flow=[dict(group=('响应' if right_time<=response else '首帧准备'),
            stage=right_name,start_us=left_time,end_us=right_time,
            duration_ms=round((right_time-left_time)/1000,3))
            for (_,left_time),(right_name,right_time) in zip(boundaries,boundaries[1:])
            if right_time>left_time]
        trace_id=hashlib.sha256(str(path).encode('utf-8')).hexdigest()[:12]
        records.append(dict(side=side,trace_id=trace_id,
            startup_id='%s-%s-%d' % (trace_id,tid,len(records)+1),
            trace_path=str(path),thread_id=tid,application_name=package,
            render_thread_ids=render_threads,
            start_us=input_up,response_us=response,first_frame_us=first_frame,
            complete_us=None,
            milestone_evidence=dict(start='launcher_publishMotionEvent_ACTION_UP',
                response='startActivityInner_system_request_proxy',
                first_frame='application_QueuedBuffer_not_present_fence',
                complete='not_observed'),
            android_flow=android_flow,
            android_flow_markers=[dict(time_us=stamp,name=name) for stamp,name in events
                                  if input_up<=stamp<=first_frame]))
    return records


class _AutoProvider:
    def __init__(self,records):self.records=records
    def scan_startups(self):return self.records


def run_startup_traces(targets,output,*,baselines=(),application=None,workers=4):
    records=[]
    for side,paths in (('target',targets),('baseline',baselines)):
        for path in paths:records.extend(scan_startups(path,side,application))
    if not any(row['side']=='target' for row in records):
        raise ValueError('No startup with launcher ACTION_UP, activityStart/resume and app QueuedBuffer was located')
    return run_startup_analysis(_AutoProvider(records),output,workers=workers)
