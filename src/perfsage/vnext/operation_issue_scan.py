"""Compare same-operation symptoms without promoting samples to matched frames."""
from collections import defaultdict

from .operation_resources import _measure_windows


# Named marker CPU load is exclusive. Wait and ready times are inside the marker.
_METRICS = {'负载':'exclusive_running_ns', '供给':'runnable_ns',
            'Sleep 阻塞':'sleep_ns', 'I/O 阻塞':'io_wait_ns'}


def issue_tool(inputs, app, saved, executions, publish, check, *, trends=None):
    groups = defaultdict(list)
    for identity, frame in saved.items():
        if not all(frame.get(k) is not None for k in ('source_id','execution','thread_id','platform','start_ns','end_ns')):
            continue
        execution = str(frame['execution'])
        if executions.get(execution,{}).get('application_mismatch'):
            continue
        groups[execution,frame['platform']].append((identity,frame))

    def scan_operation_issues(functions: list[str]):
        """Compare target jank symptoms with the baseline thread's observed operation including normal frames.
        Pass up to eight exact marker names for load, runnable, sleep and IO inside them. Locks are always
        grouped natively regardless of owner ID. An empty list scans locks and thread states only.
        new means absent in a complete independent baseline scan, never a matched-frame delta."""
        names=list(dict.fromkeys(functions))
        if len(names)>8 or any(not name.strip() for name in names):
            return dict(status='invalid_arguments')
        results=[]
        overview=[]
        for (execution,platform),group in groups.items():
            target={i:f for i,f in group if f['side']=='target' and f.get('metric_kind')=='jank'}
            baseline=defaultdict(list)
            for _,f in group:
                if f['side']=='baseline':
                    baseline[f['source_id'],f['thread_id']].append(f)
            if not target or not baseline:
                continue
            windows=defaultdict(list)
            def add(key,sid,tid,lo,hi):
                frame=dict(observation_id=key,thread_id=tid,start_ns=lo,end_ns=hi)
                queries=[dict(frame,scheduler_only=1,lock_scan=int(platform in ('aosp','guest')))]
                if names:
                    queries.append(dict(frame,observation_id=key+'/points',scan_functions=names,issue_scan=1))
                windows[sid].append(dict(id=key,start_ns=lo,end_ns=hi,evidence_only=1,frames=queries))
            for i,f in target.items():
                add(i,f['source_id'],f['thread_id'],f['start_ns'],f['end_ns'])
            bounds=[]
            for (sid,tid),anchors in baseline.items():
                lo=min(min(f['start_ns'],f.get('marker_start') or f['start_ns']) for f in anchors)
                hi=max(max(f['end_ns'],f.get('marker_end') or f['end_ns']) for f in anchors)
                add('baseline/'+str(tid),sid,tid,lo,hi)
                bounds.append(dict(source_id=sid,thread_id=tid,start_ns=lo,end_ns=hi))
            first=trends is not None and (execution,platform) not in trends.records
            if first:
                trends.attach(execution,platform,group,windows,inputs,executions.get(execution,{}))
            measured,coverage=_measure_windows(inputs,app,windows,check)
            if first:
                overview.append(trends.collect(execution,platform,measured,coverage,detail=len(overview)<2))
            targets=defaultdict(list)
            hits=defaultdict(int)
            complete=set()
            for sid,requests in windows.items():
                for query in requests:
                    key=query['id']
                    frame=target.get(key)
                    samples=measured.get(sid,{}).get(key,{}).get('frames',[])
                    if not samples or (coverage[sid].get('trace_integrity') or {}).get('status')=='loss_observed':
                        continue
                    sample=samples[0]
                    scheduler=sample['scheduler']
                    full=scheduler['covered_ns']==query['end_ns']-query['start_ns']
                    def record(category,point,amount,**extra):
                        if frame:
                            if amount:
                                targets[category,point].append(dict(vsync=frame['vsync'],observation_id=key,
                                    duration=f'{amount/1e6:.3f} ms',**extra))
                        else:
                            hits[category,point]+=amount
                            complete.add((sid,key,category,point))
                    if sample.get('lock_scan_complete') and 'lock_hits' in sample:
                        complete.add((sid,key,'锁阻塞',None))
                    for lock in sample.get('lock_hits',[]):
                        kind,point=lock['group']
                        ns=lock['end_ns']-lock['start_ns']
                        # An incidental slice is not an extra affected frame. Confirm the same
                        # waiter, window and measured delay in the saved frame diagnosis.
                        linked=bool(frame and any(
                            m.get('root_cause_id') in ('art_runtime_lock','lock_contention')
                            and m.get('thread_id')==frame['thread_id']
                            and m.get('recorded_impact')==f'{ns/1e6:.3f} ms'
                            and (m.get('root_cause_id')!='art_runtime_lock' or point in m.get('evidence',''))
                            for m in frame.get('measurements',())))
                        record('锁阻塞',(kind,point),ns,linked=linked,
                               peer=lock.get('thread_name'),tid=lock.get('thread_id'),source=lock['owner_source'])
                    if full:
                        for category,metric in _METRICS.items():
                            if category!='负载' and metric in scheduler:
                                record(category,'',scheduler[metric])
                    if names and len(samples)==2:
                        for point,m in samples[1]['points'].items():
                            for category,metric in _METRICS.items():
                                if m['scan_complete'] and metric in m:
                                    record(category,point,m[metric])
            for (category,point),events in targets.items():
                lock=category=='锁阻塞'
                total=hits[category,point]
                valid=all((sid,'baseline/'+str(tid),category,None if lock else point) in complete
                          for sid,tid in baseline)
                if not lock and (total or not valid):
                    continue
                if lock and (not point[1] or point[1]=='Monitor'):
                    valid=False
                ids=sorted({v['vsync'] for v in events})
                if lock:
                    events=[v for v in events if v['linked']]
                    if not events:
                        continue
                fact=dict(kind='measurement',scope='operation_issue_scan',comparison='independent',
                          execution=execution,platform=platform,category=category,
                          point=point[1] if lock else point or 'thread',metric=point[0] if lock else _METRICS[category],
                          baseline_windows=bounds,baseline_complete=valid,
                          baseline_total=f'{total/1e6:.3f} ms' if valid else None,
                          verdict='present' if total else 'new' if valid else 'unknown',
                          observed_jank=ids,target_jank=sorted({v['vsync'] for v in events}),
                          examples=sorted(events,key=lambda v:-float(v['duration'].split()[0]))[:5])
                fact['target_count']=f"{len(fact['target_jank'])} 帧"
                results.append(publish(('issue',execution,platform,category,point),fact))
        return dict(results=results,**({'resource_overview':overview} if overview else {}))

    return scan_operation_issues
