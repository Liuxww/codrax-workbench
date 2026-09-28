"""Deterministic scheduling corpus with ground truth independent of the parser."""
import json
from pathlib import Path

SCENARIOS=('running','runnable','sleep','d','missing_wakeup','nested','no_drawing','malformed')


def write_trace(path, cycles=10, scenario='running', side='target'):
    if cycles<1 or scenario not in SCENARIOS or side not in ('target','baseline'):
        raise ValueError('invalid synthetic workload')
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    # 100 us frame-like windows. No claim these markers establish Android jank.
    sleeping=40 if side=='target' and scenario=='sleep' else 20
    runnable=25 if side=='target' and scenario=='runnable' else 10
    finish=95 if side=='target' and scenario=='running' else 80
    drawing=not (scenario=='no_drawing' and side=='baseline')
    wait_state='D' if scenario=='d' else 'S'
    missing=scenario=='missing_wakeup' and side=='target'
    malformed=scenario=='malformed' and side=='target'
    queries=[]; expected=[]; count=0
    with path.open('w',encoding='utf-8',newline='\n') as stream:
        def emit(us,event,body,tid=10):
            nonlocal count
            stream.write('worker-%d ( 100) [000] .... %d.%06d: %s: %s\n' %
                         (tid,us//1000000,us%1000000,event,body))
            count+=1
        emit(1000000,'sched_switch','prev_pid=20 prev_state=R ==> next_pid=10',20)
        for i in range(cycles):
            t=1000000+i*100
            if drawing: emit(t+1,'tracing_mark_write','B|100|DrawFrame')
            if drawing and scenario=='nested': emit(t+2,'tracing_mark_write','B|100|work')
            emit(t+10,'sched_switch','prev_pid=10 prev_state='+wait_state+' ==> next_pid=20')
            if malformed:
                stream.write('malformed sched_switch: prev_pid=x next_pid=10\n'); count+=1
            if not missing: emit(t+10+sleeping,'sched_wakeup','pid=10 success=1',20)
            emit(t+10+sleeping+runnable,'sched_switch','prev_pid=20 prev_state=R ==> next_pid=10',20)
            if drawing and scenario=='nested': emit(t+finish-1,'tracing_mark_write','E')
            if drawing: emit(t+finish,'tracing_mark_write','E')
            emit(t+99,'cpu_frequency','state=1200000 cpu_id=0')
            query=dict(thread_id=10,start_time_us=t+1,end_time_us=t+finish)
            queries.append(query)
            states=dict(running=finish-1-sleeping-runnable,runnable=runnable,sleep=0,d=0,io=0)
            states['d' if wait_state=='D' else 'sleep']=sleeping
            unknown=0
            if missing:
                unknown=sleeping+runnable
                states.update(sleep=0,d=0,runnable=0)
            if malformed:
                # Scheduler damage is family-scoped: marker spans remain
                # valid, while only state continuity after the bad row is
                # reconstructed from later wake/switch evidence.
                preserved_running=9
                tail_running=finish-(10+sleeping+runnable)
                states.update(running=preserved_running+tail_running,sleep=0,d=0,runnable=runnable)
                unknown=(finish-1)-preserved_running-tail_running-runnable
            expected.append(dict(states_ns={k:v*1000 for k,v in states.items()},
                unknown_ns=unknown*1000,function_count=(2 if scenario=='nested' else 1) if drawing else 0))
        emit(1000000+cycles*100,'sched_switch','prev_pid=10 prev_state=R ==> next_pid=20')
    return dict(path=str(path.resolve()),line_count=count,queries=queries,expected=expected)


def write_corpus(directory,cycles=10):
    directory=Path(directory); entries=[]
    for scenario in SCENARIOS:
        for side in ('baseline','target'):
            workload=write_trace(directory/(scenario+'-'+side+'.trace'),cycles,scenario,side)
            entries.append(dict(side=side,trace_id=scenario+'-'+side,scenario=scenario,**workload))
    manifest=directory/'manifest.json'
    manifest.write_text(json.dumps(dict(schema='synthetic-traces/1',synthetic=True,traces=entries),
                                   ensure_ascii=False,indent=2),encoding='utf-8')
    return manifest
