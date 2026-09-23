"""Explain jank-count differences from corresponding drawing intervals.

Absence in collected frame records is an observed behavior difference, not
proof of capture completeness or the cause of an individual slow frame.
"""
from bisect import bisect_left, bisect_right

from .analysis_state import fingerprint
from .case_scope_scan import scope_indexes
from .diagnosis_orchestrator import _frame_key
from .operation_normalization import _unresolved_name
from .operation_timeline import _prepare, _segments
from .problem_impact import estimate_impact


def drawing_behavior_findings(data):
    indexes = scope_indexes(data)
    janks = {side: {_frame_key(r) for r in data.get(side+'_jank', [])}
             for side in ('target', 'baseline')}
    output = []
    for scope_key, target in indexes['target_frames'].items():
        baseline = indexes['baseline_frames'].get(scope_key, [])
        name = target[0].get('atom_scene_operation')
        if not baseline or _unresolved_name(name):
            continue  # Whole-operation absence has its own finding.
        lanes, coverage = {}, {}
        for side, frames in (('target', target), ('baseline', baseline)):
            operations = indexes[side+'_operations'].get(scope_key, [])
            if len(operations) != 1 or len({r['trace_path_id'] for r in frames}) != 1:
                break  # No shared clock or unambiguous operation boundary.
            operation = operations[0]
            origin = operation.get('atom_scene_operate_begin_time')
            duration = operation.get('atom_scene_duration')
            if not isinstance(origin, (int, float)) or not isinstance(duration, (int, float)) or duration <= 0:
                break
            spans = operation.get('operation_segments_us') or [(origin, origin+duration*1e6)]
            coverage[side] = [((a-origin)/1000, (b-origin)/1000) for a, b in spans]
            events = [dict(event_start_time_us=e['timestamp'], event_type=e.get('type', e.get('status', '')),
                           thread_name=e.get('thread_name')) for e in indexes[side+'_events'].get(scope_key, [])]
            lanes[side] = _prepare([dict(r, frame_start_time_us=r['kernel_time'],
                frame_duration_ms=r['function_cost'], _operation_start=origin,
                _operation_end=max(b for a, b in spans),
                _jank=_frame_key(r) in janks[side]) for r in frames], events)
        if len(lanes) != 2 or any(r.get('frame_source') == 'jank_only' for r in baseline):
            continue
        segments = _segments(lanes['target'], lanes['baseline'])
        segment_starts = [s['start'] for s in segments]
        base_rows = lanes['baseline']['rows']
        base_starts = [r['_t'] for r in base_rows]
        max_ends = []
        for r in base_rows:
            max_ends.append(max(max_ends[-1] if max_ends else float('-inf'), r['_t']+r['_d']))
        intervals = []
        for row in lanes['target']['rows']:
            if not row['_jank']:
                continue
            start, end = row['_t'], row['_t']+row['_d']
            segment = segments[max(0, bisect_right(segment_starts, start)-1)]
            if not segment['aligned'] or end > segment['end']:
                continue
            low = segment['baseline_start']+start-segment['start']
            high = low+row['_d']
            if high > segment['baseline_end'] or not all(any(a <= lo and hi <= b for a, b in coverage[side])
                    for side, lo, hi in (('target', start, end), ('baseline', low, high))):
                continue
            # Consider the entire baseline frame, including one starting before
            # this interval. No overlap is stronger than no frame-start match.
            previous = bisect_left(base_starts, high)-1
            if previous >= 0 and max_ends[previous] > low:
                continue
            intervals.append(dict(frame_key=_frame_key(row), target_start_ms=start, target_end_ms=end,
                baseline_start_ms=low, baseline_end_ms=high, anchor=segment['label']))
        keys = sorted({r['frame_key'] for r in intervals})
        if not keys:
            continue
        t = len({_frame_key(r) for r in target} & janks['target'])
        b = len({_frame_key(r) for r in baseline} & janks['baseline'])
        if t <= b:
            continue
        scope = dict(zip(('app_name', 'test_scene_name', 'test_scene_trial_id', 'operation_ordinal'), scope_key))
        scope['atom_scene_operation'] = name
        output.append(dict(problem_id=fingerprint(['drawing_behavior_v1', scope, keys]), scope=scope,
            title='应用绘制行为差异：目标额外发生 %d 次丢帧，基线对应区间无绘帧记录' % len(keys),
            result_type='phenomenon', observation_kind='drawing_behavior_difference', evidence=[], root_causes=[],
            frame_presence_evidence=dict(target=len(keys), baseline=0, missing_side='baseline', causal_claim=False),
            drawing_behavior_evidence=dict(intervals=intervals, frame_keys=keys, interval_jank_delta=len(keys),
                target_janks=t, baseline_janks=b, operation_net_delta=t-b, remaining_net_delta=t-b-len(keys),
                basis='aligned_intervals_without_overlapping_baseline_frames', causal_claim=False,
                capture_completeness='not_verified'),
            impact=estimate_impact(keys, [], 'difference'),
            action='核对两侧采集完整性、页面状态及触发条件；确认后排查目标新增绘制的应用行为。',
            operation_comparison=dict(basis='drawing_behavior_intervals', causal_claim=False, paired_frames=False,
                metrics=[dict(label='基线无绘帧区间内丢帧', unit='帧', target_values=[len(keys)], baseline_values=[0]),
                         dict(label='整个操作丢帧', unit='帧', target_values=[t], baseline_values=[b])])) )
    return output
