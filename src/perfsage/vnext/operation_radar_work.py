"""Investigate the recorded radar interval before its application callback."""
from collections import defaultdict
from contextlib import nullcontext
from html import escape,unescape
import re

from perfsage import native_unit
from .contracts import stable_id
from .operation_conclusion_policy import Candidate, worth_highlight
from .operation_radar import investigate_capture
from .summary_sources import map_summary_queries
from . import operation_sleep

_MISSING = {
    'radar_window_crosses_stage':'雷达窗起止跨出可比阶段',
    'detector_window_unavailable':'缺少与应用回调绑定的雷达窗起止',
    'trace_loss_observed':'Trace 记录有丢失',
    'unique_admitted_stage_unavailable':'缺少唯一可比阶段',
    'frame_or_detector_unavailable':'未找到与帧边界对应的原生回执',
    'native_radar_window_unavailable':'原生库未提供雷达窗回执',
    'source_investigation_failed':'Trace 取证失败',
    'incomplete_export':'Trace 窗口导出不完整',
    'operation_window_no_trace_events':'操作窗口内未采到可用的 Trace 事件',
}


def radar_gap(samples):
    reasons = dict.fromkeys(_MISSING.get(sample['status'],'帧前窗口不可用') for sample in samples)
    return '帧前取证受限：'+'、'.join(reasons)+'。'


def collect(plan, work, reviews, check, *, ledger=None):
    """Borrow each missing capture once, including frames admitted as point references."""
    by_source = defaultdict(dict)
    samples = {}
    scopes = []
    members_by_token = {}
    minimums = {}
    reviewed = {row['observation_id']:row for row in reviews}
    for row in work['rows']:
        focal = row['focal']
        if not row.get('stage_windows'):
            token = row['observation_id']
            samples[token] = dict(status='unique_admitted_stage_unavailable')
            scopes.append((row,[(token,row['frame_id'])]))
            continue
        review = reviewed[row['observation_id']]
        controls = row['candidates'] or [
            dict(point, start_ns=point['frame_start_ns'], end_ns=point['frame_end_ns'])
            for point in row.get('point_comparisons', ())]
        members = []
        for index,frame in enumerate([focal,*controls]):
            source, thread = frame['source_id'],frame['thread_id']
            lo,hi = row['stage_windows'][source]
            start = (review.get('focal_start_ns',frame['start_ns']) if index==0 else frame['start_ns'])
            work_packet = frame.get('work', {})
            start = work_packet.get('frame_start_ns',start)
            token = stable_id('operation-radar-work',(source,thread,start,frame['frame_id'],lo,hi))
            members.append((token,frame['frame_id']))
            members_by_token[token] = source, thread, plan.rows.get(frame.get('observation_id'))
            minimum=row.get('detail_min_ns',0)
            minimums[token]=min(minimums.get(token,minimum),minimum)
            if 'radar_before_frame' in work_packet:
                samples[token] = work_packet['radar_before_frame']
            elif thread and lo<=start<hi:
                by_source[source][token] = dict(id=token,thread_id=thread,start_ns=start,
                    frame_id=frame['frame_id'],stage_start_ns=lo,stage_end_ns=hi)
        scopes.append((row,members))
    source_requests = {source: [dict(item,detail_min_ns=minimums[token])
                                for token,item in items.items() if token not in samples]
                       for source,items in by_source.items()}

    def read_source(item):
        source, requests = item
        check()
        borrow = plan.source_inputs.borrow([source],check) if plan.source_inputs is not None else nullcontext(plan.sources)
        try:
            with borrow as sources:
                result = investigate_capture(sources[source],plan.operation_configuration,plan.operation['app_name'],
                    min(x['stage_start_ns'] for x in requests),max(x['stage_end_ns'] for x in requests),plan.directory,
                    frames=[],work_frames=requests,bounded=True,cancelled=lambda: (check() or False),
                    source_inputs=plan.source_inputs)
        except native_unit.NativeUnitCancelled:
            raise
        except (OSError,RuntimeError,ValueError):
            check()
            result = dict(status='source_investigation_failed')
        return requests, result

    active = ((source, requests) for source, requests in source_requests.items() if requests)
    for requests, result in map_summary_queries(plan.source_inputs, read_source, active):
        for receipt in result.get('frame_work', ()):
            samples[receipt['id']] = receipt.get('radar_before_frame',dict(status='native_radar_window_unavailable'))
        for item in requests:
            samples.setdefault(item['id'],dict(status=result.get('reason') or (
                'frame_or_detector_unavailable' if result['status']=='measured' else result['status'])))
    projected = {}
    pending = []
    for token, (source, thread, saved) in members_by_token.items():
        sample = _project((token, None), samples, saved)
        projected[token] = sample
        covered = {tuple(span) for dep in sample.get('dependencies', ()) for span in dep.get('intervals', ())}
        for wake in sample.get('wakeups', ()):
            minimum=minimums[token] or operation_sleep.LONG_SLEEP_NS
            if wake['end_ns']-wake['start_ns']>=minimum and (wake['start_ns'], wake['end_ns']) not in covered:
                pending.append((source,thread,dict(wake,detail_min_ns=minimum)))
    frame_wakes = []
    worker_wakes = []
    if ledger is not None:
        frames = {row['identity']:row for row in ledger['frames']}
        minimum_by_frame={row['observation_id']:row.get('detail_min_ns') for row in work['rows']}
        for finding in ledger['findings']:
            focal_key='baseline_frame' if finding['direction']=='baseline' else 'target_frame'
            for record in finding['records']:
                wakes = (record.get('comparison') or {}).get('wait_wakeups', ())
                minimum=minimum_by_frame.get(record.get(focal_key)) or operation_sleep.LONG_SLEEP_NS
                for key, wake in zip(('target_frame','baseline_frame'), wakes):
                    if not wake or wake['end_ns']-wake['start_ns']<minimum:
                        continue
                    if frame := frames.get(record.get(key)):
                        source, thread = frame['source_id'], frame['thread_id']
                        if render := wake.get('render_work'):
                            if render.get('scheduler_ns',{}).get('sleep_ns',0)>=minimum:
                                scope=dict(start_ns=wake['start_ns'],end_ns=wake['end_ns'],worker_scope=True,detail_min_ns=minimum)
                                pending.append((source,wake['waker_tid'],scope))
                                worker_wakes.append((source,wake['waker_tid'],wake,render))
                        elif not wake.get('saved_sleep_root'):
                            pending.append((source,thread,dict(wake,detail_min_ns=minimum)))
                            frame_wakes.append((source, thread, wake))
    supplemental = operation_sleep.investigate(plan, pending, check)
    for source, thread, wake in frame_wakes:
        if evidence := supplemental.get((source, thread, wake['start_ns'], wake['end_ns'])):
            wake['operation_sleep_investigation'] = evidence
    for source, thread, wake, render in worker_wakes:
        if evidence := supplemental.get((source,thread,wake['start_ns'],wake['end_ns'])):
            render['downstream_wait']=evidence
    for token, sample in projected.items():
        source, thread, _ = members_by_token[token]
        for wake in sample.get('wakeups', ()):
            if evidence := supplemental.get((source, thread, wake['start_ns'], wake['end_ns'])):
                wake['operation_sleep_investigation'] = evidence
                if evidence['status'] in ('root_verified', 'blocker_verified'):
                    sample['dependencies'].append(dict(evidence, kind='scoped_sleep',
                        wait_ns=wake['end_ns']-wake['start_ns']))
    def project(member, minimum):
        token, frame = member
        sample=dict(projected.get(token) or _project(member, samples),frame_id=frame)
        if 'wakeups' in sample:
            sample['wakeups']=[wake for wake in sample['wakeups'] if wake['end_ns']-wake['start_ns']>=minimum]
        return sample
    return [dict(observation_id=row['observation_id'],side=row['side'],frame_id=row['frame_id'],
                 decision=row['decision'],execution_id=row['execution_id'],
                 focal=project(members[0],row.get('detail_min_ns',0)),
                 references=[project(ref,row.get('detail_min_ns',0)) for ref in members[1:]]) for row,members in scopes]


def _project(member, samples, saved=None):
    token,frame = member
    raw = samples.get(token,dict(status='frame_or_detector_unavailable'))
    if raw['status']!='measured':
        return dict(frame_id=frame,status=raw['status'])
    if (raw.get('trace_integrity') or {}).get('status')=='loss_observed':
        return dict(frame_id=frame,status='trace_loss_observed')
    scheduler = raw['operation_scheduler']
    named = sorted((point for point in raw['operation_state_slices'] if point['running_ns']),
                   key=lambda point:-point['running_ns'])
    waits = sorted((wake for wake in raw['wakeup_observations']
                    if raw['start_ns']<=wake['start_ns']<wake['end_ns']<=raw['end_ns']
                    and wake.get('waker_name')),key=lambda wake:wake['start_ns']-wake['end_ns'])
    evidence = []
    for cause in (saved or {}).get('conclusions', ()):
        prior = cause.get('saved_sleep_dependency')
        if (not prior or not prior['blocker_name'] or not prior['observed_wait_ns']
                or prior.get('source_id') not in (None,saved.get('source_id'))
                or prior.get('waiting_thread_id') not in (None,saved.get('thread_id'))):
            continue
        same = sorted({(wake['start_ns'],wake['end_ns']) for wake in waits if wake['waker_tid']==prior['blocker_tid']})
        observed = same
        if prior.get('intervals'):
            same = sorted(set(same).intersection(map(tuple,prior['intervals'])))
        elif len(same)!=prior['segments'] and saved.get('start_ns') is not None:
            same = [(a,b) for a,b in same if saved['start_ns']<=a<b<=saved['end_ns']]
        if (len(same)==prior['segments'] and sum(b-a for a,b in same)==prior['observed_wait_ns']
                and all(a[1]<=b[0] for a,b in zip(same,same[1:]))):
            evidence.append(dict(kind='saved_sleep',name=prior['blocker_name'],point=prior['function'],
                                 wait_ns=prior['observed_wait_ns'],function_ns=prior['function_ns'],
                                 runnable_ns=prior['runnable_ns'],mechanism=prior['mechanism'],intervals=same))
        elif any(saved['start_ns']<=a<b<=saved['end_ns'] for a,b in observed):
            evidence.append(dict(kind='saved_sleep_frame_scope',name=prior['blocker_name'],
                wait_ns=prior['observed_wait_ns'],segments=prior['segments'],mechanism=prior['mechanism'],
                point=prior['function'],function_ns=prior['function_ns'],runnable_ns=prior['runnable_ns']))
    for record in raw.get('dependency_records', ()):
        lifecycle = record.get('operation_lifecycle') or {}
        worker = lifecycle.get('worker_name') or record.get('worker_thread_name')
        if not worker or record.get('observation_only') or not lifecycle:
            continue
        wait = lifecycle.get('client_wait_ns',0)
        if wait and raw['start_ns']<=lifecycle.get('request_ns',0)<lifecycle.get('resume_ns',0)<=raw['end_ns']:
            evidence.append(dict(kind='ipc',name=worker,point=lifecycle['identity'],wait_ns=wait,
                                 service_ns=lifecycle['reply_send_ns']-lifecycle['receive_ns'],
                                 intervals=[(span['start_ns'],span['end_ns'])
                                            for span in lifecycle.get('wait_intervals', ())]))
    for lock in raw.get('lock_owners', ()):
        if not lock.get('thread_name') or not lock.get('ownership_boundary'):
            continue
        for span in lock['intervals']:
            if raw['start_ns']<=span['start_ns']<span['end_ns']<=raw['end_ns']:
                evidence.append(dict(kind='lock',name=lock['thread_name'],point=lock['marker'],
                                     wait_ns=span['end_ns']-span['start_ns'],owner_states=lock.get('states_ns', {}),
                                     intervals=[(span['start_ns'],span['end_ns'])]))
    return dict(frame_id=frame,status='measured',basis=raw['basis'],callback=raw['callback'],
                duration_ns=raw['end_ns']-raw['start_ns'],radar_end_ns=raw['radar_end_ns'],
                start_ns=raw['start_ns'],end_ns=raw['end_ns'],detector_value=raw['detector_value'],
                scheduler=scheduler,trace_integrity=raw['trace_integrity'],
                unmarked_running_ns=scheduler['running_ns']-sum(p['running_ns'] for p in named),
                class_running_ns=(raw.get('operation_art_observations') or {}).get('class_descriptor_exclusive_running_ns'),
                points=named[:6],wakeups=waits[:3],
                dependencies=sorted(evidence,key=lambda item:-item['wait_ns'])[:3])


def crossing_differences(ledger, rows):
    crossing = dict(ledger['transitions']['target_only_jank'])
    for row in rows:
        refs = row['references']
        focal = row['focal']
        if (row['observation_id'] in crossing and len(refs)==1
                and refs[0]['status']=='measured' and refs[0]['basis']==focal['basis']):
            difference = focal['duration_ns']-refs[0]['duration_ns']
            yield difference,row,refs[0]


def crossing_delays(ledger, rows):
    return [record for record in crossing_differences(ledger,rows) if record[0]>0]


def problems(ledger):
    """Project radar receipts as evidence for the CPU and dependency findings."""
    crossing = dict(ledger['transitions']['target_only_jank'])
    rows = [row for row in ledger.get('radar_before_frame', ())
            if row['side']=='target' and row['focal']['status']=='measured']
    delayed = crossing_delays(ledger,rows)

    cpu = ''
    frames = set()
    total = sum(delta for delta,_,_ in delayed)
    if worth_highlight(len(delayed),total):
        delta,row,ref = max(delayed,key=lambda item:item[0])
        focal = row['focal']
        frames.update(sample['observation_id'] for _,sample,_ in delayed)
        cpu = (f'{len(delayed)} 对由正常变为丢帧的样本，进入绘帧回调前累计多 <strong>{total/1e6:.3f} ms</strong>。'
               f'目标帧 {row["frame_id"]} 对基线帧 {ref["frame_id"]}，进入 '
               f'<code>{escape(focal["callback"])}</code> 前多 {delta/1e6:.3f} ms。'
               +_running_work(focal))

    references = [row for row in rows if row['observation_id'] not in crossing
                  and row['decision'] in ('comparable_group','single_control','reference_only')
                  and row['focal']['scheduler']['running_ns']>row['focal']['scheduler']['sleep_ns']]
    if references:
        row = max(references,key=lambda item:item['focal']['scheduler']['running_ns'])
        focal = row['focal']
        if worth_highlight(1,focal['scheduler']['running_ns']):
            frames.add(row['observation_id'])
            cpu += f'目标帧 {row["frame_id"]} 的帧前窗口中，'+_running_work(focal)
            named = max(references,key=lambda item:item['focal'].get('class_running_ns') or 0)
            if named is not row and (classes := named['focal'].get('class_running_ns') or 0)>=1_000_000:
                frames.add(named['observation_id'])
                cpu += f'目标帧 {named["frame_id"]} 的类定义点位占用 {classes/1e6:.3f} ms CPU。'
            if not any(ref['status']=='measured' and ref['basis']==focal['basis'] for ref in row['references']):
                cpu += f'基线缺少与 {row["frame_id"]} 同口径的帧前窗口，该帧增量待核实。'

    waits = defaultdict(lambda: defaultdict(dict))
    for row in rows:
        focal = row['focal']
        for dep in focal['dependencies']:
            if dep['kind'] in ('saved_sleep','scoped_sleep') and worth_highlight(1,dep['wait_ns']):
                owner = dep['name']
                matches = waits[owner][dep.get('mechanism'), dep.get('point')]
                prior = matches.get(row['observation_id'])
                if prior is None or (dep.get('mechanism') is not None, dep['wait_ns']) > (
                        prior[1].get('mechanism') is not None, prior[1]['wait_ns']):
                    matches[row['observation_id']] = row, dep
    sleep = []
    for owner, mechanisms in waits.items():
        measured = frozenset(identity for group in mechanisms.values() for identity in group)
        examples = sorted((max(group.values(),key=lambda item:item[1]['wait_ns'])
                           for group in mechanisms.values()),key=lambda item:-item[1]['wait_ns'])
        details = []
        for row,dep in examples:
            downstream = next((wake['downstream_wait'] for wake in row['focal']['wakeups']
                               if wake['waker_name']==owner and wake.get('downstream_wait') and
                               wake['start_ns']==dep.get('start_ns') and wake['end_ns']==dep.get('end_ns')),None)
            detail = (f'目标帧 {row["frame_id"]} 等待 '
                      f'<strong>{dep["wait_ns"]/1e6:.3f} ms</strong>。')
            if not downstream or dep.get('mechanism'):
                detail += operation_sleep.root_text(dep)
            if dep['kind']=='scoped_sleep' and (saved := next((item for item in row['focal']['dependencies']
                    if item['kind']=='saved_sleep_frame_scope' and item['name']==owner),None)):
                detail += (f'同帧的完整等待记录包含 {saved["segments"]} 段，共 {saved["wait_ns"]/1e6:.3f} ms'
                           + ('，其中核实该线程 CPU 供给不足。' if saved.get('mechanism')=='cpu_supply' else '。'))
            if downstream:
                detail += (f'沿同一等待区间核实，<code>{escape(owner)}</code> 又等待 '
                           f'<code>{escape(downstream["name"])}</code> {downstream["wait_ns"]/1e6:.3f} ms。')
                detail += operation_sleep.root_text(downstream)
            details.append(detail)
        text = (f'<strong>主线程在绘帧前等待 <code>{escape(owner)}</code>。</strong>'
                f'{len(measured)} 个目标丢帧样本核实了等待对象。'+'<br>'.join(details))
        related = [(row,wake) for row in rows if row['observation_id'] not in measured
                   for wake in row['focal']['wakeups'][:1] if wake['waker_name']==owner
                   and worth_highlight(1,wake['end_ns']-wake['start_ns'])]
        if related:
            other,wake = max(related,key=lambda item:item[1]['end_ns']-item[1]['start_ns'])
            text += (f'同一线程也唤醒了目标帧 {other["frame_id"]} 的主线程，此前等待 '
                     f'{(wake["end_ns"]-wake["start_ns"])/1e6:.3f} ms，该段依赖起因仍待核实。')
        text += '基线对应等待链待核实。'
        sleep.append(Candidate('radar-sleep',len(measured),None,examples[0][1]['wait_ns'],
                              f'<li>{text}</li>',metric=owner,frames=measured))

    if not sleep:
        longest = max(((wake['end_ns']-wake['start_ns'],row,wake)
                       for row in rows for wake in row['focal']['wakeups'][:1]
                       if wake['end_ns']-wake['start_ns']>=operation_sleep.LONG_SLEEP_NS),
                      key=lambda item:item[0],default=None)
        if longest:
            delay,row,wake = longest
            text = ('<strong>绘帧前出现长休眠。</strong>'
                    f'目标帧 {row["frame_id"]} 的一段等待持续 {delay/1e6:.3f} ms，'
                    f'由 <code>{escape(wake["waker_name"])}</code> 唤醒。阻塞起因和基线对应链待核实。')
            sleep.append(Candidate('radar-wakeup',1,None,delay,f'<li>{text}</li>',
                                  frames=frozenset((row['observation_id'],))))
    return cpu,frames,total,sleep


def refresh_wait_findings(html, ledger):
    """Replace only saved wait findings when a new Trace result arrives."""
    from .summary_editor import fact_html

    updates = {item.metric:item for item in problems(ledger)[-1] if item.source=='radar-sleep'}
    seen = set()

    def replace(match):
        owner = unescape(match.group(1))
        if owner not in updates:
            return match.group(0)
        if owner in seen:
            return ''
        seen.add(owner)
        item = updates[owner]
        return fact_html(item.html,item.source,item.target_count,item.delta_ns)

    return re.sub(r'<!-- fact:radar-sleep:[^>]*--><li><strong>主线程在绘帧前等待 <code>(.*?)</code>'
                  r'.*?</li><!-- /fact -->',replace,html,flags=re.S)


def _running_work(focal):
    state = focal['scheduler']
    parts = [f'主线程在该段运行 {state["running_ns"]/1e6:.3f} ms']
    if (classes := focal.get('class_running_ns') or 0)>=1_000_000:
        parts.append(f'类定义点位占用其中 {classes/1e6:.3f} ms')
    elif point := next((p for p in focal['points'] if p['running_ns']>=1_000_000),None):
        parts.append(f'<code>{escape(point["name"])}</code> 占用其中 {point["running_ns"]/1e6:.3f} ms')
    if (unknown := focal['unmarked_running_ns'])>=1_000_000:
        parts.append(f'{unknown/1e6:.3f} ms 缺少具体同步点位')
    return '，'.join(parts)+'。'
