"""Interaction-anchored matching for the new analysis path; legacy stays unchanged."""
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
import json
import logging
import math

from .frame_alignment import MonotoneFrameAligner, _similarity, _frame_key
from .frame_marker_statistics import FrameMarkerStatistics
from pathlib import Path
import os

SCOPE = ('app_name', 'test_scene_name', 'test_scene_trial_id', 'operation_ordinal')
LOGGER = logging.getLogger('perfsage.pipeline')


def records(value):
    if hasattr(value, 'to_dict'):
        value = value.to_dict('records')
    return [dict(r) for r in value]


def scope(row):
    if any(row.get(k) is None or row.get(k) == '' for k in SCOPE):
        raise ValueError('interaction_alignment: missing scope fields: ' + ', '.join(k for k in SCOPE if row.get(k) is None or row.get(k) == ''))
    return tuple(str(row[k]) for k in SCOPE)


def timestamp(row, field):
    value = row.get(field)
    if isinstance(value, bool):
        raise ValueError('interaction_alignment: %s must be finite microseconds' % field)
    try:
        value = float(value)
    except (ValueError, TypeError):
        raise ValueError('interaction_alignment: %s must be finite microseconds' % field)
    if not math.isfinite(value):
        raise ValueError('interaction_alignment: %s must be finite microseconds' % field)
    return value


class InteractionFrameMatcher:
    def __init__(self, near_ms=200, expiry_ms=1000, kind_mapping=None, marker_statistics=None):
        self.near_us = float(near_ms) * 1000
        self.expiry_us = float(expiry_ms) * 1000
        if not 0 < self.near_us < self.expiry_us:
            raise ValueError('require 0 < near_ms < expiry_ms')
        self.kind_mapping = kind_mapping or {'click': 'click', 'swipe': 'swipe', 'gesture': 'gesture'}
        self.marker_statistics = marker_statistics or FrameMarkerStatistics(os.environ.get('PERFSAGE_FRAME_MARKER_STATS', str(Path(__file__).resolve().parents[2] / 'runtime' / 'frame-marker-statistics.sqlite')))

    def annotate(self, frames, events):
        frames, events = records(frames), records(events)
        grouped, event_groups = defaultdict(list), defaultdict(list)
        diagnostics = Counter()
        for row in frames:
            group = scope(row)
            timestamp(row, 'kernel_time')
            for name in list(row):
                if name.startswith('_interaction_'):
                    del row[name]
            process = row.get('process_name')
            if not process:
                diagnostics['frames_missing_process_name'] += 1
            grouped[(group, str(process or ''))].append(row)
        for row in events:
            status = str(row.get('status') or '').lower()
            raw_kind = row.get('type') if status == 'input' else status
            kind = self.kind_mapping.get(str(raw_kind or '').lower())
            if kind not in {'click', 'swipe', 'gesture'}:
                diagnostics['events_not_used'] += 1
                continue
            group = scope(row)
            time = timestamp(row, 'timestamp')
            if not row.get('thread_name'):
                diagnostics['events_missing_thread_name'] += 1
                continue
            event_groups[(group, str(row['thread_name']))].append((time, kind))
        for key, rows in grouped.items():
            rows.sort(key=lambda r: (timestamp(r, 'kernel_time'), str(r.get('function_name'))))
            frame_times = [timestamp(r, 'kernel_time') for r in rows]
            ordered = sorted(event_groups.get(key, [])) if key[1] else []
            # Equal event timestamps cannot establish a reliable sequence order.
            duplicates = {t for t, count in Counter(t for t, _ in ordered).items() if count > 1}
            if duplicates:
                diagnostics['ambiguous_event_groups'] += 1
                continue
            counts, anchors = Counter(), []
            for time, kind in ordered:
                counts[kind] += 1
                anchors.append((time, kind, counts[kind]))
            times = [a[0] for a in anchors]
            for i, row in enumerate(rows):
                j = bisect_left(times, frame_times[i]) - 1  # strictly earlier
                if j < 0:
                    diagnostics['frames_without_preceding_event'] += 1
                    continue
                time, kind, ordinal = anchors[j]
                row['_interaction_v2'] = {
                    'anchor': (kind, ordinal), 'offset_us': frame_times[i] - time,
                    'frame_gap': max(0, i - bisect_right(frame_times, time))}
                diagnostics['frames_with_event'] += 1
        return frames, dict(diagnostics)

    def score(self, target, baseline, duration_scale, state_scales):
        return self._score(target, baseline, duration_scale, state_scales, True)

    def score_only(self, target, baseline, duration_scale, state_scales):
        return self._score(target, baseline, duration_scale, state_scales, False)[0]

    def match_target_frames(self, target_frames, baseline_frames, selected_keys,
                            target_events=(), baseline_events=()):
        from .frame_similarity_matching import match_population
        targets, _ = self.annotate(target_frames, target_events)
        baselines, _ = self.annotate(baseline_frames, baseline_events)
        from .frame_semantic_events import attach_semantic_events
        attach_semantic_events(targets,records(target_events))
        attach_semantic_events(baselines,records(baseline_events))
        history = self.marker_statistics.snapshot(targets + baselines)
        result = match_population(targets, baselines, selected_keys, history)
        self.marker_statistics.observe(targets)
        self.marker_statistics.observe(baselines)
        return result

    def _score(self, target, baseline, duration_scale, state_scales, explain):
        a, b = target.get('_interaction_v2'), baseline.get('_interaction_v2')
        left_phase=target.get('_lifecycle_anchor')
        right_phase=baseline.get('_lifecycle_anchor')
        if left_phase and right_phase and left_phase[0]!=right_phase[0]:
            return -math.inf, ['生命周期阶段不同，不匹配'] if explain else []
        if a and b and a['anchor'] != b['anchor'] and 'gesture' not in (a['anchor'][0],b['anchor'][0]):
            return -math.inf, ['交互类型或操作内序号不同，不匹配'] if explain else []
        score, reasons = _similarity(target, baseline, duration_scale, state_scales, explain)
        if a and b and 'gesture' in (a['anchor'][0],b['anchor'][0]) and a['anchor']!=b['anchor']:
            # Numeric MOVE without coordinates cannot distinguish a tap with
            # jitter from a swipe; never turn that uncertainty into a veto.
            return score,reasons
        if not a or not b or max(a['offset_us'], b['offset_us']) > self.expiry_us:
            return score, reasons
        if max(a['offset_us'], b['offset_us']) < self.near_us:
            similarity = 1 / (1 + abs(a['frame_gap'] - b['frame_gap']))
            metric = '事件后间隔帧数'
        else:
            # Explicit v1 choice: mixed near/far candidates compare elapsed time.
            similarity = max(0, 1 - abs(a['offset_us'] - b['offset_us']) / self.expiry_us)
            metric = '事件后间隔时长'
        return score + 4 * similarity, reasons + (['同类型同序号交互，%s相似度%.3f' % (metric, similarity)] if explain else [])

    def align_operations(self, target_frames, baseline_frames, target_events=(), baseline_events=()):
        targets, td = self.annotate(target_frames, target_events)
        baselines, bd = self.annotate(baseline_frames, baseline_events)
        groups = [defaultdict(list), defaultdict(list)]
        for group, rows in zip(groups, (targets, baselines)):
            for row in rows:
                group[scope(row)].append(row)
        # Interaction type + ordinal already constrains the candidate sequence.
        # A narrower band avoids scoring scheduler outcomes hundreds of
        # thousands of times while the aligner still expands for length drift.
        aligner = MonotoneFrameAligner(band_width=8,
            pair_scorer=self.score, pair_score_only=self.score_only)
        output = []
        for key in sorted(set(groups[0]) | set(groups[1])):
            result = aligner.align(groups[0][key], groups[1][key])
            result['algorithm'].update(interaction_policy='typed_ordinal_v1', near_ms=self.near_us / 1000,
                expiry_ms=self.expiry_us / 1000, mixed_range_policy='elapsed_time')
            output.append({'operation_key': list(key), 'alignment': result})
        LOGGER.info(json.dumps({'stage': 'interaction_alignment', 'status': 'completed',
            'target': td, 'baseline': bd, 'operation_count': len(output)}, ensure_ascii=False))
        return output
