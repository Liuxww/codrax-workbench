"""Project already saved operation observations into compact summary evidence."""

from collections import Counter
from decimal import Decimal
import hashlib
import json
import re
from pathlib import Path

from ..analysis.results import frame_supply_amounts
from .operation_behavior_report import EVENT_KIND_LABELS
from .result_store import ResultReader


def _cpu_placement(record):
    card = record.get('frame_card') or {}
    chart = (card.get('trace_evidence') or {}).get('target') or {}
    if chart.get('source_id') != record['source_id']:
        return []
    target = card.get('target') or {}
    masks = {}
    for finding in target.get('analysis_results') or ():
        detail = finding.get('investigation_detail') or {}
        for witness in (*detail.get('epochs', ()), *detail.get('placements', ())):
            epoch = witness.get('next_info') or witness
            allowed = epoch.get('allowed_cpus')
            if allowed and epoch.get('format', '').startswith('harmony_next_info_'):
                masks.setdefault(witness.get('thread_id', finding.get('thread_id')), set()).add(tuple(allowed))
    threads = {}
    for band in chart.get('supply_bands') or ():
        dependency = band.get('impact_scope') == 'dependency'
        tid = band.get('thread_id')
        if not dependency and tid != record['thread_id']:
            continue
        for segment in band.get('segments') or ():
            low, high = segment.get('min_frequency'), segment.get('max_frequency')
            if not (type(low) is int and type(high) is int and 0 < low <= high):
                continue
            cpus = threads.setdefault((tid, dependency), {})
            cpu = segment['cpu']
            old_low, old_high = cpus.get(cpu, (low, high))
            cpus[cpu] = min(old_low, low), max(old_high, high)
    return [dict(thread_id=tid, role='阻塞线程' if dependency else '主线程',
                 observed_cpus=[dict(cpu=cpu, minimum=f'{lo/1000:g} MHz', maximum=f'{hi/1000:g} MHz')
                                for cpu, (lo, hi) in sorted(cpus.items())],
                 next_info_allowed_cpus=sorted(masks.get(tid, ())))
            for (tid, dependency), cpus in threads.items()]


def lookup_measurements(conclusions, metrics):
    measurements = []
    for cause in conclusions:
        fields = ('root_cause', 'root_cause_id', 'function', 'thread_id', 'thread_role', 'root_cause_scope',
                  'root_cause_thread_id', 'scheduler_state', 'evidence', 'function_detail', 'measurement_scope',
                  'wait_detail', 'blocker_state_observation', 'io_detail', 'io_objects', 'supply_counterfactual',
                  'saved_sleep_dependency', 'saved_sleep_root')
        measurement = {key: cause[key] for key in fields if key in cause}
        if isinstance(cause.get('impact_duration_ns'), int):
            measurement['recorded_impact'] = f"{Decimal(cause['impact_duration_ns']) / 1000000:f} ms"
        if measurement:
            measurements.append(measurement)
    for candidate in (metrics.get('frame_analysis') or {}).get('candidate_audit', ()):
        if detail := candidate.get('function_detail'):
            measurement = dict(function=detail.get('name'), thread_id=candidate.get('thread_id'),
                               function_detail=detail)
            for key in ('exclusive_running_ns', 'inclusive_wall_ns'):
                if type(detail.get(key)) is int:
                    measurement[key.removesuffix('_ns')] = f"{Decimal(detail[key]) / 1000000:f} ms"
            measurements.append(measurement)
    return measurements


def _io_observations(causes):
    from ..analysis.result_formatting import saved_io_objects

    rows = []
    for cause in causes:
        if cause.get('root_cause_id') not in ('io_blocking', 'io_wait'):
            continue
        objects = saved_io_objects({key:cause[key] for key in ('io_detail','io_objects') if key in cause})
        for obj in objects or [cause.get('io_detail') or {}]:
            flag = str(obj.get('rwbs') or obj.get('operation') or '').lower()
            direction = {'read':'读','write':'写'}.get(flag)
            if direction is None:
                if obj.get('direction') in (0,1):
                    direction = ('读','写')[obj['direction']]
                elif obj.get('rwbs') and flag.startswith(('r','w')):
                    direction = '读' if flag.startswith('r') else '写'
            rows.append(dict(file=obj.get('file_path') or obj.get('path') or obj.get('file'),
                direction=direction, count=obj.get('count') if not obj.get('estimation_method','').startswith('io_interval_') else None,
                role=cause.get('thread_role'),
                scope=cause.get('root_cause_scope'), tid=obj.get('thread_id',cause.get('thread_id')),
                site=obj.get('wait_site') or cause.get('function'), thread=obj.get('thread_name'),
                wait_ns=obj.get('wait_ns') if not obj.get('estimated') else None,
                thread_wait_ns=cause.get('impact_duration_ns') if not objects and cause.get('scheduler_state')=='io' else None))
    return rows


def saved_pair_grade(match):
    """A saved fallback can be inspected, but cannot prove a paired difference."""
    if match.get('reference_only'):
        return 'reference_only'
    if not match.get('matched'):
        return 'unconfirmed'
    return 'fallback' if '兜底' in (match.get('reason') or '') else 'confirmed'


def saved_frame_evidence(row, investigation, check, *, lookup=None, frame_balance=None, load_groups=None, supply_groups=None):
    path = investigation.get('saved_input_path')
    checksum = investigation.get('saved_input_sha256')
    if not path or not checksum or Path(path).name != 'input.jsonl':
        return [], None
    path = Path(path)
    identity = ('app_name', 'test_scene_name', 'atom_scene_operation')
    observations = {}
    matches = {}
    coverage_rows = []
    lock_groups = {}
    io_groups = {}
    render_groups = {}
    unmatched_reasons = Counter()
    fallback_pairs = 0
    digest = hashlib.sha256()
    try:
        with path.open('rb') as stream:
            first = stream.readline()
            digest.update(first)
            header = json.loads(first).get('operation') or {}
            if any(key not in row or header.get(key) != row[key] for key in identity):
                return [], None
            for line in stream:
                check()
                digest.update(line)
                frame = json.loads(line)
                if not frame.get('observation_id'):
                    continue
                metrics = frame.get('frame_metrics') or {}
                causes = []
                for cause in frame.get('conclusions') or ():
                    compact = {key: cause[key] for key in ('root_group_ref', 'root_cause', 'root_cause_id', 'function',
                        'thread_id', 'root_cause_thread_id', 'root_cause_scope', 'thread_role', 'scheduler_state',
                        'impact_duration_ns') if key in cause}
                    if text := cause.get('evidence'):
                        compact['saved_observation'] = text[:420]
                    if function := cause.get('function'):
                        for candidate in (metrics.get('frame_analysis') or {}).get('candidate_audit', ()):
                            detail = candidate.get('function_detail') or {}
                            if (detail.get('name') == function and candidate.get('thread_id') == cause.get('thread_id')
                                    and detail.get('equivalent_exclusive_running_ns', detail.get('exclusive_running_ns')) == cause.get('impact_duration_ns')
                                    and detail.get('calls') is not None):
                                compact['function_calls'] = detail['calls']
                                compact['exclusive_running_ns'] = detail['exclusive_running_ns']
                                for key in ('equivalent_exclusive_running_ns', 'uncovered_exclusive_running_ns'):
                                    if key in detail:
                                        compact[key] = detail[key]
                                break
                    causes.append(compact)
                if lookup is not None and frame.get('side') in ('target', 'baseline'):
                    measurements = lookup_measurements(frame.get('conclusions') or (), metrics)
                    bounds={k:frame[k] for k in ('source_id','thread_id','start_ns','end_ns') if k in frame}
                    if measurements or len(bounds)==4:
                        scope = frame.get('scope') or {}
                        lookup[frame['observation_id']] = dict(side=frame['side'], vsync=metrics.get('vsync_id'),
                            execution=scope.get('test_case_execution_id'), platform=scope.get('platform'),
                            marker_start=scope.get('do_frame_start_ns'), marker_end=scope.get('do_frame_end_ns'),
                            measurements=measurements,metric_kind=frame.get('metric_kind'),
                            causal_functions=list(dict.fromkeys(c['function'] for c in causes if c.get('function')
                                and c.get('thread_id')==frame.get('thread_id'))), **bounds)
                    match = frame.get('comparison') or {}
                    baseline = frame.get('baseline') or {}
                    grade = saved_pair_grade(match)
                    if frame['side'] == 'target' and grade in ('confirmed', 'fallback'):
                        if measurements and baseline.get('vsync_id') is not None:
                            lookup[frame['observation_id']]['matched_baseline_vsync'] = baseline['vsync_id']
                        baseline_rows = lookup_measurements(baseline.get('analysis_results') or (), baseline)
                        bounds={k:baseline[k] for k in ('source_id','thread_id','start_ns','end_ns') if k in baseline}
                        if baseline_rows or len(bounds)==4:
                            lookup[frame['observation_id'] + '/baseline'] = dict(side='baseline',
                                vsync=baseline.get('vsync_id'), paired_target_id=frame['observation_id'],
                                fallback_match=grade=='fallback',
                                baseline_observation_id=baseline.get('observation_id'),
                                metric_kind=baseline.get('frame_status'),measurements=baseline_rows, **bounds)
                if frame.get('metric_kind') != 'jank':
                    continue
                if frame_balance is not None and frame.get('side') == 'target':
                    match = frame.get('comparison') or {}
                    baseline = frame.get('baseline') or {}
                    matches[frame['observation_id']] = (baseline.get('observation_id'), baseline.get('frame_status')) if (
                        match.get('matched') and not match.get('reference_only')) else (None, None)
                    reason = match.get('reason') or ''
                    for cause in frame.get('conclusions', ()):
                        kind = cause.get('root_cause_id')
                        if kind not in ('shader_cache_cpu','bufferqueue_wait') or not isinstance(cause.get('impact_duration_ns'),int):
                            continue
                        sample = dict(vsync=metrics.get('vsync_id'), target_ms=cause['impact_duration_ns']/1e6)
                        if matches[frame['observation_id']][0] and '兜底' not in reason:
                            peers = [b for b in baseline.get('analysis_results', ()) if b.get('root_cause_id') == kind
                                     and b.get('root_cause_scope') == cause.get('root_cause_scope')
                                     and b.get('thread_role') == cause.get('thread_role')]
                            if len(peers)==1 and isinstance(peers[0].get('impact_duration_ns'),int):
                                sample['baseline_ms'] = peers[0]['impact_duration_ns']/1e6
                            elif kind == 'shader_cache_cpu' and (m := re.search(r'独占 Running[^。]*?；基线 (\d+(?:\.\d+)?) ms',cause.get('evidence',''))):
                                sample['baseline_ms'] = float(m[1])
                            sample['baseline_vsync'] = baseline.get('vsync_id')
                        if kind == 'shader_cache_cpu':
                            sample['point'] = cause.get('function') or cause.get('evidence','').split(' ')[0]
                        render_groups.setdefault((kind,cause.get('root_group_ref')),[]).append(sample)
                    target_io = _io_observations(frame.get('conclusions', ()))
                    if target_io:
                        paired_io = (_io_observations(baseline.get('analysis_results', ()))
                                     if matches[frame['observation_id']][0] and '兜底' not in reason else [])
                        for obj in target_io:
                            key = (obj['file'], obj['direction'])
                            peers = [b for b in paired_io if obj['file'] and obj['direction'] and obj['role']
                                     and (not obj['file'].startswith('dev ') or frame.get('source_id') == baseline.get('source_id'))
                                     and all(obj[k] == b[k] for k in ('file','direction','role','scope','site'))]
                            # Unknown identities cannot establish recurrence across frames.
                            group = key if all(key) else (*key,frame['observation_id'],obj['tid'])
                            sample = dict(obj, vsync=metrics.get('vsync_id'))
                            if len(peers)==1 and sum(all(other[k]==obj[k] for k in ('file','direction','role','scope','site'))
                                                    for other in target_io)==1:
                                sample.update(baseline=peers[0], baseline_vsync=baseline.get('vsync_id'))
                            if obj['file'] and obj['file'].startswith('dev '):
                                group = (*group,frame.get('source_id'))
                            sample['observation_id']=frame['observation_id']
                            io_groups.setdefault(group, []).append(sample)
                    locks = [c for c in frame.get('conclusions', ()) if c.get('root_cause_id') == 'lock_contention']
                    for lock in locks:
                        group = lock.get('root_group_ref')
                        if not group:
                            continue
                        sites = []
                        for c in frame['conclusions']:
                            if (c.get('thread_id') != lock.get('thread_id') or not c.get('lock_group')
                                    or c.get('measurement_basis') != 'observed_blocking_union'
                                    or not c.get('evidence','').startswith('锁等待：')):
                                continue
                            site = dict(kind=c.get('lock_kind'), evidence=c['evidence'])
                            peers = [b for b in baseline.get('analysis_results', ())
                                     if b.get('lock_group') == c['lock_group'] and c.get('thread_role')
                                     and b.get('thread_role') == c['thread_role']
                                     and b.get('measurement_basis') == c['measurement_basis']]
                            if (matches[frame['observation_id']][0] and '兜底' not in reason and len(peers)==1
                                    and isinstance(peers[0].get('impact_duration_ns'),int)
                                    and isinstance(c.get('impact_duration_ns'),int)):
                                site.update(target_ns=c['impact_duration_ns'], baseline_ns=peers[0]['impact_duration_ns'],
                                            baseline_vsync=baseline.get('vsync_id'))
                            sites.append(site)
                        lock_groups.setdefault(group, []).append(dict(vsync=metrics.get('vsync_id'), sites=sites,
                            thread_id=lock.get('thread_id'), observation=lock.get('evidence','')))
                    sleep_waits = []
                    for cause in frame.get('conclusions', ()):
                        chain = cause.get('saved_sleep_dependency') or {}
                        name = cause.get('root_cause', '')
                        site, separator, _ = name.partition('被')
                        if (not separator or cause.get('root_cause_scope') != 'blocking_dependency'
                                or cause.get('scheduler_state') != 'sleep' or not chain.get('blocker_name')
                                or not isinstance(chain.get('observed_wait_ns'), int)
                                or any(token in name for token in ('锁竞争','IO阻塞','I/O阻塞'))):
                            continue
                        wait = dict(site=site, blocker=chain['blocker_name'], waiting_tid=chain.get('waiting_thread_id'),
                                    blocker_tid=chain.get('blocker_tid'), wait_ns=chain['observed_wait_ns'],
                                    group=cause.get('root_group_ref'), function=chain.get('function'),
                                    function_ns=chain.get('function_ns'), activity=cause.get('evidence',''))
                        if matches[frame['observation_id']][0] and '兜底' not in reason:
                            peers = [other['saved_sleep_dependency'] for other in baseline.get('analysis_results', ())
                                     if other.get('root_cause','').partition('被')[0] == site
                                     and cause.get('thread_role') and other.get('thread_role') == cause['thread_role']
                                     and other.get('scheduler_state') == 'sleep'
                                     and (other.get('saved_sleep_dependency') or {}).get('blocker_name') == wait['blocker']
                                     and isinstance(other['saved_sleep_dependency'].get('observed_wait_ns'),int)]
                            if len(peers) == 1:
                                wait['baseline_wait_ns'] = peers[0]['observed_wait_ns']
                        sleep_waits.append(wait)
                    coverage_rows.append(dict(target=metrics.get('vsync_id'), observation_id=frame['observation_id'],
                        sleep_waits=sleep_waits,
                        baseline=baseline.get('vsync_id') if matches[frame['observation_id']][0] else None,
                        status=matches[frame['observation_id']][1] or 'unmatched', reason=reason,
                        groups={c['root_group_ref']:c['root_cause'] for c in causes
                                if c.get('root_group_ref') and c.get('root_cause')}))
                    if not match.get('matched') and reason:
                        unmatched_reasons[reason] += 1
                    elif match.get('matched') and not match.get('reference_only') and '兜底' in reason:
                        fallback_pairs += 1
                observations[frame['observation_id']] = dict(side=frame.get('side'), source_id=frame.get('source_id'),
                    start_ns=frame['start_ns'], end_ns=frame['end_ns'], vsync_id=metrics.get('vsync_id'),
                    duration=metrics.get('frame_duration_ms'), causes=causes,
                    frame_application=(frame.get('scope') or {}).get('frame_application'))
                if supply_groups is not None and frame.get('side') == 'target' and any(
                        c.get('root_cause_id') == 'cpu_supply' for c in causes):
                    match = frame.get('comparison') or {}
                    paired = (frame.get('baseline') or {}) if match.get('matched') and not match.get('reference_only') else {}
                    sample = {}
                    for side, record in (('target', metrics), ('baseline', paired)):
                        supply = (record.get('frame_analysis') or {}).get('supply') or {}
                        fields = frame_supply_amounts(supply)
                        if fields:
                            sample[side] = dict(vsync=record.get('vsync_id'), estimates=fields)
                    if 'target' in sample:
                        observations[frame['observation_id']]['frame_supply'] = sample
    except (OSError, ValueError):
        if lookup is not None:
            lookup.clear()
        return [], None
    if digest.hexdigest() != checksum:
        if lookup is not None:
            lookup.clear()
        return [], None

    if frame_balance is not None and row.get('target_count', 0) > row.get('baseline_count', 0):
        baseline_ids = {ref for ref, frame in observations.items() if frame['side'] == 'baseline'}
        paired_jank = [ref for ref, status in matches.values() if ref in baseline_ids and status == 'jank']
        normal = sum(status == 'normal' and ref is not None for ref, status in matches.values())
        unmatched = sum(pair == (None, None) for pair in matches.values())
        if (len(matches) == row['target_count'] and len(baseline_ids) == row['baseline_count']
                and len(paired_jank) == len(set(paired_jank))
                and len(paired_jank) + normal + unmatched == len(matches)):
            remaining = len(baseline_ids) - len(paired_jank)
            frame_balance['target_frames'] = coverage_rows
            frame_balance['text'] = (f'目标丢帧 {len(matches)} 帧，基线 {len(baseline_ids)} 帧，目标多 '
                f'{len(matches) - len(baseline_ids)} 帧。按保存的匹配结果，两侧都丢帧的 {len(paired_jank)} 对抵消。'
                f'目标有 {normal} 帧匹配到正常基线帧，另有 {unmatched} 帧未匹配；基线另有 {remaining} 个丢帧未配对。'
                '未配对帧的单侧发现只能说明该帧慢在哪里。')
            if unmatched_reasons:
                frame_balance['text'] += '目标未匹配原因：' + '，'.join(
                    f'{reason}（{count} 帧）' for reason, count in unmatched_reasons.items()) + '。'
            if fallback_pairs:
                frame_balance['text'] += f'匹配中有 {fallback_pairs} 对使用兜底规则，行为对应关系较弱。'
    if supply_groups is not None:
        target_frames = sum(f['side'] == 'target' for f in observations.values())
        for f in observations.values():
            if sample := f.get('frame_supply'):
                for group in {c['root_group_ref'] for c in f['causes'] if c.get('root_cause_id') == 'cpu_supply' and c.get('root_group_ref')}:
                    info = supply_groups.setdefault(group, dict(target_jank_samples=target_frames, measured_frames=0, samples=[]))
                    info['measured_frames'] += 1
                    if len(info['samples']) < 6:
                        info['samples'].append(sample)
    if load_groups is not None:
        totals = {}
        for identity, frame in observations.items():
            seen = set()
            for cause in frame['causes']:
                group = cause.get('root_group_ref')
                key = (group, cause.get('function'), cause.get('thread_role'))
                sample = (key, cause.get('thread_id'))
                if (not all(key) or sample in seen or 'exclusive_running_ns' not in cause
                        or cause.get('root_cause_scope') == 'blocking_dependency'):
                    continue
                seen.add(sample)
                sides = totals.setdefault(key, {})
                values = sides.setdefault(frame['side'], dict(frames={}, calls=0, ns=0, equivalent=0, uncovered=0))
                values['frames'][identity] = frame['vsync_id']
                values['calls'] += cause['function_calls']
                values['ns'] += cause['exclusive_running_ns']
                if 'equivalent_exclusive_running_ns' not in cause:
                    values['equivalent'] = None
                elif values['equivalent'] is not None:
                    values['equivalent'] += cause['equivalent_exclusive_running_ns']
                    values['uncovered'] += cause['uncovered_exclusive_running_ns']
        for (group, function, role), sides in totals.items():
            metric = dict(function=function, thread_role=role)
            for side, values in sides.items():
                metric[side] = dict(frames=len(values['frames']), calls=values['calls'],
                                    representative_vsync=list(values['frames'].values())[:3],
                                    exclusive_running=f'{values["ns"]/1e6:.3f} ms')
                if values['equivalent'] is not None:
                    metric[side]['equivalent_exclusive_running'] = f'{values["equivalent"]/1e6:.3f} ms'
                    if values['uncovered']:
                        metric[side]['uncovered'] = f'{values["uncovered"]/1e6:.3f} ms'
            if all(side in sides and sides[side]['equivalent'] is not None for side in ('target','baseline')):
                metric['difference'] = f'{(sides["target"]["equivalent"]-sides["baseline"]["equivalent"])/1e6:+.3f} ms'
            load_groups.setdefault(group, []).append(metric)
    details = []
    locations = {}
    counts = {side: Counter() for side in ('target', 'baseline')}
    labels = set()
    executions = (row.get('operation_evidence') or {}).get('execution_flow', {}).get('executions') or ()
    for execution in executions:
        stages = execution.get('stages') or ()
        if len(stages) != 1:
            continue
        stage = stages[0]
        events = [stage.get(key, {}).get(side, {}) for key in ('start', 'end') for side in counts]
        anchors = tuple(EVENT_KIND_LABELS.get(event.get('kind')) or event.get('name') or event.get('trace_point')
                        for event in events)
        if not all(anchors) or anchors[0] != anchors[1] or anchors[2] != anchors[3]:
            continue
        labels.add((anchors[0], anchors[2]))
        for side in counts:
            for ref in (execution.get('frame_refs') or {}).get(side, ()):
                frame = observations.get(ref)
                if not frame or frame.get('side') != side or ref in locations:
                    continue
                if not (window := (stage.get('windows') or {}).get(frame.get('source_id'))):
                    continue
                start, end = frame['start_ns'], frame['end_ns']
                lower, upper = window
                position = ('before' if end <= lower else 'after' if start >= upper else
                            'inside' if lower <= start < end <= upper else 'overlaps_boundary')
                locations[ref] = dict(position=position, start_anchor=anchors[0], end_anchor=anchors[2])
                counts[side][position] += 1

    representatives = Counter()
    for ref, frame in observations.items():
        side = frame.get('side')
        if side not in counts or frame['vsync_id'] is None:
            continue
        groups, findings = set(), []
        for cause in frame['causes']:
            finding = dict(cause)
            group = finding.get('root_group_ref')
            key = (side, group)
            if not group or representatives[key] >= 2:
                continue
            groups.add(group)
            if type(impact := finding.pop('impact_duration_ns', None)) is int:
                finding['recorded_impact'] = f'{Decimal(impact) / 1_000_000:.3f} ms'
            findings.append(finding)
        if not findings:
            continue
        for group in groups:
            representatives[side, group] += 1
        details.append(dict(kind='saved_frame_observation', scope='single_side', side=side,
            **({'frame_application':frame['frame_application']} if frame.get('frame_application') else {}),
            vsync_id=frame['vsync_id'], position=locations.get(ref), findings=findings,
            frame_window_duration=f'{frame["duration"]:.3f} ms' if frame['duration'] is not None else None,
            preanalysis_groups_by_frame={ref:sorted(groups)}))

    supply_frames = {next(iter(fact['preanalysis_groups_by_frame'])): fact for fact in details
                     if any(item.get('root_cause_id') == 'cpu_supply' for item in fact['findings'])}
    supply_refs = set(supply_frames)
    if lookup is not None:
        supply_refs.update(ref for ref, frame in lookup.items() if ref in observations
                           and any(m.get('root_cause_id') == 'cpu_supply' for m in frame['measurements']))
    if supply_refs and path.parent.parent.name == 'operation-summaries':
        result_path = path.parent.parent.parent/'analysis.json'
        if result_path.is_file():
            try:
                for record in ResultReader(result_path).iter_findings(supply_refs, result_fields=()):
                    check()
                    record = record.get('completed_result_payload', record)
                    ref = record['observation_id']
                    if all(record.get(key) == observations[ref][key] for key in ('side', 'source_id', 'start_ns', 'end_ns')):
                        if cpu := _cpu_placement(record):
                            if ref in supply_frames:
                                supply_frames[ref]['cpu_placement'] = cpu
                            if lookup is not None and ref in lookup:
                                for m in lookup[ref]['measurements']:
                                    if m.get('root_cause_id') == 'cpu_supply':
                                        m['cpu_placement'] = cpu
            except (OSError, ValueError):
                pass  # A retained operation summary may outlive its frame-card result.

    placement = None
    if len(labels) == 1 and locations and all(sum(counts[side].values()) == row.get(f'{side}_count') for side in counts):
        start, end = labels.pop()
        placement = dict(start_anchor=start, end_anchor=end, counts={position:{
            side:f'{counts[side][position]} 帧' for side in counts}
            for position in ('before', 'inside', 'after', 'overlaps_boundary')})
    for sample in coverage_rows:
        for wait in sample.pop('sleep_waits', ()):
            details.append(dict(kind='root', scope='single_side', category='sleep_dependency',
                                root_cause=wait['site'], root_group_ref=wait['group'],
                                target_vsync=sample['target'], baseline_vsync=sample['baseline'],
                                saved_wait=wait))
    for group, samples in lock_groups.items():
        details.append(dict(kind='root', category='lock_contention', scope='single_side',
                            root_group_ref=group, root_cause='锁竞争', saved_lock_samples=samples))
    for samples in io_groups.values():
        details.append(dict(kind='root', category='io_blocking', scope='single_side', root_cause='I/O 阻塞',
                            saved_io_samples=samples))
    for (kind,group),samples in render_groups.items():
        details.append(dict(kind='root',category=kind,root_group_ref=group,root_cause=kind,
                            saved_render_samples=samples,scope='single_side'))
    return details, placement
