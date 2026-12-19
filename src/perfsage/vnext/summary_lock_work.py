"""Bind and group the paired lock measurements published by Codrax."""
from ..trace_clock import measurement_ns
import math
from pathlib import Path


def _window(span):
    if not isinstance(span, dict):
        return None
    start, end = span.get('start_ts'), span.get('end_ts')
    if not all(type(value) in (int, float) and math.isfinite(value) for value in (start, end)):
        return None
    return measurement_ns(start,1_000_000_000), measurement_ns(end,1_000_000_000)


def _lines(span):
    start, end = span.get('line_start'), span.get('line_end')
    return (start, end) if type(start) is int and type(end) is int and 0 < start < end else None


def read_lock_work(comparison, clips):
    verified = comparison.get('verified_evidence')
    if not isinstance(verified, dict) or not isinstance(anchors := verified.get('frame_pair'), dict):
        return []
    locks = verified.get('lock_holder_work')
    if not isinstance(locks, list):
        return []
    relations = verified.get('relations')
    if not isinstance(relations, list):
        relations = []
    result = []
    for lock in locks:
        if not isinstance(lock, dict):
            continue
        key = tuple(lock.get('baseline', {}).get(field) for field in ('kind', 'wait_site', 'holder_site')) if isinstance(lock.get('baseline'), dict) else ()
        if len(key) != 3 or not all(isinstance(value, str) and value for value in key):
            continue
        sides = {}
        for name, side in (('baseline', 'baseline'), ('current', 'target')):
            value, anchor, clip = lock.get(name), anchors.get(name), clips[side]
            if not isinstance(value, dict) or not isinstance(anchor, dict):
                break
            if (tuple(value.get(field) for field in ('kind', 'wait_site', 'holder_site')) != key
                    or not isinstance(source := value.get('source'), str) or Path(source) != Path(clip['path'])
                    or not isinstance(value.get('observation_id'), str) or not value['observation_id']
                    or value.get('holder_source') not in ('contention_payload', 'ns_span_derivation')):
                break
            tid, lo, hi = (anchor.get(field) for field in ('tid', 'start_ns', 'end_ns'))
            holder = value.get('holder_tid')
            wait = value.get('observed_wait_ms')
            if (not all(type(n) is int for n in (tid, lo, hi, holder)) or min(tid, holder) <= 0
                    or value.get('waiter_tid') != tid or not clip['export_start_ns'] <= lo < hi <= clip['export_end_ns']
                    or type(wait) not in (int, float) or not math.isfinite(wait) or wait <= 0):
                break
            span = value.get('lock_span')
            if not (interval := _window(span)) or not (lines := _lines(span)):
                break
            if not lo <= interval[0] < interval[1] <= hi or measurement_ns(wait) > interval[1] - interval[0]:
                break
            wakeups = [row['span']['line_start'] for row in relations
                       if isinstance(row, dict) and row.get('side') == name and row.get('kind') == 'wakeup_event'
                       and row.get('source') == source and isinstance(row.get('span'), dict)
                       and type(row['span'].get('line_start')) is int and lines[0] <= row['span']['line_start'] <= lines[1]
                       and isinstance(row.get('subject'), str) and row['subject'].endswith(f'-{holder}')
                       and isinstance(row.get('object'), str) and row['object'].endswith(f'-{tid}')]
            sides[side] = dict(source_id=clip['source_id'], trace_name=Path(source).name, thread_id=tid,
                               start_ns=lo, end_ns=hi, vsync_id=anchor.get('frame_id'), holder_tid=holder,
                               wait_ns=measurement_ns(wait), lock_interval=interval, lock_lines=lines,
                               observation_id=value['observation_id'], wakeup_lines=wakeups,
                               holder_source=value['holder_source'])
        if len(sides) != 2:
            continue
        work = []
        entries = lock.get('groups')
        for group in entries if isinstance(entries, list) else ():
            if (not isinstance(group, dict) or group.get('paired_by_order') is not True
                    or not isinstance(name := group.get('name'), str) or not name):
                continue
            samples = {}
            for wire, side in (('baseline', 'baseline'), ('current', 'target')):
                rows = group.get(wire)
                if not isinstance(rows, list) or len(rows) < 2:
                    break
                entries = []
                lo, hi = sides[side]['lock_interval']
                for row in rows:
                    if not isinstance(row, dict) or row.get('name') != name:
                        break
                    span = row.get('span')
                    if not (interval := _window(span)) or not (lines := _lines(span)):
                        break
                    if not lo <= interval[0] < interval[1] <= hi:
                        break
                    fields = [row.get(k) for k in ('elapsed_ms', 'running_ms', 'runnable_ms',
                                                  'scheduler_covered_ms', 'frequency_covered_running_ms')]
                    if not all(type(n) in (int, float) and math.isfinite(n) and n >= 0 for n in fields):
                        break
                    elapsed, running, runnable, covered, frequency_covered = (measurement_ns(n) for n in fields)
                    if elapsed != interval[1] - interval[0] or not running + runnable <= covered <= elapsed:
                        break
                    frequency = row.get('weighted_running_khz')
                    frequency_lines = row.get('frequency_lines') or []
                    if (frequency_covered != running or not running or type(frequency) not in (int, float)
                            or not math.isfinite(frequency) or frequency <= 0
                            or not isinstance(frequency_lines, list) or not frequency_lines
                            or not all(type(line) is int and line > 0 for line in frequency_lines)):
                        frequency, frequency_lines = None, []
                    entries.append(dict(lines=lines, interval_ns=interval, elapsed_ns=elapsed, running_ns=running, runnable_ns=runnable,
                                        scheduler_complete=covered == elapsed, frequency_khz=frequency,
                                        frequency_lines=frequency_lines))
                if len(entries) != len(rows):
                    break
                samples[side] = entries
            if len(samples) == 2 and len(samples['baseline']) == len(samples['target']):
                work.append(dict(name=name, **samples))
        result.append(dict(kind=key[0], wait_site=key[1], holder_site=key[2], work=work, **sides))
    return result


def group_lock_work(frames):
    from .summary_investigation_json import read_investigation

    groups, recovered = {}, {}
    fields = ('source_id', 'thread_id', 'start_ns', 'end_ns')
    for record in frames:
        if record.get('status') not in ('succeeded', 'partial') or not record.get('comparison_id'):
            continue
        target = record.get('target_frame') or {}
        receipt = record.get('investigation_json') or {}
        locks = receipt.get('lock_work')
        if locks is None and (path := record.get('investigation_json_path')) and (clips := record.get('clips')) and len(clips) == 2:
            key = (path, tuple((clip['side'], clip['source_id'], clip['path'],
                                clip['export_start_ns'], clip['export_end_ns']) for clip in clips))
            if key not in recovered:
                recovered[key] = read_investigation(Path(path), clips).get('lock_work', ())
            locks = recovered[key]
        for lock in locks or ():
            def matches(frame, side):
                return (all(frame.get(key) == side[key] for key in fields)
                        and (frame.get('vsync_id') is None or side['vsync_id'] is None
                             or str(frame['vsync_id']) == str(side['vsync_id'])))
            if not matches(target, lock['target']):
                continue
            baseline = next((frame for frame in record.get('baseline_frames', ()) if matches(frame, lock['baseline'])), None)
            if baseline is None:
                continue
            key = tuple(lock[field] for field in ('kind', 'wait_site', 'holder_site'))
            identity = tuple(frame[field] for frame in (baseline, target) for field in fields)
            sample = dict(lock, comparison_id=record['comparison_id'], investigation_id=record.get('investigation_id'),
                          delta_ns=lock['target']['wait_ns'] - lock['baseline']['wait_ns'])
            for name, frame in (('target', target), ('baseline', baseline)):
                sample[name] = dict(sample[name], vsync_id=frame.get('vsync_id', sample[name]['vsync_id']),
                                    frame_keys=frame.get('report_frame_keys') or [frame.get('observation_id')])
            if ('锁持有者身份未证实' in (record.get('answer_markdown') or '')
                    and all(lock[side]['wakeup_lines'] for side in ('baseline', 'target'))):
                sample['report_owner_conflict'] = True
            groups.setdefault(key, {}).setdefault(identity, sample)
    return [dict(kind=key[0], wait_site=key[1], holder_site=key[2], topic='paired-lock:'+':'.join(key),
                 samples=list(samples.values()),
                 representative=max(samples.values(), key=lambda sample: abs(sample['delta_ns']))['comparison_id'])
            for key, samples in groups.items()]


def lock_group_facts(groups):
    for group in groups:
        sample = next(sample for sample in group['samples'] if sample['comparison_id'] == group['representative'])
        evidence = dict(kind='paired_lock', mechanism=group['kind'], wait_site=group['wait_site'],
                        holder_site=group['holder_site'], linked_samples=f"{len(group['samples'])} 帧对",
                        topic=group['topic'],
                        comparison_id=sample['comparison_id'], difference=f"{sample['delta_ns']/1e6:+.3f} ms")
        for side in ('target', 'baseline'):
            frame = sample[side]
            evidence[side] = dict(vsync_id=frame['vsync_id'], holder_tid=frame['holder_tid'],
                                  waiter_tid=frame['thread_id'], holder_source=frame.get('holder_source'),
                                  source_id=frame['source_id'],lock_interval_ns=frame['lock_interval'],
                                  wait=f"{frame['wait_ns']/1e6:.3f} ms")
        evidence['work'] = [
            dict(name=row['name'], **{side: [
                dict(elapsed=f"{item['elapsed_ns']/1e6:.3f} ms",
                     running=f"{item['running_ns']/1e6:.3f} ms", runnable=f"{item['runnable_ns']/1e6:.3f} ms",
                     scheduler_complete=item['scheduler_complete'], interval_ns=item.get('interval_ns'),
                     frequency_mhz=None if item['frequency_khz'] is None else item['frequency_khz']/1000)
                for item in row[side]] for side in ('target', 'baseline')})
            for row in sample['work']
        ]
        for measures, raw in zip(evidence['work'], sample['work'], strict=True):
            if all(item['scheduler_complete'] for side in ('target', 'baseline') for item in raw[side]):
                if any(a['interval_ns'][1]>b['interval_ns'][0] for side in ('target','baseline')
                       for a,b in zip(raw[side],raw[side][1:]) if a.get('interval_ns') and b.get('interval_ns')):
                    continue
                for state in ('running','runnable'):
                    delta = sum(item[state+'_ns'] for item in raw['target']) - sum(item[state+'_ns'] for item in raw['baseline'])
                    measures[state+'_difference'] = f'{delta/1e6:+.3f} ms'
        yield evidence
