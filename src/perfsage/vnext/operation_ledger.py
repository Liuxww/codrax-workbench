"""Trace evidence and count reconciliation owned by the operation summary stage."""
from collections import Counter, defaultdict
from html import escape, unescape
import re

from perfsage import native_unit
from perfsage.analysis.lock_owners import java_lock_events, lock_group_key, lock_group_title
from .contracts import stable_id
from .operation_conclusion_policy import Candidate, merge_verified_findings, select_conclusions, worth_highlight
from .operation_evidence import _platform
from .operation_radar import compare_windows, investigate_capture, phase_references, window_measurement
from .summary_sources import SummarySourceInputs, map_summary_queries, uncached_summary_executor
from .summary_editor import fact_content, fact_html, section_html
from .summary_statistics import LOCK_OWNER_SOURCES


SCHEMA = 'operation-evidence-ledger/1'
COMPARISON_SCHEMA = 'operation-comparison-ledger/1'
_SIDES = ('target', 'baseline')
_AGENT_CONCLUSIONS = '<!-- operation-agent-conclusions -->'
_LOCK_PHASES = ('after_on_vsync', 'in_frame')
_SUMMARY_LOCK_WAIT_NS = 1_000_000
_MEASUREMENT_TOPICS = {
    '函数负载':'cpu-work','线程依赖与等待':'dependency','锁与同步':'lock',
    'I/O 阻塞':'io','系统服务与 IPC':'ipc','调度与 CPU 供给':'scheduler',
    '频点、温度与限频':'thermal','内存与 GC':'memory','中断与软中断':'interrupts',
    '渲染与呈现':'display','绘帧与 VSync':'vsync',
}
_CHECK_LABELS = {
    'per_connection_vsync_delivery': '系统 VSync 投递',
    'render_submission_and_presentation': '渲染提交与呈现',
    'upstream_wait_cause': '上游等待来源',
}
_RENDER_STATES = dict(running_ns='占用 CPU', runnable_ns='等 CPU', sleep_ns='处于休眠',
                      blocked_ns='处于不可中断等待')


def verified_saved_causes(row):
    """Accept a self-contained native attribution for the exact saved window."""
    comparison = row.get('comparison') or {}
    if not (comparison.get('matched') or comparison.get('reference_only')):
        return []
    duration = row['end_ns'] - row['start_ns']
    boundary = dict(source_id=row['source_id'], thread_id=row['thread_id'],
                    start_ns=row['start_ns'], end_ns=row['end_ns'], unknown_ns=0)
    return [cause for cause in row.get('conclusions', ())
            if cause.get('causal_claim') is True and cause.get('impact_admission') == 'admitted'
            and cause.get('root_cause_id') and cause.get('evidence')
            and type(cause.get('impact_duration_ns')) is int and cause['impact_duration_ns'] == duration
            and all((cause.get('measurement_scope') or {}).get(k) == v for k,v in boundary.items())]


def _verified_saved_baseline(row, sources):
    match = row.get('comparison') or {}
    baseline = row.get('baseline') or {}
    source_id = baseline.get('source_id')
    if (row.get('side') != 'target' or not (match.get('matched') or match.get('reference_only'))
            or sources.get(source_id, {}).get('side') != 'baseline'
            or not baseline.get('observation_id')):
        return None
    return baseline


def verified_saved_differences(row, sources):
    baseline = _verified_saved_baseline(row, sources)
    return _saved_difference_causes(row,baseline) if baseline else []


def _saved_difference_causes(row, baseline):
    from .report_conclusions import admitted_differences
    results = []
    for cause in admitted_differences(row):
        target, prior, delta = (cause.get(key) for key in ('target_contribution_ns',
            'baseline_contribution_ns', 'contribution_delta_ns'))
        if (cause.get('causal_claim') is True and cause.get('impact_admission') == 'admitted'
                and cause.get('root_cause') and cause.get('evidence')
                and all(type(value) is int for value in (target, prior, delta))
                and prior >= 0 and delta > 0 and target-prior == delta):
            results.append(dict(cause, baseline_source_id=baseline['source_id'],
                                baseline_observation_id=baseline['observation_id']))
    return results


def _issue_measurements(row, baseline):
    """Project saved native operands only. A paired observation is not a causal verdict."""
    target=row['frame_metrics']
    sides=(target,baseline)
    analyses=[s.get('frame_analysis') or {} for s in sides]
    for cause in row.get('conclusions',()):
        group=cause.get('root_group_ref')
        category=cause.get('root_cause_id')
        if not group or cause.get('status')!='supported':
            continue
        extra={}
        if category=='cpu_supply':
            supplies=[a.get('supply') or {} for a in analyses]
            if not all(s.get('coverage_ratio')==1 for s in supplies) or (
                    supplies[0].get('compute_scale_basis')!=supplies[1].get('compute_scale_basis')):
                continue
            amounts=[s.get('compute_saved_ns') for s in supplies]
            parts={}
            for key,label in [('cluster_saved_ns','核簇'),('limit_saved_ns','限频'),('ramp_saved_ns','提频慢'),
                              ('unexplained_saved_ns','频率损失未归因')]:
                if all(type(s.get(key)) is int for s in supplies):
                    parts[label]=[s[key] for s in supplies]
            extra['components']=parts
            metric='参与线程 CPU 供给损失估算'
            group='cpu_supply'
        elif cause.get('thread_role')!='main' or not row.get('thread_id') or cause.get('thread_id')!=row['thread_id']:
            continue
        elif category=='io_blocking':
            if not all(s.get('main_unknown_ns') is not None for s in sides):
                continue
            amounts=[(s.get('main_states_ns') or {}).get('io') for s in sides]
            extra['unknown']=[s['main_unknown_ns'] for s in sides]
            metric='主线程 I/O 等待'
        elif category=='function_load' and (point:=cause.get('function')):
            matches=[]
            for analysis,tid in zip(analyses,(row['thread_id'],baseline.get('thread_id'))):
                candidates=[c['function_detail'] for c in analysis.get('candidate_audit',())
                            if tid and c.get('thread_id')==tid and c.get('root_cause_id')=='function_load'
                            and (c.get('function_detail') or {}).get('name')==point]
                if len(candidates)!=1:
                    break
                matches.append(candidates[0])
            if len(matches)!=2 or matches[0].get('function_key')!=matches[1].get('function_key'):
                continue
            amounts=[f.get('exclusive_running_ns') for f in matches]
            if all(f.get('calls') for f in matches):
                extra['calls']=[f['calls'] for f in matches]
            metric=f'主线程 {point} 负载'
        else:
            continue
        if all(type(n) is int for n in amounts):
            yield dict(group=group,metric=metric,amounts=amounts,**extra)


def _wait_measurements(row, baseline):
    """Compare only the same main-thread dependency or lock point in the confirmed pair."""
    prior=[b for b in baseline.get('analysis_results',()) if baseline.get('thread_id')
           and b.get('thread_id')==baseline['thread_id']]
    for c in row.get('conclusions',()):
        group=c.get('root_group_ref')
        if not group or not row.get('thread_id') or c.get('thread_id')!=row['thread_id']:
            continue
        if (c.get('root_cause_id')=='sleep_dependency' and (dep:=c.get('saved_sleep_dependency'))
                and dep.get('blocker_name') and isinstance(dep.get('observed_wait_ns'),int)):
            wait=dict(group=group,kind='sleep',name=dep['blocker_name'],tid=dep.get('blocker_tid'),
                      target_ns=dep['observed_wait_ns'],mechanism=dep.get('mechanism'),
                      runnable_ns=dep.get('runnable_ns'),detail=c['root_cause'])
            site=dep.get('waiting_site')
            matches=[p for b in prior if b.get('root_cause_id')=='sleep_dependency'
                     and (p:=b.get('saved_sleep_dependency')) and p.get('blocker_name')==wait['name']
                     and site and site!='线程' and p.get('waiting_site')==site and p.get('function')==dep.get('function')
                     and isinstance(p.get('observed_wait_ns'),int)]
            if len(matches)==1:
                wait.update(baseline_ns=matches[0]['observed_wait_ns'],basis='同等待点、同名依赖线程')
            yield wait
        elif (c.get('lock_group') and c.get('measurement_basis')=='observed_blocking_union'
              and c.get('impact_duration_ns')):
            lock=c['lock_group']
            wait=dict(group=group,kind='lock',lock=lock,name=lock[1],target_ns=c['impact_duration_ns'],
                      detail=c.get('evidence',''),peers=c.get('lock_peers',[]))
            matches=[b for b in prior if b.get('lock_group')==lock
                     and b.get('measurement_basis')=='observed_blocking_union' and b.get('impact_duration_ns')]
            if len(matches)==1:
                wait.update(baseline_ns=matches[0]['impact_duration_ns'],basis='同锁点实测阻塞并集')
            elif not matches and all(baseline.get(k) for k in ('source_id','thread_id','start_ns','end_ns')):
                wait['probe']={k:baseline[k] for k in ('source_id','thread_id','start_ns','end_ns')}
                wait['probe']['layer']=(row.get('scope') or {}).get('application_environment')
            yield wait


def contribution_key(pair):
    """Keep direct stage measurements separate from contributions with an imputed baseline."""
    if pair.get('metric')=='CPU调度延迟' and pair.get('state')=='runnable':
        return 'runnable'
    if pair.get('metric') and pair.get('delta_ns',0)>0:
        return (pair['metric'],pair.get('function'),pair.get('state'),'attribution_status' in pair)


def issue_comparisons(pairs):
    """Roll up the saved operands for display, keeping counterexamples and actual coverage."""
    groups=defaultdict(dict)
    waits=defaultdict(list)
    ready={}
    contributions=defaultdict(dict)
    for pair in pairs:
        key=pair['target_frame'],pair['baseline_frame']
        for m in pair.get('issue_measurements',()):
            groups[m['group']].setdefault(key,m)
        for w in pair.get('wait_measurements',()):
            waits[w['group']].append((pair,w))
        identity=contribution_key(pair)
        if identity=='runnable':
            ready[key]=pair
        elif identity:
            contributions[identity].setdefault(key,pair)
    result={}
    for identity,observed in contributions.items():
        metric,point,state,direct=identity
        values=list(observed.values())
        total=sum(p['delta_ns'] for p in values)
        n=len(values)
        label=metric.replace('Java锁','Java 锁')
        if point and point not in label:
            label+=f'（{point}）'
        unit='等待贡献' if state in ('sleep','d','io') else '耗时贡献'
        title=f'{label}，{n} 对帧{unit}较基线增加 {total/1e6:.3f} ms'
        if n>1:
            title+='（仅累计正差）'
        detail=title+'。'
        missing=sum(p['baseline_ns']==0 and not direct for p in values)
        if missing:
            detail+=f'其中 {missing} 对基线无同类观测，按贡献口径计零。'
        if '锁竞争' in metric and not any(p.get('explanation') for p in values):
            detail+='此项只比较锁竞争的等待贡献，不能据此确定具体锁实例或持锁线程，也不能与具体锁点的等待重复相加。'
        result[identity]=dict(title=title,observation=detail)
    for group,entries in groups.items():
        values=list(entries.values())
        if len({m['metric'] for m in values})!=1:
            continue
        target,base=map(sum,zip(*(m['amounts'] for m in values)))
        delta=target-base
        summary=dict(pairs=len(values),metric=values[0]['metric'],delta_ns=delta,
            observation=f'{len(values)} 对帧，目标 {target/1e6:.3f} ms，基线 {base/1e6:.3f} ms，累计差 {delta/1e6:+.3f} ms')
        if any(m.get('point') for m in values):
            summary['point']=next(m['point'] for m in values if m.get('point'))
        if group=='cpu_supply':
            summary['observation']='参与线程 CPU 供给损失估算，'+summary['observation']+'，反向差值也计入累计，不能折算为帧长变化'
        if summary['metric'].endswith(' 负载') or any(m.get('calls') for m in values):
            n=len(values)
            summary['observation']=(f'实测 {n} 帧，帧均负载目标 {target/n/1e6:.3f} ms，基线 {base/n/1e6:.3f} ms')
        if all(m.get('calls') for m in values):
            calls,prior=map(sum,zip(*(m['calls'] for m in values)))
            summary.update(call_delta=calls-prior,mean_increased=target*prior>base*calls if prior else None)
            summary['observation']+=f'，帧均调用次数目标 {calls/n:.3f} 次，基线 {prior/n:.3f} 次'
            if prior and calls and calls>prior and delta>0 and not summary['mean_increased']:
                summary['observation']+='，单次平均负载未增加'
        result[group]=summary
    for group,samples in waits.items():
        # The cross-version root group may contain several distinct peers. Never pool their delays.
        pair,w=max(samples,key=lambda entry:entry[1]['target_ns'])
        prefix=f"目标 VSync {pair['target_vsync']} 对基线 {pair['baseline_vsync']}"
        if w['kind']=='sleep':
            label=f"主线程等待 {w['name']}"
            state='CPU 调度延迟' if w['mechanism']=='cpu_scheduling_delay' else w['detail']
            reason=f"{w['name']}（TID {w['tid']}）{state}"
            if w['runnable_ns'] is not None:
                reason+=f" {w['runnable_ns']/1e6:.3f} ms"
            subject=label+'，依赖线程 '+state if w['mechanism']=='cpu_scheduling_delay' else w['detail']
        else:
            label=('ART '+w['name'].removesuffix(' lock') if w['lock'][0]=='art_runtime_lock' else w['name'])+' 锁等待'
            reason=w['detail']
            subject=label
            owners=list(dict.fromkeys(p.get('thread_name') or f"TID {p['thread_id']}" for p in w['peers']
                                      if p.get('owner_source') in LOCK_OWNER_SOURCES))
            if owners:
                subject+='，持锁线程 '+'、'.join(owners[:2])
            elif w['peers']:
                reason+='。唤醒关联不能确认持锁者身份'
                wakers={}
                for peer in sorted(w['peers'],key=lambda p:-p.get('runnable_ns',0)):
                    if peer.get('owner_source')=='wakeup_edge' and peer.get('thread_name'):
                        wakers.setdefault(peer['thread_name'],peer.get('activity'))
                if wakers:
                    names=list(wakers)[:2]
                    if len(set(wakers.values()))==1:
                        activity=wakers[names[0]] or ''
                        detail='、'.join(names)+('等' if len(wakers)>2 else '')+(' '+activity if activity else '')
                    else:
                        detail='、'.join((name+' '+(wakers[name] or '')).strip() for name in names)
                        if len(wakers)>2:
                            detail+='等'
                    subject+='，疑似阻塞线程 '+detail+'（唤醒推断）'
                if not any(wakers.values()) and 'CPU调度延迟' in w['detail']:
                    subject+='，其中存在 CPU 调度延迟' if wakers else '，关联线程 CPU 调度延迟'
        detail=f"{prefix}，{label} {w['target_ns']/1e6:.3f} ms"
        partial=False
        if 'baseline_ns' in w:
            delta=w['target_ns']-w['baseline_ns']
            partial=w.get('gap')=='incomplete_lock_scan'
            change=('已记录等待' if partial else '')+('较基线增加' if delta>0 else '较基线减少' if delta<0 else '与基线持平')
            if delta:
                change+=f' {abs(delta)/1e6:.3f} ms'
            detail+=f"，基线 {w['baseline_ns']/1e6:.3f} ms（{w['basis']}），差 {delta/1e6:+.3f} ms"
            if partial:
                detail+='。基线扫描覆盖不完整，只比较已记录区间'
        else:
            change=('基线未见达到门槛的同锁等待' if w.get('baseline_absent') else
                    '基线未确认同一依赖' if w['kind']=='sleep' else '基线同锁等待待核实')
            detail+='，'+change
            change=f"目标等待 {w['target_ns']/1e6:.3f} ms，"+change
        result[group]=dict(target_frame=pair['target_frame'],baseline_frame=pair['baseline_frame'],
            target_vsync=pair['target_vsync'],baseline_vsync=pair['baseline_vsync'],
            regression='baseline_ns' not in w or w['target_ns']>w['baseline_ns'],
            wait_title=(label+change+subject[len(label):] if 'baseline_ns' in w and not partial and subject.startswith(label)
                        else subject+'，'+change),observation=detail+'。'+reason.rstrip('。')+'。')
    if ready:
        n=len(ready)
        missing=sum(p['baseline_ns']==0 and not p.get('attribution_status') for p in ready.values())
        total=sum(p['delta_ns'] for p in ready.values())
        text=f'CPU 调度延迟涉及 {n} 帧，累计增加 {total/1e6:.3f} ms（仅计正差）'
        result['runnable']=dict(title=text,observation=text+'。仅统计已确认帧对中的正向贡献，不能视作全量净增。'+
            (f'其中 {missing} 对基线无同类观测，按原生贡献口径计零。' if missing else ''))
    return result


def issue_examples(pairs):
    """Keep one increase and its strongest counter-example per operation and group."""
    selected={}
    for pair in pairs:
        for item in pair.get('issue_measurements',()):
            target,base=item['amounts']
            delta=target-base
            key=(item['group'],delta>0)
            if key not in selected or abs(delta)>abs(selected[key][0]):
                selected[key]=(delta,pair,item)
    examples={}
    for (group,increase),(delta,pair,item) in sorted(selected.items(),key=lambda x:not x[0][1]):
        target,base=item['amounts']
        label='双方丢帧' if pair['baseline_status']=='jank' else '基线未丢帧'
        text=(f"目标 VSync {pair['target_vsync']} 对基线 {pair['baseline_vsync']}（{label}），"
              f"{item['metric']}从 {base/1e6:.3f} ms 到 {target/1e6:.3f} ms（{delta/1e6:+.3f} ms）")
        if calls:=item.get('calls'):
            current,prior=calls
            if current==prior:
                text+=f'，两侧均调用 {current} 次'
                if increase:
                    text+='，增量来自单次平均 CPU 时间增加'
            elif not prior:
                text+=f'，目标调用 {current} 次，基线该帧未记录同组调用'
            else:
                text+=f'，调用从 {prior} 次到 {current} 次，单次平均从 {base/prior/1e6:.3f} ms 到 {target/current/1e6:.3f} ms'
                if current>prior and increase and target*prior<=base*current:
                    text+='，累计增量来自调用增多，单次平均未增加'
        if group=='cpu_supply':
            parts=[f'{name} {b/1e6:.3f} → {a/1e6:.3f} ms' for name,(a,b) in item['components'].items() if a!=b]
            if parts:
                text+='，其中'+'，'.join(parts)
            text+='。这是 CPU 工作量估算，不能折算成整帧增量'
        if 'unknown' in item:
            if any(item['unknown']):
                text+='，两侧仅比较已记录的等待'
            text+='。该项只定位到主线程等待，不能据此认定同一文件变慢'
        examples.setdefault(group,[]).append(dict(target_frame=pair['target_frame'],baseline_frame=pair['baseline_frame'],
            target_vsync=pair['target_vsync'],baseline_vsync=pair['baseline_vsync'],baseline_status=pair['baseline_status'],
            observation=text+'。'))
    return examples


def summary_pair_differences(row, sources, *, point_followup=False):
    baseline = _verified_saved_baseline(row, sources)
    if not baseline or baseline.get('frame_status') not in ('normal','jank') or '兜底' in row['comparison'].get('reason',''):
        return
    target_platform=(row.get('scope') or {}).get('application_environment')
    prior_platform=(baseline.get('scope') or {}).get('application_environment')
    if target_platform and prior_platform and target_platform!=prior_platform:
        return
    pair = dict(target_frame=row['observation_id'],baseline_frame=baseline['observation_id'],
                target_vsync=row['frame_metrics'].get('vsync_id'),baseline_vsync=baseline.get('vsync_id'))
    if pair['target_vsync'] is not None and pair['baseline_vsync'] is not None:
        measurements=list(_issue_measurements(row,baseline))
        waits=list(_wait_measurements(row,baseline))
        measured={m['group'] for m in measurements}
        points={}
        for c in row.get('conclusions',()) if point_followup else ():
            if (c.get('root_cause_id')=='function_load' and c.get('thread_id')==row.get('thread_id')
                    and (group:=c.get('root_group_ref')) and group not in measured):
                point=c.get('probe_function') or (c.get('function') if c.get('status')=='supported' else None)
                if point:
                    points[group]=point
        keys=('source_id','thread_id','start_ns','end_ns')
        if points and all(side.get(k) for side in (row,baseline) for k in keys):
            probe=dict(points=points,layer=target_platform,
                windows=[{k:side[k] for k in keys} for side in (row,baseline)])
        else:
            probe=None
        if waits or measurements or probe:
            yield dict(pair,baseline_status=baseline['frame_status'],issue_measurements=measurements,
                       **({'point_probe':probe} if probe else {}),**({'wait_measurements':waits} if waits else {}))
    if baseline['frame_status']!='normal':
        return
    pair['baseline_status']='normal'
    investigation = row.get('difference_investigation') or {}
    if attr := investigation.get('attribution'):
        pair.update(attribution_status=investigation['status'], wall_delta_ns=attr['wall_delta_ns'],
                    primary=attr.get('primary'), target_unknown_ns=attr['target_unknown_ns'],
                    baseline_unknown_ns=attr['baseline_unknown_ns'])
        states = attr['main_state_deltas_ns']
    else:
        states = investigation.get('state_deltas_ns')
    causes = _saved_difference_causes(row,baseline)
    if attr and (explanation:=attr.get('explanation')):
        # The native decision is meaningful only together with its admitted witness.
        if explanation['level']<=2 or causes:
            pair['explanation']=explanation
    if states:yield dict(pair,state_deltas_ns=states)
    for cause in causes:
        yield dict(pair,metric=cause['root_cause'],function=cause.get('function'),state=cause.get('scheduler_state'),
                   target_ns=cause['target_contribution_ns'],baseline_ns=cause['baseline_contribution_ns'],
                   delta_ns=cause['contribution_delta_ns'])


def _supplemental_lock_waits(observation):
    if observation.get('frame_platform') != 1:
        return []
    waits = []
    owners = (observation.get('investigation_checks') or {}).get('upstream_wait_cause', {}).get('lock_owners', ())
    for phase in _LOCK_PHASES:
        slices = (observation.get(phase) or {}).get('operation_state_slices', ())
        measured = {(point['name'], point['start_ns'], point['end_ns']): point
                    for point in slices if point['sleep_ns']}
        for event in java_lock_events(list(measured.values())):
            marker = event['marker'], event['start_ns'], event['end_ns']
            group = lock_group_key(event)
            confirmed_names = {owner['thread_name'] for owner in owners
                if owner.get('thread_name') and owner.get('owner_source') in LOCK_OWNER_SOURCES
                and owner.get('marker') == marker[0]
                and any(span['start_ns'] < marker[2] and span['end_ns'] > marker[1]
                        for span in owner.get('intervals', ()))}
            waits.append(dict(phase=phase, title=lock_group_title(group), call=marker[0], start_ns=marker[1],
                              end_ns=marker[2], exclusive_sleep_ns=measured[marker]['sleep_ns'],
                              owner_tid=event.get('owner_tid'),
                              owner_name=event.get('owner_reported_name') or (
                                  next(iter(confirmed_names)) if len(confirmed_names)==1 else None),
                              owner_location=event.get('wait_location'), waiting_location=event.get('blocking_from')))
    return waits


def trace_record(observation):
    """Preserve positive observations and state the limits of the current query."""
    result = dict(observation)
    result['checks'] = {
        'frame_predecessor': 'observed' if observation.get('has_predecessor') else 'missing',
        'application_vsync_callback': 'observed' if (
            'on_vsync_ns' in observation or ((observation.get('investigation_checks') or {})
            .get('per_connection_vsync_delivery') or {}).get('application_receive_ns') is not None) else 'missing',
        'per_window_thread_state': 'observed' if all(
            (observation.get(key) or {}).get('operation_scheduler', {}).get('covered_ns', 0) > 0
            for key in ('before_frame', 'in_frame')) else 'partial',
    }
    for key in _CHECK_LABELS:
        result['checks'][key] = observation.get('investigation_checks', {}).get(key, {}).get('status', 'not_queried')
    all_waits = _supplemental_lock_waits(observation)
    result['supplemental_lock_waits'] = all_waits
    waits = [wait for wait in all_waits if wait['phase']=='after_on_vsync']
    result['verified_lock_waits'] = waits
    if 'on_vsync_to_frame_ns' in observation:
        result['unattributed_post_callback_ns'] = (
            observation['on_vsync_to_frame_ns']-sum(wait['exclusive_sleep_ns'] for wait in waits))
    result['status'] = 'partially_explained' if all_waits else 'investigation_incomplete'
    return result


def _waker_profile(edge):
    scheduler = edge['waker_scheduler']
    state = max(_RENDER_STATES, key=scheduler.__getitem__)
    points = sorted((point for point in edge['waker_state_slices'] if point[state]),
                    key=lambda point: (-point[state], point['name']))
    return state, scheduler[state], tuple((point['name'], point[state]) for point in points[:2])


def _attach_render_profile(wake, edge):
    state, elapsed, points = _waker_profile(edge)
    wake['render_work'] = dict(state=state, elapsed_ns=elapsed, points=points,
        waiting_point=edge['waiting_marker']['name'], scheduler_ns=edge['waker_scheduler'],
        running_points={point['name']:point['running_ns'] for point in edge['waker_state_slices']
                        if point['running_ns']})


def reconciliation(frames, reported=None):
    counts = {side: Counter() for side in _SIDES}
    for frame in frames:
        counts[frame['side']][frame['status']] += frame['count']
    groups = sorted(set(counts['target']) | set(counts['baseline']))
    entries = [dict(status=group, target=counts['target'][group],
                    baseline=counts['baseline'][group],
                    delta=counts['target'][group]-counts['baseline'][group]) for group in groups]
    sides = {side: sum(counts[side].values()) for side in _SIDES}
    return dict(counts=sides, delta=sides['target']-sides['baseline'], entries=entries,
                reported=reported, balances=reported is None or reported == sides)


MILESTONE_SCOPE_LABELS = {
    'target_only_jank':'基线正常、目标丢帧',
    'shared_jank':'两版均丢帧',
    'candidate_group':'基线候选组均值',
    'interval':'已核实区间',
}


def project_frame_milestones(work_rows, aliases, frames, transitions):
    """Keep measured stage receipts independently of the jank transition ledger."""
    paired_scopes={(a,b):scope for scope in ('target_only_jank','shared_jank')
                   for a,b in transitions[scope]}
    frame_by_scope={(row['source_id'],row['thread_id'],row['start_ns'],row['end_ns']):row for row in frames}
    groups=defaultdict(dict)
    for item in work_rows:
        focal=aliases.get(item['observation_id'])
        if item['side']!='target' or focal is None:
            continue
        controls=item['candidates']
        peer=None
        if len(controls)==1:
            peer=frame_by_scope.get(tuple(controls[0][key] for key in ('source_id','thread_id','start_ns','end_ns')))
        baseline=peer['identity'] if peer else None
        scope=paired_scopes.get((focal['identity'],baseline),
                                'candidate_group' if len(controls)>1 else 'interval')
        for milestone in (item.get('comparison') or {}).get('milestones', ()):
            if not milestone.get('duration') or milestone['status'] not in ('measured','partial_scheduler'):
                continue
            key=milestone['id'],milestone['window'],scope
            groups[key].setdefault(focal['identity'],dict(milestone,target_frame=focal['identity'],
                baseline_frame=baseline,target_vsync=focal['frame_id'],
                baseline_vsync=peer['frame_id'] if peer else ' / '.join(str(row['frame_id']) for row in controls),
                execution_id=item['execution_id'],stage_index=item['stage_index']))
    return [dict(id=identity,window=window,scope=scope,rows=list(by_frame.values()))
            for (identity,window,scope),by_frame in groups.items()]


def comparison_ledger(operation, rows, pairs=(), findings=(), *, execution_flow=None, work=None, targeted=None):
    """Reconcile report-only evidence. Preanalysis rows and original counts are immutable."""
    frames, aliases = {}, {}
    for identity, row in rows.items():
        key = (row['source_id'], row.get('thread_id'), row['start_ns'], row['end_ns'])
        frame = frames.setdefault(key, dict(identity=identity, source_id=key[0], thread_id=key[1],
            start_ns=key[2], end_ns=key[3], side=row['side'], jank=0, normal=False,
            frame_id=(row.get('frame_metrics') or {}).get('vsync_id',row.get('vsync_id'))))
        if row.get('metric_kind') == 'jank':
            frame['jank'] = max(frame['jank'], row.get('count', 1))
        frame['normal'] |= row.get('frame_status')=='normal' or row.get('native_decision_state')==0
        aliases[identity] = frame
    raw = {side: operation.get(f'{side}_count') for side in _SIDES}
    comparable = {side: sum(frame['jank'] for frame in frames.values() if frame['side']==side) for side in _SIDES}
    forward, reverse = defaultdict(set), defaultdict(set)
    for a, b in pairs:
        left, right = aliases.get(a), aliases.get(b)
        if left is None or right is None or left['side']!='target' or right['side']!='baseline':
            continue
        forward[left['identity']].add(right['identity'])
        reverse[right['identity']].add(left['identity'])
    index = {frame['identity']: frame for frame in frames.values()}
    paired = {}
    for a, choices in forward.items():
        if len(choices)==1:
            b = next(iter(choices))
            if len(reverse[b])==1:
                paired[a] = b
    paired_jank = {side: 0 for side in _SIDES}
    transitions = dict(target_only_jank=[], baseline_only_jank=[], shared_jank=[])
    for a,b in paired.items():
        left, right = index[a]['jank'], index[b]['jank']
        if not (left or index[a]['normal']) or not (right or index[b]['normal']):
            continue
        paired_jank['target'] += left
        paired_jank['baseline'] += right
        if left or right:
            key = 'shared_jank' if left and right else 'target_only_jank' if left else 'baseline_only_jank'
            transitions[key].append([a,b])
    positive = {a:b for a,b in transitions['target_only_jank'] if index[a]['jank']==1}
    normalized = []
    for original in findings:
        a, b = (aliases.get(original.get(f'{side}_frame')) for side in _SIDES)
        if a is None or a['side']!='target' or (b is not None and b['side']!='baseline'):
            continue
        a_id, b_id = a['identity'], b['identity'] if b else None
        owner = a if original['direction']=='target' else b
        normalized.append(dict(original, target_frame=a_id, baseline_frame=b_id,
            interval_owner=[owner['source_id'],owner['thread_id']] if owner else None,
            attributed=bool(original.get('attributed') and b_id and positive.get(a_id)==b_id)))
    grouped = merge_verified_findings(normalized)
    explained = sorted({frame for item in grouped if item['kind']=='performance' and item['direction']=='target'
                        for frame in item['attributed_frames']})
    matched_ids = {frame for pairs_in_group in transitions.values() for pair in pairs_in_group for frame in pair}
    measurements = []
    point_comparisons = []
    dependency_waits = []
    work_rows = (work or {}).get('rows', ())
    strict_rows = [row for row in work_rows if not row.get('reference_context_only')]
    resources_by_frame = {item['observation_id']:item for item in (targeted or {}).get('pairs', ())
                          if item.get('reference_context_only')}
    frame_references = []
    for item in work_rows:
        if not (reference := item.get('reference')):
            continue
        measured = resources_by_frame.get(item['observation_id'], {})
        controls = [{key: frame[key] for key in ('observation_id','source_id','thread_id','frame_id',
                                                'start_ns','end_ns','state','work_id','gap') if key in frame}
                    for frame in item['candidates']]
        frame_references.append(dict(reference,observation_id=item['observation_id'],execution_id=item['execution_id'],
            frame_id=item['frame_id'],windows=item.get('stage_windows',{}),status=item['status'],
            controls=controls or item.get('point_comparisons', []),gaps=item['gaps'],
            resource_window_ids=measured.get('reference_window_ids',{}),
            resource_frame_ids=[frame['frame']['query_id'] for frame in
                [measured.get('focal'), *measured.get('candidates', ())]
                if frame and (frame.get('frame') or {}).get('query_id')]))
    for item in strict_rows:
        if points:=item.get('point_comparisons'):
            point_comparisons.append(dict(observation_id=item['observation_id'],side=item['side'],
                frame_id=item['frame_id'],execution_id=item['execution_id'],stage_index=item['stage_index'],
                controls=points))
        focal = aliases.get(item['observation_id'])
        crossing_pair = None
        if item['side']=='target' and item.get('decision')=='retain' and focal and len(item['candidates'])==1:
            control, = item['candidates']
            candidate = frames.get(tuple(control[key] for key in ('source_id','thread_id','start_ns','end_ns')))
            if candidate and positive.get(focal['identity'])==candidate['identity']:
                crossing_pair = [focal['identity'],candidate['identity']]
        reasons = list(item.get('gaps') or ())
        chain = (item.get('comparison') or {}).get('dependency_chain')
        if chain and chain['status']=='unobserved' and any(
                window.get('operation_scheduler', {}).get(state, 0)>0
                for frame in [item.get('focal') or {}, *item['candidates']]
                for phase in ('before_frame','in_frame')
                if (window := (frame.get('work') or {}).get(phase))
                for state in ('sleep_ns','blocked_ns')):
            chain = dict(chain,status='insufficient')
        if chain and (chain['status']!='unobserved' or chain.get('comparisons')):
            covered_work = []
            for phase in ('before_frame','in_frame'):
                for entry in item['comparison'].get(phase, {}).get('work', ()):
                    residual = entry.get('outside_dependency') or {}
                    if 'mean_ns' not in residual:
                        continue
                    focal = entry['focal_ns']-residual['focal_ns']
                    control = entry['mean_ns']-residual['mean_ns']
                    if focal>0 or control>0:
                        covered_work.append(dict(name=entry['name'], focal_ns=focal, control_mean_ns=control))
            covered_work.sort(key=lambda entry: -max(entry['focal_ns'],entry['control_mean_ns']))
            dependency_waits.append(dict(chain, side=item['side'], frame_id=(item.get('focal') or {}).get('frame_id'),
                candidate_frames=[frame['frame_id'] for frame in item['candidates']],
                execution_id=item['execution_id'], observation_id=item['observation_id'], covered_work=covered_work,
                crossing_pair=crossing_pair))
        for phase in ('before_frame','in_frame'):
            comparison = (item.get('comparison') or {}).get(phase)
            if comparison and comparison['status']!='measured':
                reasons.append(phase+':'+comparison['status'])
        if reasons:
            measurements.append(dict(observation_id=item['observation_id'],side=item['side'],
                execution_id=item['execution_id'],stage_index=item.get('stage_index'),reasons=reasons))
    stage_comparisons = [dict(side=row['side'],frame_id=row['frame_id'],note=row['stage_comparison_note'],
                              candidates=[frame['frame_id'] for frame in row['candidates']])
                         for row in strict_rows if row.get('stage_comparison_note') and row['candidates']]
    return dict(schema=COMPARISON_SCHEMA, raw=raw, comparable=comparable,
        deltas=dict(raw=raw['target']-raw['baseline'] if all(type(v) is int for v in raw.values()) else None,
                    comparable=comparable['target']-comparable['baseline'],
                    paired=paired_jank['target']-paired_jank['baseline']),
        paired_jank=paired_jank, transitions=transitions, frames=list(frames.values()),
        findings=grouped, attributed_target_frames=explained, dependency_waits=dependency_waits,
        shared_point_comparisons=point_comparisons,
        **({'frame_references':frame_references} if frame_references else {}),
        **({'stage_frame_comparisons':stage_comparisons} if stage_comparisons else {}),
        frame_cpu=frame_cpu_evidence(dict(work,rows=strict_rows) if work is not None else work,
                                     targeted=targeted, inventory=frames.values()),
        frame_milestones=project_frame_milestones(strict_rows,aliases,frames.values(),transitions),
        gaps=dict(outside_comparable_or_unbound={side: raw[side]-comparable[side]
                  if type(raw[side]) is int and raw[side]>=comparable[side] else None for side in _SIDES},
                  no_unique_pair=[frame['identity'] for frame in frames.values() if frame['jank'] and frame['identity'] not in matched_ids],
                  target_transitions_without_causal_attribution=[a for a,_ in transitions['target_only_jank'] if a not in explained],
                  frame_work=measurements, targeted_resources={key:sample['gaps'] for key,sample in
                      (targeted or {}).get('samples', {}).items() if sample.get('gaps')}),
        execution_coverage=(execution_flow or {}).get('catalog_coverage'),
        execution_findings=[item for item in (execution_flow or {}).get('executions', ())
                            if item['status']!='comparable'])


def _representative_wakeup(frame, phase, point, state):
    """Project a saved wakeup for an exact scheduler interval in this point."""
    window = (frame.get('work') or {}).get(phase) or {}
    if (window.get('trace_integrity') or {}).get('status') == 'loss_observed':
        return None
    intervals = {tuple(span) for item in window.get('operation_state_slices', ())
                 if item['name'] == point for span in (item.get('intervals') or {}).get(state, ())}
    edge = max((item for item in window.get('wakeup_observations', ())
                if item.get('waker_name') and (item['start_ns'], item['end_ns']) in intervals),
               key=lambda item: item['end_ns'] - item['start_ns'], default=None)
    if not edge:
        return None
    wake = dict(edge,frame_id=frame['frame_id'])
    if edge.get('waker_scheduler'):
        _attach_render_profile(wake,edge)
    return wake


def _wait_evidence_record(item):
    return max((record for record in item['records']
                if (record.get('comparison') or {}).get('wait_wakeups', [None])[0]),
               key=lambda record: record['delta_ns'], default=None)


def attach_saved_sleep_root(wake, conclusions):
    if wake:
        roots = [root for cause in conclusions
                 if (root := cause.get('saved_sleep_root')) and root['blocker_tid']==wake['waker_tid']
                 and root['observed_wait_ns']==wake['end_ns']-wake['start_ns']
                 and (not root.get('intervals') or (wake['start_ns'],wake['end_ns']) in map(tuple,root['intervals']))]
        if len(roots)==1:
            wake['saved_sleep_root']=roots[0]


def _sleep_root_detail(wake, *, include_title=True):
    root = wake['saved_sleep_root']
    label = f'{root["title"]}，' if include_title else ''
    text = f'目标帧 {wake["frame_id"]}，{label}该段等待 {root["observed_wait_ns"]/1e6:.3f} ms'
    if root.get('runnable_ns') is not None:
        text += f'，{root["blocker_name"]} 等 CPU {root["runnable_ns"]/1e6:.3f} ms'
    if root.get('waiting_priority') is not None and root.get('blocker_priority') is not None:
        text += f'（等待线程优先级 {root["waiting_priority"]:g}，阻塞线程 {root["blocker_priority"]:g}）'
    return text+'。'


def _saved_sleep_highlights(ledger):
    cases={}
    for finding in ledger['findings']:
        if finding['direction']!='target':
            continue
        for record in finding['records']:
            wakes=(record.get('comparison') or {}).get('wait_wakeups')
            if wakes and wakes[0] and wakes[0].get('saved_sleep_root'):
                wake=wakes[0]
                key=record['target_frame'],wake['start_ns'],wake['end_ns']
                cases.setdefault(key,wake)
    return sorted(cases.values(),key=lambda wake:wake['start_ns']-wake['end_ns'])


def supplement_render_waits(plan, work, ledger, check):
    """Measure each material paired wait on its own verified render thread."""
    rows = {row['observation_id']: row for row in work['rows']}
    requests = defaultdict(list)
    for item in ledger['findings']:
        if item['direction'] != 'target':
            continue
        for record in item['records']:
            wakes = (record.get('comparison') or {}).get('wait_wakeups', ())
            row = rows.get(record['target_frame'])
            if not row or not wakes or not wakes[0] or wakes[0]['waker_name']!='RenderThread':
                continue
            if 'detail_min_ns' not in row and not worth_highlight(1,record['delta_ns']):
                continue
            for frame, wake in zip((row['focal'], *row['candidates']), wakes, strict=True):
                if (not wake or wake['waker_name']!='RenderThread' or wake.get('render_work')
                        or wake['end_ns']-wake['start_ns']<row.get('detail_min_ns',0)):
                    continue
                source_id = frame['source_id']
                requests[source_id, tuple(row['stage_windows'][source_id])].append((frame, wake))
    if not requests:
        return
    def read_render_work(item):
        (source_id, span), matches = item
        check()
        frames = [dict(thread_id=tid, frame_id=frame_id)
                  for tid, frame_id in dict.fromkeys((frame['thread_id'], frame['frame_id']) for frame, _ in matches)]
        try:
            with plan.source_inputs.borrow([source_id], check) as prepared:
                result = investigate_capture(prepared[source_id], plan.operation_configuration, plan.operation['app_name'],
                    *span,plan.directory,frames=frames,bounded=True,cancelled=lambda: (check() or False),
                    source_inputs=plan.source_inputs)
        except native_unit.NativeUnitCancelled:
            raise
        except (OSError, RuntimeError, ValueError):
            check()
            return matches, {}
        if result['status'] != 'measured' or (result.get('trace_integrity') or {}).get('status') == 'loss_observed':
            return matches, {}
        verified = {}
        for sequence in result['sequences']:
            for frame in sequence['investigations']:
                for edge in frame['investigation_checks']['upstream_wait_cause']['edges']:
                    if edge.get('waker_scheduler'):
                        key = (sequence['thread_id'], frame['frame_id'], edge['start_ns'], edge['end_ns'], edge['waker_tid'])
                        verified[key] = edge
        return matches, verified

    for matches, verified in map_summary_queries(plan.source_inputs, read_render_work, requests.items()):
        for frame, wake in matches:
            key = (frame['thread_id'], frame['frame_id'], wake['start_ns'], wake['end_ns'], wake['waker_tid'])
            if edge := verified.get(key):
                _attach_render_profile(wake,edge)


def handoff_dependency_resources(work, ledger, radar):
    """Route the verified worker, not just the caller, to the resource stage."""
    rows = {row['observation_id']:row for row in work['rows']}
    scopes = {}

    def add(row, frame, worker, start, end, name, evidence, *, phase='in_frame'):
        if not worker or worker<=0 or start>=end or end-start<row.get('detail_min_ns',0):
            return
        source = frame['source_id']
        key = row['observation_id'],source,frame['frame_id'],worker,start,end,name
        scopes[key] = dict(pair_observation_id=row['observation_id'],source_id=source,
            execution_id=row['execution_id'],stage_index=row.get('stage_index'),
            frame_id=frame['frame_id'],observation_id=frame['observation_id'],thread_id=worker,
            caller_thread_id=frame['thread_id'],start_ns=start,end_ns=end,
            phase=phase,reason='verified_dependency_worker',name=phase+':'+name,evidence=evidence)

    for finding in ledger['findings']:
        if finding['direction']!='target':
            continue
        for record in finding['records']:
            row=rows.get(record['target_frame'])
            wakes=(record.get('comparison') or {}).get('wait_wakeups', ())
            if not row or not wakes:
                continue
            for frame,wake in zip((row['focal'],*row['candidates']),wakes,strict=True):
                if not wake:
                    continue
                render=wake.get('render_work')
                sleep=wake.get('operation_sleep_investigation') or {}
                if render or sleep.get('status') in ('blocker_verified','root_verified'):
                    name = 'render:'+render['waiting_point'] if render else 'sleep:'+sleep['name']
                    phase=finding['mechanism'].split(':',2)[1]
                    add(row,frame,wake['waker_tid'],wake['start_ns'],wake['end_ns'],name,
                        dict(wake_source_line=wake.get('wakeup_source_line'),scope=render or sleep),phase=phase)
    for sample in radar:
        row=rows.get(sample['observation_id'])
        if not row:
            continue
        for frame,packet in zip((row['focal'],*row['candidates']),
                                (sample['focal'],*sample['references'])):
            for wake in packet.get('wakeups', ()):
                sleep=wake.get('operation_sleep_investigation') or {}
                if sleep.get('status') in ('blocker_verified','root_verified'):
                    add(row,frame,wake['waker_tid'],wake['start_ns'],wake['end_ns'],'radar-sleep:'+sleep['name'],
                        sleep,phase='before_frame')
    for row in work['rows']:
        chain=(row.get('comparison') or {}).get('dependency_chain') or {}
        for dependency in chain.get('worker_dependencies', ()):
            for frame,side in zip((row['focal'],*row['candidates']),
                                  (dependency['focal'],*dependency['candidates']),strict=True):
                if side is None:
                    continue
                add(row,frame,side['worker_tid'],side['start_ns'],side['end_ns'],
                    dependency['family']+':'+dependency['identity']+' · '+side['worker'],dict(record_id=side['record_id'],
                    point=side['point'],worker=side['worker']),phase=dependency['phase'])
        for call in chain.get('comparisons', ()):
            if call['status']!='measured' or call['metrics']['client_wait_ns']['delta_ns']<=0:
                continue
            for frame,side in zip((row['focal'],*row['candidates']),
                                  (call['focal'],*call['candidates']),strict=True):
                for episode in side['episodes']:
                    site=episode.get('call_site')
                    service=episode.get('worker_process_name') or frame['source_id']
                    name=call['identity']+' · '+service+(' · '+site if site and len(side['episodes'])>1 else '')
                    add(row,frame,episode['worker_tid'],episode['receive_ns'],episode['reply_send_ns'],
                        name,dict(source_positions=episode['source_positions']),phase=call['phase'])
    work['focus_windows'].extend(scopes.values())


def attach_dependency_resources(ledger, targeted):
    """Use verified scheduler coverage from the same paired worker windows."""
    assessments = ledger['dependency_resource_assessments'] = [
        row for row in targeted.get('resource_assessments', ()) if row['scope'].startswith('dependency-worker:')]
    ledger['dependency_file_io'] = [row for row in targeted.get('file_io', ())
        if row['scope'].startswith('dependency-worker:') and row['comparable']]
    scopes = {(row['observation_id'],row['scope']):row['query_ids'] for row in assessments}
    samples = targeted.get('samples', {})
    for finding in ledger['findings']:
        if not finding['mechanism'].startswith('exclusive-work:'):
            continue
        phase = finding['mechanism'].split(':',2)[1]
        for record in finding['records']:
            wakes = (record.get('comparison') or {}).get('wait_wakeups', ())
            if not wakes or not wakes[0] or not (render := wakes[0].get('render_work')):
                continue
            scope = f'dependency-worker:{phase}:render:{render["waiting_point"]}'
            queries = scopes.get((record['target_frame'],scope), ())
            if len(queries)!=len(wakes):
                continue
            for wake,query in zip(wakes,queries,strict=True):
                if not wake or not (profile := wake.get('render_work')):
                    continue
                sample = samples.get(query, {})
                if (sample.get('scheduler_coverage')!='complete'
                        or sample['thread_id']!=wake['waker_tid']
                        or (sample['start_ns'],sample['end_ns'])!=(wake['start_ns'],wake['end_ns'])):
                    continue
                profile['resource_query_id'] = query
                if profile['scheduler_ns']['covered_ns'] < wake['end_ns']-wake['start_ns']:
                    scheduler = sample['evidence']['scheduler']
                    profile['scheduler_ns'] = {key:scheduler[key] for key in
                        ('running_ns','runnable_ns','sleep_ns','blocked_ns','covered_ns')}
                    profile['scheduler_ns']['io_ns'] = scheduler['io_wait_ns']


def frame_step_evidence(plan, work, check):
    """Bind checked frame work before scheduling dependent resource queries."""
    pairs = [] if work is not None else [(identity, review['candidate_observation_id']) for identity, review in plan.reviews.items()
             if review.get('decision')=='retain' and review.get('candidate_observation_id') in plan.rows]
    findings = []
    for row in (work or {}).get('rows', ()):
        if row.get('reference_context_only'):
            continue
        focal = row.get('focal')
        if focal is None:
            continue
        candidates = []
        for candidate in row['candidates']:
            if candidate.get('gap') or 'work' not in candidate:
                continue
            identity = candidate['observation_id'] or stable_id('operation-control-frame',
                [candidate[key] for key in ('source_id','thread_id','start_ns','end_ns','frame_id')])
            physical = {key:candidate[key] for key in ('source_id','side','thread_id','start_ns','end_ns')}
            plan.rows[identity] = dict(plan.rows.get(identity, physical), native_decision_state=candidate['state'],
                                       vsync_id=candidate['frame_id'])
            candidates.append(identity)
        if row['decision']=='retain' and len(row['candidates'])==len(candidates)==1:
            candidate, = candidates
            pairs.append((row['observation_id'],candidate) if row['side']=='target' else (candidate,row['observation_id']))
        if not candidates:
            continue
        reverse = row['side']=='baseline'
        target = candidates[0] if reverse and len(candidates)==1 else None if reverse else row['observation_id']
        baseline = row['observation_id'] if reverse else candidates[0] if len(candidates)==1 else None
        if target is None:
            continue
        chain = (row.get('comparison') or {}).get('dependency_chain')
        if chain and chain['status'] in ('measured','partial') and chain['focal_ns']>chain['max_ns']:
            findings.append(dict(kind='performance', direction='baseline' if reverse else 'target',
                title='已核实的依赖等待变长', mechanism='dependency:wait-union',
                target_frame=target, baseline_frame=baseline, delta_ns=chain['focal_ns']-chain['max_ns'],
                baseline_count_known=baseline is not None, baseline_affected=True, step=4,
                execution_id=row['execution_id'], stage_index=row['stage_index'],
                comparison=dict(chain,conservative=len(candidates)>1), control_frames=candidates))
        for phase in ('before_frame','in_frame'):
            window = (row.get('comparison') or {}).get(phase) or {}
            if window.get('status')=='measured':
                changes = [(change, 'exclusive-work') for change in window.get('work', ())
                           if change['kind'] in ('longer','new_in_window')]
                if chain is None:
                    changes.extend((dict(change, name=family, state='依赖关联区间'), 'dependency')
                                   for family,change in (window.get('dependency_families') or {}).items()
                                   if change['sample_count']==len(row['candidates']))
            elif window.get('status')=='partial_scheduler' and row['decision']=='retain' and len(candidates)==1:
                frames = [focal,row['candidates'][0]]
                platforms = {_platform(plan.sources[frame['source_id']],{}) for frame in frames}
                if None in platforms or len(platforms)!=1:
                    continue
                measured = []
                for frame in frames:
                    receipt = frame.get('work', {}).get(phase)
                    if receipt and (receipt.get('trace_integrity') or {}).get('status')!='loss_observed':
                        scope = dict(source_id=frame['source_id'],thread_id=frame['thread_id'],
                                     start_ns=receipt['start_ns'],end_ns=receipt['end_ns'])
                        measured.append(window_measurement(scope,receipt))
                if len(measured)!=2 or None in measured:
                    continue
                result = compare_windows(*measured,cancelled=lambda:(check() or False),inputs=getattr(plan,'source_inputs',None))
                if not result['state']:
                    continue
                metric = result['state']['metric']
                changes = [(dict(name=point['name'],state=metric,focal_ns=point['target'][metric],
                                 mean_ns=point['baseline'][metric],max_ns=point['baseline'][metric]+measured[1]['unmeasured_ns'],
                                 conservative=True), 'exclusive-work') for point in result['increases']]
            else:
                continue
            for change, category in changes:
                if residual := change.get('outside_dependency'):
                    if residual.get('max_ns') is None:
                        continue
                    change = dict(change, **residual)
                if change.get('max_ns') is None or change['focal_ns']<=change['max_ns']:
                    continue
                delta = change['focal_ns']-change['max_ns']
                title = f'{change["name"]} · {"绘制前" if phase=="before_frame" else "帧内"} · '
                title += _RENDER_STATES.get(change['state'],change['state'])
                if category=='exclusive-work' and change['state']=='running_ns':
                    calls = next((row for row in window.get('closed_calls', ())
                                  if row['name']==change['name'] and row['sample_count']==len(candidates)),None)
                    if calls:
                        change = dict(change, closed_calls=calls)
                if category == 'exclusive-work' and change['state'] in ('sleep_ns', 'blocked_ns'):
                    change = dict(change, wait_wakeups=[
                        _representative_wakeup(frame, phase, change['name'], change['state'])
                        for frame in (focal, *row['candidates'])])
                    for frame,wake in zip((focal,*row['candidates']), change['wait_wakeups'], strict=True):
                        attach_saved_sleep_root(wake, plan.rows.get(frame.get('observation_id'), {}).get('conclusions', ()))
                findings.append(dict(kind='performance', direction='baseline' if reverse else 'target',
                    title=title, mechanism=category+':'+phase+':'+change['state']+':'+change['name'],
                    target_frame=target, baseline_frame=baseline, delta_ns=round(delta),
                    baseline_count_known=baseline is not None, step=4, execution_id=row['execution_id'],
                    stage_index=row['stage_index'], comparison=change, control_frames=candidates))
    return pairs, findings


def step_evidence(plan, packet=None, resources=None, work=None, targeted=None, *, check=lambda:None,
                  frame_evidence=None):
    """Translate existing verified native receipts into the comparison ledger input."""
    pairs, base = frame_evidence if frame_evidence is not None else frame_step_evidence(plan, work, check)
    findings = list(base)
    admitted = set(pairs)
    for frame in (packet or {}).get('frames', ()):
        identity = frame['observation_id']
        for cause in frame.get('paired_causes', ()):
            baseline = cause['baseline_observation_id']
            if (identity, baseline) not in admitted:
                continue
            title = cause['root_cause']
            findings.append(dict(kind='performance', direction='target', title=title,
                mechanism='native-cause:'+str(cause.get('root_cause_id') or title)+':'+str(cause.get('function') or ''),
                target_frame=identity, baseline_frame=baseline, delta_ns=cause['contribution_delta_ns'],
                baseline_count_known=True, baseline_affected=cause['baseline_contribution_ns']>0,
                step=4, evidence=cause['evidence']))
    for stage in (resources or {}).get('stages', ()):
        frames = {frame['observation_id']: frame for side in (stage.get('frames') or {}).values() for frame in side or ()}
        for target, baseline in stage.get('frame_pairs', ()):
            if (target, baseline) not in admitted:
                continue
            measurements = [{row['object']: row['duration_ns'] for row in frames[identity]['totals']['application_cpu']
                             if row['relation']=='function_running'} for identity in (target, baseline)]
            for label in sorted(measurements[0].keys() & measurements[1].keys()):
                now, prior = (m[label] for m in measurements)
                if now != prior:
                    findings.append(dict(kind='performance', direction='target' if now>prior else 'baseline',
                        title=label+' 标记内 CPU 执行', mechanism='inclusive-running:'+label,
                        target_frame=target, baseline_frame=baseline, delta_ns=abs(now-prior),
                        baseline_count_known=True, step=5, target_ns=now, baseline_ns=prior,
                        execution_id=stage['execution_id'], stage_index=stage['index']))
    samples = (targeted or {}).get('samples', {})
    file_io = {(pair['side'], pair['observation_id']): pair
               for pair in (targeted or {}).get('file_io', ()) if pair.get('comparable')
               and not pair.get('scope','').startswith('dependency-worker:')}
    runnable = {(row['side'], row['observation_id']): row for row in (targeted or {}).get('runnable', ())
                if row.get('comparable') and not row.get('scope','').startswith('dependency-worker:')}
    from .operation_resources import aligned_trace_points, targeted_findings
    chains = {row['observation_id']: (row.get('comparison') or {}).get('dependency_chain')
              for row in (work or {}).get('rows', ()) if row['side']=='target'}
    for pair in (targeted or {}).get('pairs', ()):
        if pair.get('side')!='target':
            continue
        target = pair['observation_id']
        controls = [row['observation_id'] for row in pair['candidates']]
        baseline = controls[0] if len(controls)==1 and (target, controls[0]) in admitted else None
        comparison = runnable.get(('target', target))
        if comparison:
            query = comparison['query_ids'][0]
            detail = samples[query]['evidence']['runnable_detail']
            short = comparison.get('short')
            long_change = detail['episodes'] and comparison['excess_wait_ns']>0
            short_change = short and short['delta_ns']>0
            if long_change or short_change:
                delta = comparison['excess_wait_ns'] if long_change else short['delta_ns']
                focal_ns = comparison['focal_wait_ns'] if long_change else short['focal_ns']
                mean_ns = comparison['control_mean_wait_ns'] if long_change else short['control_mean_ns']
                count_title = '帧线程等待 CPU 变长' if long_change else '短 Runnable 累计等待增加'
                scope = comparison['scope']
                mechanism = 'scheduler:runnable' if long_change else 'scheduler:short-runnable'
                if scope=='layout_to_draw':
                    count_title = '布局完成到开始绘制期间 · '+count_title
                    mechanism += ':'+scope
                points = aligned_trace_points(pair, comparison['query_ids']) if scope=='layout_to_draw' else None
                short_evidence = None
                if short_change and not long_change and len(controls)==1 and baseline is not None:
                    evidence = [samples[key]['evidence']['runnable_detail'].get('short_evidence')
                                for key in comparison['query_ids']]
                    if all(evidence):
                        short_evidence = dict(zip(('target','baseline'),evidence,strict=True))
                findings.append(dict(kind='performance', direction='target', title=count_title,
                    mechanism=mechanism,
                    target_frame=target, baseline_frame=baseline,
                    delta_ns=delta, baseline_count_known=baseline is not None,
                    baseline_affected=comparison['control_max_wait_ns']>0, step=5,
                    execution_id=pair['execution_id'], stage_index=pair['stage_index'],
                    comparison=dict(conservative=len(controls)>1, focal_ns=focal_ns, mean_ns=mean_ns, short=short,
                                    scope=scope, trace_points=points, short_evidence=short_evidence),
                    targeted_resource_refs=comparison['query_ids'], control_frames=controls))
        file_comparison = file_io.get(('target',target), {})
        for item in file_comparison.get('comparisons', ()):
            if item['kind'] not in ('more_data', 'equal_data_longer_wait') or item['excess_wait_ns']<=0:
                continue
            chain = chains.get(target) or {}
            file_sides = [item['focal'], *item['controls']]
            if any(left<episode['end_ns'] and episode['start_ns']<right
                   for file, scope in zip(file_sides,chain.get('sides', ()))
                   for left,right in scope['intervals'] for episode in file.get('episodes', ())):
                continue  # The file witness remains in step five details.
            title = ('块读取量和 I/O 等待增加' if item['kind']=='more_data' else '同量块读取的 I/O 等待变长')
            scope = file_comparison['scope']
            if scope=='layout_to_draw':
                title = '布局完成到开始绘制期间 · '+title
            points = aligned_trace_points(pair, file_comparison['query_ids']) if scope=='layout_to_draw' else None
            findings.append(dict(kind='performance', direction='target', title=item['path']+' '+title,
                mechanism='file-io:'+item['kind']+':'+item['path']+':'+scope, target_frame=target, baseline_frame=baseline,
                delta_ns=item['excess_wait_ns'], baseline_count_known=baseline is not None,
                baseline_affected=True, step=5, execution_id=pair['execution_id'], stage_index=pair['stage_index'],
                comparison=dict(conservative=True, focal_ns=item['focal']['wait_ns'],
                                mean_ns=item['control_mean_wait_ns'], focal_bytes=item['focal']['request_bytes'],
                                candidate_bytes=[row['request_bytes'] for row in item['controls']],scope=scope,
                                trace_points=points),
                control_frames=controls,targeted_resource_refs=file_comparison['query_ids']))
    linked = defaultdict(set)
    for pair in (targeted or {}).get('pairs', ()):
        for frame in [pair['focal'], *pair['candidates']]:
            for interval in (frame or {}).get('intervals', ()):
                query = interval.get('query_id')
                sample = samples.get(query, {})
                if sample.get('status')!='observed' or sample.get('layer')=='host_or_guest_unresolved':
                    continue
                evidence = interval.get('evidence_refs') or {}
                key = (pair['observation_id'],evidence.get('phase'),evidence.get('state'),evidence.get('name'))
                linked[key].add(query)
    for finding in findings:
        if finding['mechanism'].startswith('exclusive-work:'):
            _,phase,state,name = finding['mechanism'].split(':',3)
            focal = finding['target_frame'] if finding['direction']=='target' else finding['baseline_frame']
            if links := linked.get((focal,phase,state,name)):
                finding['targeted_resource_refs'] = sorted(links)
    if targeted:
        findings.extend(targeted_findings(targeted,admitted))
    return pairs, findings


def test_executions(samples):
    """Compare only execution IDs observed on both sides, keeping each pair together."""
    by_side = {side: {r['execution_id']: r['jank'] for r in samples if r['side'] == side}
               for side in _SIDES}
    shared = sorted(by_side['target'].keys() & by_side['baseline'].keys())
    if not shared:
        return dict(status='no_shared_executions')
    if len(shared) < 2:
        return dict(status='insufficient_comparable_executions')
    try:
        from scipy.stats import permutation_test
    except ImportError:
        return dict(status='scipy_unavailable', method='paired_permutation')
    target, baseline = ([by_side[side][execution] for execution in shared] for side in _SIDES)
    resamples = 9999
    exact = (1 << len(shared)) <= resamples
    result = permutation_test((target, baseline), lambda a, b: sum(a)/len(a)-sum(b)/len(b),
        permutation_type='samples', alternative='two-sided', n_resamples=resamples, vectorized=False,
        random_state=0)
    return dict(status='measured', method='paired_permutation', exact=exact,
                resamples=int(result.null_distribution.size), effect_frames_per_execution=float(result.statistic),
                p_value=float(result.pvalue), execution_counts={side: len(shared) for side in _SIDES})


def adjust_tests(packets):
    measured = sorted((p['test'] for p in packets if p['test']['status']=='measured'),
                      key=lambda test: test['p_value'])
    correction = 0.0
    for remaining, test in zip(range(len(measured), 0, -1), measured):
        correction = max(correction, min(1.0, test['p_value']*remaining))
        test.update(holm_p_value=correction, family_size=len(measured))


def _operation_bounds(plan, operation):
    if getattr(plan, 'admitted_ranges', None) is not None:
        return plan.admitted_ranges
    declared = defaultdict(set)
    for scope in plan.operation_scopes:
        if (scope.get('test_case_name') != operation['test_scene_name']
                or scope.get('operation_name') != operation['atom_scene_operation']
                or scope.get('time_domain') not in ('trace', 'absolute')):
            continue
        start, end = scope.get('start_us'), scope.get('end_us')
        if (type(start) in (int, float) and type(end) in (int, float) and
                0 <= start < end and start == int(start) and end == int(end)):
            key = (scope.get('source_id'), scope.get('side'),
                   str(scope.get('test_case_execution_id')), scope.get('data_directory'))
            declared[key].add((int(start)*1000, int(end)*1000))
    bounds = {}
    for sid, source in plan.sources.items():
        side, execution = source.get('side'), source.get('test_case_execution_id')
        if side not in _SIDES or not execution or source.get('test_case_name') != operation['test_scene_name']:
            continue
        roots = (sid, None)
        directories = (source.get('data_directory'), None)
        spans = set().union(*(declared.get((scope_id, side, str(execution), directory), ())
                              for scope_id in roots for directory in directories))
        if len(spans) == 1:
            bounds[sid] = next(iter(spans))
    return bounds


def _measure_phase_references(context, operation, inputs, selected, check):
    windows_by_source = defaultdict(list)
    for index, reference in enumerate(selected):
        for side in _SIDES:
            window = reference[side]
            windows_by_source[window['source_id'], reference.get('stage_key')].append(dict(window,id=f'{index}-{side}'))
    measured = {}
    reads = 0
    for (source_id, stage_key), windows in windows_by_source.items():
        check()
        try:
            with inputs.borrow([source_id], check) as prepared:
                reads += 1
                receipt = investigate_capture(prepared[source_id],context.manifest['config'],operation['app_name'],
                    min(w['start_ns'] for w in windows),max(w['end_ns'] for w in windows),context.run,
                    frames=[],windows=windows,**({'bounded': True} if stage_key is not None else {}),
                    cancelled=lambda: (check() or False),source_inputs=inputs)
        except native_unit.NativeUnitCancelled:
            raise
        except (ValueError,OSError,RuntimeError):
            check()
            continue
        if receipt['status']!='measured' or (receipt.get('trace_integrity') or {}).get('status')=='loss_observed':
            continue
        returned = {row['id']:row for row in receipt['reference_windows']}
        for window in windows:
            observation = returned.get(window['id'])
            if observation is not None:
                measured[window['id']] = window_measurement(window,observation)
    for index, reference in enumerate(selected):
        target, baseline = (measured.get(f'{index}-{side}') for side in _SIDES)
        reference['evidence'] = (compare_windows(target,baseline,cancelled=lambda: (check() or False),inputs=inputs)
                                 if target is not None and baseline is not None else dict(status='incomplete_scheduler'))
    return reads


def build(context, plan, operation, check):
    if operation.get('has_baseline') is False:
        return None
    known = _operation_bounds(plan, operation)
    stages = getattr(plan, 'admitted_stages', None)
    scan_windows = ([(sid, span, (stage['execution_id'], stage['index']))
                     for stage in stages for sid, span in stage['windows'].items()]
                    if stages is not None else [(sid, span, None) for sid, span in known.items()])
    frame_rows = []
    pending = defaultdict(list)
    normal_pairs = {}
    detectors = defaultdict(list)
    seen = set()
    platforms = {}
    for row in plan.rows.values():
        check()
        side, source_id = row.get('side'), row.get('source_id')
        if (row.get('metric_kind') != 'jank' or side not in _SIDES or
                side != plan.sources.get(source_id, {}).get('side')):
            continue
        count = row.get('count', 1)
        key = (side, source_id, row['observation_id'])
        if key in seen or not count:
            continue
        seen.add(key)
        frame_id = (row.get('frame_metrics') or {}).get('vsync_id')
        item = dict(observation_id=row['observation_id'], source_id=source_id, side=side,
                    frame_id=frame_id, count=count, thread_id=row.get('thread_id'),
                    execution_id=plan.sources[source_id].get('test_case_execution_id'),
                    start_ns=row['start_ns'], end_ns=row['end_ns'],
                    saved_causes=row.get('conclusions', []), status='investigation_incomplete')
        frame_rows.append(item)
        platforms[source_id] = _platform(plan.sources[source_id], row.get('scope') or {})
        paired = verified_saved_differences(row, plan.sources)
        if paired:
            item['paired_causes'] = paired
        if side == 'target' and (baseline := _strict_normal_baseline(row, plan.sources)):
            normal_pairs[item['observation_id']] = baseline
        accepted = verified_saved_causes(row)
        if accepted:
            item.update(status='reused_verified', verified_causes=accepted)
        elif source_id not in known or type(frame_id) is not int or type(item['thread_id']) is not int:
            item['reason'] = 'operation_scope_or_frame_identity_unavailable'
        else:
            pending[source_id].append(item)

    # Only independent, fully identified captures with one saved operation
    # window can provide a same-offset reference.
    executions = Counter((plan.sources[sid]['side'],plan.sources[sid].get('test_case_execution_id')) for sid in known)
    hashes = Counter(plan.sources[sid].get('sha256') for sid in known)
    roster = {sid for sid in known if plan.sources[sid].get('sha256') and hashes[plan.sources[sid]['sha256']]==1
              and executions[plan.sources[sid]['side'],plan.sources[sid]['test_case_execution_id']]==1}
    fresh = {(item['source_id'],item['thread_id'],item['frame_id'],item['start_ns']):item['observation_id']
             for items in pending.values() for item in items if item['side']=='target' and not item.get('paired_causes')}
    if not fresh or {plan.sources[sid]['side'] for sid in roster}!=set(_SIDES):
        roster.clear()
    detector_sources = {item['source_id'] for item in frame_rows if item['observation_id'] in normal_pairs}
    detector_sources.update(baseline['source_id'] for baseline in normal_pairs.values())
    requested = [(sid, span, stage_key, [item for item in pending.get(sid, ())
                  if span[0] <= item['start_ns'] < item['end_ns'] <= span[1]])
                 for sid, span, stage_key in scan_windows
                 if sid in pending or sid in roster or sid in detector_sources]
    phase_captures = []
    reads = 0
    inputs = getattr(plan,'source_inputs',None)
    if requested:
        inputs = inputs or SummarySourceInputs(context.run, context.manifest,
            getattr(context, 'source_lifecycle', None), compute_admission=getattr(context, 'compute_admission', None))
        for source_id, span, stage_key, items in requested:
            check()
            try:
                with inputs.borrow([source_id], check) as prepared:
                    reads += 1
                    source = dict(plan.sources[source_id], **prepared[source_id])
                    receipt = investigate_capture(source, context.manifest['config'],
                        operation['app_name'], *span, context.run,
                        frames=[dict(thread_id=x['thread_id'], frame_id=x['frame_id']) for x in items],
                        **({'bounded': True} if stages is not None else {}),
                        cancelled=lambda: (check() or False),source_inputs=inputs)
            except native_unit.NativeUnitCancelled:
                raise
            except (ValueError, OSError, RuntimeError) as error:
                check()
                receipt = dict(status='investigation_incomplete', reason=str(error))
            found = defaultdict(list)
            integrity = receipt.get('trace_integrity') or {}
            for sequence in receipt.get('sequences', ()):
                if integrity.get('status') != 'loss_observed' and receipt.get('scan_complete') is True:
                    for fact in sequence.get('detector_rows', ()):
                        detectors[source_id, sequence['thread_id'], fact['frame_id'], fact['frame_end_ns']].append(fact)
                for frame in sequence.get('investigations', ()):
                    found[sequence['thread_id'], frame['frame_id'], frame['frame_end_ns']].append(frame)
            if (source_id in roster and receipt['status']=='measured' and receipt.get('scan_complete') is True
                    and integrity.get('status')!='loss_observed'):
                by_platform = defaultdict(list)
                for sequence in receipt['sequences']:
                    platforms_in_thread = defaultdict(list)
                    for frame in sequence['frames']:
                        platforms_in_thread[frame[6]].append(frame)
                    for platform, frames in platforms_in_thread.items():
                        by_platform[platform].append((sequence['thread_id'],frames))
                start,end = span
                source = plan.sources[source_id]
                for platform, sequences in by_platform.items():
                    if len(sequences)!=1:continue
                    thread, frames = sequences[0]
                    phase_captures.append(dict(source_id=source_id,side=source['side'],
                        execution_id=str(source['test_case_execution_id']),thread_id=thread,frame_platform=platform,
                        stage_key=stage_key,
                        start_ns=start,end_ns=end,frames=frames))
            for item in items:
                matches = found[item['thread_id'], item['frame_id'], item['end_ns']]
                if receipt['status'] == 'measured' and len(matches) == 1 and integrity.get('status') != 'loss_observed':
                    item['trace'] = trace_record(matches[0])
                    item['status'] = item['trace']['status']
                else:
                    item['reason'] = receipt.get('reason') or ('trace_loss_observed' if
                        integrity.get('status') == 'loss_observed' else 'exact_frame_not_uniquely_observed')

    selected = []
    if {capture['side'] for capture in phase_captures}==set(_SIDES):
        cohorts = defaultdict(list)
        for capture in phase_captures:
            cohort = (capture['execution_id'] if getattr(plan,'admitted_ranges',None) is not None else None,
                      capture['stage_key'])
            cohorts[cohort].append(capture)
        references = ((stage_key, reference) for (_, stage_key), captures in cohorts.items()
                      if {capture['side'] for capture in captures}==set(_SIDES)
                      for reference in phase_references(captures,cancelled=lambda: (check() or False),inputs=inputs))
        for stage_key, reference in references:
            target = reference['target']
            identity = fresh.get((target['source_id'],target['thread_id'],reference['frame_id'],reference['frame_start_ns']))
            if identity is not None:
                selected.append(dict(reference,observation_id=identity,
                    **({'stage_key': stage_key} if stage_key is not None else {}),
                    target_execution=plan.sources[target['source_id']]['test_case_execution_id'],
                    baseline_execution=plan.sources[reference['baseline']['source_id']]['test_case_execution_id']))
        reads += _measure_phase_references(context,operation,inputs,selected,check)
    by_observation = {row['observation_id']: row for row in frame_rows}
    phase_observations = []
    for reference in selected:
        evidence = reference['evidence']
        if evidence['status'] != 'measured':
            continue
        identity = reference['observation_id']
        trace = by_observation[identity].get('trace') or {}
        target, baseline = (evidence[side] for side in _SIDES)
        measured_points = {point['name'] for point in target['slices'] if point['running_ns']>0}
        phase_observations.append(dict(observation_id=identity,
            target_class_ns=(target.get('art') or {}).get('class_descriptor_exclusive_running_ns'),
            baseline_class_ns=(baseline.get('art') or {}).get('class_descriptor_exclusive_running_ns'),
            baseline_unmeasured_ns=baseline['unmeasured_ns'],
            pre_frame_classes=[dict(name=point['name'], running_ns=point['running_ns'])
                               for point in (trace.get('before_frame') or {}).get('operation_state_slices', ())
                               if point.get('art_class_descriptor') and point['name'] in measured_points],
            callback_to_frame_ns=trace.get('on_vsync_to_frame_ns'),
            drawing_gap_ns=reference['drawing_gap_ns'], baseline_gap_ns=reference['baseline_gap_ns'],
            has_state_increase=int(bool(evidence.get('state'))),
            has_named_increase=int(bool(evidence.get('increases')))))
    execute = uncached_summary_executor(inputs)
    phase_investigation = execute(dict(schema='native-operation-evidence-comparison-request/1',
        phase_observations=phase_observations), cancelled=lambda: (check() or False)) if phase_observations else {}
    pair_facts = []
    for item in frame_rows:
        observed = detectors[item['source_id'], item['thread_id'], item['frame_id'], item['end_ns']]
        if len(observed) == 1 and not observed[0].get('status'):
            item['detector'] = observed[0]
        baseline = normal_pairs.get(item['observation_id'])
        if baseline is None or 'detector' not in item:
            continue
        prior = detectors[baseline['source_id'], baseline.get('thread_id'), baseline.get('vsync_id'), baseline.get('end_ns')]
        if len(prior) == 1 and not prior[0].get('status'):
            pair_facts.append(dict(observation_id=item['observation_id'], target=item['detector'],
                baseline=prior[0], baseline_source_id=baseline['source_id'],
                baseline_observation_id=baseline.get('observation_id')))
    crossings = execute(dict(schema='native-operation-evidence-comparison-request/1',
        threshold_pairs=pair_facts), cancelled=lambda: (check() or False))['crossings'] if pair_facts else []
    reported = dict(target=operation.get('target_count'), baseline=operation.get('baseline_count'))
    balance = reconciliation(frame_rows, reported)
    test = dict(status='comparable_execution_census_unavailable')
    samples = []
    if stages is None and operation.get('count_comparison_available') and balance['balances'] and known and all(
            item['source_id'] in known for item in frame_rows):
        sample_platforms = {platforms.get(sid) or _platform(plan.sources[sid], {}) for sid in known}
        captures = {plan.sources[sid].get('sha256') for sid in known}
        executions = {(plan.sources[sid]['side'], plan.sources[sid].get('test_case_execution_id'))
                      for sid in known}
        if len(sample_platforms) == 1 and None not in sample_platforms and None not in captures and all(
                execution for _, execution in executions) and (
                len(captures) == len(executions) == len(known)):
            common_ns = min(end-start for start,end in known.values())
            per_source = Counter()
            for item in frame_rows:
                start, _ = known[item['source_id']]
                if start <= item['start_ns'] < start+common_ns:
                    per_source[item['source_id']] += item['count']
            samples = [dict(side=plan.sources[sid]['side'], source_id=sid, jank=per_source[sid],
                            execution_id=plan.sources[sid]['test_case_execution_id'],
                            common_window_ns=common_ns) for sid in known]
            test = test_executions(samples)
    return dict(schema=SCHEMA, frames=frame_rows, reconciliation=balance,
                trace_reads=reads, samples=samples, test=test, phase_references=selected,
                phase_investigation=phase_investigation, threshold_crossings=crossings,
                strict_normal_pair_count=len(normal_pairs))


def _strict_normal_baseline(row, sources):
    comparison, baseline = row.get('comparison') or {}, row.get('baseline') or {}
    if ((comparison.get('matched') or comparison.get('reference_only'))
            and baseline.get('frame_status') == 'normal'):
        execution = sources[row['source_id']].get('test_case_execution_id')
        source = sources.get(baseline.get('source_id'), {})
        if execution and source.get('side') == 'baseline' and source.get('test_case_execution_id') == execution:
            return baseline


def saved_summary_frames(plan):
    frames = []
    for row in plan.rows.values():
        if row.get('side') != 'target' or row.get('metric_kind') != 'jank':
            continue
        paired = verified_saved_differences(row, plan.sources)
        transition = None
        if baseline := _strict_normal_baseline(row, plan.sources):
            target_ms = (row.get('frame_metrics') or {}).get('frame_duration_ms')
            baseline_ms = baseline.get('frame_duration_ms')
            if target_ms is not None and baseline_ms is not None:
                transition = target_ms - baseline_ms
        if paired or transition is not None:
            frames.append(dict(side='target', observation_id=row['observation_id'],
                               paired_causes=paired, normal_to_jank_ms=transition))
    return frames


def saved_mechanism_frames(plan, saved_frames):
    """Attach only the already verified paired contributions to saved scope rows."""
    paired = {row['observation_id']:row['paired_causes'] for row in saved_frames if row['paired_causes']}
    return tuple(dict(row,paired_causes=paired[identity]) if identity in paired else row
                 for identity,row in plan.rows.items())


def _mechanism_comparison_facts(groups):
    facts, detail = [], []
    for group in groups:
        if group['direction']!='target_increase' or group['evidence_level']!='admitted_attribution':
            continue
        pairs = []
        for frame in group['frame_members']:
            evidence = [row for row in frame['evidence'] if row.get('baseline_source_id') and
                        row.get('baseline_observation_id') and row.get('contribution_delta_ns',0)>0]
            if evidence:
                pairs.append(max(evidence,key=lambda row:row['contribution_delta_ns']))
        if not pairs:
            continue
        label = escape(group['title'])
        count = len(pairs)
        deltas = [row['contribution_delta_ns'] for row in pairs]
        scope = '帧线程' if group['attribution_scope']=='frame_thread' else '已保存的归因范围'
        environment = {'aosp':'安卓','harmony':'鸿蒙','guest':'卓易通客体','host':'宿主'}.get(group.get('environment'))
        if environment:
            scope = environment+scope
        if worth_highlight(count,max(deltas)):
            facts.append(fact_html(f'<li><strong>{label}</strong>。{count} 个目标丢帧在{scope}内的已核实配对中，'
                                   f'代表记录贡献分别比各自基线多 {_range_ms(deltas)}。</li>',
                                   'mechanism-paired',count))
        measurements = []
        for row in pairs:
            target_ref = f'{row["source_id"]} / {row["observation_id"]}'
            baseline_ref = f'{row["baseline_source_id"]} / {row["baseline_observation_id"]}'
            measurements.append(f'<li>目标 {row["target_contribution_ns"]/1e6:.3f} ms，'
                                f'基线 {row["baseline_contribution_ns"]/1e6:.3f} ms，'
                                f'差值 {row["contribution_delta_ns"]/1e6:+.3f} ms。'
                                f'目标 <code>{escape(target_ref)}</code>，基线 <code>{escape(baseline_ref)}</code>。</li>')
        detail.append(f'<details><summary>{label} · {count} 帧</summary><ul>{"".join(measurements)}</ul></details>')
    return facts, ''.join(detail)


def _range_ms(values):
    values = sorted(values)
    first, last = values[0]/1e6, values[-1]/1e6
    return f'{first:.2f} ms' if first == last else f'{first:.2f}–{last:.2f} ms'


def _ipc_server_prose(example, increases, details):
    representative = details.get(example)
    if not representative:
        return '', []
    points = representative['points']
    relayout = any(p.startswith('relayoutWindow: ') for p in points)
    owner = escape(representative['service'])
    opening = (f'主线程同步等待 <code>{owner}</code> 完成窗口布局更新（<code>relayoutWindow</code>）并回复。'
               if relayout else f'调用方同步等待 <code>{owner}</code> 的 Binder 回复。')
    work = []
    issues = []
    point = 'performSurfacePlacement' if relayout else max(
        (name for name in points if points[name][0] > points[name][1]),
        key=lambda name: points[name][0]-points[name][1], default=None)
    if point in points and points[point][0] > points[point][1]:
        measured = [details[frame]['points'][point] for _, _, _, _, frame in increases
                    if frame in details and point in details[frame]['points']
                    and details[frame]['points'][point][0] > details[frame]['points'][point][1]]
        total = sum(target-baseline for target, baseline in measured)
        name = f'窗口表面更新（<code>{point}</code>）' if relayout else f'<code>{escape(point)}</code>'
        work.append(f'{len(measured)} 帧的{name}累计多占 CPU {total/1e6:.3f} ms。')
        target, baseline = points[point]
        line = f'代表帧该点位 CPU 从 {baseline/1e6:.3f} ms 增至 {target/1e6:.3f} ms'
        if relayout and 'applySurfaceChanges' in points:
            change = points['applySurfaceChanges']
            if change[0] > change[1]:
                line += f'，其中应用表面变更（<code>applySurfaceChanges</code>）多 {(change[0]-change[1])/1e6:.3f} ms'
                if 'performLayout' in points:
                    layout = points['performLayout']
                    if layout[0] > layout[1]:
                        line += f'（内含布局 <code>performLayout</code> 多 {(layout[0]-layout[1])/1e6:.3f} ms）'
        work.append(line + '。')
        if relayout and (dispatch := representative.get('dispatch_running_ns')):
            work.append(f'该目标帧还记录到待处理事件派发（<code>dispatchPendingEvents1</code>）占用 CPU {dispatch/1e6:.3f} ms。')
        title = '窗口表面更新更耗 CPU' if relayout else f'{name} 更耗 CPU'
        issues.append((title, ''.join(work)))
    blocks = [(observation, frame, b) for frame, _, _, _, observation in increases
              if observation in details for b in details[observation]['blocked']]
    if blocks:
        total = sum(b['end_ns']-b['start_ns'] for _, _, b in blocks)
        _, longest_frame, longest = max(blocks, key=lambda item:item[2]['end_ns']-item[2]['start_ns'])
        callers = sorted({b['caller'].split('+', 1)[0] for _, _, b in blocks if b.get('caller')})
        names = '、'.join(f'<code>{escape(name)}</code>' for name in callers)
        title = '服务线程在回复前阻塞'
        line = f'{len({observation for observation, _, _ in blocks})} 帧的服务线程在发回复前累计阻塞 {total/1e6:.3f} ms'
        line += '，这些请求的基线对应服务区间未见同类阻塞'
        if names:
            action = 'Binder 缓冲区分配或填充' if all(name.startswith('binderfs_mem_') for name in callers) else '内核阻塞'
            if action != '内核阻塞':
                title = 'Binder 回复前出现缓冲区阻塞'
            line += f'。{action}点位为 {names}'
        line += f'。目标帧 {longest_frame} 阻塞 {(longest["end_ns"]-longest["start_ns"])/1e6:.3f} ms'
        if longest.get('waker'):
            line += f'，由 <code>{escape(longest["waker"])}</code> 唤醒'
            if prior := longest.get('waker_recent_block'):
                line += f'，该线程在此期间也曾阻塞，由 <code>{escape(prior["waker"])}</code> 唤醒'
        issues.append((title, line + '。Trace 尚未确认阻塞资源由谁持有。'))
    elif representative.get('target_blocked') and representative.get('baseline_blocked'):
        target, baseline = (sum(item['end_ns']-item['start_ns'] for item in representative[key])
                            for key in ('target_blocked','baseline_blocked'))
        if target>baseline:
            issues.append(('服务线程在回复前阻塞变长',
                           f'代表调用的阻塞从 {baseline/1e6:.3f} ms 增至 {target/1e6:.3f} ms。'))
    states = representative.get('states') or {}
    if states and not issues:
        labels = {'running_ns': '执行', 'runnable_ns': '等 CPU', 'sleep_ns': '休眠', 'blocked_ns': '不可中断等待'}
        changes = [(a-b, name, a, b) for name, (a,b) in states.items() if a>b]
        if changes:
            _, name, a, b = max(changes)
            label = labels[name]
            issues.append((f'服务线程在回复前{label}时间增加',
                           f'代表调用从 {b/1e6:.3f} ms 增至 {a/1e6:.3f} ms。'))
    nested = representative.get('target_nested_ipc')
    if nested:
        other = representative.get('baseline_nested_ipc')
        detail = f'代表调用的服务线程在回复前，有 {nested["observed_wait_ns"]/1e6:.3f} ms 阻塞对应到下游 Binder 回复。'
        names = sorted({episode['service'] for episode in nested['episodes'] if episode['service']})
        if names:
            services = '、'.join(f'<code>{escape(name)}</code>' for name in names)
            detail += f'观察到的下游服务为 {services}。'
        if other:
            detail += f'基线观测到 {other["observed_wait_ns"]/1e6:.3f} ms。'
        else:
            detail += '基线的下游等待未核实。'
        issues.append(('服务线程同步等待下游 Binder 回复', detail))
    return opening, issues


def _paired_ipc_highlights(ledger):
    """Summarize every measured IPC change, retaining the pair or candidate scope."""
    transitions = dict(ledger['transitions']['target_only_jank'])
    frame_ids = {row['identity']:row['frame_id'] for row in ledger.get('frames', ())}
    groups = defaultdict(dict)
    server_details = defaultdict(dict)
    paired_details = defaultdict(dict)
    ambiguous = set()
    for row in ledger['dependency_waits']:
        if row['side']!='target':
            continue
        crossing=row.get('crossing_pair')
        if crossing and transitions.get(crossing[0])!=crossing[1]:
            continue
        target=crossing[0] if crossing else row['observation_id']
        scope='transition' if crossing else 'other'
        for call in row.get('comparisons', ()):
            if call['family']!='ipc' or call['status']!='measured' or not call['candidates']:
                continue
            key = call['phase'],call['identity'],scope if len(call['candidates'])==1 else 'group'
            control = frame_ids.get(crossing[1]) if crossing else None
            measure = (row['frame_id'],call['metrics']['client_wait_ns']['delta_ns'],
                       call['metrics']['service_ns']['delta_ns'],control,target)
            previous = groups[key].setdefault(target,measure)
            if previous!=measure:
                ambiguous.add((key,target))
            if detail := call.get('server_comparison'):
                server_details[key][target] = detail
            elif details := call.get('server_pairings'):
                paired_details[key][target] = details, row.get('candidate_frames', ())
    highlights = []
    for key,by_frame in groups.items():
        phase,identity,scope = key
        facts = [value for target,value in by_frame.items() if (key,target) not in ambiguous]
        increases = [value for value in facts if value[1]>0]
        decreases = [value for value in facts if value[1]<0]
        if not increases:
            continue
        example,wait,service,control,observation = max(increases,key=lambda value:(value[1],value[0]))
        total = sum(value[1] for value in increases)
        quicker = -sum(value[1] for value in decreases)
        label = identity.removeprefix('transact[').removesuffix(']')
        phase_label = '绘制前' if phase=='before_frame' else '帧内'
        scope_name={'transition':'基线正常、目标丢帧的配对','other':'已核对的调用参照',
                    'group':'基线候选组，时长差按候选上界'}[scope]
        opening, issues = _ipc_server_prose(observation, increases, server_details[key])
        reference = ''
        if not issues and observation in paired_details[key]:
            details, frames = paired_details[key][observation]
            matched = [(entry, entry['comparison']['client_wait_ns']) for entry in details]
            longer = [(entry,a,b) for entry,(a,b) in matched if a>b]
            if longer:
                entry,a,b = max(longer,key=lambda item:item[1]-item[2])
                pair = entry['comparison']
                index = entry['candidate_index']
                site = f'（<code>{escape(entry["call_site"])}</code>）' if entry.get('call_site') else ''
                candidate = f'基线帧 {frames[index]}' if index<len(frames) else '其对应基线调用'
                reference = (f'代表帧核实 {len(matched)} 项调用与候选的对应关系。'
                          f'其中同一调用位置{site}对照{candidate}多等 {(a-b)/1e6:.3f} ms。')
                gains = [(x-y,name) for name,(x,y) in pair['points'].items() if x>y]
                if gains:
                    delta,name = max(gains)
                    reference += f'服务端 <code>{escape(name)}</code> 多占 CPU {delta/1e6:.3f} ms。'
        title = ('窗口服务调用等待变长' if label.startswith('android.view.IWindowSession:')
                 else f'{phase_label}系统服务调用等待变长')
        html = (f'<li data-conclusion-kind="paired-ipc"><strong>{title}。</strong>{opening}<code>{escape(label)}</code> '
                f'{scope_name}中，核实 {len(facts)} 个目标样本，{len(increases)} 个多等，累计多 {total/1e6:.3f} ms。')
        if decreases:
            html += f'另有 {len(decreases)} 个合计少等 {quicker/1e6:.3f} ms。'
        if example is not None:
            sample = f'目标帧 {example}' if control is None else f'目标帧 {example} 对基线帧 {control}'
            html += f'例如{sample}，调用方多等 {wait/1e6:.3f} ms'
            if service>0:
                html += f'，服务端从接收请求到发出回复多 {service/1e6:.3f} ms'
            html += '。'
        if issues:
            html += ''.join(f'<div class="summary-subproblem"><strong>{heading}</strong><p>{detail}</p></div>'
                            for heading, detail in issues)
        else:
            html += reference or ('<details><summary>服务端证据范围</summary>'
                '<p>Trace 仅核实到请求和回复，服务端变慢的具体原因待核实。</p></details>')
        html += '</li>'
        note = (opening + f'{scope_name}中 {len(increases)} 个目标样本多等 {total/1e6:.3f} ms。'
                f'目标帧 {example} 多等 {wait/1e6:.3f} ms'
                + (f'，其中服务端从接收请求到回复多用 {service/1e6:.3f} ms' if service>0 else '') + '。'
                + reference + ''.join(f'\n{heading}。{detail}' for heading, detail in issues))
        note = unescape(re.sub(r'</?code>', '', note))
        highlights.append(Candidate('paired-ipc',len(increases),None,total,html,metric=scope,
                                    label=f'{phase_label} {label} 调用等待差异',evidence_note=note,
                                    frames=frozenset(target for target,value in by_frame.items()
                                                     if (key,target) not in ambiguous and value[1]>0)))
    return highlights


def _worker_dependency_highlights(ledger):
    frames = {row['identity']:row['frame_id'] for row in ledger['frames']}
    by_role = defaultdict(dict)
    for row in ledger['dependency_waits']:
        if row['side']!='target':
            continue
        for entry in row.get('worker_dependencies', ()):
            if entry['status']!='measured':
                continue
            focus = entry['focal']
            controls = entry['candidates']
            current = focus['end_ns']-focus['start_ns']
            baseline = max(item['end_ns']-item['start_ns'] for item in controls)
            if current>baseline:
                by_role[entry['family'],entry['identity']].setdefault(
                    row['observation_id'],(current-baseline,current,baseline,focus,controls))
    highlights = []
    for (family,name),rows in by_role.items():
        total = sum(item[0] for item in rows.values())
        if not worth_highlight(len(rows),total):
            continue
        identity, (_,current,baseline,focus,controls) = max(rows.items(),key=lambda item:item[1][0])
        title = f'等待{"锁 " if family=="lock" else "任务 "}<code>{escape(name)}</code> 变长'
        text = (f'{len(rows)} 个目标丢帧样本累计多等 {total/1e6:.3f} ms。'
                f'例如目标帧 {frames.get(identity, "待核实")}，'
                f'等待从 {baseline/1e6:.3f} ms 增至 {current/1e6:.3f} ms，'
                f'执行方为 <code>{escape(focus["worker"])}</code>。')
        if all(item['worker']==focus['worker'] for item in controls):
            changes = [(focus['states_ns'][key]-max(c['states_ns'][key] for c in controls),label)
                       for key,label in (('running','执行'),('runnable','等 CPU'),('sleep','休眠'),
                                         ('d','不可中断等待'),('io','I/O 等待'))]
            if (delta := max(changes)[0])>0:
                _, label = max(changes)
                text += f'该线程在等待区间内{label}多 {delta/1e6:.3f} ms。'
        else:
            names = '、'.join(escape(item) for item in sorted({c['worker'] for c in controls}))
            text += f'基线执行方为 <code>{names}</code>，按各自线程事实计量。'
        highlights.append(Candidate('worker-dependency',len(rows),None,total,
            f'<li><strong>{title}。</strong>{text}</li>',frames=frozenset(rows),label=name))
    return highlights


def frame_cpu_evidence(work, *, targeted=None, inventory=()):
    """Project native Running comparisons and exact shared-point scheduler receipts."""
    samples = (targeted or {}).get('samples', {})
    shared = (targeted or {}).get('shared_cpu', {})
    rows = {}
    for item in (work or {}).get('rows', ()):
        if item['side']!='target' or not item.get('focal'):
            continue
        focal = item['focal']
        key = tuple(focal.get(k) for k in ('source_id', 'thread_id', 'start_ns', 'end_ns'))
        candidates = item['candidates']
        row = dict(frame_id=item['frame_id'], execution_id=item['execution_id'], basis=item['decision'],
                   candidates=[candidate['frame_id'] for candidate in candidates],
                   baseline_states=[candidate.get('state') for candidate in candidates],
                   gaps=item.get('gaps', ()), identity=item['observation_id'])
        if candidates:
            comparison = (item.get('comparison') or {}).get('in_frame', {})
            total = comparison.get('scheduler', {}).get('running_ns', {})
            windows = [(frame.get('work') or {}).get('in_frame') for frame in (focal, *candidates)]
            missing = [frame['frame_id'] for frame, window in zip((focal, *candidates), windows, strict=True)
                       if not window or not window['operation_scheduler']['covered_ns'] or
                       (window.get('trace_integrity') or {}).get('status')=='loss_observed']
            if not missing and total.get('sample_count')==len(candidates):
                row['running'] = total
                row['uncovered_ns'] = [window['end_ns']-window['start_ns']-
                                       window['operation_scheduler']['covered_ns'] for window in windows]
                if comparison['status']=='measured':
                    if item['decision']=='comparable_group' and not any(row['uncovered_ns'][1:]):
                        row['candidate_scheduler_ranges_ns'] = {
                            state:[measure['min_ns'],measure['max_ns']]
                            for state,measure in comparison['scheduler'].items()
                            if measure['sample_count']==len(candidates) and 'min_ns' in measure and 'max_ns' in measure}
                    row['points'] = sorted((p for p in comparison.get('work', ())
                        if p['state']=='running_ns' and p['kind']!='observed_only' and
                        p.get('sample_count')==len(candidates) and p.get('delta_ns')),
                        key=lambda p: (-abs(p['delta_ns']), p['name']))[:3]
            else:
                row['missing'] = missing
        elif item.get('point_comparisons'):
            row['basis'] = 'shared_points'
            row['candidates'] = list(dict.fromkeys(c['frame_id'] for c in item['point_comparisons']))
            points = []
            for receipt in shared.get(item['observation_id'], ()):
                side_values = []
                for window in receipt['windows']:
                    sample = samples.get(window.get('query_id'), {})
                    scheduler = (sample.get('evidence') or {}).get('scheduler', {})
                    if (sample.get('scheduler_coverage') not in ('complete', 'partial') or
                            not scheduler.get('covered_ns')):
                        side_values.append(dict(reason=sample.get('reason') or window.get('reason') or
                                                sample.get('scheduler_coverage') or 'receipt_unavailable'))
                        continue
                    missing_ns = window['end_ns']-window['start_ns']-scheduler['covered_ns']
                    side_values.append(dict(running_ns=scheduler['running_ns'],uncovered_ns=missing_ns))
                points.append(dict(receipt, values=side_values))
            row['points'] = points
        rows.setdefault(key, row)
    for frame in inventory:
        if frame['side']=='target' and frame['jank']:
            key = tuple(frame[k] for k in ('source_id', 'thread_id', 'start_ns', 'end_ns'))
            rows.setdefault(key, dict(frame_id=frame['frame_id'],execution_id=None,basis='unavailable',
                                      candidates=[],gaps=('no_verified_control',),identity=frame['identity']))
    return list(rows.values())


def baseline_jank_note(rows):
    if not any('baseline_states' in row for row in rows):
        return ''
    counts = Counter()
    for row in rows:
        states = set(row.get('baseline_states', ()))
        if row['basis']=='shared_points':
            counts['points'] += 1
        elif states=={1}:
            counts['jank'] += 1
            counts['group_jank'] += row['basis']=='comparable_group'
        elif states=={0}:
            counts['normal'] += 1
            counts['group_normal'] += row['basis']=='comparable_group'
        elif states=={0,1}:
            counts['mixed'] += 1
        else:
            counts['unknown'] += 1
    jank = f'基线也丢帧 {counts["jank"]} 帧'
    if counts['group_jank']:
        jank += f'（其中 {counts["group_jank"]} 帧的基线候选均丢帧）'
    normal = f'基线未丢帧 {counts["normal"]} 帧'
    if counts['group_normal']:
        normal += f'（其中 {counts["group_normal"]} 帧的基线候选均正常）'
    remainder = [f'{counts[key]} 帧{label}' for key,label in (
        ('mixed','的基线候选有正常帧也有丢帧'),
        ('points','能比较部分调用，整帧对应关系待核实'),
        ('unknown','的基线帧判定待核实')) if counts[key]]
    return f'按 {len(rows)} 个目标丢帧样本计，{jank}，{normal}。'+(
        '另有 '+'、'.join(remainder)+'。' if remainder else '')


def _shared_render_highlights(ledger):
    """Keep distinct waits with same-pair, same-point render work evidence."""
    shared = dict(ledger['transitions']['shared_jank'])
    crossings = dict(ledger['transitions']['target_only_jank'])
    examples = defaultdict(dict)
    groups = defaultdict(dict)
    for finding in ledger['findings']:
        if finding['direction'] != 'target':
            continue
        for record in finding['records']:
            key = record['target_frame']
            baseline_id = record['baseline_frame']
            wakes = (record.get('comparison') or {}).get('wait_wakeups', ())
            if baseline_id is None and len(wakes)>2 and all(wake and wake.get('render_work') for wake in wakes):
                target, *controls = wakes
                points={wake['render_work']['waiting_point'] for wake in wakes}
                reference=[wake['end_ns']-wake['start_ns'] for wake in controls]
                elapsed=target['end_ns']-target['start_ns']
                if len(points)==1 and worth_highlight(1,elapsed-max(reference)):
                    groups[next(iter(points))].setdefault(key,(elapsed,reference,target))
            if baseline_id is None or baseline_id not in (shared.get(key),crossings.get(key)):
                continue
            if (len(wakes)!=2 or not all(wake and wake['waker_name']=='RenderThread' for wake in wakes)
                    or not wakes[0].get('render_work')):
                continue
            target, baseline = wakes
            t, b = target['render_work'],baseline.get('render_work')
            elapsed, reference = (wake['end_ns']-wake['start_ns'] for wake in wakes)
            if (b and t['waiting_point']!=b['waiting_point']) or elapsed<=reference:
                continue
            if not worth_highlight(1,elapsed-reference):
                continue
            common = (b.get('running_points') or dict(b['points'])) if b and b['state']=='running_ns' else {}
            target_points = t.get('running_points') or (dict(t['points']) if t['state']=='running_ns' else {})
            gains = [(ns-common[name],name,ns,common[name]) for name,ns in target_points.items()
                     if name in common and ns>common[name]]
            gain=max(gains,default=(0,'',0,0))
            examples[key in crossings,t['waiting_point'],gain[1]].setdefault(
                key,(gain,elapsed,reference,target,baseline))
    highlights=[]
    for (crossing,waiting_point,name),cases in examples.items():
        representative,(gain,elapsed,reference,target,baseline)=max(cases.items(),key=lambda item:item[1][1]-item[1][2])
        delta,_,t_ns,b_ns=gain
        point=escape(waiting_point)
        scope = '基线正常、目标丢帧' if crossing else '两版均丢帧'
        body = (f'{scope}的样本中核实 {len(cases)} 对。代表目标帧 {escape(str(target["frame_id"]))} '
                f'对基线帧 {escape(str(baseline["frame_id"]))}，'
                f'等待从 {reference/1e6:.3f} ms 增到 {elapsed/1e6:.3f} ms，多 {(elapsed-reference)/1e6:.3f} ms。')
        render, control = target['render_work'], baseline.get('render_work')
        if control and render.get('scheduler_ns') and control.get('scheduler_ns'):
            states, prior = render['scheduler_ns'],control['scheduler_ns']
            changes = [(label,states.get(state,0),prior.get(state,0)) for state,label in (
                ('running_ns','执行'),('runnable_ns','等 CPU'),('sleep_ns','休眠'),
                ('blocked_ns','不可中断等待'),('io_ns','I/O 等待'))
                if states.get(state,0) or prior.get(state,0)]
            body += '等待窗内观测到 RenderThread '+ '、'.join(
                f'{label} {b/1e6:.3f} → {a/1e6:.3f} ms' for label,a,b in changes)+'。'
        if name:
            body += (f'同名点位 <code>{escape(name)}</code> 的 CPU 时间从 {b_ns/1e6:.3f} ms'
                     f' 增到 {t_ns/1e6:.3f} ms，多 {delta/1e6:.3f} ms。')
        downstream=render.get('downstream_wait') or {}
        if downstream.get('status') in ('blocker_verified','root_verified'):
            body += (f'目标 RenderThread 的休眠中，核实等待 <code>{escape(downstream["name"])}</code>'
                     f' {downstream["wait_ns"]/1e6:.3f} ms。')
        if not control:
            points = '、'.join(f'<code>{escape(p)}</code> {ns/1e6:.3f} ms'
                                for p, ns in render['points'])
            if points:
                body += f'目标 RenderThread 的主要{_RENDER_STATES[render["state"]]}点位为 {points}。'
            body += '基线缺少同口径的渲染线程明细。'
        elif (left := render.get('scheduler_ns')) and (right := control.get('scheduler_ns')) and (
                left.get('covered_ns')!=elapsed or right.get('covered_ns')!=reference):
            body += '渲染线程调度覆盖不足，剩余等待起因待核实。'
        suffix = ':render:'+waiting_point
        resource_labels = {'eligible_cpus_busy':'可运行核全忙',
            'thread_reclaim_or_compaction':'直接回收或规整','same_cpu_running_overlap':'同核中断覆盖'}
        resource = [(metric['delta_ns'],resource_labels[metric['relation']]) for row in
            ledger.get('dependency_resource_assessments',()) if row['observation_id']==representative
            and row['scope'].endswith(suffix) for dimension in row['dimensions'].values()
            if dimension['status']=='measured' for metric in dimension['metrics']
            if metric['relation'] in resource_labels and metric['delta_ns']>0]
        files = [(item['excess_wait_ns'],item['path']) for row in ledger.get('dependency_file_io',())
                 if row['observation_id']==representative and row['scope'].endswith(suffix)
                 for item in row['comparisons'] if item['excess_wait_ns']>0]
        if resource:
            duration,label=max(resource)
            body += f'渲染线程同一等待窗内，{label}比基线多 {duration/1e6:.3f} ms。'
        if files:
            duration,_=max(files)
            body += f'关联到同一文件的 I/O 等待多 {duration/1e6:.3f} ms，文件身份见差异统计。'
        html = ('<li data-conclusion-kind="shared-render-wait"><strong>'
                f'<code>{point}</code> 等 RenderThread 变长。</strong>'
                +body+'</li>')
        highlights.append(Candidate('shared-render-wait',len(cases),0 if crossing else len(cases),
                          elapsed-reference,html,frames=frozenset(cases),label=f'{waiting_point} 等 RenderThread 变长',
                          windows={key:(left['start_ns'],left['end_ns'],duration-prior)
                                   for key,(_,duration,prior,left,_) in cases.items()},
                          evidence_note=unescape(re.sub(r'</?code>','',body))))
    for point,cases in groups.items():
        elapsed,reference,target=max(cases.values(),key=lambda item:item[0]-max(item[1]))
        body=(f'{len(cases)} 个目标丢帧样本已核实渲染等待区间。代表帧 {target["frame_id"]} 等待 {elapsed/1e6:.3f} ms，'
              f'{len(reference)} 个基线候选为 {min(reference)/1e6:.3f}–{max(reference)/1e6:.3f} ms。')
        highlights.append(Candidate('shared-render-wait',len(cases),None,elapsed-max(reference),
            f'<li><strong><code>{escape(point)}</code> 等 RenderThread 变长。</strong>{body}</li>',
            frames=frozenset(cases),label=f'{point} 等 RenderThread 变长',evidence_note=body,
            windows={key:(wake['start_ns'],wake['end_ns'],duration-max(values))
                     for key,(duration,values,wake) in cases.items()}))
    return highlights


def _difference_category(mechanism):
    kind, _, detail = mechanism.partition(':')
    if kind=='native-cause':
        from .summary_framewise import ROOT_STATISTIC_SECTION_BY_ID
        identity = detail.split(':', 1)[0]
        return ROOT_STATISTIC_SECTION_BY_ID.get(identity, '其他已记录差异')
    if kind=='resource':
        return {
            'system_cpu': '调度与 CPU 供给',
            'application_cpu': '函数负载',
            'frequency_thermal': '频点、温度与限频',
            'storage_io': 'I/O 阻塞',
            'memory': '内存与 GC',
            'interrupts': '中断与软中断',
            'ipc': '系统服务与 IPC',
            'display': '渲染与呈现',
        }.get(detail.split(':',1)[0], '其他已记录差异')
    if kind=='file-io':
        return 'I/O 阻塞'
    if kind=='scheduler':
        return '调度与 CPU 供给'
    if kind=='dependency':
        return '线程依赖与等待'
    if kind=='exclusive-work':
        _, state, point = detail.split(':',2)
        if state=='runnable_ns':
            return '调度与 CPU 供给'
        if point.startswith(('Lock contention on ', 'monitor contention with owner ')):
            return '锁与同步'
        if point.startswith('transact['):
            return '系统服务与 IPC'
        return '函数负载' if state=='running_ns' else '线程依赖与等待'
    if kind=='inclusive-running':
        return '函数负载'
    return '其他已记录差异'


def _render_frame_cpu(rows):
    if not rows:
        return '', ''
    groups = {
        'retain': '一对一',
        'comparable_group': '一对多',
        'single_control': '单个同类样本',
        'shared_points': '仅共有点位',
        'unavailable': '缺少对应记录',
    }
    grouped = defaultdict(list)
    for row in rows:
        grouped[row['basis'] if row['basis'] in groups else 'unavailable'].append(row)
    def value(ns, *, delta=False):
        return '—' if ns is None else (f'{ns/1e6:+.3f}' if delta else f'{ns/1e6:.3f}')
    def cells(*values):
        return '<tr>'+''.join(f'<td>{v}</td>' for v in values)+'</tr>'
    def status(missing, reasons=()):
        if missing:
            return 'Trace 信息不足。调度未覆盖 '+ '、'.join(f'{width/1e6:.3f} ms' for width in missing)+'。'
        if 'unique_admitted_stage_unavailable' in reasons:
            return '未核实两侧共同阶段。'
        return '缺少双侧可用的调度回执。'
    coverage = '、'.join(f'{groups[k]} {len(grouped[k])} 帧' for k in groups if grouped.get(k))
    tables = []
    for kind, label in groups.items():
        if not grouped.get(kind):
            continue
        point_scope = kind=='shared_points'
        headers = ('执行', '目标帧', '基线帧', '核验区间', '目标 CPU（ms）', '基线 CPU（ms）',
                   '差额（ms）', '证据')
        table_rows = []
        for row in grouped[kind]:
            start = (escape(str(row['execution_id'] or '—')), escape(str(row['frame_id'])))
            candidates = '、'.join(escape(str(n)) for n in row['candidates']) or '—'
            if point_scope:
                for point in row.get('points', ()):
                    target, baseline = point['values']
                    a, b = target.get('running_ns'), baseline.get('running_ns')
                    missing = [x['uncovered_ns'] for x in point['values'] if x.get('uncovered_ns')]
                    exact = a is not None and b is not None and not missing
                    evidence = '仅此点位，整帧对应待核实。' if exact else status(missing)
                    if not exact and any(x.get('reason')=='trace_loss' for x in point['values']):
                        evidence = 'Trace 记录了采集丢失。'
                    table_rows.append(cells(*start, escape(str(point['frame_id'])),
                        f'<code>{escape(point["point"])}</code>',value(a),value(b),
                        value(a-b if exact else None,delta=True),evidence))
                if not row.get('points'):
                    table_rows.append(cells(*start,candidates,'共有点位','—','—','—','缺少点位内的调度回执。'))
                continue
            total = row.get('running', {})
            missing = row.get('uncovered_ns')
            exact = missing is not None and not any(missing)
            evidence = '完整覆盖。' if exact else status([],row['gaps'])
            if missing and any(missing):
                evidence = (f'调度覆盖缺口。目标 {value(missing[0])} ms，基线各帧 '
                            +'、'.join(value(n) for n in missing[1:])+' ms。时长为已观测值。')
            elif row.get('missing'):
                evidence += '缺少可用回执的帧为 '+'、'.join(escape(str(n)) for n in row['missing'])+'。'
            if row.get('points'):
                evidence += ' '.join(f'<code>{escape(p["name"])}</code> {value(p["delta_ns"],delta=True)} ms。'
                                     for p in row['points'])
            base = ('均值 '+value(total['mean_ns'])+f'（{len(row["candidates"])} 帧）'
                    if 'mean_ns' in total and kind=='comparable_group' else value(total.get('mean_ns')))
            table_rows.append(cells(*start,candidates,'应用绘帧区间' if row['candidates'] else '待核实',
                value(total.get('focal_ns')),base,value(total.get('delta_ns') if exact else None,delta=True),evidence))
        tables.append(f'<details><summary>{label} · {len(grouped[kind])} 帧</summary><table><thead><tr>'
            +''.join(f'<th scope="col">{heading}</th>' for heading in headers)+'</tr></thead><tbody>'
            +''.join(table_rows)+'</tbody></table></details>')
    note = f'目标 {len(rows)} 个丢帧中，{coverage}。'
    return note, ('<details><summary>全部目标丢帧的 CPU 对照</summary>'
        f'<p>{note}候选组对每帧等权取均值。共有点位可能嵌套，各行单独看。</p>'
        +''.join(tables)+'</details>')


def _frame_cpu_highlights(rows):
    """Keep every verified positive CPU point, retaining its comparison scope."""
    highlights = []
    unique, shared, groups = defaultdict(list), defaultdict(list), []
    for row in rows:
        running = row.get('running')
        if running and not any(row['uncovered_ns']):
            if row['basis']=='comparable_group' and running['delta_ns']>0:
                groups.append(row)
            elif row['basis']=='retain':
                for point in row.get('points', ()):
                    if point['delta_ns']>0:
                        unique[point['name']].append((row, point))
        elif row['basis']=='shared_points':
            by_point = defaultdict(list)
            for point in row['points']:
                by_point[point['point']].append(point)
            for name, points in by_point.items():
                deltas = []
                for point in points:
                    target, baseline = point['values']
                    if not all('running_ns' in side and not side['uncovered_ns'] for side in (target, baseline)):
                        break
                    deltas.append(target['running_ns']-baseline['running_ns'])
                else:
                    first = points[0]['windows'][0]
                    shared[name].append((row, len(deltas), min(deltas), max(deltas),
                                         first['end_ns']-first['start_ns']))
    if groups:
        total = sum(r['running']['delta_ns'] for r in groups)
        example = max(groups,key=lambda r:r['running']['delta_ns'])
        metric = example['running']
        points = '、'.join(f'<code>{escape(p["name"])}</code> 多 {p["delta_ns"]/1e6:.3f} ms'
                          for p in example.get('points', ()) if p['delta_ns']>0)
        source = 'frame-cpu-candidate-group'
        html = (f'<li data-conclusion-kind="{source}"><strong>应用绘帧的主线程 CPU 执行时间高于基线候选组均值。</strong>'
                f'{len(groups)} 个目标丢帧累计多 {total/1e6:.3f} ms。'
                f'其中目标帧 {escape(str(example["frame_id"]))} 为 {metric["focal_ns"]/1e6:.3f} ms，'
                f'{len(example["candidates"])} 个基线候选均值 {metric["mean_ns"]/1e6:.3f} ms。')
        if points:
            html += f'该帧{points}。'
        evidence_note = (f'目标帧 {example["frame_id"]} 的主线程运行 {metric["focal_ns"]/1e6:.3f} ms，'
                         f'{len(example["candidates"])} 个基线候选均值 {metric["mean_ns"]/1e6:.3f} ms。')
        if points:
            evidence_note += '该帧的主要增量是'+'、'.join(
                f'{p["name"]} +{p["delta_ns"]/1e6:.3f} ms' for p in example['points'] if p['delta_ns']>0)+'。'
        highlights.append(Candidate(source,len(groups),None,total,html+'</li>',
                                    label='应用绘帧的主线程 CPU 执行时间高于基线候选组均值',
                                    evidence_note=evidence_note,
                                    frames=frozenset(r['identity'] for r in groups)))
    for name,pairs in sorted(unique.items(),key=lambda item:(
            -len(item[1]),-sum(p['delta_ns'] for _,p in item[1]),item[0])):
        target = sum(p['focal_ns'] for _,p in pairs)
        baseline = sum(p['mean_ns'] for _,p in pairs)
        delta = target-baseline
        source = 'frame-cpu-unique-point'
        label = {'measure':'视图测量（<code>measure</code>）','layout':'布局（<code>layout</code>）'}.get(
            name,f'<code>{escape(name)}</code>')
        example, strongest = max(pairs,key=lambda item:item[1]['delta_ns'])
        cpu_example=dict(target_vsync=example['frame_id'],baseline_vsync=example['candidates'][0],
                         target_cpu=f'{strongest["focal_ns"]/1e6:.3f} ms',
                         baseline_cpu=f'{strongest["mean_ns"]/1e6:.3f} ms',
                         difference=f'{strongest["delta_ns"]/1e6:+.3f} ms')
        # A retained CPU pair already has a target jank frame. Only describe
        # this representative pair, never infer the whole group's transition.
        states=example.get('baseline_states')
        if states in ([0],[1]):
            cpu_example['frame_scope']=MILESTONE_SCOPE_LABELS['target_only_jank' if states==[0] else 'shared_jank']
        evidence_note = (f'{name} 在 {len(pairs)} 对帧分别增加 '
                         +'、'.join(f'{point["delta_ns"]/1e6:.3f} ms' for _,point in pairs)+'。'
                         f'增量最大的目标帧 {example["frame_id"]} 对基线帧 {example["candidates"][0]}，'
                         f'该点位实际占用 CPU 目标 {cpu_example["target_cpu"]}，基线 {cpu_example["baseline_cpu"]}。')
        highlights.append(Candidate(source,len(pairs),None,delta,
            f'<li data-conclusion-kind="{source}"><strong>{label}占用更多主线程 CPU。</strong>'
            f'{len(pairs)} 个已一一对应的目标丢帧样本累计多 {delta/1e6:.3f} ms'
            f'（目标 {target/1e6:.3f} ms，基线 {baseline/1e6:.3f} ms）。</li>',
            frames=frozenset(row['identity'] for row,_ in pairs),
            label=f'{name} 占用更多主线程 CPU',metric=name,evidence_note=evidence_note,cpu_example=cpu_example))
    changes = [(name, evidence, [r for r in evidence if r[2]>0]) for name,evidence in shared.items()]
    for name,evidence,slower in sorted((item for item in changes if item[2]),key=lambda item:(
            -len(item[2]),-sum(r[2] for r in item[2]),item[0])):
        # Use the minimum difference across all references for each target.
        lower = sum(r[2] for r in slower)
        row, count, lo, hi, _ = max(slower,key=lambda r:r[2])
        span = f'{lo/1e6:.3f} ms' if lo==hi else f'{lo/1e6:.3f}–{hi/1e6:.3f} ms'
        source = 'frame-cpu-shared-point'
        label = '录制视图绘制（<code>Record View#draw()</code>）' if name=='Record View#draw()' else f'<code>{escape(name)}</code>'
        html = (f'<li data-conclusion-kind="{source}"><strong>{label}占用更多主线程 CPU。</strong>'
                f'{len(evidence)} 个仅核对共有点位的目标丢帧中，{len(slower)} 个在该点位都高于各自全部基线参考帧，'
                f'按逐帧最小差额合计多 {lower/1e6:.3f} ms。目标帧 {escape(str(row["frame_id"]))} '
                f'比 {count} 个基线参考帧多 {span}。'
                '<details><summary>对照范围</summary><p>整帧对应仍待核实。</p></details></li>')
        highlights.append(Candidate(source,len(slower),None,lower,html,
                                    label=f'{name} 占用更多主线程 CPU',metric=name,
                                    evidence_note=(f'目标帧 {row["frame_id"]} 的 {name} 比 {count} 个基线参考帧'
                                                   f'多占用 CPU {span}。两侧按该调用的起止核对。'),
                                    frames=frozenset(r[0]['identity'] for r in slower)))
    return highlights


def milestone_cpu_pairs(rows):
    for row in rows:
        windows = (row['focal'], *row.get('candidates', ()))
        if len(windows)==2 and all('cpu_work' in window and
                (window.get('trace_integrity') or {}).get('status')!='loss_observed' and
                window['operation_scheduler']['covered_ns']>0 for window in windows):
            yield windows


def milestone_state_range(row, state):
    if row['status']=='measured':
        exact=row['scheduler'][state]['delta_ns']
        return exact,exact
    if bounds:=row.get('scheduler_bounds',{}).get(state):
        return bounds['delta_lower_ns'],bounds['delta_upper_ns']
    return None


def _milestone_cpu_work(rows):
    covered = list(milestone_cpu_pairs(rows))
    if not covered:
        return '', '', ''
    labels = {
        'traversal': '<code>traversal</code> 内无更细点位',
        'class_definition': '类定义相关点位',
        'art_contention': 'ART 锁竞争点位内的 CPU 执行',
        'other': '其他已标记调用',
        'unmarked': '无同步点位',
    }
    totals = (Counter(), Counter())
    counts = (Counter(), Counter())
    names = (Counter(), Counter())
    classes = (Counter(), Counter())
    calls_by_name = (Counter(), Counter())
    frames_by_name = (Counter(), Counter())
    class_frames = 0
    for pair in covered:
        for side, window in enumerate(pair):
            work = window['cpu_work']
            totals[side]['unmarked'] += work['unmarked_running_ns']
            if side==0 and any(point['category']=='class_definition' for point in work['points']):
                class_frames += 1
            for point in work['points']:
                category = point['category']
                elapsed = point['running_ns']
                totals[side][category] += elapsed
                counts[side][category] += point['closed_count']
                if category=='class_definition':
                    classes[side][point['name']] += elapsed
                elif category=='other':
                    names[side][point['name']] += elapsed
                if category in ('class_definition', 'other'):
                    calls_by_name[side][point['name']] += point['closed_count']
                    frames_by_name[side][point['name']] += 1

    def table_row(label, target, baseline, *, total=False):
        col = 'th' if total else 'td'
        return (f'<tr><th scope="row">{label}</th><{col}>{target/1e6:.3f} ms</{col}>'
                f'<{col}>{baseline/1e6:.3f} ms</{col}><{col}>{(target-baseline)/1e6:+.3f} ms</{col}></tr>')

    table = ('<details><summary>主线程 CPU 执行明细</summary>'
             '<table><thead><tr><th scope="col">Trace 点位</th><th scope="col">目标已观测</th>'
             '<th scope="col">基线已观测</th><th scope="col">观测差额</th></tr></thead><tbody>')
    table += ''.join(table_row(label, totals[0][key], totals[1][key])
                     for key, label in labels.items() if totals[0][key] or totals[1][key])
    table += table_row('合计', *(sum(side.values()) for side in totals), total=True)
    table += '</tbody></table>'
    table += f'<p>覆盖 {len(covered)} 对帧。嵌套点位只计最内层的 CPU 执行时间。'
    if any(window['operation_scheduler']['covered_ns']<window['end_ns']-window['start_ns']
           for pair in covered for window in pair):
        table += '两侧按已观测时长对账，调度覆盖缺口另计入正文差额下界。'
    table += '</p>'
    text = f'其中 {len(covered)} 对帧可拆分 CPU 执行。' if len(covered)<len(rows) else ''
    for key in ('class_definition', 'traversal', 'unmarked'):
        delta = totals[0][key]-totals[1][key]
        if delta<=0:
            continue
        if key=='class_definition':
            text += (f'{class_frames} 个目标丢帧样本包含类定义相关点位，'
                     f'目标观测 {counts[0][key]} 次、CPU {totals[0][key]/1e6:.3f} ms')
            text += (f'，基线观测 {counts[1][key]} 次、CPU {totals[1][key]/1e6:.3f} ms。'
                     if totals[1][key] else '，基线对应区间未观测到这类点位。')
        else:
            text += f'{labels[key]}的部分观测多执行 {delta/1e6:.3f} ms，Trace 信息不足以定位具体方法。'
    for title, points in (('代表类点位', classes), ('其他观测增量较大的点位', names)):
        changes = [(name, ns-points[1][name]) for name, ns in points[0].items() if ns>points[1][name]]
        changes.sort(key=lambda change: (-change[1], change[0]))
        if not changes:
            continue
        if title=='代表类点位' and totals[0]['class_definition']>totals[1]['class_definition']:
            name, _ = changes[0]
            short_name = name.removeprefix('L').removesuffix(';').rsplit('/', 1)[-1]
            text += f'目标的 <code title="{escape(name)}">{escape(short_name)}</code> 占 {points[0][name]/1e6:.3f} ms。'
        table += f'<p>{title}</p><ul>'
        for name, _ in changes[:5]:
            table += f'<li><code>{escape(name)}</code>。'
            for side, label in enumerate(('目标', '基线')):
                if frames_by_name[side][name]:
                    table += (f'{label} {frames_by_name[side][name]} 帧、'
                              f'{calls_by_name[side][name]} 次闭合调用、CPU {points[side][name]/1e6:.3f} ms。')
                else:
                    table += f'{label}未观测到。'
            table += '</li>'
        table += '</ul>'
    traversal=totals[0]['traversal']-totals[1]['traversal']
    brief=(f'按已观测 CPU，<code>traversal</code> 内未细分到具体方法的部分多 {traversal/1e6:.3f} ms。'
           if worth_highlight(len(covered),traversal) else '')
    return text, table+'</details>', brief


def _drawing_problem(ledger, phases, cpu_findings):
    """Explain the operation's drawing work after the callback begins."""
    points = {'measure': '视图测量', 'traversal': '视图树遍历', 'layout': '布局'}
    prefix = 'exclusive-work:in_frame:running_ns:'
    measurements = {item['mechanism'].removeprefix(prefix): item for item in ledger['findings']
                    if item['direction']=='target' and item['mechanism'].startswith(prefix)
                    and worth_highlight(len(item['target_frames']), item['delta_ns'])}
    selected = [measurements[name] for name in points if name in measurements]
    if not selected and not phases and not cpu_findings:
        return None
    frames = set().union(*(item['target_frames'] for item in selected))
    title = '主线程测量、遍历和布局变重' if len(selected)==len(points) else '应用绘帧变慢'
    body = f'<strong>{title}。</strong>'
    if selected:
        measures = []
        for item in selected:
            name = item['mechanism'].removeprefix(prefix)
            count = len(item['target_frames'])
            measures.append(f'{points[name]}（<code>{name}</code>）在 {count} 帧累计多占用 '
                            f'{item["delta_ns"]/1e6:.3f} ms CPU')
        body += '，'.join(measures)+'。'
    # Keep stage wall time and whole-frame CPU distinct, including when the same frames contribute to both.
    primary = max(phases,key=lambda item:(item[0]=='target_only_jank',item[1]),default=None)
    if primary:
        _,_,label,proof,_,brief,stage_frames,example = primary
        frames.update(stage_frames)
        body += f'{label}期间，{proof}'+brief+example
        other = next((row for row in phases if row[0]=='shared_jank' and row[2]==label and row is not primary),None)
        if other:
            body += other[4]
            frames.update(other[6])
    if selected:
        example = max(max(selected,key=lambda item:item['delta_ns'])['records'],key=lambda row:row['delta_ns'])
        calls = (example.get('comparison') or {}).get('closed_calls') or {}
        if calls.get('focal_count',0)>calls.get('max_count',float('inf')):
            point = escape(calls['name'])
            body += (f'代表样本的 <code>{point}</code> 调用从基线'
                     f'最多 {calls["max_count"]} 次增到 {calls["focal_count"]} 次。')
    if selected and not phases:
        strongest = max(selected,key=lambda item:item['delta_ns'])
        example = max(strongest['records'],key=lambda row:row['delta_ns'])
        inventory = {row['identity']:row['frame_id'] for row in ledger.get('frames', ())}
        if example['target_frame'] in inventory:
            values = example.get('comparison') or {}
            sample = inventory[example['target_frame']]
            ref = inventory.get(example['baseline_frame'])
            scope = f'对基线帧 {ref}' if ref is not None else '对基线候选组均值'
            if values.get('focal_ns') is not None and values.get('mean_ns') is not None:
                name = strongest['mechanism'].removeprefix(prefix)
                body += (f'代表目标帧 {sample} {scope}，<code>{name}</code> 用了 '
                         f'{values["focal_ns"]/1e6:.3f} 比 {values["mean_ns"]/1e6:.3f} ms CPU。')
    group = next((item for item in cpu_findings if item.source=='frame-cpu-candidate-group'),None)
    if group:
        body += '一对多按各自基线候选均值对照，'+fact_content(group.html).split('</strong>',1)[1]
    elif stage := max((row for row in phases if row[0]=='candidate_group' and row is not primary),
                      key=lambda row:row[1],default=None):
        body += f'{stage[2]}期间，{stage[4]}'
        frames.update(stage[6])
    shared = max((item for item in cpu_findings if item.source=='frame-cpu-shared-point'),
                 key=lambda item:(item.target_count,item.delta_ns),default=None)
    if shared:
        body += '<p>'+fact_content(shared.html)+'</p>'
    for item in cpu_findings:
        frames.update(item.frames)
    if not frames:
        return None
    delta = max([*[item['delta_ns'] for item in selected], *[row[1] for row in phases],
                 *[item.delta_ns for item in cpu_findings]])
    return Candidate('problem-drawing',len(frames),None,delta,f'<li>{body}</li>',frames=frozenset(frames))


def _operation_problem_list(ledger, candidates, phases, longer_roots, preanalysis_statistics=()):
    """Choose issues once. Leave other validated comparisons in the statistics."""
    from .operation_radar_work import problems as radar_problems

    significant = [item for item in candidates if item.source=='saved-sleep-root' or
                   worth_highlight(item.target_count,item.delta_ns,verified_delta=item.verified_delta,
                       root_frame_delta=(item.target_count-item.baseline_count
                                         if item.metric=='root_occurrence' else None))]
    cpu = [item for item in significant if item.source in ('frame-cpu-candidate-group','frame-cpu-shared-point')]
    before,frames,elapsed,sleep = radar_problems(ledger)
    before_drawing = None
    if before:
        title = '进入绘帧回调更晚' if elapsed else '绘帧前主线程长时间占用 CPU'
        before_drawing = Candidate('problem-before-drawing',len(frames),None,elapsed,
                                  f'<li><strong>{title}。</strong>{before}</li>',frames=frozenset(frames))
    drawing = _drawing_problem(ledger,phases,cpu)
    if drawing:
        root_notes = []
        for group in preanalysis_statistics:
            title = group.get('display_title') or group['title']
            if title not in ('视图树遍历高负载','测量高负载'):
                continue
            stats = group['statistics']
            baseline = stats.get('baseline_comparison') or {}
            if (baseline.get('frame_delta') or 0)>0:
                root_notes.append(f'{escape(title)}由 {baseline["target_frames"]} 帧增至 {stats["target_frames"]} 帧')
        if root_notes:
            from dataclasses import replace
            drawing = replace(drawing,html=drawing.html.removesuffix('</li>')+
                              '已有根因记录中，'+'，'.join(root_notes)+'。</li>')
    problems = list(sleep)
    render = []
    ipc = {}
    for item in significant:
        if item.source=='paired-ipc':
            prior = ipc.get(item.label)
            if prior is None or (item.metric=='transition',item.delta_ns) > (prior.metric=='transition',prior.delta_ns):
                ipc[item.label] = item
        elif item.source=='shared-render-wait':
            render.append(item)
        elif item.source=='worker-dependency':
            problems.append(item)
        elif item.source in ('saved-sleep-root','root-increase'):
            if item.source=='root-increase':
                if drawing and any(token in item.label for token in (
                        '遍历高负载','测量高负载','traversal负载','traversal高负载')):
                    continue
                if item.target_count==1 and item.difference_category in ('function_load','thread_high_load'):
                    continue
                if (sleep and item.difference_category=='function_load' and any(
                        root.metric and item.label==f'{root.metric}高负载' for root in sleep)):
                    continue
            problems.append(item)
        elif item.source=='scenario-difference' and item.table:
            # Timing of a Sleep point alone does not explain its dependency. Prefer the checked chain.
            title = item.table[0]
            if any(marker in title for marker in (' · 处于休眠','依赖等待')):
                continue
            if ' · 占用 CPU' in title:
                if drawing and (title.startswith(('measure ·','traversal ·','layout ·','Record View#draw() ·'))
                                or (item.frames <= drawing.frames and (item.delta_ns or 0)<10_000_000)):
                    continue
                item = Candidate('scenario-difference',item.target_count,item.baseline_count,item.delta_ns,
                    item.html.removesuffix('</li>')+item.evidence_note+'</li>',frames=item.frames)
            if item.difference_category in ('I/O 阻塞','调度与 CPU 供给','频点、温度与限频',
                                            '内存与 GC','中断与软中断','渲染与呈现'):
                continue
            problems.append(item)
    problems.extend(ipc.values())
    covered_render = defaultdict(list)
    for item in sorted(render,key=lambda item:('postAndWait' not in item.label,-item.target_count,-item.delta_ns)):
        if any(not any(left<end and start<right for left,right in covered_render[key])
               for key,(start,end,_) in item.windows.items()):
            problems.append(item)
            for key,(start,end,_) in item.windows.items():
                covered_render[key].append((start,end))
    problems.extend(item for item in longer_roots if worth_highlight(item.target_count,item.delta_ns)
                    and not (drawing and any(token in item.html for token in ('遍历高负载','测量高负载'))))
    transitions = {row[0] for row in ledger['transitions']['target_only_jank']}
    problems.sort(key=lambda item:(-len(item.frames & transitions),
                                   item.source not in ('radar-sleep','saved-sleep-root'),-item.target_count,
                                   item.baseline_count if item.baseline_count is not None else float('inf'),
                                   -(item.delta_ns or 0)))
    return [item for item in (before_drawing,drawing) if item]+problems


def _net_frame_summary(ledger):
    paired = ledger['transitions']
    deltas = ledger['deltas']
    net, comparable, matched = (deltas[key] for key in ('raw','comparable','paired'))
    new, recovered = (len(paired[key]) for key in ('target_only_jank','baseline_only_jank'))
    unresolved = len(ledger['gaps']['target_transitions_without_causal_attribution'])
    lines = []
    if net is not None and comparable is not None and net!=comparable:
        lines.append(f'逐帧核对的记录相差 {comparable:+d} 帧，其余差异未纳入逐帧对账。')
    if new or recovered:
        states = []
        if new:
            states.append(f'{new} 对由基线正常变为目标丢帧')
        if recovered:
            states.append(f'{recovered} 对由基线丢帧变为目标正常')
        lines.append('逐帧核实 '+ '、'.join(states)+f'，合计净差 {matched:+d} 帧。')
    if comparable is not None and comparable!=matched:
        remaining = comparable-matched
        if 'radar_before_frame' in ledger and net==comparable:
            paired_ids = {identity for pairs in paired.values() for pair in pairs for identity in pair}
            counts = Counter(frame['side'] for frame in ledger['frames']
                             if frame['jank'] and frame['identity'] not in paired_ids)
            if counts['target']-counts['baseline']==remaining:
                lines.append(f'其余目标 {counts["target"]} 帧与基线 {counts["baseline"]} 帧相抵，净差 {remaining:+d} 帧。')
            else:
                lines.append(f'其余样本净差 {remaining:+d} 帧。')
        elif remaining>0:
            lines.append(f'还有 {remaining} 帧净差未通过唯一帧对应核实。')
        else:
            lines.append(f'其余样本的净差为 {remaining} 帧，唯一帧对应待核实。')
    if unresolved:
        lines.append(f'{unresolved} 对仍缺少确认丢帧触发原因的证据。')
    radar = [row['focal'] for row in ledger.get('radar_before_frame', ()) if row['side']=='target']
    if radar and all(row['status']!='measured' for row in radar):
        from .operation_radar_work import radar_gap
        lines.append(radar_gap(radar))
    return f'<p class="summary-frame-accounting">{"".join(lines)}</p>' if lines else ''


def _reference_review_summary(rows):
    labels = ('已核实唯一对应', '有帧或点位参照', '仅有共同阶段或操作区间', '仅有待核验候选', '缺少可用参照')
    observations = {}
    for row in rows:
        if row['side'] != 'target':
            continue
        admitted = row.get('admitted') or ()
        references = row.get('operation_references') or ()
        points = row.get('point_comparisons') or ()
        windows = row.get('operation_reference_windows') or {}
        candidates = row.get('saved_operation_references') or row.get('preanalysis_candidates') or ()
        audit = row.get('operation_reference_review')
        if row['decision']=='retain' and admitted and row.get('matching_scope')!='same_operation_stage':
            level = 0
        elif admitted or references or points:
            level = 1
        elif len(windows)>=2:
            level = 2
        elif candidates and audit is None and not row.get('rejected'):
            level = 3
        else:
            level = 4
        identity = row['observation_id']
        grouped = observations.setdefault(identity,dict(level=level, execution=row['execution_id'], sources={}))
        grouped['level'] = min(grouped['level'],level)
        for kind, frames in (('对照帧',admitted),('同操作参照',references),('共同点位',points),('候选',candidates)):
            for frame in frames:
                source = frame.get('source_id') or '来源未记录'
                text = f'{kind} {source} / 帧 {frame.get("frame_id")}'
                grouped['sources'][text] = None
        for source,(start,end) in windows.items():
            grouped['sources'][f'{source} [{start}, {end}) ns'] = None
        for unused in (audit or {}).get('unused_candidates', ()):
            grouped['sources'][f'未采用 {unused["source_id"]} / 帧 {unused["frame_id"]}（{unused["reason"]}）'] = None
    if not observations:
        return '', '', False
    counts = Counter(item['level'] for item in observations.values())
    description = '，'.join(f'{labels[level]} {counts[level]} 帧' for level in range(len(labels)) if counts[level])
    fact = fact_html(f'<li>已复核 {len(observations)} 个目标帧的基线参照，{description}。</li>',
                     'operation-coverage',len(observations))
    details = ['<details><summary>逐帧参照复核明细</summary><ul>']
    for identity,item in observations.items():
        sources = '；'.join(escape(text) for text in item['sources'])
        execution = item['execution']
        details.append(f'<li>执行 {escape(str(execution)) if execution is not None else "标识缺失"}，目标观测 {escape(identity)}，'
                       f'{labels[item["level"]]}{("；" + sources) if sources else ""}。</li>')
    details.append('</ul></details>')
    return fact, ''.join(details), any(level<=2 for level in counts)


def render_sections(packet=None, *, preanalysis_statistics=(), operation=None, coverage=None, saved_frames=(),
                    execution_flow=None, ranked_evidence=None, resources=None, mechanism_frames=(), reference_review=()):
    from .operation_behavior_report import (event_label, execution_stage_labels, frame_scope_label,
                                            render_behavior, stage_interval_label, system_startup_notes)
    from .operation_execution_flow import operation_trace_comparable
    from .summary_frame_review import ADMITTED_FRAME_BASES

    out = ['<section><h2>操作总结</h2>']
    operation, coverage = operation or {}, coverage or {}
    comparison_prose = bool(operation) and operation.get('has_baseline',True) and execution_flow is not None
    coverage_note = ''
    review_fact,review_details,has_review_reference = _reference_review_summary(reference_review)
    shared_executions = coverage.get('common_executions')
    no_shared = shared_executions == 0
    target, baseline = operation.get('target_count'), operation.get('baseline_count')
    frame_cpu = (ranked_evidence or {}).get('frame_cpu', ())
    counts_available = operation.get('count_comparison_available') and type(target) is int and type(baseline) is int
    full_comparison = (counts_available and frame_cpu and
                       ranked_evidence['comparable'] == ranked_evidence['raw'] == {'target':target,'baseline':baseline})
    if full_comparison:
        paired = ranked_evidence['transitions']
        normal = {target_id for target_id, _ in paired['target_only_jank']}
        jank = {target_id for target_id, _ in paired['shared_jank']}
        classified = normal | jank
        admitted = {row['identity']:set(row.get('baseline_states', ())) for row in frame_cpu
                    if row['basis'] in ADMITTED_FRAME_BASES and row['candidates']
                    and row['identity'] not in classified}
        normal.update(identity for identity, values in admitted.items() if values=={0})
        jank.update(identity for identity, values in admitted.items() if values=={1})
        states = [f'目标丢帧、基线正常 {len(normal)} 帧',
                  f'目标和基线均丢帧 {len(jank)} 帧']
        unknown = len(admitted.keys()-normal-jank)
        if unknown:
            states.append(f'{unknown} 帧已匹配但基线丢帧状态不能统一确认')
        unmatched = {row['identity'] for row in frame_cpu} - normal - jank - admitted.keys()
        if unmatched:
            states.append(f'{len(unmatched)} 帧未匹配到基线帧')
        if paired['baseline_only_jank']:
            states.append(f'目标正常、基线丢帧 {len(paired["baseline_only_jank"])} 对')
        delta = target-baseline
        delta_text = f'{delta:+d}' if delta else '0'
        separator = f'，净差 {delta_text} 帧。' if comparison_prose else '，'
        out.append(f'<p data-operation-jank-overview>目标丢帧 {target} 帧，基线丢帧 {baseline} 帧{separator}'
                   f'逐帧核实{"、".join(states)}。</p>')
    else:
        out.append('<!-- operation-summary-totals:start -->')
        if counts_available:
            count_delta = target - baseline
            change = f'比基线多 {count_delta} 帧' if count_delta > 0 else (
                f'比基线少 {-count_delta} 帧' if count_delta < 0 else '与基线相同')
            out.append(f'<p>丢帧{change}（{target} 比 {baseline}）。</p>')
        out.append('<!-- operation-summary-totals:end -->')
        if frame_cpu:
            out.append(_net_frame_summary(ranked_evidence))
    threshold_sensitivity = operation.get('threshold_sensitivity') or {}
    for band in threshold_sensitivity.get('bands', ()):
        detector, threshold = band['detector'], band['threshold']
        label = {'radar_count':'雷达计数','radar_time':'雷达跳帧时长',
                 'frame_duration':'帧耗时','frame_interval':'帧间隔'}[detector]
        if detector == 'radar_count':
            limit, upper = f'{threshold} 帧', f'{threshold + 1} 帧'
            lower = f'{threshold - 1}–{threshold} 帧' if threshold else '0 帧'
        else:
            margin = threshold // 10
            limit = f'{threshold / 1e6:g} ms'
            upper = f'大于 {threshold / 1e6:g} 至 {(threshold + margin) / 1e6:g} ms'
            lower = f'{(threshold - margin) / 1e6:g}–{threshold / 1e6:g} ms'
        note = f'{label}阈值为 {limit}。'
        if band['target_samples']:
            note += f'目标临界丢帧 {band["target_near_jank"]} 帧（{label} {upper}）。'
        if operation.get('has_baseline', True):
            if band['baseline_samples']:
                note += (f'基线临界丢帧 {band["baseline_near_jank"]} 帧，'
                         f'接近阈值但未超过的有 {band["baseline_near_normal"]} 帧（{label} {lower}）。')
            if band['near_jank_delta'] is None:
                note += '一侧缺少同口径记录，无法计算临界丢帧净差。'
            else:
                note += f'临界丢帧净差 {band["near_jank_delta"]:+d} 帧。'
                if band['target_near_jank'] and band['baseline_near_normal']:
                    note += '两侧均有记录贴近判定边界，解读差异时应考虑测试环境波动。'
        out.append(f'<p class="operation-threshold-note">{escape(note)}</p>')
    if fluctuation := threshold_sensitivity.get('possible_fluctuation_frames'):
        out.append(f'<p class="operation-threshold-note">原始丢帧增量中，最多 {fluctuation} 帧可能受阈值波动影响。</p>')
    principal_phases=[]
    cpu_note, cpu_details = _render_frame_cpu(frame_cpu)
    resource_findings = [] if frame_cpu else None
    background = ''
    if resources or ranked_evidence:
        from .operation_resources import render_background_summary
        background = render_background_summary(resources,ranked_evidence,
            execution_flow=execution_flow,summary_findings=resource_findings)
    flow_notes = []
    flow_coverage_notes = []
    execution_details = ''
    formatted_titles = {}
    if execution_flow is not None:
        application_checks = []
        comparison_details = []
        behavior_notes = render_behavior(execution_flow['executions'], application_checks=application_checks,
            comparison_details=comparison_details if comparison_prose else None)
        case_coverage = execution_flow.get('case_operation_coverage') if comparison_prose else None
        not_reached = {side: set(case_coverage[side]['not_reached_ids']) for side in _SIDES} if case_coverage else {}
        missing_by_side = defaultdict(list)
        coverage_reasons = {}
        partial_comparisons = set()
        uncovered_sides = set()
        recorded_on_both = False
        covered_operations = 0
        duration_differences = defaultdict(list)
        duration_checked = 0
        stage_comparisons = defaultdict(lambda: dict(counts=Counter(), executions=0))
        event_notes = []
        execution_rows = []
        reasons = dict(execution_identity_unavailable='缺少可核对的执行身份',
                       execution_coverage_unverified='操作列表或执行覆盖不完整',
                       ambiguous_capture='有多份候选 Trace，采集归属待核实',
                       ambiguous_operation_window='同名操作有多个窗口，归属待核实',
                       operation_occurrence_unmatched='两侧同名操作的步骤序号未能确认对应',
                       other_operation_windows_uncovered='其余同名操作窗口的采集覆盖待核实',
                       operation_clock_unbound='操作列表与 Trace 的时钟无法绑定',
                       operation_clock_uncertain='时钟对齐精度不足，无法确认操作与 Trace 的交集',
                       operation_window_unavailable='缺少可核实的操作窗口',
                       operation_timing_basis_mismatch='两侧操作计时口径不同',
                       trace_missing='缺少对应 Trace',
                       trace_coverage_unavailable='Trace 或其覆盖边界不可用',
                       trace_loss_observed='Trace 有采集丢失记录',
                       operation_outside_trace='操作窗口在 Trace 覆盖范围之外',
                       operation_trace_truncated='Trace 未完整覆盖操作窗口',
                       operation_fragments_combined='多段 Trace 合计覆盖完整',
                       fragment_stage_unverified='已录制区间的共同阶段待核实',
                       operation_fragment_recording_gap='Trace 分段之间有录制间隙，操作窗口部分覆盖',
                       operation_fragment_coverage_incomplete='分段 Trace 未覆盖操作的完整起止范围',
                       identical_capture='两侧使用了相同的 Trace 内容，缺少独立采集',
                       operation_trace_coverage='操作窗口或 Trace 覆盖未核实',
                       operation_window_no_trace_events='操作窗口内未采到可用的 Trace 事件',
                       operation_behavior_followup_pending='高层点位待补查',
                       startup_state='两侧启动状态不同',
                       actual_application_difference='两侧实际运行的应用不同',
                       application_mismatch='用例期望应用与 Trace 实际应用不一致',
                       operation_application_unverified='未核实两侧同一被测应用及其主线程',
                       aligned_stage_unavailable='Trace 中缺少能界定同一阶段的双侧对应事件',
                       operation_events_unchecked='尚未核对双侧操作事件')
        for item in execution_flow['executions']:
            execution = item['execution_id']
            missing_side = item.get('missing_side')
            did_not_reach = missing_side in not_reached and execution in not_reached[missing_side]
            name = f'执行 <code>{escape(execution)}</code>' if execution else '部分执行'
            if occurrence := item.get('occurrence'):
                name += f'，第 {occurrence} 次同名操作'
            impact = f'目标 {item["counts"]["target"]} 帧丢帧，基线 {item["counts"]["baseline"]} 帧。'
            gap_notes = []
            missing_coverage = []
            observed_sources = item.get('observed_windows', {})
            recorded_sides = {side for side, ids in item.get('source_ids', {}).items()
                              if any(sid in observed_sources for sid in ids)}
            if item.get('status') == 'comparable' and (item.get('windows') or item.get('stages')):
                recorded_sides.update(_SIDES)
            both_recorded = all(side in recorded_sides for side in _SIDES)
            recorded_on_both |= both_recorded
            operation_comparable = (operation_trace_comparable(item)
                                    and (item.get('execution_review') or {}).get('scope')!='excluded')
            covered_operations += operation_comparable
            for side, gaps in item.get('coverage_gaps', {}).items():
                label = '目标' if side == 'target' else '基线'
                for gap in dict.fromkeys(gaps.values()):
                    note = f'{label}侧{reasons[gap]}'
                    gap_notes.append(note)
                    if side not in recorded_sides and not (did_not_reach and side == missing_side) and gap not in (
                            'operation_fragments_combined', 'operation_fragment_recording_gap'):
                        missing_coverage.append(note)
            if gap := item.get('duration_comparison_gap'):
                gap_notes.append(reasons[gap])
            if item.get('reason') == 'operation_occurrence_unmatched' or (
                    item.get('reason') in ('operation_trace_coverage', 'operation_window_unavailable',
                                           'execution_identity_unavailable', 'identical_capture') and not gap_notes):
                gap_notes.append(reasons[item['reason']])
                if not both_recorded and item['reason'] != 'identical_capture':
                    missing_coverage.append(reasons[item['reason']])
            if not execution_flow['windows']:
                for note in missing_coverage:
                    coverage_reasons[note] = None
            if missing_coverage:
                partial_comparisons.add((execution, item.get('occurrence')))
                if 'observed_windows' in item:
                    uncovered_sides.update(side for side in _SIDES if side not in recorded_sides)
            duration_detail = ''
            if duration := item.get('duration_comparison'):
                duration_checked += 1
                if duration['suspected']:
                    duration_differences[duration['delta_ns'] > 0].append(item)
                duration_detail = (f'操作时长目标 {duration["target_ns"]/1e9:.3f} 秒、'
                                   f'基线 {duration["baseline_ns"]/1e9:.3f} 秒，'
                                   f'相差 {duration["delta_ns"]/1e9:+.3f} 秒。'
                                   '时长按原始操作区间起止计算')
                if duration.get('trace_coverage_complete') is False:
                    duration_detail += '，包含分段录制间隙'
                duration_detail += '。'
                if item.get('complete'):
                    duration_detail += '两侧操作区间已核实为同一阶段。'
                elif item['status'] == 'comparable':
                    duration_detail += '同阶段仅在表列区间内核实。'
                else:
                    duration_detail += '两侧操作的同阶段范围待核实。'
            for difference in item.get('event_differences', ()):
                occurrence = (difference['target'] or difference['baseline'])[0]
                label = event_label(occurrence) or escape(difference['name'] or difference['kind'])
                sides = []
                for side, side_label in (('target', '目标'), ('baseline', '基线')):
                    number = len(difference[side])
                    if number:
                        sides.append(f'{side_label}观测到 {number} 次')
                    elif item['application_observed'][side]:
                        sides.append(f'{side_label}未观测到')
                    else:
                        sides.append(f'{side_label}侧应用活动证据不足')
                scope = '操作窗口内' if item['event_scope_complete'] else '已采到的操作区间内'
                material = item['event_scope_complete'] and item.get('reason') in (
                    'actual_application_difference','aligned_stage_unavailable')
                destination = comparison_details if comparison_prose and not material else event_notes
                destination.append(f'<li data-conclusion-kind="execution-variation"><strong>操作事件差异</strong>。'
                                   f'{name}，{scope} {label}，{"，".join(sides)}。</li>')
            for region in item.get('event_relative_counts', ()):
                label = event_label(region['anchor']['target']) or '锚点待核实'
                position = '前' if region['position'] == 'before' else '后'
                title = f'{label}{position}'
                aggregate = stage_comparisons[(title, 'relative')]
                aggregate['counts'].update(region['counts'])
                aggregate['executions'] += 1
            if item.get('reason') in ('missing_execution', 'execution_coverage_unverified'):
                if not did_not_reach:
                    missing_by_side[missing_side, item['reason']].append(item)
                missing = '目标' if missing_side == 'target' else '基线'
                whole_counts = ' / '.join(str(item['counts'][side]) if side != missing_side else '—'
                                          for side in _SIDES)
                if did_not_reach:
                    reason = f'{missing}未执行到当前操作'
                elif case_coverage:
                    reason = f'{missing}没有该用例执行 ID'
                else:
                    reason = f'{missing}缺少当前操作的可对照记录'
                if item['reason'] == 'execution_coverage_unverified':
                    reason += '，操作列表或执行覆盖待核实'
                execution_rows.append(f'<tr><td>{name}</td><td>—</td><td>—</td><td>—</td>'
                                      f'<td>{whole_counts}</td><td>{reason}</td></tr>')
                continue
            if startup := item.get('startup'):
                sides = []
                for record, label in zip(startup, ('目标', '基线')):
                    if record['state'] == 'cold':
                        marker = '主线程检测到冷启动证据'
                        if record.get('bind_application_ns') is not None:
                            scope = record['scope']
                            start = scope.get('operation_start_us', scope.get('start_us'))
                            offset = f'在操作起点后 {(record["bind_application_ns"]-start*1000)/1e6:.2f} ms ' if start is not None else ''
                            marker = f'主线程{offset}执行 <code>bindApplication</code>'
                        elif evidence := record.get('startup_evidence'):
                            if evidence.get('activation_marker'):
                                marker = f'应用主线程出现 <code>{escape(evidence["activation_marker"])}</code>，有新进程创建证据'
                        sides.append(f'{label}冷启动，{marker}')
                    else:
                        evidence = record.get('startup_evidence') or {}
                        if record['state']=='prelaunch':
                            marker = '<code>OnStart</code> 内提前创建窗口'
                        elif record.get('reason') == 'complete_operation_without_bindApplication':
                            marker = '完整操作窗口内已有主线程生命周期活动，未出现 <code>bindApplication</code>'
                        elif evidence.get('activation_marker'):
                            marker = f'已有进程出现 <code>{escape(evidence["activation_marker"])}</code>'
                        else:
                            marker = '已有进程进入启动生命周期'
                        from .summary_framewise import STARTUP_LABELS
                        sides.append(f'{label}{STARTUP_LABELS[record["state"]]}，{marker}')
                difference = '从启动前段分叉。'+'。'.join(sides)+'。'
                flow_notes.append(f'<li data-conclusion-kind="execution-variation"><strong>启动类型不同</strong>。'
                                  f'{name}，{difference}{impact}</li>')
            if operation_comparable or item['status'] != 'different' or item.get('behavior') or duration_detail:
                reason = reasons.get(item.get('reason'), '其余区间的应用行为待核实')
                stage, stage_counts, durations = '—', '—', '—'
                if operation_comparable:
                    stage = '双方均有操作记录'
                if item['status'] == 'timing_comparable':
                    stage = '已核对操作时长'
                if item['status'] == 'comparable':
                    admitted = item['comparable_counts']
                    stage_counts = f'{admitted["target"]} / {admitted["baseline"]}'
                    stage = '已确认同阶段'
                    if stages := item.get('stages'):
                        stage = execution_stage_labels(item, stages)
                        durations = ' / '.join(f'{sum(piece[side+"_ns"] for piece in stages)/1e6:.2f} ms'
                                               for side in _SIDES)
                    if anchors := item.get('aligned_events'):
                        interval = dict(start=anchors[0], end=anchors[-1])
                        stage = execution_stage_labels(item, [interval])
                        durations = ' / '.join(
                            f'{(anchors[-1][side]["timestamp_ns"]-anchors[0][side]["timestamp_ns"])/1e6:.2f} ms'
                            for side in _SIDES)
                        aggregate = stage_comparisons[(stage_interval_label(interval) or '区间起止事件待核实', 'matched')]
                        aggregate['counts'].update(admitted)
                        aggregate['executions'] += 1
                    if item['complete']:
                        reason = '操作区间已核对'
                if gap_notes and item.get('reason') == 'operation_trace_coverage':
                    reason = '，'.join(gap_notes)
                elif gap_notes and reason not in gap_notes:
                    reason += '。' + '，'.join(gap_notes)
                for side, gaps in item.get('coverage_gaps', {}).items():
                    for sid in gaps:
                        if trace := item.get('trace_windows', {}).get(sid):
                            start, end = item['operation_windows'][sid]
                            label = '目标' if side == 'target' else '基线'
                            reason += (f'<br>{label}侧操作 [{start}, {end}) ns，'
                                       f'Trace [{trace[0]}, {trace[1]}) ns（来源 <code>{escape(sid)}</code>）')
                for side, fragment in item.get('fragment_coverage', {}).items():
                    label = '目标' if side == 'target' else '基线'
                    intervals = '、'.join(f'[{lo}, {hi})' for lo, hi in fragment['ranges_ns'])
                    reason += (f'<br>{label}侧 {len(fragment["sources"])} 段 Trace 覆盖操作相对区间 '
                               f'{intervals} ns，操作时长 {fragment["duration_ns"]/1e9:.9g} 秒，'
                               f'已录制 {fragment["recorded_duration_ns"]/1e9:.9g} 秒')
                    if recording_gaps := fragment.get('recording_gaps_ns'):
                        durations_text = '、'.join(f'{(hi-lo)/1e9:.9g} 秒' for lo, hi in recording_gaps)
                        reason += f'，分段间隙 {durations_text}'
                reason = duration_detail + reason
                whole_counts = ' / '.join(
                    str(item['counts'][side]) if side != item.get('missing_side') and (
                        item['counts'][side] or not item.get('coverage_gaps', {}).get(side)
                        or any(sid in item.get('observed_windows', {}) for sid in item['source_ids'][side]))
                    else '—' for side in _SIDES)
                execution_rows.append('<tr>'+''.join(f'<td>{value}</td>' for value in
                    (name, stage, durations, stage_counts, whole_counts, reason))+'</tr>')
        if case_coverage:
            for execution in sorted(not_reached['target'] & not_reached['baseline']):
                name = f'执行 <code>{escape(execution)}</code>'
                execution_rows.append(f'<tr><td>{name}</td><td>—</td><td>—</td><td>—</td>'
                                      '<td>— / —</td><td>两侧均未执行到当前操作</td></tr>')
        if execution_rows:
            headers = ('执行', '对照范围', '同阶段时长（目标 / 基线）', '同阶段丢帧（目标 / 基线）',
                       '已观测丢帧（目标 / 基线）', '说明')
            execution_details = ('<details class="root-statistics-section">'
                '<summary><h3 style="display:inline">执行对照明细</h3></summary>'
                '<div class="root-cause-table-wrap"><table class="root-cause-table"><thead><tr>'
                + ''.join(f'<th scope="col">{label}</th>' for label in headers)
                + '</tr></thead><tbody>' + ''.join(execution_rows) + '</tbody></table></div></details>')
        coverage_notes = []
        if case_coverage:
            from .summary_framewise import case_operation_coverage_notes
            coverage_notes.extend(case_operation_coverage_notes(
                case_coverage, lambda identity: f'<code>{escape(identity)}</code>'))
        for side, other, missing, observed in (('baseline','target','基线','目标'),
                                              ('target','baseline','目标','基线')):
            for reason in ('missing_execution', 'execution_coverage_unverified'):
                items = missing_by_side[side, reason]
                if not items:
                    continue
                ids = '、'.join(f'<code>{escape(item["execution_id"])}</code>' for item in items)
                count = sum(item['counts'][other] for item in items)
                observations = f'{observed}已观测到 {count} 帧丢帧'
                if reason == 'missing_execution':
                    scope = '用例执行 ID' if case_coverage else '当前操作的可对照记录'
                    coverage_notes.append(f'{missing}缺少 {len(items)} 个{scope}（{ids}），{observations}。')
                else:
                    coverage_reasons[f'{missing}侧执行记录不完整'] = None
                    partial_comparisons.update((item['execution_id'], item.get('occurrence')) for item in items)
        stage_notes = []
        ordered = sorted(stage_comparisons.items(),
                         key=lambda item: (item[1]['counts']['target'] - item[1]['counts']['baseline'],
                                          -item[1]['counts']['baseline']),
                         reverse=True)
        for (title, basis), aggregate in ordered:
            counts = aggregate['counts']
            delta = counts['target'] - counts['baseline']
            if not delta:
                continue
            direction = '多' if delta > 0 else '少'
            sample = '各取等长区间' if basis == 'relative' else '按对应事件比较同一阶段'
            stage_notes.append(f'<li><strong>{title}比基线{direction} {abs(delta)} 帧</strong>。'
                               f'{aggregate["executions"]} 组区间{sample}，目标 {counts["target"]} 帧、'
                               f'基线 {counts["baseline"]} 帧。</li>')
        execution_notes = []
        if coverage_notes:
            title = '当前操作覆盖' if any(not_reached.values()) else '测试执行有差异'
            flow_coverage_notes.append(f'<li data-conclusion-kind="execution-variation"><strong>{title}</strong>。'
                                       + ''.join(coverage_notes) + '</li>')
        for target_longer, items in duration_differences.items():
            deltas = [abs(item['duration_comparison']['delta_ns']) for item in items]
            lower, upper = min(deltas)/1e9, max(deltas)/1e9
            span = f'{lower:.3f}' if min(deltas) == max(deltas) else f'{lower:.3f}–{upper:.3f}'
            direction = '长' if target_longer else '短'
            counts = {side: sum(item['counts'][side] for item in items) for side in _SIDES}
            delta = counts['target'] - counts['baseline']
            frame_delta = f'目标{"多" if delta > 0 else "少"} {abs(delta)} 帧' if delta else '两侧相同'
            title = '操作耗时变化'
            repeated = any('occurrence' in item for item in items)
            unit = '组操作对照' if repeated else '对执行'
            scope = '这些操作窗口' if repeated else '这些执行'
            execution_notes.append(
                f'<li data-conclusion-kind="execution-variation"><strong>{title}</strong>。'
                f'{len(items)} {unit}中，目标操作用时比基线{direction} {span} 秒。'
                f'{scope}的整段丢帧为目标 {counts["target"]} 帧、基线 {counts["baseline"]} 帧（{frame_delta}）。'
                '<details><summary>时长对照范围</summary><p>时长差的原因和它对丢帧的影响待核实。</p></details></li>')
        if partial_comparisons and execution_flow['windows']:
            scope = '、'.join(label+'侧' for side,label in (('target','目标'),('baseline','基线'))
                             if side in uncovered_sides)
            limitation = f'涉及{scope}缺少可核实的操作覆盖。' if scope else ''
            flow_coverage_notes.append(f'<li>{len(partial_comparisons)} 组执行对照的计时或采集覆盖不完整，'
                                       f'两侧对照限于已核实的区间。{limitation}</li>')
        if duration_checked and not duration_differences and not coverage_notes:
            unit = '组操作对照' if any('occurrence' in item for item in execution_flow['executions']) else '对执行'
            note = f'未发现明显操作时长差异。已核对 {duration_checked} {unit}。'
            execution_details += f'<details><summary>操作时长核对</summary><p>{note}</p></details>'
        startup_notes = list(system_startup_notes(execution_flow['executions']))
        if startup_notes:
            execution_details += ('<details><summary>系统启动画面阶段对照（仅供参考）</summary>'
                                  '<p>时长为系统线程 doFrame 区间，不计入应用丢帧或严格帧对。</p><ul>'
                                  + ''.join(f'<li>{escape(note)}</li>' for note in startup_notes)
                                  + '</ul></details>')
        if application_checks or comparison_details:
            execution_details += ('<details><summary>应用与操作事件核对</summary><ul>'
                                  + ''.join(application_checks + comparison_details) + '</ul></details>')
        flow_notes = behavior_notes + stage_notes + event_notes + flow_notes
        if execution_flow['windows']:
            flow_notes.extend(execution_notes)
        if covered_operations:
            out.append(f'<p>两侧均记录了 {covered_operations} 次相同操作。</p>')
        if not execution_flow['windows']:
            if flow_notes:
                out.extend(('<ol>', *flow_notes, '</ol>'))
            if execution_notes or flow_coverage_notes:
                out.extend(('<ul>', *execution_notes, *flow_coverage_notes, '</ul>'))
            side_notes = []
            for side, label in (('target', '目标'), ('baseline', '基线')):
                roots = []
                for group in preanalysis_statistics:
                    stats = group['statistics']
                    if side == 'baseline':
                        stats = stats.get('baseline_comparison') or {}
                    if count := stats.get('target_frames'):
                        roots.append((count, group.get('display_title') or group['title']))
                if roots:
                    highlights = '、'.join(f'{escape(title)}（{count} 帧）'
                                         for count, title in sorted(roots, key=lambda item: (-item[0], item[1]))[:3])
                    side_notes.append(f'{label}侧观测到{highlights}')
            observations = []
            if not counts_available:
                observed = [f'{label} {count} 帧' for label, count in (('目标', target), ('基线', baseline))
                            if type(count) is int and count > 0]
                if observed:
                    observations.append(f'已保存的丢帧记录中，{"，".join(observed)}')
            if side_notes:
                observations.append('；'.join(side_notes))
            reason = '、'.join(coverage_reasons)
            scope = '阶段耗时待核对' if execution_flow.get('behavior_followup_pending') else '缺少对应的阶段耗时'
            if has_review_reference:
                scope = '已有局部参照，尚未核实造成丢帧差异的原因'
            elif any((item.get('behavior') or {}).get('alignment_basis')=='drawing'
                     for item in execution_flow['executions']):
                scope = '无法按共同绘制区间归因，单帧对应以帧卡的独立证据为准'
            elif any({capture['side'] for capture in item.get('operation_captures',())
                      if capture.get('events') or capture.get('applications')} == set(_SIDES)
                     for item in execution_flow['executions']):
                scope = '同次操作两侧的已录观测可供对照，共同阶段和逐帧对应尚未核实'
            elif covered_operations:
                scope = '共同阶段和逐帧对应尚未核实'
            elif recorded_on_both:
                scope = '同次操作两侧均有录制覆盖，共同阶段和逐帧对应尚未核实'
            else:
                scope += '，无法判断哪些丢帧由版本变化引起'
            observations.append((reason + '，' if reason else '') + scope)
            if review_fact:
                out.append(section_html('frames',[review_fact]))
            out.append('<p>' + '。'.join(observations) + '。</p>')
            out.extend((coverage_note, '</section>'))
            return ''.join(out), execution_details + review_details
    mechanism_facts = []
    if comparison_prose and mechanism_frames:
        from .operation_mechanism_summary import operation_mechanism_groups
        grouped = operation_mechanism_groups(mechanism_frames,preanalysis_statistics)
        mechanism_facts, mechanism_details = _mechanism_comparison_facts(grouped['groups'])
        if mechanism_details:
            execution_details += ('<details><summary>配对机制证据</summary>'
                                  '<p>同一帧可能出现在多组，组间帧数和时长不可相加。</p>'
                                  +mechanism_details+'</details>')
    conclusions = defaultdict(dict)
    paired_baselines = defaultdict(dict)
    lock_groups = defaultdict(lambda: defaultdict(Counter))
    before_draw = defaultdict(Counter)
    render_waits = defaultdict(lambda: defaultdict(dict))
    waits_by_frame = {}
    lock_frames = {}
    saved_art_by_name = defaultdict(set)
    frame_rows = {row['observation_id']:row for row in (packet or {}).get('frames', ())}
    for row in frame_rows.values():
        trace = row.get('trace') or {}
        waits = trace.get('supplemental_lock_waits')
        if waits is None or (waits and 'owner_location' not in waits[0] and 'frame_platform' in trace):
            waits = _supplemental_lock_waits(trace)
        waits_by_frame[row['observation_id']] = waits
        if waits:
            lock_frames[row['observation_id']] = row
        if row['side']=='target':
            for cause in row.get('saved_causes', ()):
                if cause.get('root_cause_id')=='art_runtime_lock':
                    saved_art_by_name[cause['root_cause']].add(row['observation_id'])
            upstream = trace.get('investigation_checks', {}).get('upstream_wait_cause', {})
            edge = max(upstream.get('edges', ()),
                       key=lambda candidate: candidate['end_ns']-candidate['start_ns'], default=None)
            if edge and edge.get('waiting_marker'):
                wait = edge['end_ns']-edge['start_ns']
                state, observed, points = _waker_profile(edge)
                if observed*2 > wait:
                    finding = render_waits[edge['waiting_marker']['name']][state,tuple(point for point, _ in points)]
                    frame = row['observation_id']
                    finding[frame] = max(finding.get(frame, (0, 0, ())), (wait, observed, points))
        for wait in waits:
            title = wait['title'].partition('（')[0]
            lock_groups[title][row['side']][row['observation_id']] += wait['exclusive_sleep_ns']
            if row['side']=='target' and wait['phase']=='after_on_vsync':
                before_draw[title][row['observation_id']] += wait['exclusive_sleep_ns']
    transitions = {}
    crossings = () if no_shared else (packet or {}).get('threshold_crossings', ())
    for row in (*saved_frames, *(packet['frames'] if packet else ())):
        if row['side'] != 'target':
            continue
        frame = row['observation_id']
        if not no_shared and row.get('normal_to_jank_ms') is not None:
            transitions[frame] = row['normal_to_jank_ms']
        for cause in (() if comparison_prose and mechanism_frames else row.get('paired_causes', ())):
            label = cause['root_cause']
            function = cause.get('function')
            if isinstance(function, str) and function and function not in label:
                label = f'{label}（{function}）'
            key = (cause.get('root_cause_id'), label, '比基线多')
            values = conclusions[key]
            values[frame] = max(values.get(frame, 0), cause['contribution_delta_ns'])
            baseline_id = cause.get('baseline_observation_id')
            baseline_ns = cause.get('baseline_contribution_ns')
            if baseline_id and type(baseline_ns) is int:
                identity = cause.get('baseline_source_id'), baseline_id
                baseline_values = paired_baselines[key]
                baseline_values[identity] = baseline_values.get(identity,False) or baseline_ns>0
    findings = []
    operation_highlights = []
    ranked_note = ''
    reverse_findings = []
    ledger_details = ''
    if ranked_evidence is not None:
        for item in ranked_evidence['findings']:
            title = item['title']
            count = len(item['target_frames'])
            baseline_count = len(item['baseline_frames']) if all(
                record.get('baseline_count_known') for record in item['records']) else None
            if item['direction']=='baseline':
                reverse_findings.append(f'<li>{escape(title)}，基线额外耗时 {item["delta_ns"]/1e6:.3f} ms。</li>')
                continue
            frame_delta = item['verified_delta']
            scope = f'已核实新增 {frame_delta} 帧' if frame_delta is not None else f'涉及目标 {count} 帧'
            elapsed = f'{item["delta_ns"]/1e6:.3f} ms' if item['delta_ns'] is not None else '待核实'
            lower_bound = any((row.get('comparison') or {}).get('conservative') for row in item['records'])
            baseline_text = f'{baseline_count} 个对应帧' if baseline_count is not None else '已核实候选组'
            examples = []
            short_counts = {}
            for record in item['records']:
                point = record.get('comparison') or {}
                if point.get('focal_ns') is not None and point.get('mean_ns') is not None:
                    example = (f'{point["focal_ns"]/1e6:.3f} 比 {point["mean_ns"]/1e6:.3f} ms')
                    if sizes := point.get('candidate_bytes'):
                        size_label = (f'{min(sizes)/1024:g} KiB' if min(sizes)==max(sizes)
                                      else f'{min(sizes)/1024:g}–{max(sizes)/1024:g} KiB')
                        example = f'块读取量 {point["focal_bytes"]/1024:g} KiB 比 {size_label}，等待 '+example
                    if item['mechanism'].startswith('scheduler:short-runnable'):
                        short = point['short']
                        if 'control_mean_count' in short:
                            example = f'{short["focal_count"]} 比 {short["control_mean_count"]:g} 次，累计 '+example
                        owner = record['target_frame']
                        if owner not in short_counts or record['delta_ns']>short_counts[owner][0]:
                            short_counts[owner] = (record['delta_ns'],short['delta_count'])
                    if example not in examples:
                        examples.append(example)
            extra = sum(value for _,value in short_counts.values())
            count_note = (f'短等待多 {extra} 次，' if extra>0 else
                          f'短等待少 {-extra} 次，' if extra<0 else '短等待次数相同，' if short_counts else '')
            prefix = '累计等待' if short_counts else '耗时'
            headline = re.sub(r' \(owner tid: \d+\)(?= · |$)', '', title)
            headline = headline.replace(' · 帧内 · 处于休眠', ' 帧内休眠').replace(
                ' · 帧内 · 占用 CPU', ' 帧内 CPU 执行')
            if short_counts:
                headline = '短 Runnable 等 CPU'
            elif headline.startswith('postAndWait 帧内休眠'):
                headline = 'postAndWait 帧内等待'
            headline_html = escape(headline)
            records = [record.get('comparison') or {} for record in item['records']]
            if records and all(record.get('scope')=='layout_to_draw' for record in records):
                points = {tuple(record.get('trace_points') or ()) for record in records}
                span = frame_scope_label('layout_to_draw', next(iter(points)) if len(points)==1 else None)
                headline_html = f'{span}期间短时等 CPU' if short_counts else (
                    headline_html.replace('布局完成到开始绘制', span, 1)
                    if '布局完成到开始绘制' in headline_html else f'{span}期间，{headline_html}')
                formatted_titles[title] = (escape(title).replace('布局完成到开始绘制', span, 1)
                    if '布局完成到开始绘制' in title else f'{span}期间，{escape(title)}')
            evidence_note = escape('目标与基线候选均值：'+'、'.join(examples[:3])+'。') if examples else ''
            if lower_bound:
                evidence_note = '增量按基线候选上界计算。'+evidence_note
            if any(row.get('wait_wakeups') for row in records):
                wakes = _wait_evidence_record(item)
                if wakes:
                    focal_wake, *controls = wakes['comparison']['wait_wakeups']
                    evidence_note += ' 点位内代表性等待结束时，' + '，'.join(
                        f'{side}帧 {edge["frame_id"]} 由 {escape(edge["waker_name"])} 唤醒'
                        f'（此前等待 {(edge["end_ns"]-edge["start_ns"])/1e6:.3f} ms）'
                        for side, edge in [('目标', focal_wake), *(('基线', edge) for edge in controls[:2])]
                        if edge) + '。'
                    for side, edge in [('目标', focal_wake), *(('基线', edge) for edge in controls[:2])]:
                        profile = edge and edge.get('render_work')
                        if profile:
                            points = '、'.join(f'<code>{escape(name)}</code> {ns/1e6:.3f} ms'
                                                for name, ns in profile['points'])
                            evidence_note += (f'{side}在 <code>{escape(profile["waiting_point"])}</code> 内等待期间，'
                                              f'RenderThread {_RENDER_STATES[profile["state"]]} '
                                              f'{profile["elapsed_ns"]/1e6:.3f} ms'
                                              + (f'，主要点位为 {points}' if points else '') + '。')
                    if focal_wake.get('saved_sleep_root'):
                        evidence_note += escape(_sleep_root_detail(focal_wake))
                    elif ((investigation := focal_wake.get('operation_sleep_investigation') or {}).get('status')
                          in ('root_verified','blocker_verified')):
                        from .operation_sleep import root_text
                        evidence_note += root_text(investigation)
                    elif not focal_wake.get('render_work'):
                        evidence_note += '唤醒事件只确认等待的结束，等待起因仍待核实。'
                else:
                    evidence_note += ' Trace 未核实此点位休眠的唤醒方和等待起因。'
            elif item['mechanism']=='dependency:wait-union':
                links = sorted({entry['identity'] for record in records
                                for entry in record.get('comparisons', ())
                                if entry['status']=='measured'
                                and (entry['metrics'].get('client_wait_ns') or {}).get('delta_ns',0)>0})
                if links:
                    evidence_note += ' 同帧已核实等待增加的调用：' + '、'.join(map(escape, links[:3])) + '。'
            html = (f'<li data-conclusion-kind="scenario-difference"><strong>{headline_html}</strong>，{scope}，'
                    f'比基线{count_note}{prefix}{"至少" if lower_bound else ""}多 {elapsed}。</li>')
            findings.append(Candidate('scenario-difference', count, item['baseline_affected_count'], item['delta_ns'], html,
                frames=frozenset(item['target_frames']), verified_delta=frame_delta,
                table=(title, scope, baseline_text, elapsed), evidence_note=evidence_note,
                difference_category=_difference_category(item['mechanism'])))
        comparable = ranked_evidence['comparable']
        paired_transitions = ranked_evidence['transitions']
        gaps = ranked_evidence['gaps']
        target_transitions = len(paired_transitions['target_only_jank'])
        if target_transitions:
            if type(target) is int and type(baseline) is int and target>baseline:
                paired_delta = ranked_evidence['deltas']['paired']
                remainder = target-baseline-paired_delta
                if paired_delta>=0 and remainder>0:
                    ranked_note = f'另有 {remainder} 帧原始净差尚未通过唯一帧对应对账。'
            findings.append(Candidate('threshold-crossing', target_transitions, 0, None,
                f'<li data-conclusion-kind="threshold-crossing"><strong>{target_transitions} 帧逐一确认基线正常、目标丢帧</strong>。</li>',
                verified_delta=target_transitions,
                table=('唯一对应帧的判定变化',f'{target_transitions} 帧','基线正常',f'+{target_transitions} 帧')))
        milestone_rows = []
        milestone_work_tables = []
        def state_difference(bounds):
            if bounds is None:
                return '—'
            lo,hi = bounds
            if lo==hi:
                return f'{lo/1e6:+.3f} ms'
            return f'{lo/1e6:+.3f} 至 {hi/1e6:+.3f} ms'

        from .operation_frame_work import detail_window_min_ns
        detail_minimums = {row['identity']:detail_window_min_ns(row) for row in ranked_evidence.get('frames', ())}
        for group in ranked_evidence.get('frame_milestones', ()):
            measured = group['rows']
            scope=group.get('scope','target_only_jank')
            scope_label=MILESTONE_SCOPE_LABELS[scope]
            unit='对' if scope in ('target_only_jank','shared_jank') else '个'
            slower = [row for row in measured if row['duration']['delta_ns'] >=
                      max(1,detail_minimums.get(row['target_frame'],1))]
            def scope_points(row):
                focal = row.get('focal') or {}
                return focal.get('start_point'), focal.get('end_point')
            deltas = [row['duration']['delta_ns'] for row in slower]
            difference = sum(deltas)
            if slower:
                points = {scope_points(row) for row in measured}
                label = frame_scope_label(group['id'], next(iter(points)) if len(points)==1 else None)
                slower_label=(f'{scope_label}的样本中，{len(slower)}/{len(measured)} '
                              f'{unit}累计多 <strong>{difference/1e6:.3f} ms</strong>。')
                faster=[-row['duration']['delta_ns'] for row in measured if row['duration']['delta_ns']<0]
                if faster:
                    slower_label+=f'另有 {len(faster)} {unit}合计少 {sum(faster)/1e6:.3f} ms。'
                main=(f'{scope_label}的样本中，{len(slower)} {unit}累计多 '
                      f'<strong>{difference/1e6:.3f} ms</strong>。')
                facts = (f'<strong>{label}变慢。</strong>'
                         f'{slower_label}')
                if min(deltas)!=max(deltas):
                    facts += f'单帧多 {min(deltas)/1e6:.3f}–{max(deltas)/1e6:.3f} ms。'
                scheduler_rows = [row for row in slower if milestone_state_range(row,'running_ns') is not None]
                if scheduler_rows:
                    cpu = tuple(map(sum,zip(*(milestone_state_range(row,'running_ns') for row in scheduler_rows))))
                    ready = tuple(map(sum,zip(*(milestone_state_range(row,'runnable_ns') for row in scheduler_rows))))
                    if len(scheduler_rows)!=len(slower):
                        facts += f'其中 {len(scheduler_rows)} 对可核算主线程状态。'
                    if cpu[0]>0:
                        facts += f'主线程在 CPU 上{"至少" if cpu[0]!=cpu[1] else ""}多执行 {cpu[0]/1e6:.3f} ms。'
                    else:
                        facts += f'主线程 CPU 执行差额 {state_difference(cpu)}。'
                    facts += f'就绪后等 CPU 的差额为 {state_difference(ready)}。'
                    if cpu[0]>0 and len(scheduler_rows)==len(slower):
                        main+=f'主线程{"至少" if cpu[0]!=cpu[1] else ""}多执行 <strong>{cpu[0]/1e6:.3f} ms</strong>。'
                else:
                    facts += '主线程调度状态证据不足。'
                if scope=='target_only_jank' and len(measured)<target_transitions:
                    facts += f'共核实 {target_transitions} 对基线正常、目标丢帧，其中本阶段可计时 {len(measured)} 对。'
                description, table, brief = _milestone_cpu_work(slower)
                if table:
                    facts += ' '+description
                    milestone_work_tables.append(table)
                operation_highlights.append(Candidate('milestone-difference', len(slower), 0, difference,
                    f'<li data-conclusion-kind="milestone-difference">{facts}</li>',
                    frames=frozenset(row['target_frame'] for row in slower)))
                example = max(slower,key=lambda row:row['duration']['delta_ns'])
                sample = (f'代表目标帧 {escape(str(example["target_vsync"]))} 对基线帧 '
                          f'{escape(str(example["baseline_vsync"]))}，这段多 '
                          f'{example["duration"]["delta_ns"]/1e6:.3f} ms。')
                principal_phases.append((scope,difference,label,main,slower_label,brief,
                                         operation_highlights[-1].frames,sample))
            for row in measured:
                label = frame_scope_label(group['id'], scope_points(row))
                values = [f'{row["duration"]["delta_ns"]/1e6:+.3f} ms',
                          *(state_difference(milestone_state_range(row,state))
                            for state in ('running_ns','runnable_ns','sleep_ns','blocked_ns'))]
                milestone_rows.append(f'<tr><td>{escape(str(row["target_vsync"]))}</td>'
                                      f'<td>{escape(str(row["baseline_vsync"]))}</td><td>{escape(scope_label)}</td><td>{label}</td>'
                                      + ''.join(f'<td>{escape(value)}</td>' for value in values)+'</tr>')
        if milestone_rows:
            headings = ('目标帧','基线帧','对照范围','同口径区间','区间差额','CPU 执行','就绪后等 CPU','休眠','阻塞')
            ledger_details = ('<details><summary>同一帧内阶段的逐帧对照</summary><table><thead><tr>'
                +''.join(f'<th scope="col">{heading}</th>' for heading in headings)
                +'</tr></thead><tbody>'+''.join(milestone_rows)+'</tbody></table>'
                +''.join(milestone_work_tables)+'</details>')
        findings.extend(operation_highlights)
        cpu_highlights=_frame_cpu_highlights(ranked_evidence.get('frame_cpu', ()))
        findings.extend(cpu_highlights)
        findings.extend(_shared_render_highlights(ranked_evidence))
        findings.extend(_worker_dependency_highlights(ranked_evidence))
        for sleep_root in _saved_sleep_highlights(ranked_evidence) if frame_cpu else ():
            findings.append(Candidate('saved-sleep-root',1,None,None,
                '<li data-conclusion-kind="saved-sleep-root"><strong>主线程长休眠已追到阻塞线程。</strong>'
                +escape(_sleep_root_detail(sleep_root))+'<details><summary>基线等待链</summary>'
                '<p>对应基线等待链待核实。</p></details></li>'))
        ipc_highlights = _paired_ipc_highlights(ranked_evidence)
        findings.extend(ipc_highlights)
        operation_highlights.extend(ipc_highlights)
        if unresolved:=len(gaps['target_transitions_without_causal_attribution']):
            ranked_note += f'已建立唯一对应的样本中，{unresolved} 帧的丢帧原因待核实。'
            if any(item.source=='milestone-difference' for item in operation_highlights):
                ranked_note += ('现有 Trace 尚无法确认这些 CPU 增量是否触发了丢帧。' if milestone_work_tables else
                    '现有 Trace 尚未定位新增执行时间对应的具体函数，也无法确认这段增量是否触发了丢帧。')
        if note := baseline_jank_note(frame_cpu) or cpu_note:
            ledger_details += f'<p>{note}</p>'
        ledger_details += cpu_details
        ledger_details += ('<details><summary>丢帧对账</summary>'
            f'<p>逐帧核对了目标 {comparable["target"]} 帧，基线 {comparable["baseline"]} 帧。'
            f'唯一核实的配对中，双侧均丢帧 {len(paired_transitions["shared_jank"])} 对，'
            f'仅目标丢帧 {len(paired_transitions["target_only_jank"])} 对，仅基线丢帧 {len(paired_transitions["baseline_only_jank"])} 对。'
            f'已核实归因 {len(ranked_evidence["attributed_target_frames"])} 帧，'
            f'{len(gaps["no_unique_pair"])} 条丢帧记录缺少唯一帧对照。</p>')
        if gaps.get('frame_work'):
            ledger_details += f'<p>{len(gaps["frame_work"])} 条帧工作对照存在候选或采集覆盖缺口，详情见逐帧工作回执。</p>'
        ledger_details += '</details>'
        if reverse_findings:
            ledger_details += '<details><summary>反向对照</summary><ul>'+''.join(reverse_findings)+'</ul></details>'
        if stage_comparisons := ranked_evidence.get('stage_frame_comparisons'):
            ledger_details += '<details><summary>同阶段帧对照</summary><ul>'
            for row in stage_comparisons:
                side = '目标' if row['side']=='target' else '基线'
                frames = '、'.join(map(str,row['candidates']))
                ledger_details += f'<li>{side}帧 {row["frame_id"]}，对照帧 {frames}。{escape(row["note"])}</li>'
            ledger_details += '</ul></details>'
        points = []
        for row in ranked_evidence.get('shared_point_comparisons', ()):
            label = '目标' if row['side']=='target' else '基线'
            for control in row['controls']:
                for point in control['points']:
                    cells = (f'{label}帧 {row["frame_id"]}',str(control['frame_id']),point['point'],
                             f'{point["focal_ns"]/1e6:.3f} ms',f'{point["control_ns"]/1e6:.3f} ms',
                             f'{point["delta_ns"]/1e6:+.3f} ms')
                    points.append('<tr>'+''.join(f'<td>{escape(cell)}</td>' for cell in cells)+'</tr>')
        if points:
            headers = ('本侧帧','对侧参考帧','已对齐点位','本侧','对侧','差额')
            ledger_details += ('<details><summary>共有点位的耗时</summary>'
                '<p>以下仅比较能核实起止的点位。整帧对应及丢帧变化待核实。</p><table><thead><tr>'
                +''.join(f'<th scope="col">{header}</th>' for header in headers)
                +'</tr></thead><tbody>'+''.join(points)+'</tbody></table></details>')
        dependency_rows = []
        for row in ranked_evidence.get('dependency_waits', ()):
            side = '目标' if row['side']=='target' else '基线'
            label = f'{side}帧 {row["frame_id"]}，对照帧 '+ '、'.join(map(str,row['candidate_frames']))
            if row['status'] in ('insufficient','unobserved'):
                description = 'Trace 信息不足。未核实双侧依赖端点和对应的等待区间。'
            else:
                families = {'ipc':'IPC', 'lock':'锁', 'task':'任务', 'buffer':'Buffer'}
                names = '、'.join(families.get(name,name) for name in row['families'])
                values = [f'{entry["wait_ns"]/1e6:.3f} ms' +
                          (f'（依赖关系重叠 {entry["overlap_removed_ns"]/1e6:.3f} ms 已去重）'
                           if entry['overlap_removed_ns'] else '') for entry in row['sides']]
                description = f'{names}。{side} {values[0]}，对侧 '+ '、'.join(values[1:])+'。'
                if row['status']=='partial':
                    description += '部分依赖端点或等待覆盖不足，仅对照双方均核实的区间。'
                examples = [f'{entry["name"]} 的重复等待 {entry["focal_ns"]/1e6:.3f} 比 '
                            f'{entry["control_mean_ns"]/1e6:.3f} ms'
                            for entry in row.get('covered_work', ())[:3]]
                if examples:
                    description += '已归入依赖耗时的工作点位（本侧比对侧候选均值）'+ '、'.join(examples)+'。'
            lifecycle_rows = []
            for entry in row.get('comparisons', ()):
                identity = entry['identity']
                if entry['status']!='measured':
                    lifecycle_rows.append(f'<li><code>{escape(identity)}</code> 的双侧请求、回复或恢复端点不足。</li>')
                    continue
                labels = {'delivery_ns':'请求送达','service_ns':'接收至发出回复',
                          'wake_after_reply_ns':'回复至唤醒','resume_after_wake_ns':'唤醒至恢复执行',
                          'reply_receive_after_resume_ns':'恢复执行至收到回复','client_wait_ns':'调用方等待'}
                metrics = entry['metrics']
                segments = [f'{name} {metrics[key]["focal_ns"]/1e6:.3f} ms，比对侧上界 '
                            f'{metrics[key]["delta_ns"]/1e6:+.3f} ms'
                            for key,name in labels.items() if key in metrics]
                status = '本侧区间新增该调用。' if entry.get('new_in_window') else ''
                if entry.get('worker_process_comparison')=='different':
                    status += '双侧执行进程发生变化。'
                lifecycle_rows.append(f'<li><code>{escape(identity)}</code>。{status}'
                                      + escape('，'.join(segments)) + '。</li>')
            breakdown = '<ul>'+''.join(lifecycle_rows)+'</ul>' if lifecycle_rows else ''
            dependency_rows.append(f'<li>{escape(label)}。{escape(description)}{breakdown}</li>')
        if dependency_rows:
            ledger_details += ('<details><summary>依赖链耗时去重</summary>'
                '<p>按帧等待线程的墙钟区间去重。被等待线程的耗时作为链路分解。</p><ul>'
                +''.join(dependency_rows)+'</ul></details>')
    top_findings = []
    incomplete_comparison = False
    longer_roots = []
    for group in preanalysis_statistics:
        if group.get('root_cause_id') in ('unknown','content_submission_observed'):
            continue
        stats = group['statistics']
        baseline = stats.get('baseline_comparison') or {}
        target_count, baseline_count = stats.get('target_frames'), baseline.get('target_frames')
        if type(target_count) is not int or target_count <= 0:
            continue
        label = escape(group.get('display_title') or group['title'])
        delta = baseline.get('frame_delta')
        target_ns, baseline_ns = stats.get('target_ns'), baseline.get('target_ns')
        if type(delta) is int and delta > 0:
            description = (f'目标 {target_count} 帧，基线 {baseline_count} 帧' if frame_cpu or 'io_files' in group
                           else f'记录到该原因的丢帧比基线多 {delta} 帧')
        elif baseline_count is None:
            incomplete_comparison = True
            description = f'目标涉及 {target_count} 帧，基线覆盖待核对'
        elif baseline.get('root_facts_complete') is not True and target_count > baseline_count:
            incomplete_comparison = True
            if not baseline_count:
                description = f'目标记录 {target_count} 帧，基线暂无同类记录'
            elif 'io_files' in group:
                description = f'目标 {target_count} 帧，基线 {baseline_count} 帧'
            else:
                description = f'比基线多 {target_count-baseline_count} 帧'
        elif (frame_cpu and delta is not None and delta<=0 and target_ns is not None
              and baseline_ns is not None and target_ns>baseline_ns):
            if len(stats.get('roots', ())) == 1 and not (
                    stats.get('unquantified_roots') or baseline.get('unquantified_roots')):
                frames_text=(f'两侧均为 {target_count} 帧' if delta==0
                             else f'目标 {target_count} 帧，基线 {baseline_count} 帧')
                longer_roots.append(Candidate('root-duration',target_count,baseline_count,target_ns-baseline_ns,
                    f'<li data-conclusion-kind="root-duration"><strong>{label}</strong>，{frames_text}，'
                    f'记录影响时长从 {baseline_ns/1e6:.2f} ms 增到 {target_ns/1e6:.2f} ms'
                    f'（多 {(target_ns-baseline_ns)/1e6:.2f} ms）。</li>'))
            continue
        else:
            continue
        if target_ns is not None:
            description += f'，目标侧记录影响时长 {target_ns/1e6:.2f} ms'
            if baseline_ns is not None:
                description += f'，基线 {baseline_ns/1e6:.2f} ms'
        if 'io_files' in group:
            files = []
            for side, name in (('target','目标'),('baseline','基线')):
                file = group['io_files'][side]
                if file is None:
                    files.append(f'{name}主要文件及 I/O 次数未记录')
                    continue
                count = file.get('count')
                count_text = f'关联 I/O {count} 次' if count is not None else 'I/O 次数未记录'
                file_ns = file.get('impact_duration_ns', file.get('impact_ns'))
                impact = (f'，{"估算" if file.get("estimated") else ""}文件影响时长 {file_ns/1e6:.2f} ms'
                          if file_ns is not None else '')
                identity = file['file']
                file_label = '主要文件身份' if identity.startswith('dev ') and ' ino ' in identity else '主要文件'
                files.append(f'{name}{file_label} <code>{escape(identity)}</code>（代表帧{count_text}{impact}）')
            description += ('。' + '；'.join(files) if any(group['io_files'].values())
                            else '，Trace 未记录主要文件及 I/O 次数')
        baseline_sort = (None if baseline_count==0 and baseline.get('root_facts_complete') is False
                         else baseline_count)
        impact_delta = (target_ns-baseline_ns if target_ns is not None and baseline_ns is not None
                        else target_ns if delta is not None and baseline_count==0 else None)
        art_frames = frozenset().union(*(saved_art_by_name.get(name, ())
                                         for name in group['title'].split('；')))
        findings.append(Candidate('root-increase', target_count, baseline_sort, impact_delta,
            f'<li data-conclusion-kind="root-increase"><strong>{label}</strong>，{description}。</li>',
            role='saved_art_lock' if len(art_frames)==target_count else '', frames=art_frames,
            metric='root_occurrence' if delta is not None else '',label=group.get('display_title') or group['title'],
            difference_category=group.get('root_cause_id') or ''))
    has_root_increases = bool(findings)
    compare_versions = bool(operation) and operation.get('has_baseline',True)
    target_only, baseline_only = coverage.get('target_only_frames',0), coverage.get('baseline_only_frames',0)
    execution_frames = target_only + baseline_only
    different_coverage = execution_frames or any(
        row['category'] in ('target_only', 'baseline_only') for row in coverage.get('executions', ()))
    target_locks = [(title, sides) for title, sides in lock_groups.items()
                    if max(sides.get('target', {}).values(),default=0)>=_SUMMARY_LOCK_WAIT_NS]
    references = (packet or {}).get('phase_references',())
    phase_investigation = (packet or {}).get('phase_investigation', {})
    class_groups = defaultdict(list)
    for sample in phase_investigation.get('class_work_increase', ()):
        class_groups[sample['dominant_class']].append(sample)
    unresolved_phase = phase_investigation.get('unresolved_before_callback', ())
    reference_findings = defaultdict(dict)
    baseline_gaps = {}
    for reference in references:
        baseline_gaps[reference['observation_id']] = reference['baseline_gap_ns']
        evidence = reference['evidence']
        for change in evidence.get('increases',()):
            metric = evidence['state']['metric']
            reference_findings[change['name'],metric][reference['observation_id']] = change
    execution_test = (packet or {}).get('test') or {}
    has_case_comparison = {sample['side'] for sample in (packet or {}).get('samples', ())} == set(_SIDES)
    measured_shared = (not no_shared and execution_test.get('status')=='measured'
                       and execution_test.get('method')=='paired_permutation')
    test_note = ''
    if measured_shared:
        paired_runs = execution_test['execution_counts']['target']
        test_note = (f'{paired_runs} 对共有执行的等长窗口内，'
                     f'目标每次执行平均丢帧差 {execution_test["effect_frames_per_execution"]:+.2f} 帧')
        adjusted = execution_test.get('holm_p_value')
        if adjusted is not None:
            test_note += f'（Holm 校正 p={adjusted:.3g}）'
        test_note += '。'
    if (compare_versions or conclusions or findings or target_locks or transitions
            or different_coverage or reference_findings or render_waits or class_groups or unresolved_phase
            or crossings or measured_shared or flow_notes or flow_coverage_notes or mechanism_facts or review_fact
            or (no_shared and has_case_comparison)):
        for marker, cases in class_groups.items():
            lower = [sample['lower_increase_ns']/1e6 for sample in cases]
            increase = f'{lower[0]:.2f}' if min(lower)==max(lower) else f'{min(lower):.2f}–{max(lower):.2f}'
            findings.append(Candidate('scenario-difference', len(cases), None,
                sum(sample['lower_increase_ns'] for sample in cases),
                '<li data-conclusion-kind="scenario-difference"><strong>绘帧前 ART 类相关 CPU 时间增加</strong>。'
                f'{len(cases)} 帧在绘帧前都记录到 <code>{escape(marker)}</code>。'
                f'同阶段对照中，窗口内全部类相关切片的独占 CPU 每帧至少多 {increase} ms。</li>',
                role='class_work', frames=frozenset(sample['observation_id'] for sample in cases),
                class_bounds={sample['observation_id']:(
                    sample['lower_increase_ns'], sample['target_ns']-sample['baseline_ns'],
                    baseline_gaps.get(sample['observation_id'], 0)) for sample in cases},
                table=(f'绘帧前 ART 类相关 CPU 增加（{marker}）',
                       f'{len(cases)} 帧\n{_range_ms(sample["target_ns"] for sample in cases)}',
                       _range_ms(sample['baseline_ns'] for sample in cases),
                       f'每帧至少多 {increase} ms')))
        if unresolved_phase:
            gaps = [sample['drawing_gap_ns']/1e6 for sample in unresolved_phase]
            callback_max = max(sample['callback_to_frame_ns'] for sample in unresolved_phase)/1e6
            findings.append(Candidate('unresolved', len(gaps), None, None,
                '<li data-conclusion-kind="unresolved"><strong>绘帧间隔与 VSync 回调</strong>。'
                f'{len(gaps)} 个目标丢帧样本的绘帧间隔为 {min(gaps):.2f}–{max(gaps):.2f} ms，'
                f'收到 VSync 后均在 {callback_max:.2f} ms 内开始绘帧。'
                '<details><summary>回调前的证据范围</summary>'
                '<p>Trace 信息不足以核实回调前的原因。</p></details></li>',
                role='callback_gap', frames=frozenset(sample['observation_id'] for sample in unresolved_phase),
                impact_by_frame={sample['observation_id']:sample['drawing_gap_ns']-sample['baseline_gap_ns']
                                 for sample in unresolved_phase},
                table=('绘帧间隔与 VSync 回调',
                       f'{len(gaps)} 帧\n绘帧间隔 {_range_ms(sample["drawing_gap_ns"] for sample in unresolved_phase)}',
                       _range_ms(sample['baseline_gap_ns'] for sample in unresolved_phase), '—')))
        for marker, groups in render_waits.items():
            frames = {frame for visits in groups.values() for frame in visits}
            examples = []
            for (state, _), visits in groups.items():
                wait, observed, points = max(visits.values())
                names = '、'.join(f'<code>{escape(point)}</code> {duration/1e6:.2f} ms' for point, duration in points)
                prefix = '代表样本等待'
                if len(groups) > 1:
                    prefix = '1 帧等待' if len(visits)==1 else f'{len(visits)} 帧中最长等待'
                examples.append((wait,
                    f'{prefix} {wait/1e6:.2f} ms，'
                    f'期间 RenderThread {_RENDER_STATES[state]} {observed/1e6:.2f} ms'
                    f'{f"（其中 {names}）" if names else ""}。'))
            samples = ''.join(description for _, description in sorted(examples, reverse=True))
            cpu_frames = reference_findings.get((marker, 'running_ns'), {})
            overlap = ''
            if cpu_frames:
                shared = len(frames.intersection(cpu_frames))
                overlap = (f'与主线程 CPU 时间增加的样本重合 {shared} 帧。' if shared else
                           '与主线程 CPU 时间增加的样本是两组不同的帧。')
            findings.append(Candidate('scenario-difference', len(frames), None, None,
                f'<li data-conclusion-kind="scenario-difference">'
                f'<strong>主线程等待 RenderThread（<code>{escape(marker)}</code>）</strong>，'
                f'涉及 {len(frames)} 个目标丢帧样本，均由 RenderThread 唤醒主线程。'
                f'{samples}{overlap}<details><summary>基线对照范围</summary>'
                '<p>基线对应帧待核实。</p></details></li>',
                role='render_wait', frames=frozenset(frames),
                impact_by_frame={frame:max(visits[frame][0] for visits in groups.values() if frame in visits)
                                 for frame in frames},
                table=(f'等待 RenderThread（{marker}）',
                       f'{len(frames)} 帧\n最长等待 {max(wait for wait, _ in examples)/1e6:.2f} ms',
                       '待核实', '—')))
        for key, per_frame in conclusions.items():
            root_id, label, measure = key
            lo, hi = min(per_frame.values()), max(per_frame.values())
            duration = f'{hi/1000000:.2f} ms' if lo==hi else f'{lo/1000000:.2f}–{hi/1000000:.2f} ms'
            baseline_frames = paired_baselines.get(key)
            findings.append(Candidate('scenario-difference',len(per_frame),sum(baseline_frames.values()) if baseline_frames else None,
                             sum(per_frame.values()),f'<li data-conclusion-kind="scenario-difference">'
                             f'<strong>{escape(label)}</strong>，{measure} {duration}，'
                             f'涉及 {len(per_frame)} 个目标版丢帧样本。</li>', frames=frozenset(per_frame),
                             difference_category=_difference_category(f'native-cause:{root_id}'),
                             table=(label, f'{len(per_frame)} 帧',
                                    f'{sum(baseline_frames.values())} 帧' if baseline_frames else '待核实',
                                    f'{measure} {duration}')))
        state_labels = dict(running_ns='独占 CPU 时间',runnable_ns='就绪待调度时间',
                            sleep_ns='独占睡眠时间',blocked_ns='独占不可中断等待')
        for (name,metric), cases in reference_findings.items():
            strongest = max(cases.values(),key=lambda change:change['min_delta_ns'])
            target_ms, baseline_ms = (strongest[side][metric]/1e6 for side in _SIDES)
            delta_ms = strongest['min_delta_ns']/1e6
            shortest = min(c['min_delta_ns'] for c in cases.values())/1e6
            spread = f'每个样本的增量下界为 {shortest:.2f}–{delta_ms:.2f} ms。' if shortest<delta_ms else ''
            callback_lengths = [(trace['frame_end_ns']-trace['frame_start_ns'])/1e6 for identity in cases
                                if (trace := frame_rows.get(identity, {}).get('trace')) and
                                'frame_start_ns' in trace and 'frame_end_ns' in trace]
            callback = (f'目标绘帧回调耗时 {min(callback_lengths):.2f}–{max(callback_lengths):.2f} ms。'
                        if len(callback_lengths)==len(cases) and len(cases)>1 else '')
            windows = {frame:(change['target']['start_ns'],change['target']['end_ns'],change['min_delta_ns'])
                       for frame, change in cases.items() if 'start_ns' in change['target'] and 'end_ns' in change['target']}
            findings.append(Candidate('scenario-difference', len(cases), None,sum(c['min_delta_ns'] for c in cases.values()),
                f'<li data-conclusion-kind="scenario-difference">'
                f'<strong>主线程{state_labels[metric]}增加（<code>{escape(name)}</code>）</strong>。'
                f'同阶段对照涉及 {len(cases)} 个目标丢帧样本。{callback}{spread}'
                f'代表样本目标 {target_ms:.2f} ms，基线 {baseline_ms:.2f} ms，至少多 {delta_ms:.2f} ms。</li>',
                role='slice', frames=frozenset(cases), metric=metric, windows=windows, label=name,
                impact_by_frame={frame:change['min_delta_ns'] for frame, change in cases.items()},
                table=(f'主线程{state_labels[metric]}增加（{name}）',
                       f'{len(cases)} 帧\n代表样本 {target_ms:.2f} ms',
                       f'代表样本 {baseline_ms:.2f} ms',
                       '每帧至少多 '+_range_ms(c['min_delta_ns'] for c in cases.values()))))
        for title, sides in target_locks:
            stats = []
            measured = {side:[ns for ns in frames.values() if ns>=_SUMMARY_LOCK_WAIT_NS]
                        for side, frames in sides.items()}
            for side, label in (('target','目标'),('baseline','基线')):
                samples = measured.get(side)
                if samples is None:continue
                if not samples:
                    stats.append(f'{label}样本均低于 1 ms')
                    continue
                lo, hi = min(samples)/1e6, max(samples)/1e6
                duration = f'{hi:.2f} ms' if lo==hi else f'{lo:.2f}–{hi:.2f} ms/帧'
                stats.append(f'{label} {len(samples)} 帧，独占等待 {duration}')
            strongest = sides['target'].most_common(2)
            before = before_draw[title].most_common(1)
            if before and before[0][1]>=_SUMMARY_LOCK_WAIT_NS:
                frame = before[0][0]
                if frame not in {identity for identity, _ in strongest}:
                    strongest[1:] = [(frame, sides['target'][frame])]
            examples = [(lock_frames[frame], ns, before_draw[title][frame])
                        for frame, ns in strongest if ns>=_SUMMARY_LOCK_WAIT_NS]
            labels = []
            owner_scope = ''
            for row, ns, before_ns in examples:
                elapsed = row['trace'].get('on_vsync_to_frame_ns')
                before_scope = before_ns>=_SUMMARY_LOCK_WAIT_NS and elapsed is not None
                owners = Counter()
                locations = defaultdict(Counter)
                for wait in waits_by_frame[row['observation_id']]:
                    if wait['title'].partition('（')[0]!=title or (before_scope and wait['phase']!='after_on_vsync'):
                        continue
                    key = wait.get('owner_name'), wait.get('owner_tid')
                    owners[key] += wait['exclusive_sleep_ns']
                    position = wait.get('owner_location')
                    if position:
                        locations[key]['持锁位置', position] += wait['exclusive_sleep_ns']
                    elif wait.get('waiting_location'):
                        locations[key]['等待位置', wait['waiting_location']] += wait['exclusive_sleep_ns']
                key, owner_ns = owners.most_common(1)[0]
                owner_name = key[0]
                owner = f'持锁线程 {escape(owner_name)}' if owner_name else ''
                position = locations[key].most_common(1)
                location = ''
                if position:
                    (role, site), _ = position[0]
                    source = re.search(r'\(([^()]+:[1-9]\d*)\)$', site)
                    location = f'（{role} <code>{escape(source[1] if source else site)}</code>）'
                if owner:
                    wait_text = f'等待{owner} {owner_ns/1e6:.2f} ms{location}'
                elif location:
                    wait_text = f'等锁 {owner_ns/1e6:.2f} ms{location}'
                else:
                    wait_text = f'{owner_ns/1e6:.2f} ms 的锁等待'
                    owner_scope = ('<details><summary>锁等待证据范围</summary>'
                                   '<p>部分代表帧的持锁方名称和源码位置待确认。</p></details>')
                if before_scope:
                    labels.append(f'收到回调后 {elapsed/1e6:.2f} ms 才开始绘帧，其中{wait_text}')
                elif ns!=owner_ns:
                    labels.append(f'累计等锁 {ns/1e6:.2f} ms，其中{wait_text}')
                else:
                    labels.append(wait_text)
            baseline_samples = measured.get('baseline')
            findings.append(Candidate('root-increase', len(measured['target']),
                             len(baseline_samples) if baseline_samples is not None else None,
                             sum(measured['target'])-sum(baseline_samples) if baseline_samples is not None else None,
                             f'<li data-conclusion-kind="root-increase"><strong>{escape(title)}</strong>。目标 {"，另一个样本 ".join(labels)}。'
                             f'{"，".join(stats)}。{owner_scope}</li>', role='lock',
                             frames=frozenset(frame for frame, ns in sides['target'].items()
                                              if ns>=_SUMMARY_LOCK_WAIT_NS),
                             metric='art_runtime_lock' if title.startswith('ART ') else 'monitor_wait',
                             example=f'{escape(title)}代表样本{labels[0]}。',
                             table=(title, f'{len(measured["target"])} 帧\n{_range_ms(measured["target"])}',
                                    f'{len(baseline_samples)} 帧\n{_range_ms(baseline_samples)}'
                                    if baseline_samples else '无达标样本' if baseline_samples==[] else '待核实',
                                    '—')))
        grouped_crossings = defaultdict(list)
        for cross in crossings:
            fact = cross['target']
            grouped_crossings[fact['detector'], fact['unit'], fact['threshold'],
                              cross['adjacent_count_crossing']].append(cross)
        for (detector, unit, threshold, adjacent), pairs in grouped_crossings.items():
            def magnitude(value):
                return f'{value/1e6:g}' if unit == 'ns' else f'{value:g}'
            target_values = [cross['target']['value'] for cross in pairs]
            baseline_values = [cross['baseline']['value'] for cross in pairs]
            values = ['–'.join(magnitude(value) for value in sorted({min(items), max(items)}))
                      for items in (baseline_values, target_values)]
            label = '临界帧跨线' if adjacent else '判定阈值跨线'
            metric = ('雷达上报值' if unit == 'count' else
                      '雷达报告跳过时长' if detector == 'harmony_radar' else '帧时长')
            suffix = '' if unit == 'count' else ' ms'
            findings.append(Candidate('threshold-crossing', len(pairs), 0, None,
                f'<li data-conclusion-kind="threshold-crossing"><strong>{label}</strong>，'
                f'{len(pairs)} 帧。{metric}由基线 {values[0]}{suffix} 升到目标 {values[1]}{suffix}。</li>',
                table=(label, f'{len(pairs)} 帧\n{values[1]}{suffix}', f'{values[0]}{suffix}', '由正常转为丢帧')))
        if transitions and not crossings and packet is None:
            lo, hi = min(transitions.values()), max(transitions.values())
            delta_text = f'{lo:+.2f}' if lo == hi else f'{lo:+.2f} 至 {hi:+.2f}'
            findings.append(Candidate('threshold-crossing', len(transitions),0,None,
                             f'<li data-conclusion-kind="threshold-crossing">{len(transitions)} 个匹配样本由基线正常帧变为目标丢帧，'
                             f'帧时长变化 {delta_text} ms。距判定阈值尚未核实。</li>'))
        if execution_flow is None and (different_coverage or (no_shared and has_case_comparison)):
            shared_delta = coverage.get('comparable_frame_count_delta')
            common = (f'共有执行丢帧差 {shared_delta:+d} 帧。' if shared_executions and shared_delta is not None
                      else '没有同执行对照。' if no_shared else '同执行差值不可用。')
            coverage_note = (f'仅目标执行涉及 {target_only} 帧丢帧，仅基线执行涉及 {baseline_only} 帧。'
                             if 'target_only_frames' in coverage else '')
            missing_baseline = list(dict.fromkeys(
                row['execution_label'] for row in coverage.get('executions', ())
                if row['category']=='target_only' and row['execution_label']!='未提供'))
            if missing_baseline:
                ids = '、'.join(f'<code>{escape(identity)}</code>' for identity in missing_baseline)
                impact = f'，涉及目标 {target_only} 帧丢帧' if 'target_only_frames' in coverage else ''
                coverage_note = f'基线缺少可对比的 {len(missing_baseline)} 次用例执行（{ids}）{impact}。'
                if baseline_only:
                    coverage_note += f'仅基线执行涉及 {baseline_only} 帧丢帧。'
            findings.append(Candidate('execution-variation', target_only, baseline_only, None,
                '<li data-conclusion-kind="execution-variation"><strong>测试条件存在差异</strong>。'
                f'{coverage_note}{common}</li>'))
        if test_note:
            findings.append(Candidate('execution-variation', 0, None, None,
                '<li data-conclusion-kind="execution-variation"><strong>共有执行的丢帧差异检验</strong>。'
                f'{test_note}</li>'))
        if compare_versions and ranked_evidence is None:
            if not has_root_increases:
                missing_root_facts = any((group['statistics'].get('baseline_comparison') or {}).get(
                    'root_facts_complete') is False for group in preanalysis_statistics)
                root_note = ('基线根因记录不完整，发生次数变化待核对。' if missing_root_facts
                             else '当前记录暂无可核对的同类根因增量。')
                findings.append(Candidate('root-increase', 0, None, None,
                    '<li data-conclusion-kind="root-increase"><strong>同类根因增量</strong>。'
                    +root_note+'</li>', role='status'))
            strict = 0 if no_shared else (packet or {}).get('strict_normal_pair_count', 0)
            if strict and not crossings:
                ledger_details += ('<details><summary>帧判定对照覆盖</summary>'
                    f'<p>{strict} 对正常帧与丢帧已匹配，双侧同口径的判定值未能核实。</p></details>')
            investigated = [row for row in (packet or {}).get('frames', ())
                            if row['side']=='target' and row.get('trace')]
            stages = {key:Counter() for key in _CHECK_LABELS}
            for row in investigated:
                for key, counter in stages.items():
                    counter[row['trace'].get('checks', {}).get(key, 'not_queried')] += row['count']
            missing = [_CHECK_LABELS[key]
                       for key, counts in stages.items() if counts['missing'] or counts['partial']]
            remaining = [_CHECK_LABELS[key] for key, counts in stages.items() if counts['not_queried']]
            if missing:
                observed = sum(row['count'] for row in investigated
                               if row['trace'].get('checks', {}).get('application_vsync_callback')=='observed'
                               and any(edge.get('waker_name') for edge in row['trace'].get('investigation_checks', {})
                                       .get('upstream_wait_cause', {}).get('edges', ())))
                unknown_note = (f'{observed} 帧查到了应用侧 VSync 回调和结束等待的唤醒线程。' if observed else '')
                unknown_note += 'Trace 信息不足，仍无法核实'+'、'.join(missing).replace('上游等待来源', '等待起因')+'。'
                if remaining:
                    unknown_note += '另有样本尚未核查'+'、'.join(remaining)+'。'
            elif remaining:
                unknown_note = '尚未核查'+'、'.join(remaining)+'。'
            elif packet and any(row['status']!='reused_verified' for row in packet['frames']):
                unknown_note = '部分丢帧缺少可用的 Trace 回执或双侧归因证据。'
            else:
                unknown_note = ''
            if unknown_note:
                ledger_details += '<details><summary>Trace 证据覆盖</summary><p>'+escape(unknown_note)+'</p></details>'
        top_findings, _ = select_conclusions(findings, verified_ranking=ranked_evidence is not None)
        visible = top_findings
        if comparison_prose:
            visible = [item for item in visible if not (
                item.source=='root-increase' and item.baseline_count is None or
                item.role=='status' and item.source=='root-increase')]
        behavior_facts = ([fact_html(note, 'application-mismatch' if note.startswith(
                              '<li data-conclusion-kind="application-mismatch">') else 'operation-behavior')
                           for note in flow_notes]
                          +[fact_html(note,'operation-coverage') for note in flow_coverage_notes]
                          if comparison_prose else flow_notes+flow_coverage_notes)
        if review_fact:
            behavior_facts.append(review_fact)
        if operation_highlights and not frame_cpu:
            visible = [item for item in visible if item.source!='scenario-difference'
                       or item.verified_delta is not None]
        if frame_cpu:
            scope_notes = [item.html for item in visible if item.source=='execution-variation' and item.role!='status']
            problems = _operation_problem_list(ranked_evidence,visible,principal_phases,longer_roots,preanalysis_statistics)
            for resource in resource_findings:
                storage = next((i for i,item in enumerate(problems) if item.difference_category=='io_blocking'),None)
                if resource.difference_category=='I/O 阻塞' and storage is not None:
                    from dataclasses import replace
                    root = problems[storage]
                    problems[storage] = replace(root,html=root.html.removesuffix('</li>')+
                                                fact_content(resource.html)+'</li>')
                else:
                    problems.append(resource)
            facts = [fact_html(item.html,item.source,item.target_count,item.delta_ns) for item in problems]
            statuses = [item.html for item in visible if item.role=='status']
            if facts or mechanism_facts or scope_notes or behavior_facts or statuses:
                out.append(section_html('frames',
                    [*facts,*mechanism_facts,*behavior_facts,*scope_notes,_AGENT_CONCLUSIONS,*statuses]))
        else:
            single_frame_roots = [item for item in visible if item.metric == 'root_occurrence'
                                  and item.target_count == 1 and item.baseline_count == 0
                                  and item.label] if counts_available and operation['target_count'] == 1 and operation['baseline_count'] == 0 else []
            main_items = [item for item in visible if item.role != 'status']
            single_frame_note = ''
            if len(single_frame_roots) > 1:
                durations = {group.get('display_title') or group['title']: group['statistics'].get('target_ns')
                             for group in preanalysis_statistics}
                names = [escape(item.label) + (f'（{durations[item.label]/1e6:.2f} ms）'
                         if durations.get(item.label) is not None else '') for item in single_frame_roots]
                main_items = [item for item in main_items if item not in single_frame_roots]
                single_frame_note = ('<li data-conclusion-kind="root-increase">这一个目标丢帧同时记录到'
                                     + '、'.join(names) + '。各项为记录影响时长，可能重叠。</li>')
                execution_details += ('<details><summary>单帧根因记录</summary><ul>'
                                      + ''.join(item.html for item in single_frame_roots) + '</ul></details>')
            statuses = [item.html for item in visible if item.role=='status']
            if comparison_prose:
                lead = [fact_html(single_frame_note,'root-increase',1)] if single_frame_note else []
                main_notes = [fact_html(item.html,item.source,item.target_count,item.delta_ns) for item in main_items]
                if lead or main_notes or mechanism_facts or behavior_facts or statuses:
                    out.append(section_html('frames',
                        [*lead,*main_notes,*mechanism_facts,*behavior_facts,_AGENT_CONCLUSIONS,*statuses]))
            else:
                out.extend(('<ol class="summary-problems">', single_frame_note, *(item.html for item in main_items),
                            *behavior_facts,_AGENT_CONCLUSIONS,*statuses,'</ol>'))
            if ranked_note:
                ledger_details += f'<details><summary>配对证据覆盖</summary><p>{escape(ranked_note)}</p></details>'
            if ranked_evidence is not None and sum(item.source == 'scenario-difference' for item in visible) > 1:
                out.append('<p>同一帧可能涉及多项差异，以上帧数和耗时不可相加。</p>')
        if incomplete_comparison:
            note = '<p>基线根因记录不完整，记录数差只用于核对样本。</p>'
            if comparison_prose:
                execution_details += note
            else:
                out.append(note)
    else:
        out.append('<p>本次操作的丢帧统计见下方。</p>')
    if background and not frame_cpu:
        out.append(background)
        background = ''
    out.extend((coverage_note, '</section>'))
    summary = ''.join(out)
    table_groups = defaultdict(list)
    for item in top_findings:
        if item.table is None:
            continue
        title, *measures = item.table
        if ranked_evidence is not None and title=='唯一对应帧的判定变化':
            continue
        category = item.difference_category or ({
            'class_work': '函数负载', 'callback_gap': '绘帧与 VSync', 'render_wait': '线程依赖与等待',
            'lock': '锁与同步', 'saved_art_lock': '锁与同步', 'slice': {
                'running_ns': '函数负载', 'runnable_ns': '调度与 CPU 供给',
            }.get(item.metric,'线程依赖与等待'),
        }.get(item.role) or ('丢帧判定变化' if item.source=='threshold-crossing' else '其他已记录差异'))
        cells = ''.join(f'<td class="root-cause-impact">{"<br>".join(escape(value).splitlines())}</td>'
                        for value in measures)
        table_groups[category].append(f'<th scope="row" class="root-cause-title">{formatted_titles.get(title, escape(title))}</th>{cells}'
                          '<td><details class="root-cause-frames"><summary>查看证据</summary>'
                          f'<ul>{item.html}</ul>'
                          + (f'<p>{item.evidence_note}</p>' if item.evidence_note else '') + '</details></td>')
    out = []
    if table_groups:
        columns = ''.join(f'<col style="width:{width}%">' for width in (13,18,17,16,16,20))
        headers = ''.join(f'<th scope="col">{label}</th>' for label in
                          ('一级分类','二级分类','目标影响','基线参照','差异','证据'))
        bodies = []
        for label, rows in table_groups.items():
            category = f'<th scope="rowgroup" rowspan="{len(rows)}" class="root-cause-category">{escape(label)}</th>'
            bodies.append('<tbody><tr>'+category+rows[0]+'</tr>'
                          +''.join(f'<tr>{row}</tr>' for row in rows[1:])+'</tbody>')
        out.append('<details class="root-statistics-section" data-difference-categories><summary><h3 style="display:inline">差异统计</h3></summary>'
                   '<div class="root-cause-table-wrap">'
                   f'<table class="root-cause-table"><colgroup>{columns}</colgroup>'
                   f'<thead><tr>{headers}</tr></thead>{"".join(bodies)}</table></div>{background}</details>')
    elif background:
        out.append('<details class="root-statistics-section" data-difference-categories>'
                   '<summary><h3 style="display:inline">差异统计</h3></summary>'+background+'</details>')
    return summary, ''.join(out) + execution_details + review_details + ledger_details


def revise_native_stage_observations(evidence, observations):
    """Admit host-native observations from the interval investigation in known stages."""
    if not observations:
        return evidence
    available = {tuple(sorted((sid, *span) for sid,span in stage['windows'].items())): stage
                 for stage in evidence['execution_flow'].get('stages', ())}
    checked = {}
    for observation in observations.values():
        sides = observation.get('sides') or ()
        if (not observation.get('comparable_stage') or len(sides)!=2
                or {side['side'] for side in sides}!=set(_SIDES)
                or any(side['incomplete'] for side in sides)):
            continue
        windows = tuple(sorted((side['source_id'],side['start_ns'],side['end_ns']) for side in sides))
        if stage := available.get(windows):
            checked[stage['execution_id'],stage['index']] = dict(execution_id=stage['execution_id'],
                stage_index=stage['index'], windows=stage['windows'], counts={side['side']:side['counts'] for side in sides})
    if not checked:
        return evidence
    ledger = dict(evidence['comparison_ledger'], late_stage_observations=list(checked.values()))
    lines = []
    for item in checked.values():
        target,baseline = (item['counts'][side]['jank'] for side in _SIDES)
        lines.append(f'<li>执行 <code>{escape(str(item["execution_id"]))}</code>，第 {item["stage_index"]+1} 段，'
                     f'绘帧观测中的丢帧记录为目标 {target}、基线 {baseline}。</li>')
    details = evidence['details_html']+'<details><summary>调查阶段新增的原生观测</summary><ul>'+''.join(lines)+'</ul></details>'
    return dict(evidence, comparison_ledger=ledger,details_html=details,summary_revision=2)


def render(packet):
    return ''.join(render_sections(packet))


def investigation_conclusions(frames):
    """Read distinct conclusions from successful or usable partial investigations."""
    conclusions = {}
    for frame in frames:
        answer = (frame.get('answer_markdown') or '').strip()
        if frame.get('status') not in ('succeeded', 'partial') or not answer:
            continue
        section = re.search(r'^#{2,6}[ \t]+(?:主要)?结论[ \t]*[：:]?[ \t]*\n(.*?)(?=^#{2,6}[ \t]|\Z)',
                            answer, flags=re.M | re.S)
        if section:
            lines = re.split(r'^\s*(?:[-*+] |\d+[.)] )', section[1], flags=re.M)
        else:
            # Older saved answers put their main finding before the evidence.
            paragraphs = re.split(r'\n\s*\n', answer)
            lines = [next((paragraph for paragraph in paragraphs if not paragraph.startswith('#')), '')]
        for line in lines:
            text = ' '.join(line.replace('**', '').replace('`', '').replace('预分析', '已有记录').split())
            if text:
                conclusions[text] = None
    return list(conclusions)


def revise_summary(summary, frames):
    """Reuse the agent's stated conclusions without deriving new impact from prose."""
    conclusions = investigation_conclusions(frames)
    if not conclusions:
        return summary
    items = ''.join(f'<li>{escape(text)}</li>' for text in conclusions)
    if _AGENT_CONCLUSIONS in summary:
        return summary.replace(_AGENT_CONCLUSIONS, items, 1)
    return summary.removesuffix('</section>') + '<ol>' + items + '</ol></section>'
