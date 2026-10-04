"""Create labelled startup test captures by time-warping a real Android Trace.

All events share one monotonic clock transform in each capture: scheduler,
wakeup and B/E dependencies stay ordered, rather than stretching just one B/E
marker. This models timing changes, not six independently recorded launches.
"""
import argparse
import json
from pathlib import Path
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from perfsage.startup_auto import scan_startups,run_startup_traces

STAMP=re.compile(rb'(?P<time>\d+\.\d{3,9})(?=: [a-zA-Z_][a-zA-Z_0-9]*:)')


def warp(time,origin,scale,adjustments):
    value=origin+(time-origin)*scale
    for start,end,factor in adjustments:
        value+=max(0,min(time,end)-start)*scale*(factor-1)
    return value


def build(source,output,application=None):
    source=Path(source).resolve();output=Path(output).resolve()
    launches=scan_startups(source,application=application)
    if not launches:raise ValueError('No real Android startup found in source Trace')
    launch=launches[0];origin=launch['start_us']
    lo=origin-100_000;hi=launch['first_frame_us']+250_000
    # Locate actual paired monitor/layout work, never invent a new call marker.
    events=[];stacks={};spans=[]
    tid_pattern=re.compile(rb'^\s*.+-(\d+)\s+(?:\([^)]*\)\s+)?\[\d+\]')
    with source.open('rb',buffering=1024*1024) as stream:
        for line in stream:
            match=STAMP.search(line)
            if not match:continue
            time=float(match[0])*1_000_000
            if not lo<=time<=hi:continue
            events.append((time,line,match.start(),match.end()))
            thread=tid_pattern.match(line)
            if not thread or int(thread[1])!=launch['thread_id']:continue
            marker=re.search(rb'tracing_mark_write:\s+([BE])(?:\|\d+\|(.+))?',line)
            if not marker:continue
            tid=int(thread[1]);stack=stacks.setdefault(tid,[])
            if marker[1]==b'B':stack.append((time,(marker[2] or b'').strip().decode('utf-8','replace')))
            elif stack:
                start,name=stack.pop()
                if time>start:spans.append((start,time,name))
    locks=[s for s in spans if 'monitor contention' in s[2].lower()]
    layouts=[s for s in spans if '.xml' in s[2].lower()]
    if not locks or not layouts:raise ValueError('Source lacks paired monitor contention or XML layout markers')
    lock=max(locks,key=lambda s:s[1]-s[0]);layout=max(layouts,key=lambda s:s[1]-s[0])
    if min(lock[1],layout[1])>max(lock[0],layout[0]):
        raise ValueError('Selected mechanisms overlap; choose disjoint source spans')
    ipc_candidates=[s for s in spans if s[2].startswith('transact[') and
        all(min(s[1],other[1])<=max(s[0],other[0]) for other in (lock,layout))]
    if not ipc_candidates:raise ValueError('Source lacks a disjoint Binder transaction')
    ipc=max(ipc_candidates,key=lambda s:s[1]-s[0])
    profiles=[('baseline',1,.95,1.,1.,1.,'正常波动'),('baseline',2,1.,1.,1.,1.,'正常波动'),
              ('baseline',3,1.06,1.,1.,1.,'正常波动'),
              ('target',1,.98,2.6,1.,1.,'Dex 加载锁等待增加'),
              ('target',2,1.01,2.2,9.,1.,'共同锁等待与个别布局加载增加'),
              ('target',3,1.03,2.4,1.,12.,'共同锁等待与个别 Binder 等待增加'),
              ('target',4,.90,1.,.95,1.,'较快启动对照'),
              ('target',5,1.,2.3,1.,1.,'共同锁等待增加')]
    samples=[]
    for side,index,scale,lock_factor,layout_factor,ipc_factor,scenario in profiles:
        adjustments=[(*lock[:2],lock_factor),(*layout[:2],layout_factor),(*ipc[:2],ipc_factor)]
        path=output/'traces'/side/('qqmusic-%s-%d-constructed.ftrace'%(side,index))
        path.parent.mkdir(parents=True,exist_ok=True)
        with path.open('wb') as stream:
            stream.write(b'# SYNTHETIC TIMING MUTATION of a real Trace; not an independent recording.\n')
            for time,line,start,end in events:
                stamp=('%.9f'%(warp(time,origin,scale,adjustments)/1_000_000)).encode()
                stream.write(line[:start]+stamp+line[end:])
        samples.append(dict(side=side,iteration=index,path=str(path),time_scale=scale,
            monitor_scale=lock_factor,layout_scale=layout_factor,ipc_scale=ipc_factor,scenario=scenario,
            first_submission_ms=round((warp(launch['first_frame_us'],origin,scale,adjustments)-origin)/1000,3)))
    manifest=dict(synthetic=True,source=str(source),application=launch['application_name'],
        original_interval_us=[lo,hi],original_monitor=dict(start_us=lock[0],end_us=lock[1],name=lock[2]),
        original_layout=dict(start_us=layout[0],end_us=layout[1],name=layout[2]),
        original_ipc=dict(start_us=ipc[0],end_us=ipc[1],name=ipc[2]),
        policy='one monotonic time transform for all threads; original events, identities and order retained',samples=samples)
    (output/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    return manifest


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source')
    parser.add_argument('--output',default='outputs/startup-comparison-sample-20261002')
    parser.add_argument('--app',default='com.tencent.qqmusic')
    parser.add_argument('--run',action='store_true')
    parser.add_argument('--workers',type=int,default=2)
    args=parser.parse_args();manifest=build(args.source,args.output,args.app)
    print(json.dumps(manifest,ensure_ascii=False,indent=2))
    if args.run:
        targets=[s['path'] for s in manifest['samples'] if s['side']=='target']
        baselines=[s['path'] for s in manifest['samples'] if s['side']=='baseline']
        print(json.dumps(run_startup_traces(targets,Path(args.output)/'report',baselines=baselines,
            application=args.app,workers=args.workers,synthetic=True),ensure_ascii=False,indent=2))


if __name__=='__main__':main()
