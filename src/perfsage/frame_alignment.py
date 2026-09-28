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
                duration_scale: float, state_scales: Mapping[str, float],
                explain: bool = True) -> Tuple[float, List[str]]:
    """Return a bounded score and human-readable contributing evidence."""
    score = 0.0
    reasons: List[str] = []
    prior_baseline = target.get("_prior_baseline_frame_key")
    if prior_baseline:
        if str(prior_baseline) == _frame_key(baseline):
            score += 8.0
            if explain: reasons.append("已有匹配结果作为强先验")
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
            if explain: reasons.append("输入事件类型及出现顺序一致")
            target_offset = _float(target, "_interaction_offset_us")
            baseline_offset = _float(baseline, "_interaction_offset_us")
            if abs(target_offset - baseline_offset) <= 8334.0:
                score += 1.0
                if explain: reasons.append("相对点击事件的帧位置接近")
            target_event_duration = _float(target, "_interaction_duration_us")
            baseline_event_duration = _float(baseline, "_interaction_duration_us")
            if target_event_duration and baseline_event_duration:
                tolerance = max(1000.0, baseline_event_duration * 0.25)
                if abs(target_event_duration - baseline_event_duration) <= tolerance:
                    score += 0.5
                    if explain: reasons.append("输入事件持续时间接近")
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
            if explain: reasons.append("生命周期阶段及顺序一致")
        elif target_lifecycle[0] == baseline_lifecycle[0]:
            score += 0.75
            if explain: reasons.append("生命周期阶段一致但出现顺序不同")
        else:
            score -= 2.5
    target_display, baseline_display = target.get("is_display"), baseline.get("is_display")
    if target_display is not None and baseline_display is not None:
        if bool(target_display) == bool(baseline_display):
            score += 1.5
            if explain: reasons.append("送显状态一致")
        else:
            score -= 1.5

    # function_name is often a frame identity.  It is useful only when its
    # canonical form is actually shared; no equality is required.
    target_name = target.get("_alignment_function_template")
    baseline_name = baseline.get("_alignment_function_template")
    if target_name is None:
        target_name = canonicalize_dynamic_name(target.get("function_name"))["template"]
    if baseline_name is None:
        baseline_name = canonicalize_dynamic_name(baseline.get("function_name"))["template"]
    if target_name and target_name == baseline_name:
        score += 1.0
        if explain: reasons.append("帧标识模板一致")

    # Stack shape is a final discriminator, not a primary alignment signal.
    # Interaction/lifecycle anchors outrank it, and an interaction ordinal
    # contradiction has already returned -inf in InteractionFrameMatcher.
    strong_anchor = bool((target_interaction and baseline_interaction and
                          target_interaction == baseline_interaction) or
                         (target_lifecycle and baseline_lifecycle and
                          target_lifecycle == baseline_lifecycle))
    target_stack=dict(target.get("_alignment_stack_profile") or ())
    baseline_stack=dict(baseline.get("_alignment_stack_profile") or ())
    if not strong_anchor and target_stack and baseline_stack:
        names=set(target_stack)|set(baseline_stack)
        shared=sum(min(target_stack.get(name,0),baseline_stack.get(name,0)) for name in names)
        total=sum(max(target_stack.get(name,0),baseline_stack.get(name,0)) for name in names)
        similarity=shared/total if total else 0.0
        score += 0.75*similarity
        if explain and similarity>=0.5:reasons.append("候选帧调用栈结构相似")

    target_duration = target.get("_alignment_duration")
    baseline_duration = baseline.get("_alignment_duration")
    if target_duration is None: target_duration = _float(target, "function_cost")
    if baseline_duration is None: baseline_duration = _float(baseline, "function_cost")
    duration_gap = abs(target_duration - baseline_duration)
    # Duration and scheduler state are outcomes of a regression.  They remain
    # weak tie-breakers only; otherwise the aligner can hide the very change
    # that the comparison is expected to discover.
    duration_component = max(-0.5, 0.5 - duration_gap / max(duration_scale * 6.0, 1.0))
    score += duration_component
    if duration_component >= 0.5:
        if explain: reasons.append("绘制时长接近")

    state_distance = 0.0
    used = 0
    target_states=target.get("_alignment_states")
    baseline_states=baseline.get("_alignment_states")
    if target_states is None or baseline_states is None:
        pairs=((_float(target,field),_float(baseline,field))
               if field in target and field in baseline else (None,None)
               for field in STATE_FIELDS)
    else:
        pairs=zip(target_states,baseline_states)
    for field,(target_state,baseline_state) in zip(STATE_FIELDS,pairs):
        if target_state is None or baseline_state is None: continue
        state_distance += min(3.0, abs(target_state - baseline_state) /
                              max(state_scales.get(field, 1.0), 0.001))
        used += 1
    if used:
        average = state_distance / used
        component = max(-0.5, 0.5 - average * 0.25)
        score += component
        if component >= 0.5:
            if explain: reasons.append("调度状态结构接近")
    return score, reasons


class MonotoneFrameAligner:
    """Needleman-Wunsch style alignment with a deterministic, explainable score."""

    def __init__(self, gap_penalty: float = -1.25, minimum_match_score: float = 0.25,
                 band_width: int = 24, pair_scorer=None, pair_score_only=None) -> None:
        self.gap_penalty = float(gap_penalty)
        self.minimum_match_score = float(minimum_match_score)
        self.band_width = max(8, int(band_width))
        self.pair_scorer = pair_scorer or _similarity
        self.pair_score_only = pair_score_only or (
            (lambda target,baseline,duration_scale,state_scales:
             _similarity(target,baseline,duration_scale,state_scales,False)[0])
            if pair_scorer is None else
            (lambda target,baseline,duration_scale,state_scales:
             self.pair_scorer(target,baseline,duration_scale,state_scales)[0]))

    def align(self, target_frames: Sequence[Mapping[str, Any]],
              baseline_frames: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
        target = sorted((dict(row) for row in target_frames), key=lambda row: _float(row, "kernel_time"))
        baseline = sorted((dict(row) for row in baseline_frames), key=lambda row: _float(row, "kernel_time"))
        for row in target + baseline:
            row["_alignment_function_template"] = canonicalize_dynamic_name(
                row.get("function_name"))["template"]
            row["_alignment_duration"] = _float(row,"function_cost")
            row["_alignment_states"] = tuple(
                _float(row,field) if field in row else None for field in STATE_FIELDS)
        duration_scale = _robust_scale(target + baseline, "function_cost", 1.0)
        state_scales = {field: _robust_scale(target + baseline, field, 0.2) for field in STATE_FIELDS}
        n, m = len(target), len(baseline)
        # Operations may contain thousands of frames.  A full n*m matrix is
        # unnecessary because valid UI-frame alignment is monotone and local.
        # The band expands by the length difference so the terminal cell is
        # always reachable while memory remains O((n+m)*band).
        # The length delta guarantees the terminal cell is reachable.  Eight
        # extra positions absorb local insertions without doubling work for
        # the common equal-length, interaction-anchored sequences.
        band = max(self.band_width, abs(n - m) + 8)
        # Only the preceding row is needed to score the next row.  Keep the
        # same candidate band and tie order, but avoid retaining a Python
        # tuple/dict entry and a float for every candidate cell.  Traceback
        # needs just one byte per visited cell (1=diag, 2=up, 3=left).
        moves = []
        previous, previous_start = [], 0
        score_pair = self.pair_score_only
        gap_penalty = self.gap_penalty
        for i in range(0, n + 1):
            center = int(round(i * m / n)) if n else 0
            start_j, end_j = max(0, center - band), min(m, center + band)
            current = [None] * (end_j - start_j + 1)
            row_moves = bytearray(len(current))
            for j in range(start_j, end_j + 1):
                offset = j - start_j
                if i == 0 and j == 0:
                    current[offset] = 0.0
                    continue
                best, move = None, 0
                diagonal = j - 1 - previous_start
                if i and j and 0 <= diagonal < len(previous) and previous[diagonal] is not None:
                    best = previous[diagonal] + score_pair(
                        target[i - 1], baseline[j - 1], duration_scale, state_scales)
                    move = 1
                above = j - previous_start
                if i and 0 <= above < len(previous) and previous[above] is not None:
                    candidate = previous[above] + gap_penalty
                    if best is None or candidate > best:
                        best, move = candidate, 2
                if offset and current[offset - 1] is not None:
                    candidate = current[offset - 1] + gap_penalty
                    if best is None or candidate > best:
                        best, move = candidate, 3
                current[offset], row_moves[offset] = best, move
            moves.append((start_j, row_moves))
            previous, previous_start = current, start_j

        aligned: List[Dict[str, Any]] = []
        i, j = n, m
        while i or j:
            start_j, row_moves = moves[i]
            offset = j - start_j
            move = row_moves[offset] if 0 <= offset < len(row_moves) else 0
            if move == 1:
                # Explanations are materialised only for the O(n) selected path,
                # not for every O(n*band) candidate pair considered by the DP.
                raw_score, reasons = self.pair_scorer(
                    target[i - 1], baseline[j - 1], duration_scale, state_scales)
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
            elif move == 2:
                i -= 1
            elif move == 3:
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
