"""Bounded visual locators, not statistical significance or root-cause claims."""
from statistics import median


def _p90(rows):
    values = sorted(float(row['frame_duration_ms']) for row in rows)
    return values[int((len(values) - 1) * .9)] if values else None


def select_timeline_windows(target_buckets, baseline_buckets, limit=3):
    """Prefer actual target jank; allow at most one sustained non-jank shift.

    Inputs must belong to one execution and the same relative-time grid. Missing
    baseline occupancy is unknown, never a zero-duration comparison. These are
    display thresholds only: no frame, finding or investigation is removed.
    """
    candidates = []
    for bucket, rows in sorted(target_buckets.items()):
        if not rows:
            continue
        baseline = baseline_buckets.get(bucket, [])
        if any(row['_jank'] for row in rows):
            candidates.append((bucket, 'target_jank'))
        elif baseline:
            target_p90, baseline_p90 = _p90(rows), _p90(baseline)
            if target_p90 - baseline_p90 >= max(8.0, baseline_p90 * .5):
                candidates.append((bucket, 'strong_non_jank'))

    runs = []
    for bucket, kind in candidates:
        gap = 2 if kind == 'target_jank' else 1
        if runs and runs[-1]['kind'] == kind and bucket <= runs[-1]['last'] + gap:
            runs[-1]['last'] = bucket
        else:
            runs.append(dict(kind=kind, first=bucket, last=bucket))

    accepted = []
    for run in runs:
        buckets = range(run['first'], run['last'] + 1)
        target = [row for bucket in buckets for row in target_buckets.get(bucket, [])]
        baseline = [row for bucket in buckets for row in baseline_buckets.get(bucket, [])]
        if run['kind'] == 'strong_non_jank':
            # A lone spike or a P90 tail without a typical-frame shift is not a
            # sustained non-jank regression. Do not fill spare highlight slots.
            if len(target) < 3 or len(baseline) < 3:
                continue
            target_median = median(float(row['frame_duration_ms']) for row in target)
            baseline_median = median(float(row['frame_duration_ms']) for row in baseline)
            if target_median - baseline_median < max(8.0, baseline_median * .5):
                continue
        comparable = all(baseline_buckets.get(bucket) for bucket in buckets
                         if target_buckets.get(bucket))
        target_janks = sum(bool(row['_jank']) for row in target)
        baseline_janks = sum(bool(row['_jank']) for row in baseline) if comparable else None
        deltas = [_p90(target_buckets[bucket]) - _p90(baseline_buckets[bucket])
                  for bucket in buckets if target_buckets.get(bucket) and baseline_buckets.get(bucket)]
        accepted.append(dict(run, target_janks=target_janks, baseline_janks=baseline_janks,
                             jank_delta=target_janks-baseline_janks if comparable else None,
                             p90_delta=max(deltas) if deltas else None))

    accepted.sort(key=lambda run: (
        run['kind'] == 'target_jank', run['target_janks'],
        run['jank_delta'] if run['jank_delta'] is not None else float('-inf'),
        run['p90_delta'] if run['p90_delta'] is not None else float('-inf')), reverse=True)
    selected = []
    non_jank_selected = False
    for run in accepted:
        if len(selected) >= limit:
            break
        if run['kind'] == 'strong_non_jank':
            if non_jank_selected:
                continue
            non_jank_selected = True
        selected.append(run)
    return sorted(selected, key=lambda run: run['first'])
