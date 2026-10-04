"""Disjoint main-thread time budget, not a counterfactual speedup estimate.

Only measured synchronous dependencies replace main-thread waiting. Parallel
work is excluded. Missing facts remain unassigned; state names are not causes.
"""
from bisect import bisect_right
from collections import defaultdict
from statistics import mean
from .startup_flow import _title
from .startup_wait_analysis import WAIT_STATES,resolved_wait_title
from .startup_milestones import phase_before_first_frame,response_anchor


def build_budget(row, facts):
    origin = row['start_us']
    end = row.get('complete_us') or row['first_frame_us']
    tracks = {t['thread_id']: t['segments'] for t in row['execution_tracks']}
    dependencies = row.get('critical_dependencies', [])
    tids = {row['process_id']} | {d['thread_id'] for d in dependencies}
    states = defaultdict(list)
    for state in facts.get('states', []):
        if state['thread_id'] in tids and state['end_us'] > origin and state['start_us'] < end:
            states[state['thread_id']].append(state)
    series = {}
    boundaries = {origin, end, response_anchor(row)}
    if row.get('first_frame_us') is not None:
        boundaries.add(row['first_frame_us'])
    for kind, data in [('state', states), ('call', tracks)]:
        for tid in tids:
            items = sorted(data.get(tid, []), key=lambda s: s['start_us'])
            series[kind, tid] = ([s['start_us'] for s in items], items)
            for item in items:
                boundaries.update(max(origin, min(end, item[k])) for k in ('start_us', 'end_us'))
    for dep in dependencies:
        for a, b in dep['blocking_intervals_us']:
            boundaries.update((max(origin, min(end, a)), max(origin, min(end, b))))
        for rel in dep['relations']:
            boundaries.update(max(origin, min(end, rel[k])) for k in ('service_start_us', 'service_end_us'))

    def at(kind, tid, time):
        starts, items = series.get((kind, tid), ([], []))
        index = bisect_right(starts, time)-1
        if index >= 0 and items[index]['end_us'] > time:
            return items[index]
        return {}

    spans = []
    times = sorted(t for t in boundaries if origin <= t <= end)
    for a, b in zip(times, times[1:]):
        tid = row['process_id']
        state = at('state', tid, a).get('state', 'Unknown')
        call = at('call', tid, a)
        name, path = call.get('name', ''), call.get('path', [])
        thread, dependency = '主线程', False
        matches = [d for d in dependencies if any(x <= a and b <= y for x, y in d['blocking_intervals_us'])]
        if state in ('Sleep', 'Uninterruptible') and len(matches) == 1:
            dep = matches[0]
            dependency, thread, tid = True, dep['thread_name'], dep['thread_id']
            in_service = any(r['service_start_us'] <= a and b <= r['service_end_us'] for r in dep['relations'])
            call = at('call', tid, a) if in_service else {}
            name, path = call.get('name', ''), call.get('path', [])
            state = at('state', tid, a).get('state', 'Unknown') if in_service else 'Unknown'
        known_call = bool(call.get('observed'))
        located = dependency or (known_call and state == 'Running')
        labels = {'Running': '执行', 'Runnable': '等待CPU', 'Sleep': '等待', 'Uninterruptible': '不可中断等待', 'Unknown': '状态未定位'}
        label = (('主线程同步等待 ' + thread + ' · ') if dependency else '主线程 · ')
        label += (name + ' · ' if known_call else '') + labels.get(state, state)
        if not located:
            label = '未归因 · ' + label
        phase = (phase_before_first_frame(row,a) if row.get('first_frame_us') is None or a<row['first_frame_us'] else 'content')
        spans.append(dict(start_us=a, end_us=b, duration_ms=(b-a)/1000, phase=phase,
                          thread_name=thread, function_name=name if known_call else '', path=path,
                          state=state, dependency=dependency, located=located, label=label))
    return spans


def compare_budgets(rows):
    def buckets(row, endpoint):
        result = defaultdict(float)
        for span in row.get('time_budget', []):
            end = min(row[endpoint], span['end_us'])
            if end > span['start_us']:
                key = (span['phase'], span['label'], tuple(span['path']), span['located'])
                result[key] += (end-span['start_us'])/1000
        return result

    for row in rows:
        if row['side'] != 'target':
            continue
        baseline = [r for r in rows if r['side'] == 'baseline' and r['application_name'] == row['application_name']
                    and r.get('has_function_evidence')]
        peers = [r for r in baseline if row['startup_type'] != 'unknown' and r['startup_type'] == row['startup_type']] or baseline
        comparisons = []
        for endpoint in ('first_frame_us', 'complete_us'):
            if endpoint=='complete_us' and (row.get('milestone_evidence') or {}).get('complete')=='external_Excel_interval_end':
                continue
            if row.get(endpoint) is None or not peers or any(r.get(endpoint) is None for r in peers):
                continue
            target = buckets(row, endpoint)
            bases = [buckets(r, endpoint) for r in peers]
            entries = []
            for key in set(target).union(*(set(b) for b in bases)):
                ref = mean(b.get(key, 0.) for b in bases)
                evidence=next((s for s in row.get('time_budget',[]) if
                    (s['phase'],s['label'],tuple(s['path']),s['located'])==key),{})
                entries.append(dict(phase=key[0], label=key[1], located=key[3], target_ms=target.get(key, 0.),
                                    baseline_ms=ref, delta_ms=target.get(key, 0.)-ref,
                                    function_name=evidence.get('function_name',''),path=list(key[2]),
                                    state=evidence.get('state','Unknown'),thread_name=evidence.get('thread_name',''),
                                    change_kind='target_only' if key in target and not any(key in b for b in bases) else 'difference'))
            entries.sort(key=lambda e: (-e['delta_ms'], e['label']))
            delta = (row[endpoint]-row['start_us'])/1000-mean((r[endpoint]-r['start_us'])/1000 for r in peers)
            comparisons.append(dict(endpoint=endpoint, delta_ms=delta, baseline_samples=len(peers),
                reference_scope='same_type' if peers != baseline else 'all_baseline',
                entries=entries, located_delta_ms=sum(e['delta_ms'] for e in entries if e['located']),
                unassigned_delta_ms=sum(e['delta_ms'] for e in entries if not e['located']),
                evidence_level='main_thread_time_budget', expected_benefit_ms=None))
        row['latency_comparisons'] = comparisons
        first=next((c for c in comparisons if c['endpoint']=='first_frame_us'),None)
        # Conclusions use disjoint local deltas, not the largest absolute cost
        # or a shared aggregate finding copied onto every launch.
        row['regression_causes']=[]
        if first:
            for item in first['entries']:
                if item['delta_ms']<2 or not item['function_name'] or item['state']=='Unknown':continue
                title=resolved_wait_title(row,item['path'],item['state'])
                if item['state'] in WAIT_STATES and not title:continue
                row['regression_causes'].append(dict(item,
                    title=title or _title(item['function_name'],item['path'],item['state'])))
            row['regression_causes']=row['regression_causes'][:3]
        view=row.get('trace_view')
        if view is not None:
            view['evidence_events']=[]
            for rank,cause in enumerate(row['regression_causes'],1):
                for span in row.get('slices',[]):
                    if span['name']==cause['function_name'] and list(span.get('path') or [])==cause['path'] and span['start_us']<(row.get('first_frame_us') or row['evidence_end_us']):
                        view['evidence_events'].append(dict(id=str(span['id']),rank=rank,
                            label=cause['title']+' · 增加 %.2f ms'%cause['delta_ms']))
