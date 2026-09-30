"""Aggregate discovery, per-startup verification. Never synthesize a trace.

Only recorded work is compared. Local duration increases are not automatically
critical-path contributions, and nested durations are never summed as benefits.
"""
from collections import defaultdict
from bisect import bisect_left, bisect_right
import math
from statistics import median
from .startup_segments import execution_segments
from .startup_dependencies import critical_dependencies
from .startup_attribution import build_budget, compare_budgets

PHASES = [('response', '响应', 'start_us', 'response_us'),
          ('present', '首帧准备', 'response_us', 'first_frame_us'),
          ('content', '内容加载', 'first_frame_us', 'complete_us')]


def number(value, label):
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value):
        raise ValueError('%s: expected finite microsecond timestamp, got %r' % (label, value))
    return value


def validate_startup(raw):
    row = dict(raw)
    for key in ('startup_id', 'trace_id', 'trace_path'):
        if row.get(key) is None or str(row[key]).strip() == '':
            raise ValueError('%s: required field missing' % key)
        row[key] = str(row[key])
    thread_id = row.get('thread_id', row.get('process_id'))
    if isinstance(thread_id, bool) or not isinstance(thread_id, int) or thread_id <= 0:
        raise ValueError('thread_id: positive integer required')
    # Android application main-thread TID is also the process leader ID. Keep
    # process_id as an internal compatibility alias; providers only need to
    # return the thread that owns the startup.
    row['thread_id'] = thread_id
    row['process_id'] = thread_id
    application = row.get('application_name')
    row['application_name'] = str(application).strip() if application is not None else ''
    if isinstance(row.get('complete_us'),float) and math.isnan(row['complete_us']):
        row['complete_us'] = None  # DataFrame nullable optional timestamp.
    if row.get('side') not in ('target', 'baseline'):
        raise ValueError('side: expected target or baseline')
    previous = None
    for key in ('start_us', 'response_us', 'first_frame_us', 'complete_us'):
        if key in ('first_frame_us', 'complete_us') and row.get(key) is None:
            continue
        value = number(row.get(key), key)
        if previous is not None and value < previous:
            raise ValueError('%s: timestamp precedes previous milestone' % key)
        previous = value
    if row.get('first_frame_us') is None and row.get('complete_us') is None:
        raise ValueError('first_frame_us or complete_us: an observed analysis endpoint is required')
    if row.get('first_frame_us') is not None and row['first_frame_us'] <= row['start_us']:
        raise ValueError('first_frame_us must be after start_us')
    return row


def union_duration(intervals):
    total, end = 0., None
    for left, right in sorted(intervals):
        if end is None or left > end:
            total += right-left
        elif right > end:
            total += right-end
        end = max(end, right) if end is not None else right
    return total


def summary(values):
    return None if not values else dict(n=len(values), median=median(values), minimum=min(values), maximum=max(values))


def phase_at(row, ts):
    for key, _, begin, end in PHASES:
        if row.get(begin) is not None and row.get(end) is not None and row[begin] <= ts < row[end]:
            return key
    return 'after_first_frame'


def describe_startup(row, facts, post_first_frame_us=2000000):
    row = validate_startup(row)
    external_start=(row.get('milestone_evidence') or {}).get('start')=='external_Excel_interval_start'
    external_end=(row.get('milestone_evidence') or {}).get('complete')=='external_Excel_interval_end'
    leading_gap=facts['start_us']-row['start_us']
    trailing_gap=(row.get('complete_us') or row.get('first_frame_us') or facts['end_us'])-facts['end_us']
    if ((leading_gap>0 and (not external_start or leading_gap>100_000)) or
            (trailing_gap>0 and (not external_end or trailing_gap>100_000))):
        raise ValueError('STARTUP_OUTSIDE_TRACE: required milestone outside recorded trace')
    if not row['application_name']:
        names = facts.get('thread_names') or {}
        row['application_name'] = str(names.get(row['thread_id'], names.get(str(row['thread_id']),
            'thread-%s' % row['thread_id'])))
    stop = row.get('complete_us')
    evidence_stop = stop if stop is not None else min(facts['end_us'], row['first_frame_us']+post_first_frame_us)
    render_ids=set(row.get('render_thread_ids') or [])
    all_slices = [dict(s) for s in facts['slices']
                  if (s.get('thread_id') == row['thread_id'] or
                      (s.get('thread_name') == 'RenderThread' and
                       (not render_ids or s.get('thread_id') in render_ids)))
                  and s['start_us'] < evidence_stop and s['end_us'] > row['start_us']]
    for item in all_slices:
        if item.get('thread_id') == row['thread_id']:
            item['thread_role'] = 'main'
    selected = [s for s in all_slices if s.get('thread_role') in ('main', 'render')]
    markers = {s['name'] for s in selected if s.get('thread_role') == 'main'
               and not s.get('incomplete') and row['start_us'] <= s['start_us'] < (row.get('first_frame_us') or evidence_stop)}
    if {'bindApplication', 'activityStart', 'activityResume'} <= markers:
        kind = 'cold'
    elif {'activityStart', 'activityResume'} <= markers:
        kind = 'warm'
    elif 'activityResume' in markers:
        kind = 'hot'
    else:
        kind = 'unknown'
    # Fallback marker classification is an observation, not proof of absence of
    # process creation. Provider labels never gate comparisons.
    row.update(startup_type=kind, classification_basis='observed_atrace_markers',
               evidence_end_us=evidence_stop, slices=selected,
               diagnostics=facts.get('diagnostics', {}), features={})
    if 'wakeup_trees' in facts:
        row['wakeup_trees']=facts['wakeup_trees']
    row['durations_ms'] = {key: (row[end]-row[begin])/1000 for key, _, begin, end in PHASES
                           if row.get(begin) is not None and row.get(end) is not None}
    if row.get('first_frame_us') is not None:
        row['durations_ms']['first_frame'] = (row['first_frame_us']-row['start_us'])/1000
    if stop is not None:
        row['durations_ms']['complete'] = (stop-row['start_us'])/1000
    intervals = [(key, row[begin], row[end]) for key, _, begin, end in PHASES
                 if row.get(begin) is not None and row.get(end) is not None]
    if row.get('first_frame_us') is None and evidence_stop > row['response_us']:
        intervals.append(('startup_work',row['response_us'],evidence_stop))
    if stop is None and row.get('first_frame_us') is not None and evidence_stop > row['first_frame_us']:
        intervals.append(('after_first_frame', row['first_frame_us'], evidence_stop))
    groups = defaultdict(list)
    for s in selected:
        if s.get('incomplete'):
            continue
        for phase, lo, hi in intervals:
            begin, end = max(lo, s['start_us']), min(hi, s['end_us'])
            if end > begin:
                key = (phase, s['thread_role'], tuple(s.get('path', [s['name']])))
                groups[key].append((s, begin, end))
    if '_startup_state_index' not in facts:
        states = defaultdict(list)
        for state in facts.get('states', []):
            states[state['thread_id']].append(state)
        facts['_startup_state_index'] = {}
        for tid, items in states.items():
            items.sort(key=lambda s:s['start_us'])
            facts['_startup_state_index'][tid] = ([s['start_us'] for s in items], items)
    state_index = facts['_startup_state_index']
    for key, pieces in groups.items():
        spans = [(lo, hi) for _, lo, hi in pieces]
        duration = union_duration(spans)
        state_intervals = defaultdict(list)
        for s, lo, hi in pieces:
            starts, items = state_index.get(s['thread_id'], ([],[]))
            for state in items[max(0,bisect_right(starts,lo)-1):bisect_left(starts,hi)]:
                left, right = max(lo, state['start_us']), min(hi, state['end_us'])
                if right > left:
                    state_intervals[state['state']].append((left, right))
        measured = {name: union_duration(xs)/1000 for name, xs in state_intervals.items()}
        covered = sum(measured.values())
        # Cumulative node statistics have no state transition timestamps. Use
        # them only for complete, non-overlapping calls, never prorate by phase.
        aggregate = None
        if all(lo==s['start_us'] and hi==s['end_us'] and s.get('aggregate_states_ms') for s,lo,hi in pieces) and abs(sum(hi-lo for _,lo,hi in pieces)-duration)<.01:
            common=set.intersection(*(set(s['aggregate_states_ms']) for s,_,_ in pieces))
            aggregate={state:sum(s['aggregate_states_ms'][state] for s,_,_ in pieces) for state in common}
        row['features'][key] = dict(name=pieces[0][0]['name'], phase=key[0], role=key[1], path=list(key[2]),
            duration_ms=duration/1000, count=len(pieces), slices=[s['id'] for s, _, _ in pieces],
            intervals_us=spans, states_ms=measured if abs(covered-duration/1000) < .01 else aggregate)
    row['has_function_evidence'] = bool(groups)
    dependencies,dependency_audit=critical_dependencies(row,facts)
    row['critical_dependencies'],row['dependency_audit']=dependencies,dependency_audit
    for dep in dependencies:
        for s in facts['slices']:
            if s['thread_id']!=dep['thread_id']:
                continue
            for relation in dep['relations']:
                a,b=max(s['start_us'],relation['service_start_us']),min(s['end_us'],relation['service_end_us'])
                if b>a:
                    row['slices'].append(dict(s,start_us=a,end_us=b,thread_role='dependency'))
    row['execution_tracks'] = execution_segments(row)
    row['time_budget'] = build_budget(row, facts)
    return row


def _feature(row, key):
    # A record with no usable function facts is missing, never a zero sample.
    if not row['has_function_evidence']:
        return None
    return row['features'].get(key, dict(duration_ms=0., count=0, states_ms=None))


def analyze_startups(rows, min_delta_ms=2., min_ratio=.10):
    compare_budgets(rows)
    applications, findings = [], []
    grouped = defaultdict(lambda: defaultdict(list))
    for row in rows:
        grouped[row['application_name']][row['side']].append(row)
    for app, sides in sorted(grouped.items()):
        target, baseline = sides['target'], sides['baseline']
        if not target:
            continue
        metrics = {}
        for metric in ('response', 'present', 'content', 'first_frame', 'complete'):
            # Completion comparisons exist only when every observation has an endpoint.
            if metric in ('content', 'complete') and any(
                    (r.get('milestone_evidence') or {}).get('complete')=='external_Excel_interval_end'
                    for r in target+baseline):
                continue
            if metric in ('content', 'complete') and any(r.get('complete_us') is None for r in target+baseline):
                continue
            metrics[metric] = {side: summary([r['durations_ms'][metric] for r in data if metric in r['durations_ms']])
                               for side, data in [('target', target), ('baseline', baseline)]}
        applications.append(dict(application_name=app, target_count=len(target), baseline_count=len(baseline),
            metrics=metrics, types={side: {kind: sum(r['startup_type'] == kind for r in data)
                 for kind in ('cold', 'warm', 'hot', 'unknown')} for side, data in [('target', target), ('baseline', baseline)]}))
        for key in sorted({k for r in target for k in r['features']}):
            if key[0] in ('content', 'after_first_frame') and baseline and any(r.get('complete_us') is None for r in target+baseline):
                # A fixed observation window and a measured completion window
                # have different exposure. Do not compare one with a zero from
                # the other; retain the evidence in each individual detail.
                continue
            trows = [(r, _feature(r, key)) for r in target]
            brows = [(r, _feature(r, key)) for r in baseline]
            trows = [(r, v) for r, v in trows if v is not None]
            brows = [(r, v) for r, v in brows if v is not None]
            if not trows:
                continue
            tv = [v['duration_ms'] for _, v in trows]
            bv = [v['duration_ms'] for _, v in brows]
            baseline_median = median(bv) if bv else None
            delta = median(tv)-baseline_median if bv else None
            hits, baseline_hits = sum(v['count'] > 0 for _, v in trows), sum(v['count'] > 0 for _, v in brows)
            occurrences_increased = bool(brows) and hits/len(trows) > baseline_hits/len(brows)
            count_delta = median([v['count'] for _, v in trows])-median([v['count'] for _, v in brows]) if brows else None
            affected = []
            for row, value in trows:
                # Same-type population refines local verification when available,
                # but never filters the whole-population comparison away.
                peers = [(r, v) for r, v in brows if r['startup_type'] == row['startup_type'] and row['startup_type'] != 'unknown'] or brows
                ref = median([v['duration_ms'] for _, v in peers]) if peers else None
                ref_count = median([v['count'] for _, v in peers]) if peers else None
                extra = value['duration_ms']-ref if ref is not None else None
                if value['count'] and (ref is None or extra >= max(min_delta_ms, ref*min_ratio)
                        or value['count'] > ref_count or occurrences_increased):
                    affected.append(dict(startup_id=row['startup_id'], trace_id=row['trace_id'], duration_ms=value['duration_ms'],
                        count=value['count'], baseline_ms=ref, delta_ms=extra, baseline_count=ref_count,
                        intervals_us=value.get('intervals_us', []), states_ms=value.get('states_ms'),
                        change_kind='target_only' if peers and all(v['count']==0 for _, v in peers) else 'difference',
                        reference_scope='same_type' if peers and peers != brows else 'all_baseline'))
            if not affected:
                continue
            if bv and not (delta >= max(min_delta_ms, baseline_median*min_ratio) or occurrences_increased
                           or (count_delta is not None and count_delta > 0)
                           or any(a['delta_ms'] is not None and a['delta_ms'] >= min_delta_ms for a in affected)):
                continue
            prototype = next(r['features'][key] for r in target if key in r['features'])
            reason = ('目标新增' if brows and baseline_hits==0 else '出现比例增加' if occurrences_increased else '调用次数增加' if count_delta and count_delta > 0
                      else '耗时增加' if bv else '主要耗时点位')
            state_deltas = {}
            for state in ('Running', 'Runnable', 'Sleep', 'Uninterruptible'):
                t = [v['states_ms'][state] for _, v in trows if state in (v.get('states_ms') or {})]
                b = [v['states_ms'][state] for _, v in brows if state in (v.get('states_ms') or {})]
                if t and b and median(t)-median(b) >= min_delta_ms:
                    state_deltas[state] = median(t)-median(b)
            findings.append(dict(id='startup-problem-%d' % (len(findings)+1), application_name=app,
                name=prototype['name'], path=prototype['path'], phase=key[0], role=key[1], reason=reason,
                target=summary(tv), baseline=summary(bv), delta_ms=delta,
                target_count=summary([v['count'] for _, v in trows]), baseline_count=summary([v['count'] for _, v in brows]),
                target_occurrences=hits, baseline_occurrences=baseline_hits, target_samples=len(trows), baseline_samples=len(brows),
                affected=affected, affected_count=len(affected), state_deltas_ms=state_deltas,
                evidence_level='observed_difference' if bv else 'observed_cost', expected_benefit_ms=None))
    findings.sort(key=lambda f: (-f['affected_count'], -(f['delta_ms'] or f['target']['median']), f['name']))
    # A large Trace contains thousands of nested spans. The report is a
    # prioritized inventory; the complete per-startup facts remain below.
    if len(findings)>32:
        has_baseline=any(row['side']=='baseline' for row in rows)
        by_app_phase=defaultdict(list)
        for finding in findings:
            by_app_phase[(finding['application_name'],finding['phase'])].append(finding)
        selected=[]
        for candidates in by_app_phase.values():
            # Leaf costs are more actionable than inclusive parents; keep a
            # bounded inventory in the report, full facts remain in startups.
            parent_paths={path[:depth] for item in candidates
                          for path in [tuple(item['path'])]
                          for depth in range(1,len(path))}
            leaves=[item for item in candidates if tuple(item['path']) not in parent_paths]
            pool=leaves or candidates
            pool.sort(key=lambda item:(-item['affected_count'] if has_baseline else 0,
                -(item['delta_ms'] or 0) if has_baseline else -(item['target']['median'] or 0),
                item['name']))
            selected.extend(pool[:12 if has_baseline else 8])
        findings=sorted(selected,key=lambda item:(
            -item['affected_count'] if has_baseline else 0,
            -(item['delta_ms'] or 0) if has_baseline else -(item['target']['median'] or 0),
            item['name']))[:32 if has_baseline else 24]
    # The structured result uses JSON-compatible feature arrays, not tuple keys.
    details = [dict(r, features=list(r['features'].values())) for r in rows]
    return dict(schema_version='startup-preview-1', applications=applications, findings=findings,
                startups=details, thresholds=dict(min_delta_ms=min_delta_ms, min_ratio=min_ratio))
