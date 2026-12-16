"""Independent operation observations for jank without an admitted frame pair."""

import json
from collections import defaultdict

from .. import native_unit
from .summary_sources import map_summary_queries, uncached_summary_executor
from .operation_execution_flow import _same_capture, _pair_has_trace_loss
from .platform_scope import source_platform

_SIDES=('target','baseline')
_STATES={'io_blocking':('io_wait_ns','主线程 I/O 等待'),
         'cpu_scheduling_delay':('runnable_ns','主线程 Runnable 等待'),
         'sleep_dependency':('sleep_ns','主线程 Sleep')}


def needs_comparison(frame):
    match=frame.get('comparison') or {}
    return (frame.get('side')=='target' and frame.get('metric_kind')=='jank' and frame.get('count',1)>0
            and (not match.get('matched') or match.get('reference_only') or '兜底' in (match.get('reason') or ''))
            and any(_issues(frame)))


def _issues(frame):
    for c in frame.get('conclusions',()):
        category=c.get('root_cause_id')
        group=c.get('root_group_ref')
        if category=='cpu_supply':
            yield 'cpu_supply','supply',None
        elif group and c.get('thread_id')==frame['thread_id']:
            if category=='function_load' and (point:=c.get('function') or c.get('probe_function')):
                yield group,'point',point
            elif c.get('lock_group'):
                yield group,'lock',c['lock_group']
            elif category in _STATES:
                yield group,category,c.get('saved_sleep_dependency')


def _samples(inputs,app,query,check):
    sid=query['source_id']
    check()
    try:
        with inputs.borrow([sid],check) as sources:
            source=sources[sid]
            if query['platform']=='guest':
                source=dict(source,platform='guest')
            receipt=uncached_summary_executor(inputs)(dict(schema='native-summary-frame-scan-request/1',
                configuration=inputs.configuration,source=source,thread_id=0,catalogue_application=app,
                start_ns=query['start_ns'],end_ns=query['end_ns'],operation_issue_series=query['series']),
                cancelled=lambda: (check() or False))
    except native_unit.NativeUnitCancelled:
        raise
    except (OSError,RuntimeError,ValueError) as error:
        check()
        return dict(reason='series_query_failed',error=str(error)[:240])
    if receipt.get('schema')!='native-operation-issue-series/1':
        return dict(reason='series_unavailable')
    if (receipt.get('trace_integrity') or {}).get('status')=='loss_observed':
        return dict(reason='trace_loss')
    return receipt


def _observations(receipt,category,point,metric):
    for frame in receipt.get('samples',()):
        calls=None
        if category=='point':
            sample=frame.get('points',{}).get(point,{})
            if not sample.get('scan_complete'):
                continue
            amount=sample.get(metric)
            calls=sample.get('observed_calls')
        elif category=='lock':
            if not frame.get('lock_complete'):
                continue
            amount=next((s['wait_ns'] for s in frame['locks'] if s['group']==point),0)
        else:
            amount=frame.get(_STATES[category][0])
        if amount is not None:
            yield dict(vsync=frame['vsync'],start_ns=frame['start_ns'],end_ns=frame['end_ns'],
                       amount_ns=amount,calls=calls)


def _observation(frame,category,point,series,anchors,window):
    vsync=frame['frame_metrics']['vsync_id']
    start=frame['scope'].get('do_frame_start_ns') or frame['scope'].get('receive_vsync_start_ns')
    prefix=f'VSync {vsync}'
    if category=='supply':
        label='参与线程 CPU 供给损失估算'
        supply=(frame['frame_metrics'].get('frame_analysis') or {}).get('supply') or {}
        basis=supply.get('compute_scale_basis')
        if not basis or supply.get('coverage_ratio')!=1 or supply.get('compute_saved_ns') is None:
            return dict(observation=prefix+' 供给估算覆盖不足。',status='unknown')
        base=[s for s in anchors['baseline'].values() if s.get('supply') and
              s['supply'].get('coverage_ratio')==1 and s['supply'].get('compute_scale_basis')==basis
              and s['supply'].get('compute_saved_ns') is not None]
        if not base:
            return dict(observation=prefix+' 缺少同口径供给估算。',status='unknown')
        amount=supply['compute_saved_ns']
        peak=max(base,key=lambda s:s['supply']['compute_saved_ns'])
        prior=peak['supply']['compute_saved_ns']
        parts=[(supply[k]-peak['supply'][k],name) for k,name in [('cluster_saved_ns','核簇'),
            ('limit_saved_ns','限频'),('ramp_saved_ns','提频慢'),('unexplained_saved_ns','未归因频率')]
            if type(supply.get(k)) is int and type(peak['supply'].get(k)) is int]
        text=(f'{prefix} {label} {amount/1e6:.3f} ms，基线独立留存的 {len(base)} 帧中最高 '
              f'{prior/1e6:.3f} ms（VSync {peak["vsync"]}），与该峰值相差 {(amount-prior)/1e6:+.3f} ms。')
        if parts and amount>prior and max(parts)[0]>0:
            diff,part=max(parts)
            text+=f'分项差异最大的是{part}损失（{diff/1e6:+.3f} ms）。'
        return dict(observation=text+'仅比较已保存的 CPU 工作量估算，不能换算为帧长变化。',
                    status='observed',target_ns=amount,baseline_peak_ns=prior,baseline_count=len(base),
                    baseline_peak_vsync=peak['vsync'],basis=basis)
    label=(f'主线程 {point} 负载' if category=='point' else
           f'{point[1]} 锁等待' if category=='lock' else _STATES[category][1])
    # Use the same metric on both sides. A missing Running interval may still
    # leave a complete function slice, including waiting and nested calls.
    for metric in ('exclusive_running_ns','summed_wall_ns') if category=='point' else (None,):
        sides={s:list(_observations(series[s],category,point,metric)) for s in _SIDES}
        chosen=[s for s in sides['target'] if s['vsync']==vsync and (not start or s['start_ns']==start)]
        if metric=='summed_wall_ns':
            label=f'主线程 {point} 调用累计墙钟耗时'
        if chosen and sides['baseline']:
            break
    prior=sides['baseline']
    counts={s:len(series[s].get('samples',())) for s in _SIDES}
    if len(chosen)!=1 or not prior or len(prior)<2 and not window:
        return dict(status='unknown',observation=f'{prefix} {label}缺少可核实的独立回调样本。',
                    coverage=counts)
    sample=chosen[0]
    amount=sample['amount_ns']
    peak=max(prior,key=lambda s:s['amount_ns'])
    diff=amount-peak['amount_ns']
    support={k:dict(valid=len(v),frames=counts[k],hits=sum(s['amount_ns']>0 or bool(s['calls']) for s in v),
        total_ns=sum(s['amount_ns'] for s in v),calls=sum(s['calls'] or 0 for s in v)) for k,v in sides.items()}
    a,b=support['target'],support['baseline']
    complete=series['baseline'].get('scan_complete') and b['valid']==b['frames']
    new=bool(complete and not b['hits'] and amount and category in ('point','lock'))
    text=(f'{prefix} 回调内{label} {amount/1e6:.3f} ms，基线 {len(prior)}/{counts["baseline"]} 个有效回调中')
    if new:
        text+='未观察到同组'+('调用。' if category=='point' else '等待。')
    elif peak['amount_ns']==0:
        text+='未测到正值，不能据此认定新增。'
    else:
        text+=f'最高 {peak["amount_ns"]/1e6:.3f} ms，'+(
            f'超出基线样本峰值 {diff/1e6:.3f} ms。' if diff>0 else '未超过基线样本峰值。')
    if metric=='summed_wall_ns':
        text+='负载 覆盖不足，墙钟耗时包含等待与子调用。'
    if category=='point' and a['calls'] and b['calls']:
        unit='墙钟耗时' if metric=='summed_wall_ns' else 'CPU'
        mean_a=a['total_ns']/a['calls']
        mean_b=b['total_ns']/b['calls']
        text+=(f"同组调用每个有效回调平均 {a['calls']/a['valid']:.2f} 次，基线 {b['calls']/b['valid']:.2f} 次，"
               f'单次平均{unit} {mean_a/1e6:.3f} ms，基线 {mean_b/1e6:.3f} ms。')
    if category=='io_blocking':
        text+='仅为线程等待，未确认同一文件。'
    if category=='sleep_dependency':
        text+='仅为 Sleep 总时长，不能归为同一对端。'
    headline=''
    if new:
        headline=f'{prefix} {label} {amount/1e6:.3f} ms，基线独立样本未见同组记录'
    elif diff>0 and peak['amount_ns']>0 and category!='sleep_dependency':
        headline=f'{prefix} {label}超出基线独立样本峰值 {diff/1e6:.3f} ms'
    return dict(status='not_seen' if new else 'observed',observation=text,coverage=support,
                headline=headline,metric=metric or ('lock_wait_ns' if category=='lock' else _STATES[category][0]),
                target_ns=amount,target_calls=sample['calls'],baseline_peak_ns=peak['amount_ns'],
                baseline_peak_vsync=peak['vsync'],baseline_complete=bool(complete))


def compare_unpaired(path,row,inputs,check,limit):
    """Read the staged operation once. Partition before collecting any time ranges."""
    executions=defaultdict(list)
    for e in ((row.get('operation_evidence') or {}).get('execution_flow') or {}).get('executions',()):
        executions[str(e['execution_id'])].append(e)
    groups=defaultdict(lambda:dict(target={},baseline={},subjects=[]))
    with path.open(encoding='utf-8') as stream:
        next(stream)
        for line in stream:
            check()
            f=json.loads(line)
            scope=f.get('scope') or {}
            source=inputs.sources.get(f.get('source_id'),{})
            execution=str(scope.get('test_case_execution_id') or source.get('test_case_execution_id') or '')
            layer=scope.get('application_environment') or scope.get('platform')
            if not execution or not layer or not f.get('thread_id') or f.get('side')!=source.get('side') or not source:
                continue
            if source.get('test_case_execution_id') and str(source['test_case_execution_id'])!=execution:
                continue
            g=groups[execution,layer]
            m=f['frame_metrics']
            if needs_comparison(f):
                g['subjects'].append(f)
            for side,sample,metrics in [(f['side'],f,m),('baseline',f.get('baseline'),f.get('baseline'))]:
                if not sample or not sample.get('thread_id') or metrics.get('vsync_id') is None:
                    continue
                sid=sample.get('source_id')
                src=inputs.sources.get(sid,{})
                if (src.get('side')!=side or str(src.get('test_case_execution_id') or execution)!=execution
                        or (sample.get('scope') or {}).get('application_environment',layer)!=layer
                        or not sample.get('start_ns') or not sample.get('end_ns')):
                    continue
                key=(sid,sample['thread_id'],metrics['vsync_id'])
                g[side][key]=dict(vsync=metrics['vsync_id'],start_ns=sample['start_ns'],end_ns=sample['end_ns'],
                    supply=(metrics.get('frame_analysis') or {}).get('supply'))
    result=[]
    scanned=0
    for (execution,layer),g in groups.items():
        if not g['subjects']:
            continue
        decisions=executions[execution]
        decision=decisions[0] if len(decisions)==1 else {}
        if (decision.get('execution_review') or {}).get('scope') in ('excluded','stages_only'):
            continue
        endpoints={s:{(k[0],k[1]) for k in g[s]} for s in _SIDES}
        # A baseline with no jank cards may still have a verified main thread.
        # Only an aligned operation can supply the missing source and bounds.
        paired=decision.get('paired_sources',{})
        app_scope=(decision.get('behavior') or {}).get('application_scope') or {}
        if (not endpoints['baseline'] and decision.get('status')=='comparable'
                and app_scope.get('status')=='confirmed' and paired
                and all(sid in decision.get('operation_windows',{}) for sid in paired.values())
                and endpoints['target']=={(paired['target'],app_scope['target']['main_thread']['thread_id'])}):
            sid=paired['baseline']
            source=inputs.sources[sid]
            platform=source.get('frame_platform') or source_platform(inputs.configuration,source)
            if (source['side']=='baseline' and platform==layer
                    and str(source.get('test_case_execution_id'))==execution):
                endpoints['baseline'].add((sid,app_scope['baseline']['main_thread']['thread_id']))
        pairs={s:next(iter(v)) for s,v in endpoints.items() if len(v)==1}
        if (len(decisions)>1 or decision.get('status')=='different' or decision.get('application_mismatch')
                or decision.get('missing_side') or decision.get('reason') in (
                    'operation_occurrence_unmatched','application_mismatch','identical_capture')
                or len(pairs)!=2 or any(paired.get(s,sid)!=sid for s,(sid,_) in pairs.items())
                or _same_capture(*(inputs.sources[pairs[s][0]] for s in _SIDES))
                or _pair_has_trace_loss(decision,*(pairs[s][0] for s in _SIDES))):
            result.extend(dict(target_frame=f['observation_id'],vsync=f['frame_metrics']['vsync_id'],
                status='unknown',reason='no_unique_execution_scope') for f in g['subjects'])
            continue
        issues=[(f,*issue) for f in g['subjects'] for issue in _issues(f)]
        points=list(dict.fromkeys(p for _,_,category,p in issues if category=='point'))[:8]
        locks=layer in ('aosp','android','guest') and any(c=='lock' for _,_,c,_ in issues)
        states=any(c in _STATES for _,_,c,_ in issues)
        window=decision.get('status')=='comparable' and all(
            decision.get('paired_sources',{}).get(s)==sid and sid in decision.get('operation_windows',{})
            for s,(sid,_) in pairs.items())
        ranges={}
        for s,(sid,tid) in pairs.items():
            lo,hi=decision['operation_windows'][sid] if window else (
                min(f['start_ns'] for f in g[s].values()),max(f['end_ns'] for f in g[s].values()))
            ranges[s]=dict(source_id=sid,thread_id=tid,start_ns=lo,end_ns=hi,platform=layer)
        series={s:dict(reason='budget_or_interval_limit') for s in _SIDES}
        if (points or locks or states) and scanned<limit and all(0<r['end_ns']-r['start_ns']<=30_000_000_000 for r in ranges.values()):
            scanned+=1
            def measure(side):
                spec=dict(thread_id=ranges[side]['thread_id'],frame_platform=2 if layer in ('harmony','openharmony','host') else 1,
                          functions=points,scheduler=int(states),lock_scan=int(locks))
                if locks:
                    spec['lock_wait_min_ns']=int(inputs.configuration['thresholds']['sleep_wakeup_min_duration_us']*1000)
                return side,_samples(inputs,row['app_name'],dict(ranges[side],series=spec),check)
            series.update(map_summary_queries(inputs,measure,_SIDES))
        for f,group,category,point in issues:
            observation=_observation(f,category,point,series,g,window)
            result.append(dict(group=group,category=category,target_frame=f['observation_id'],
                vsync=f['frame_metrics']['vsync_id'],execution=execution,platform=layer,
                scope='operation' if window else 'anchors',ranges=ranges,
                gaps={s:r['reason'] for s,r in series.items() if category!='supply' and r.get('reason')},**observation))
    return result


def comparison_notes(evidence,group):
    # Leave Trace coordinates in the local receipt. The writer only needs the measured contrast.
    if not group:
        return []
    return [dict(target_frame=r['target_frame'],target_vsync=r['vsync'],execution=r['execution'],
                 scope=r['scope'],status=r['status'],observation=r['observation'],headline=r.get('headline',''))
            for r in evidence.get('independent_comparisons',()) if r.get('group')==group]
