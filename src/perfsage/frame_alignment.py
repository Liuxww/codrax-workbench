"""Explainable monotone frame alignment for comparable operation sequences."""
from __future__ import annotations

import math
from statistics import median
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .progressive_facts import canonicalize_dynamic_name


STATE_FIELDS = (
    "running_time", "runnable_time", "sleep_time", "interrupt_sleep_time", "io_cost",
    "rt_running_time", "rt_runnable_time", "rt_sleep_time", "rt_interrupt_sleep_time",
)


def _float(row: Mapping[str, Any], key: str) -> float:
    try:
        return float(row.get(key) or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _frame_key(row: Mapping[str, Any]) -> str:
    return "%s::%s" % (row.get("trace_path_id", ""), row.get("function_name", ""))


def _robust_scale(rows: Sequence[Mapping[str, Any]], key: str, floor: float = 1.0) -> float:
    values = sorted(_float(row, key) for row in rows)
    if not values:
        return floor
    center = median(values)
    mad = median(abs(value - center) for value in values)
    return max(floor, mad * 1.4826)


def _similarity(target: Mapping[str, Any], baseline: Mapping[str, Any],
                duration_scale: float, state_scales: Mapping[str, float]) -> Tuple[float, List[str]]:
    """Return a bounded score and human-readable contributing evidence."""
    score = 0.0
    reasons: List[str] = []
    prior_baseline = target.get("_prior_baseline_frame_key")
    if prior_baseline:
        if str(prior_baseline) == _frame_key(baseline):
            score += 8.0
            reasons.append("已有匹配结果作为强先验")
        else:
            # Existing matching is valuable but not ground truth.  Click,
            # lifecycle and monotone-sequence contradictions may overturn the
            # prior instead of permanently preserving its known error tail.
            score -= 2.0

    target_interaction = target.get("_interaction_anchor")
    baseline_interaction = baseline.get("_interaction_anchor")
    if target_interaction and baseline_interaction:
        if target_interaction == baseline_interaction:
            score += 4.0
            reasons.append("输入事件类型及出现顺序一致")
            target_offset = _float(target, "_interaction_offset_us")
            baseline_offset = _float(baseline, "_interaction_offset_us")
            if abs(target_offset - baseline_offset) <= 8334.0:
                score += 1.0
                reasons.append("相对点击事件的帧位置接近")
            target_event_duration = _float(target, "_interaction_duration_us")
            baseline_event_duration = _float(baseline, "_interaction_duration_us")
            if target_event_duration and baseline_event_duration:
                tolerance = max(1000.0, baseline_event_duration * 0.25)
                if abs(target_event_duration - baseline_event_duration) <= tolerance:
                    score += 0.5
                    reasons.append("输入事件持续时间接近")
        elif target_interaction[0] == baseline_interaction[0]:
            score -= 4.0
        else:
            score -= 5.0
    elif target_interaction or baseline_interaction:
        score -= 1.0
    target_lifecycle = target.get("_lifecycle_anchor")
    baseline_lifecycle = baseline.get("_lifecycle_anchor")
    if target_lifecycle and baseline_lifecycle:
        if target_lifecycle == baseline_lifecycle:
            score += 3.0
            reasons.append("生命周期阶段及顺序一致")
        elif target_lifecycle[0] == baseline_lifecycle[0]:
            score += 0.75
            reasons.append("生命周期阶段一致但出现顺序不同")
        else:
            score -= 2.5
    target_display, baseline_display = target.get("is_display"), baseline.get("is_display")
    if target_display is not None and baseline_display is not None:
        if bool(target_display) == bool(baseline_display):
            score += 1.5
            reasons.append("送显状态一致")
        else:
            score -= 1.5

    # function_name is often a frame identity.  It is useful only when its
    # canonical form is actually shared; no equality is required.
    target_name = canonicalize_dynamic_name(target.get("function_name"))["template"]
    baseline_name = canonicalize_dynamic_name(baseline.get("function_name"))["template"]
    if target_name and target_name == baseline_name:
        score += 1.0
        reasons.append("帧标识模板一致")

    duration_gap = abs(_float(target, "function_cost") - _float(baseline, "function_cost"))
    # Duration and scheduler state are outcomes of a regression.  They remain
    # weak tie-breakers only; otherwise the aligner can hide the very change
    # that the comparison is expected to discover.
    duration_component = max(-0.5, 0.5 - duration_gap / max(duration_scale * 6.0, 1.0))
    score += duration_component
    if duration_component >= 0.5:
        reasons.append("绘制时长接近")

    state_distance = 0.0
    used = 0
    for field in STATE_FIELDS:
        if field not in target or field not in baseline:
            continue
        state_distance += min(3.0, abs(_float(target, field) - _float(baseline, field)) /
                              max(state_scales.get(field, 1.0), 0.001))
        used += 1
    if used:
        average = state_distance / used
        component = max(-0.5, 0.5 - average * 0.25)
        score += component
        if component >= 0.5:
            reasons.append("调度状态结构接近")
    return score, reasons


class MonotoneFrameAligner:
    """Needleman-Wunsch style alignment with a deterministic, explainable score."""

    def __init__(self, gap_penalty: float = -1.25, minimum_match_score: float = 0.25,
                 band_width: int = 64, pair_scorer=None) -> None:
        self.gap_penalty = float(gap_penalty)
        self.minimum_match_score = float(minimum_match_score)
        self.band_width = max(8, int(band_width))
        self.pair_scorer = pair_scorer or _similarity

    def align(self, target_frames: Sequence[Mapping[str, Any]],
              baseline_frames: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
        target = sorted((dict(row) for row in target_frames), key=lambda row: _float(row, "kernel_time"))
        baseline = sorted((dict(row) for row in baseline_frames), key=lambda row: _float(row, "kernel_time"))
        duration_scale = _robust_scale(target + baseline, "function_cost", 1.0)
        state_scales = {field: _robust_scale(target + baseline, field, 0.2) for field in STATE_FIELDS}
        n, m = len(target), len(baseline)
        # Operations may contain thousands of frames.  A full n*m matrix is
        # unnecessary because valid UI-frame alignment is monotone and local.
        # The band expands by the length difference so the terminal cell is
        # always reachable while memory remains O((n+m)*band).
        band = max(self.band_width, abs(n - m) + 16)
        scores: Dict[Tuple[int, int], float] = {(0, 0): 0.0}
        moves: Dict[Tuple[int, int], str] = {}
        pair_scores: Dict[Tuple[int, int], Tuple[float, List[str]]] = {}
        for i in range(0, n + 1):
            center = int(round(i * m / n)) if n else 0
            start_j, end_j = max(0, center - band), min(m, center + band)
            for j in range(start_j, end_j + 1):
                if i == 0 and j == 0:
                    continue
                candidates = []
                if i and j and (i - 1, j - 1) in scores:
                    pair_scores[(i - 1, j - 1)] = self.pair_scorer(
                        target[i - 1], baseline[j - 1], duration_scale, state_scales
                    )
                    candidates.append((scores[(i - 1, j - 1)] + pair_scores[(i - 1, j - 1)][0], "diag"))
                if i and (i - 1, j) in scores:
                    candidates.append((scores[(i - 1, j)] + self.gap_penalty, "up"))
                if j and (i, j - 1) in scores:
                    candidates.append((scores[(i, j - 1)] + self.gap_penalty, "left"))
                if not candidates:
                    continue
                best = max(candidates, key=lambda item: (item[0], {"diag": 2, "up": 1, "left": 0}[item[1]]))
                scores[(i, j)], moves[(i, j)] = best

        aligned: List[Dict[str, Any]] = []
        i, j = n, m
        while i or j:
            move = moves.get((i, j), "")
            if move == "diag":
                raw_score, reasons = pair_scores[(i - 1, j - 1)]
                if raw_score >= self.minimum_match_score:
                    quality = "high" if raw_score >= 2.5 else "medium" if raw_score >= 1.25 else "low"
                    aligned.append({
                        "target_index": i - 1, "baseline_index": j - 1,
                        "target_frame_key": _frame_key(target[i - 1]),
                        "baseline_frame_key": _frame_key(baseline[j - 1]),
                        "score": round(raw_score, 4), "quality": quality,
                        "reasons": reasons,
                    })
                i -= 1
                j -= 1
            elif move == "up":
                i -= 1
            elif move == "left":
                j -= 1
            else:
                break
        aligned.reverse()
        target_matched = {item["target_index"] for item in aligned}
        baseline_matched = {item["baseline_index"] for item in aligned}
        return {
            "schema_version": "frame_alignment/0.1",
            "target_frame_count": n, "baseline_frame_count": m,
            "matches": aligned,
            "unmatched_target_frame_keys": [_frame_key(row) for index, row in enumerate(target)
                                             if index not in target_matched],
            "unmatched_baseline_frame_keys": [_frame_key(row) for index, row in enumerate(baseline)
                                               if index not in baseline_matched],
            "algorithm": {
                "name": "banded_monotone_global_alignment",
                "gap_penalty": self.gap_penalty,
                "minimum_match_score": self.minimum_match_score,
                "band_width": band,
            },
        }
