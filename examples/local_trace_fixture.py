"""Synthetic raw events only; all displayed slices are extracted, not authored results."""
import json
from pathlib import Path
from perfsage.local_trace import extract_chrome_trace


def blocking_frame_raw(delay):
    """A synchronous resource wait with explicit flow and scheduling events."""
    events = []
    for tid, name in ((101, "main"), (103, "ResourceWorker")):
        events.append(dict(ph="M", pid=1, tid=tid, name="thread_name", args={"name": name}))
    def add(tid, name, start, duration, state=False):
        events.append(dict(ph="X", pid=1, tid=tid, name=name, ts=1000000+start*1000,
                           dur=duration*1000, cat="perfsage.thread_state" if state else "function"))
    add(101, "Choreographer#doFrame", 1, delay+8)
    add(101, "awaitResource", 3, delay+2)
    add(103, "prepareResource", 3, delay+2)
    add(103, "decodeResource", delay+3, 2)
    for tid, states in ((101, [("Running",1,2),("S",3,delay+2),("Running",delay+5,4)]),
                        (103, [("R",3,delay),("Running",delay+3,2)])):
        for name, start, duration in states:
            add(tid,name,start,duration,True)
    for phase, tid, start, ident, name in (("s",101,3,1,"同步资源请求"),("f",103,3,1,"同步资源请求"),
                                          ("s",103,delay+5,2,"资源完成通知"),("f",101,delay+5,2,"资源完成通知")):
        events.append(dict(ph=phase,pid=1,tid=tid,ts=1000000+start*1000,id=ident,cat="resource_flow",name=name))
    events.append(dict(ph="i",s="t",pid=1,tid=103,ts=1000000+(delay+5)*1000,cat="perfsage.sched_wakeup",
                       name="sched_wakeup",args={"waker_tid":103,"target_tid":101}))
    return {"traceEvents":events}


def configure_blocking_frame(context, scenario='resource'):
    """Keep one fixture frame's diagnosis and raw event evidence consistent."""
    from perfsage.local_trace import extract_chrome_events
    raw = {side:blocking_frame_raw(delay) for side,delay in (("target",19),("baseline",4))}
    names = {
        'resource': ('ResourceWorker', 'awaitResource', 'prepareResource', 'decodeResource'),
        'binder': ('binder:SettingsService', 'BinderProxy.transact', 'handleTransaction', 'querySettings'),
        'shader': ('RenderThread', 'syncAndDrawFrame', 'DrawFrame', 'compileGraphicsPipeline'),
    }
    worker, wait_function, work_function, leaf = names[scenario]
    if scenario != 'resource':
        for document in raw.values():
            for event in document['traceEvents']:
                if event['ph']=='M' and event['tid']==103:
                    event['args']['name']=worker
                event['name']={'awaitResource':wait_function,'prepareResource':work_function,'decodeResource':leaf,
                    '同步资源请求':'同步Binder请求' if scenario=='binder' else '提交绘制任务',
                    '资源完成通知':'Binder返回' if scenario=='binder' else '绘制任务完成'}.get(event['name'],event['name'])
                if event.get('cat')=='perfsage.thread_state' and event['tid']==103 and event['name']=='R':
                    event['name']='Running'
                if scenario=='shader' and event['name']==leaf:
                    event['ts']=1003000
                    event['dur']=19000 if document is raw['target'] else 4000
    windows = {side:extract_chrome_events(data,thread_ids=[101,103],start_us=1001000,end_us=1030000,
                  source_kind="synthetic_raw_events",focus_us=(1003000,1024000 if side=='target' else 1009000)) for side,data in raw.items()}
    def states(side):
        result={k:0.0 for k in ('running_ms','runnable_ms','sleep_ms','d_ms','io_ms')}
        aliases={'Running':'running_ms','R':'runnable_ms','S':'sleep_ms','D':'d_ms'}
        for track in windows[side]['tracks']:
            if track['thread_name']=='main' and track['kind']=='state':
                for event in track['events']:
                    result[aliases[event['name']]]+=event['duration_ms']
        return result
    context['frame_metrics']={'function_cost_ms':27.0,**states('target')}
    context['comparison'].update(matched_status='基线未丢帧',baseline_cost_ms=12.0,target_cost_ms=27.0,delta_cost_ms=15.0,baseline_metrics=states('baseline'))
    cause=context['root_causes'][0]
    cause['context']['availability']['blocking_threads']='available'
    cause.update(cause='awaitResource函数被阻塞，ResourceWorker线程阻塞',evidence='合成Trace：主线程同步等待21ms，基线6ms；ResourceWorker同期Runnable19ms，完成资源准备后唤醒主线程；同步请求和完成flow事件均存在。',impact_ms=15.0)
    cause['context'].update(main_thread_blocked_function='awaitResource',frame_func_info=[{'function_name':'awaitResource','running_time':0.0,'total_time':21.0}],
        blocking_threads=[{'thread_name':'ResourceWorker','cost':21.0,'running_time':2.0,'runnable_time':19.0,'sleep_time':0.0,'d_time':0.0,'io_time':0.0}])
    if scenario != 'resource':
        cause.update(cause=worker+('线程同步Binder阻塞' if scenario=='binder' else '线程Shader编译'),
            evidence='合成Trace：主线程在%s等待21ms，基线6ms；%s同期Running21ms，存在任务请求／完成关联及唤醒事件。%s' % (
                wait_function,worker,'compileGraphicsPipeline目标19ms、基线4ms。' if scenario=='shader' else '服务端handleTransaction覆盖同步等待区间。'))
        cause['context'].update(main_thread_blocked_function=wait_function,
            frame_func_info=[{'function_name':leaf,'running_time':19.0 if scenario=='shader' else 2.0,'total_time':19.0 if scenario=='shader' else 2.0}],
            blocking_threads=[{'thread_name':worker,'cost':21.0,'running_time':21.0,'runnable_time':0.0,'sleep_time':0.0,'d_time':0.0,'io_time':0.0}])
    context['comparison']['baseline_context'] = {
        'availability': {'frame_func_info': 'available', 'blocking_threads': 'available'},
        'frame_func_info': [{'function_name': 'awaitResource' if scenario == 'resource' else leaf,
            'running_time': 0.0 if scenario == 'resource' else 4.0 if scenario == 'shader' else 2.0,
            'total_time': 6.0 if scenario == 'resource' else 4.0 if scenario == 'shader' else 2.0}],
        'blocking_threads': [{'thread_name': 'ResourceWorker' if scenario == 'resource' else worker,
            'cost': 6.0, 'running_time': 2.0 if scenario == 'resource' else 6.0,
            'runnable_time': 4.0 if scenario == 'resource' else 0.0,
            'sleep_time': 0.0, 'd_time': 0.0, 'io_time': 0.0}]}
    return raw


def demo_trace_windows(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    windows = {}
    for version, delay in (("target", 19), ("baseline", 4)):
        events = []
        for tid, name in ((101, "main"), (102, "RenderThread"), (103, "ResourceWorker"), (104, "BackgroundIndexer")):
            events.append(dict(ph="M", pid=1, tid=tid, name="thread_name", args={"name": name}))
        def add(tid, name, start, duration, state=False):
            events.append(dict(ph="X", pid=1, tid=tid, name=name, ts=1000000+start*1000,
                               dur=duration*1000, cat="perfsage.thread_state" if state else "function"))
        add(101, "Choreographer#doFrame", 1, delay+8)
        add(101, "ViewRootImpl#performTraversals", 2, delay+5)
        add(101, "awaitResource", 3, delay+2)
        add(103, "prepareResource", 3, delay+2)
        add(103, "decodeResource", 3+delay, 2)
        add(102, "DrawFrame", delay+5, 4)
        add(102, "syncAndDrawFrame", delay+6, 2)
        for tid, segments in ((101, [("Running", 1, 2), ("S", 3, delay+2), ("Running", delay+5, 4)]),
                              (103, [("R", 3, delay), ("Running", delay+3, 2)]),
                              (102, [("Running", delay+5, 4)]),
                              (104, [("Running", 2, delay)])):
            for state, start, duration in segments:
                add(tid, state, start, duration, True)
        add(104, "indexDocuments", 2, delay)
        path = directory / (version+".json")
        path.write_text(json.dumps({"traceEvents": events}), encoding="utf-8")
        windows[version] = extract_chrome_trace(path, thread_ids=[101,102,103,104], start_us=1000000,
            end_us=1032000, focus_us=(1003000, 1000000+(delay+5)*1000), source_kind="synthetic_raw_events")
    return {"resource-wait-demo": {"title": "资源准备等待：目标与基线局部 Trace",
        "description": "独立演示：由合成原始事件提取，不是报告中某帧的实测证据。两侧按演示窗口起点展示，不代表自动完成真实帧对齐。",
        "problem": "目标主线程 awaitResource 等待区间长于基线；ResourceWorker 在等待区间内长时间处于 Runnable。",
        "why": "高亮区间显示等待与 Runnable 的时间重叠；BackgroundIndexer 同期运行，但仅凭重叠不能确认其抢占了同一 CPU，也不能证明唤醒关系。",
        "action": "检查 ResourceWorker 所在 CPU 的调度竞争与优先级；检查 awaitResource 是否可改为资源就绪后通知，避免主线程同步等待。确认竞争后，再评估将后台索引移出交互窗口。",
        **windows}}
