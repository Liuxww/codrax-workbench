"""Whole-operation resource screening and single-side follow-up."""
from collections import defaultdict
from contextlib import nullcontext
from html import escape
from statistics import quantiles

from perfsage import native_unit

from .contracts import stable_id
from .operation_resources import _measure_windows
from .summary_statistics import ms


def operation_windows(manifest, packets, saved_frames):
    windows = defaultdict(lambda: defaultdict(list))
    declarations = defaultdict(set)
    for packet in packets.values():
        packet['operation_resources'] = []
    for scope in manifest.get('local_scopes', ()):
        key = (scope.get('application_name'), scope.get('test_case_name'), scope.get('operation_name'))
        if key not in packets or scope.get('side') != 'target' or scope.get('time_domain') != 'trace':
            continue
        declarations[key].add((scope.get('source_id'), scope.get('test_case_execution_id'),
                              scope.get('start_us'), scope.get('end_us')))
    for key, rows in saved_frames.items():
        if key not in packets:
            continue
        for frame in rows.values():
            scope = frame['scope']
            declarations[key].add((frame['source_id'], scope.get('test_case_execution_id'),
                                  scope.get('operation_start_us'), scope.get('operation_end_us')))
    sources = {s['source_id']: s for s in manifest['sources'] if s.get('side') == 'target'}
    seen = set()
    for key, items in declarations.items():
        for sid, execution, start, end in sorted(items, key=lambda item: str(item)):
            if sid not in sources or not all(type(v) is int for v in (start, end)) or end <= start:
                continue
            execution = execution or sources[sid].get('test_case_execution_id')
            identity = stable_id('single-operation-resource', (key, sid, start, end))
            if identity in seen:
                continue
            seen.add(identity)
            window = dict(id=identity, start_ns=start*1000, end_ns=end*1000, frames=[])
            windows[key[0]][sid].append(window)
            packets[key]['operation_resources'].append(dict(source_id=sid, execution=execution, window=window))
    return windows


def record_window(target, measured, coverage):
    target.update(layer=coverage.get('layer'), platform=coverage.get('platform'),
                  application_pid=coverage.get('application_pid'), trace_integrity=coverage.get('trace_integrity'),
                  capture_coverage=coverage.get('capture_coverage'))
    identity = target['window']['id']
    if identity in coverage['outside_budget']:
        target['reason'] = 'stage_window_exceeds_native_query_budget'
    elif (target['trace_integrity'] or {}).get('status') == 'loss_observed':
        target['reason'] = 'trace_loss_observed'
    elif identity not in measured:
        target['reason'] = coverage.get('reason') or 'window_unavailable'
    else:
        target['families'] = measured[identity]['families']


def _main_value(receipt, family, metric):
    return next((row['value'] for row in receipt.get('families', {}).get(family, {}).get('metrics', ())
                 if row['metric'] == metric and row['object'] == 'main'), None)


def _phase_ranges(receipt, events):
    window = receipt['window']
    lo, hi = window['start_ns'], window['end_ns']
    pid = receipt['application_pid']
    layer = 'guest' if receipt['platform'] == 'guest' else (
        'harmony' if receipt['platform'] in ('harmony', 'openharmony') else 'android')
    relevant = [event for event in events if event['pid'] == pid and event['layer'] == layer
                and lo < event['timestamp_ns'] < hi]
    landmarks = [('操作开始', lo)]
    for kinds in (('bind',), ('resume',), ('focus_gain', 'focus_change')):
        marker = next((event for event in relevant if event['kind'] in kinds
                       and event['timestamp_ns'] > landmarks[-1][1]), None)
        if marker:
            landmarks.append((marker['trace_point'], marker['timestamp_ns']))
    landmarks.append(('操作结束', hi))
    return [dict(label=f'{name} → {next_name}', start_ns=start, end_ns=end)
            for (name, start), (next_name, end) in zip(landmarks, landmarks[1:])]


def _follow_io(inputs, app, receipt, saved_frames, check):
    sid, window, pid = (receipt[key] for key in ('source_id', 'window', 'application_pid'))
    lo, hi = window['start_ns'], window['end_ns']
    admission=getattr(inputs,'compute_admission',None)
    permit=admission.acquire(1,check) if admission is not None else nullcontext()
    with inputs.borrow([sid], check) as sources,permit:
        behavior = native_unit.execute(dict(schema='native-summary-frame-scan-request/1',
            source=dict(sources[sid], platform=receipt['platform'], analysis_platform=receipt['platform']),
            configuration=inputs.configuration, catalogue_application=app, operation_behavior_only=True,
            thread_id=0, start_ns=lo, end_ns=hi), cancelled=lambda: (check() or False))
    events = behavior.get('events', ()) if (behavior.get('trace_integrity') or {}).get('status') != 'loss_observed' else ()
    phases = _phase_ranges(receipt, events)
    candidates = [row for row in saved_frames.values() if row['source_id'] == sid and row['thread_id'] == pid
                  and all(type(row[key]) is int for key in ('start_ns', 'end_ns'))
                  and lo <= row['start_ns'] < row['end_ns'] <= hi]
    requests = [dict(observation_id=f'phase-{i}', thread_id=pid, scheduler_only=1,
                     start_ns=phase['start_ns'], end_ns=phase['end_ns']) for i, phase in enumerate(phases)]
    requests.extend(dict(observation_id=frame['observation_id'], thread_id=pid, scheduler_only=1,
                         start_ns=frame['start_ns'], end_ns=frame['end_ns']) for frame in candidates)
    measured, coverage = _measure_windows(inputs, app,
        {sid: [dict(window, evidence_only=1, frames=requests)]}, check)
    if (coverage[sid].get('trace_integrity') or {}).get('status') == 'loss_observed':
        return dict(status='unavailable')
    result = measured.get(sid, {}).get(window['id'])
    if not result:
        return dict(status='unavailable')
    states = {row['observation_id']: row['scheduler'] for row in result['frames']}
    for i, phase in enumerate(phases):
        state = states[f'phase-{i}']
        phase.update(io_wait_ns=state['io_wait_ns'], covered_ns=state['covered_ns'])
    overlapping = [dict(frame_id=row['frame_id'], observation_id=row['observation_id'],
                       io_wait_ns=states[row['observation_id']]['io_wait_ns'], saved_io_root_ns=row.get('io_root_ns'),
                       phase=next((phase['label'] for phase in phases
                                   if phase['start_ns'] <= row['start_ns'] < row['end_ns'] <= phase['end_ns']), None))
                   for row in candidates if states[row['observation_id']]['io_wait_ns']]
    return dict(status='measured', phases=phases, frames=overlapping, checked_frames=len(candidates),
                phase_total_ns=sum(phase['io_wait_ns'] for phase in phases),
                operation_total_ns=_main_value(receipt, 'storage_io', 'app_io_wait_ns'))


def investigate_resources(inputs, packets, saved_frames, check):
    # Compare like executions within one operation. A single execution, missing
    # measurements, and ubiquitous pressure cannot establish a statistical outlier.
    metrics = (
        ('storage_io', 'app_io_wait_ns', '主线程 I/O 等待'),
        ('application_cpu', 'runnable_ns', '主线程等待 CPU'),
    )
    for key, packet in packets.items():
        measured = [row for row in packet.get('operation_resources', ()) if row.get('families')]
        for family, metric, label in metrics:
            entries = [(row, _main_value(row, family, metric)) for row in measured]
            entries = [(row, value) for row, value in entries if value is not None and row['execution']]
            if len({row['execution'] for row, _ in entries}) != len(entries) or len(entries) < 5:
                continue
            rates = [value/(row['window']['end_ns']-row['window']['start_ns']) for row, value in entries]
            first, _, third = quantiles(rates, method='inclusive')
            maximum = third+1.5*(third-first)
            for (row, value), rate in zip(entries, rates):
                if rate <= maximum:
                    continue
                others = [peer for other, peer in entries if other is not row]
                lead = dict(execution=row['execution'], metric=metric, label=label, duration_ns=value,
                            peers=len(others), peers_min_ns=min(others), peers_max_ns=max(others))
                if family == 'storage_io' and row.get('application_pid'):
                    try:
                        lead['follow_up'] = _follow_io(inputs, key[0], row, saved_frames.get(key, {}), check)
                    except native_unit.NativeUnitCancelled:
                        raise
                    except (OSError, RuntimeError, ValueError):
                        lead['follow_up'] = dict(status='unavailable')
                packet.setdefault('operation_resource_leads', []).append(lead)


def render_resource_leads(leads):
    out = []
    for lead in leads:
        text = (f'整操作扫描发现，执行 {lead["execution"]} 的{lead["label"]}累计 {ms(lead["duration_ns"])}，'
                f'其余 {lead["peers"]} 次为 {ms(lead["peers_min_ns"])}–{ms(lead["peers_max_ns"])}。')
        part = [escape(text)]
        follow = lead.get('follow_up')
        if not follow or follow['status'] != 'measured':
            part.append('阶段和丢帧关联证据仍不足。')
            out.append('<span class="operation-resource-lead">' + ''.join(part) + '</span>')
            continue
        phases = follow['phases']
        if len(phases) > 1 and follow['phase_total_ns'] == follow['operation_total_ns']:
            strongest = max(phases, key=lambda row: row['io_wait_ns'])
            share = strongest['io_wait_ns']/follow['operation_total_ns']
            part.append(f'其中 {ms(strongest["io_wait_ns"])} 落在 {escape(strongest["label"])} 区间，'
                        f'占已记录等待的 {share:.1%}。')
        else:
            part.append('等待集中在哪个应用阶段仍待核实。')
        if follow['frames']:
            confirmed, observed = [], []
            for row in follow['frames']:
                frame = ('<button type="button" class="root-frame-link" data-codrax-side="target" '
                         f'data-codrax-observation="{escape(row["observation_id"], quote=True)}">'
                         f'Vsync {escape(str(row["frame_id"]))}</button>（{ms(row["io_wait_ns"])}）')
                (confirmed if row.get('saved_io_root_ns') == row['io_wait_ns'] else observed).append(frame)
            if confirmed:
                part.append('、'.join(confirmed) + ' 的帧内等待与已保存的 I/O 根因记录一致。')
            if observed:
                part.append('、'.join(observed) + ' 仅确认帧内发生了 I/O 等待。')
        else:
            part.append(f'核对了 {follow["checked_frames"]} 个同线程丢帧，暂未建立帧关联。')
        out.append('<span class="operation-resource-lead">' + ''.join(part) + '</span>')
    return ''.join(out)
