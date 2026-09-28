"""Generate small, deterministic branch traces using donghu.ftrace's text dialect."""
import argparse
import hashlib
import json
import re
from pathlib import Path


MAIN=17267
WORKER=45001
DEEP=45002
HOG=45003


class Trace:
    def __init__(self,base_us):self.base=base_us;self.lines=[]
    def emit(self,offset_us,event,body,tid=MAIN,name=None,cpu=3,tgid=None):
        name=name or ('app-main' if tid==MAIN else 'worker')
        tgid=MAIN if tgid is None else tgid
        stamp=self.base+offset_us
        self.lines.append('%-24s-%-5d (%5d) [%03d] .... %d.%06d: %s: %s\n' % (
            name,tid,tgid,cpu,stamp//1_000_000,stamp%1_000_000,event,body))
    def switch(self,offset_us,prev_tid,next_tid,state='R',prev_name='thread',next_name='thread',
               prev_prio=50,next_prio=50,cpu=3):
        self.emit(offset_us,'sched_switch',
            'prev_comm=%s prev_pid=%d prev_prio=%d prev_state=%s ==> next_comm=%s next_pid=%d next_prio=%d' % (
                prev_name,prev_tid,prev_prio,state,next_name,next_tid,next_prio),
            tid=prev_tid,name=prev_name,cpu=cpu)
    def begin(self,offset_us,name,tid=MAIN,comm=None,cpu=3):
        self.emit(offset_us,'print','B|%d|%s' % (tid,name),tid=tid,name=comm,cpu=cpu)
    def end(self,offset_us,tid=MAIN,comm=None,cpu=3):
        self.emit(offset_us,'print','E|%d' % tid,tid=tid,name=comm,cpu=cpu)
    def wake(self,offset_us,wakee,waker=WORKER,waker_name='worker',cpu=3):
        self.emit(offset_us,'sched_wakeup','comm=thread pid=%d prio=50 target_cpu=%03d success=1' % (wakee,cpu),
                  tid=waker,name=waker_name,cpu=cpu)


def _frame_prefix(trace,function='Choreographer#doFrame 900001'):
    trace.switch(0,0,MAIN,'R','idle','app-main',-2,80)
    trace.begin(1,function)


def _frame_suffix(trace,end_us):
    trace.end(end_us-1);trace.switch(end_us,MAIN,0,'R','app-main','idle',80,-2)


def running_trace(base,low_frequency):
    t=Trace(base);t.emit(0,'cpu_frequency','state=%d cpu_id=3' % (1_000_000 if low_frequency else 2_000_000))
    t.emit(0,'cpu_frequency_limits','min=300000 max=2000000 cpu_id=3')
    _frame_prefix(t);t.begin(2,'DecodeAndLayout');t.end(120_000);_frame_suffix(t,121_000)
    return t,dict(start=1,end=121_000)


def runnable_trace(base):
    t=Trace(base);_frame_prefix(t);t.begin(2,'ScheduleFrame')
    t.switch(5_000,MAIN,HOG,'R','app-main','cpu-hog',130,40)
    t.switch(120_000,HOG,MAIN,'R','cpu-hog','app-main',40,130)
    t.end(125_000);_frame_suffix(t,126_000)
    return t,dict(start=1,end=126_000)


def wait_trace(base,io=False):
    t=Trace(base);_frame_prefix(t);t.begin(2,'ReadCache' if io else 'AcquireSceneLock')
    t.switch(5_000,MAIN,WORKER,'D','app-main','worker',80,50)
    t.emit(5_100,'sched_blocked_reason','pid=%d iowait=%d caller=%s' % (
        MAIN,1 if io else 0,'io_schedule_timeout' if io else 'mutex_lock_slowpath'),tid=WORKER)
    if io:t.emit(30_000,'mm_filemap_add_to_page_cache','dev 260:132 ino 0x259ff page=0xffffff pfn=1 ofs=0',tid=MAIN)
    t.wake(115_000,MAIN);t.switch(116_000,WORKER,MAIN,'R','worker','app-main',50,80)
    t.end(120_000);_frame_suffix(t,121_000)
    return t,dict(start=1,end=121_000,io_name='cache.db' if io else None)


def sleep_direct_load(base):
    t=Trace(base);_frame_prefix(t);t.begin(2,'waitForData')
    t.switch(5_000,MAIN,WORKER,'S','app-main','MapDataWorker',80,50)
    t.begin(5_001,'BuildMapData',WORKER,'MapDataWorker');t.end(115_000,WORKER,'MapDataWorker')
    t.wake(115_100,MAIN,WORKER,'MapDataWorker');t.switch(116_000,WORKER,MAIN,'R','MapDataWorker','app-main',50,80)
    t.end(120_000);_frame_suffix(t,121_000)
    return t,dict(start=1,end=121_000)


def sleep_indirect(base):
    t=Trace(base);_frame_prefix(t);t.begin(2,'waitForBinderReply')
    t.switch(5_000,MAIN,WORKER,'S','app-main','BinderWorker',80,50)
    t.begin(5_001,'DispatchRequest',WORKER,'BinderWorker')
    t.switch(15_000,WORKER,DEEP,'S','BinderWorker','StorageWorker',50,50)
    t.begin(15_001,'ReadMetadata',DEEP,'StorageWorker');t.end(104_000,DEEP,'StorageWorker')
    t.wake(105_000,WORKER,DEEP,'StorageWorker');t.switch(106_000,DEEP,WORKER,'R','StorageWorker','BinderWorker')
    t.end(114_000,WORKER,'BinderWorker');t.wake(115_000,MAIN,WORKER,'BinderWorker')
    t.switch(116_000,WORKER,MAIN,'R','BinderWorker','app-main',50,80)
    t.end(120_000);_frame_suffix(t,121_000)
    return t,dict(start=1,end=121_000)


def sleep_multi(base):
    t=Trace(base);_frame_prefix(t);t.begin(2,'waitCacheA')
    t.switch(5_000,MAIN,WORKER,'S','app-main','CacheWorker',80,50);t.begin(5_001,'FillCache',WORKER,'CacheWorker')
    t.end(64_000,WORKER,'CacheWorker');t.wake(65_000,MAIN,WORKER,'CacheWorker');t.switch(66_000,WORKER,MAIN,'R','CacheWorker','app-main')
    t.end(70_000);t.begin(71_000,'waitDeepOnce');t.switch(72_000,MAIN,DEEP,'S','app-main','DeepWorker')
    t.begin(72_001,'OneOffDeepWork',DEEP,'DeepWorker');t.end(161_000,DEEP,'DeepWorker');t.wake(162_000,MAIN,DEEP,'DeepWorker')
    t.switch(163_000,DEEP,MAIN,'R','DeepWorker','app-main');t.end(166_000);t.begin(167_000,'waitCacheB')
    t.switch(168_000,MAIN,WORKER,'S','app-main','CacheWorker');t.begin(168_001,'FillCache',WORKER,'CacheWorker')
    t.end(227_000,WORKER,'CacheWorker');t.wake(228_000,MAIN,WORKER,'CacheWorker');t.switch(229_000,WORKER,MAIN,'R','CacheWorker','app-main')
    t.end(232_000);_frame_suffix(t,233_000)
    return t,dict(start=1,end=233_000)


def sleep_blocker_state(base,state):
    t=Trace(base);_frame_prefix(t);t.begin(2,'waitForDependency')
    # Establish the blocker state before the main thread starts waiting. The
    # missing upstream wake edge intentionally terminates dependency traversal.
    if state in ('d','io'):
        t.switch(100,0,WORKER,'R','idle','DependencyWorker',-2,50,cpu=2)
        t.switch(1_000,WORKER,0,'D','DependencyWorker','idle',50,-2,cpu=2)
        t.emit(1_100,'sched_blocked_reason','pid=%d iowait=%d caller=%s' % (
            WORKER,1 if state=='io' else 0,'io_schedule_timeout' if state=='io' else 'rwsem_down_read_slowpath'),tid=DEEP)
    if state=='runnable':
        t.switch(100,0,WORKER,'R','idle','DependencyWorker',-2,130,cpu=2)
        t.switch(200,WORKER,0,'S','DependencyWorker','idle',130,-2,cpu=2)
    if state=='running_supply':
        t.emit(4_000,'cpu_frequency','state=1000000 cpu_id=3');t.emit(4_000,'cpu_frequency_limits','min=300000 max=2000000 cpu_id=3')
    t.switch(5_000,MAIN,0,'S','app-main','idle',80,-2)
    if state=='io':t.emit(30_000,'mm_filemap_add_to_page_cache','dev 260:132 ino 0x777 page=0xffffff pfn=2 ofs=0',tid=WORKER)
    if state=='runnable':
        t.switch(6_000,0,HOG,'R','idle','cpu-hog',-2,40)
        # Wake makes DependencyWorker runnable at low priority, but it does not
        # run until the end of the blocking contribution interval.
        t.wake(6_100,WORKER,DEEP,'event-source')
        t.switch(115_000,HOG,WORKER,'R','cpu-hog','DependencyWorker',40,130)
    elif state=='running_supply':
        t.switch(6_000,0,WORKER,'R','idle','DependencyWorker',-2,50)
        t.begin(6_001,'PrepareDependency',WORKER,'DependencyWorker')
    else:
        if state in ('d','io'):t.wake(114_000,WORKER,DEEP,'dependency-source')
        t.switch(115_000,0,WORKER,'R','idle','DependencyWorker',-2,50)
    if state=='running_supply':t.end(115_000,WORKER,'DependencyWorker')
    t.wake(116_000,MAIN,WORKER,'DependencyWorker');t.switch(117_000,WORKER,MAIN,'R','DependencyWorker','app-main',50,80)
    t.end(120_000);_frame_suffix(t,121_000)
    return t,dict(start=1,end=121_000,io_name='dependency.db' if state=='io' else None)


def sleep_short_or_missing(base,missing=False):
    t=Trace(base);_frame_prefix(t);t.begin(2,'shortWait' if not missing else 'waitWithoutWake')
    end=5_050 if not missing else 120_000
    t.switch(5_000,MAIN,WORKER,'S','app-main','worker')
    if not missing:t.wake(end,MAIN);t.switch(end+10,WORKER,MAIN,'R','worker','app-main')
    else:t.switch(end,WORKER,MAIN,'R','worker','app-main')
    t.end(end+100);_frame_suffix(t,end+200)
    return t,dict(start=1,end=end+200)


SCENARIOS={
    'running_supply':(lambda b:running_trace(b,True),'cpu_supply',None),
    'running_high_load':(lambda b:running_trace(b,False),'function_load',None),
    'runnable_priority':(runnable_trace,'priority_insufficiency',None),
    'd_lock':(lambda b:wait_trace(b,False),'lock_contention',None),
    'io_file':(lambda b:wait_trace(b,True),'io_blocking',None),
    'sleep_direct_high_load':(sleep_direct_load,'sleep_dependency','function_load'),
    'sleep_indirect_exclusive':(sleep_indirect,'sleep_dependency','function_load'),
    'sleep_multi_aggregate':(sleep_multi,'sleep_dependency','function_load'),
    'sleep_supply':(lambda b:sleep_blocker_state(b,'running_supply'),'sleep_dependency','cpu_supply'),
    'sleep_priority':(lambda b:sleep_blocker_state(b,'runnable'),'sleep_dependency','priority_insufficiency'),
    'sleep_lock':(lambda b:sleep_blocker_state(b,'d'),'sleep_dependency','lock_contention'),
    'sleep_io':(lambda b:sleep_blocker_state(b,'io'),'sleep_dependency','io_blocking'),
    'sleep_short_ignored':(lambda b:sleep_short_or_missing(b,False),'function_load',None),
    'sleep_missing_wakeup':(lambda b:sleep_short_or_missing(b,True),'unknown',None),
}


def generate(seed,output):
    seed=Path(seed);payload=seed.read_bytes();text=payload[:65536].decode('utf-8','replace')
    match=re.search(r'\s(\d+)\.(\d{6}):',text)
    if not match:raise ValueError('cannot find a donghu-style timestamp in seed')
    base=int(match.group(1))*1_000_000+int(match.group(2))
    output=Path(output);output.mkdir(parents=True,exist_ok=True);records=[]
    for index,(name,(builder,mechanism,nested)) in enumerate(SCENARIOS.items()):
        trace,query=builder(base+index*1_000_000)
        path=output/(name+'.ftrace')
        header='# PerfSage branch fixture derived from donghu.ftrace dialect; seed_sha256=%s\n' % hashlib.sha256(payload).hexdigest()
        path.write_text(header+''.join(trace.lines),encoding='utf-8')
        records.append(dict(name=name,path=path.name,thread_id=MAIN,
            start_time_us=base+index*1_000_000+query['start'],
            end_time_us=base+index*1_000_000+query['end'],
            io_name=query.get('io_name'),expected_mechanism=mechanism,
            expected_nested_mechanism=nested))
    manifest=dict(schema='perfsage-root-cause-corpus/1',source_trace='donghu.ftrace',
        source_sha256=hashlib.sha256(payload).hexdigest(),timestamp_origin_us=base,
        analysis_policy=dict(supply_threshold_ms=110,low_priority_threshold=100,
            low_priority_min_duration_ms=0,low_priority_min_runnable_ratio=0,
            function_load_min_duration_ms=0,function_load_min_running_ratio=0,
            sleep_wakeup_min_duration_us=100),records=records)
    (output/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    return output/'manifest.json'


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--seed',default=r'F:\codrax\codrax\eval\fixtures\real_traces\donghu.ftrace')
    parser.add_argument('--output',default=r'tests\fixtures\donghu_root_cause_branches')
    args=parser.parse_args();print(generate(args.seed,args.output))


if __name__=='__main__':main()
