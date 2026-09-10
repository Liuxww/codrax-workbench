"""Deterministic quality gate for cross-scope performance mining.

The gate deliberately distinguishes broken test data from poor performance.
It never marks a trial invalid merely because frame time or jank count is high.
"""
from __future__ import annotations

from collections import defaultdict
from statistics import median
from typing import Any, Dict, Iterable, List, Mapping, Tuple

from .cross_scope_contract import validate_cross_scope_input


BASE_METRICS = (
    "function_cost", "running_time", "runnable_time", "sleep_time",
    "interrupt_sleep_time", "io_cost",
)
PRACTICAL_DELTA_MS = 0.5
GPU_COVERAGE_DELTA_POINTS = 20.0


def _operation_key(row: Mapping[str, Any]) -> Tuple[Any, ...]:
    return tuple(row[name] for name in (
        "app_name", "test_scene_name", "test_scene_trial_id", "operation_ordinal",
    ))


def _trial_key(row: Mapping[str, Any]) -> Tuple[Any, ...]:
    return tuple(row[name] for name in ("app_name", "test_scene_name", "test_scene_trial_id"))


def _median(values: Iterable[float]) -> float:
    data = [float(value) for value in values]
    return float(median(data)) if data else 0.0


def _mad(values: Iterable[float]) -> float:
    data = [float(value) for value in values]
    if not data:
        return 0.0
    center = _median(data)
    return _median(abs(value - center) for value in data)


def _failed_semantics(row: Mapping[str, Any]) -> bool:
    tokens = ("unknown", "unmatched", "待调整")
    return any(
        not str(row.get(field, "")).strip()
        or any(token in str(row.get(field, "")).lower() for token in tokens)
        for field in ("current_page", "operation_type", "next_page")
    )


class TestRunQualityGate:
    """Classify each app/test/trial as valid, suspect, or invalid."""

    schema_version = "test_run_quality_result/0.1"

    def evaluate(self, context: Mapping[str, Any]) -> Dict[str, Any]:
        context = validate_cross_scope_input(context)
        target = context["target"]
        baseline = context["baseline"]
        trial_reasons: Dict[Tuple[Any, ...], List[Dict[str, str]]] = defaultdict(list)

        target_operations = {_operation_key(row): row for row in target["operations"]}
        baseline_operations = {_operation_key(row): row for row in baseline["operations"]}
        all_operation_keys = sorted(set(target_operations) | set(baseline_operations))
        for key in all_operation_keys:
            trial = key[:3]
            if key not in target_operations or key not in baseline_operations:
                self._add(trial_reasons, trial, "invalid", "unpaired_operation", "target/baseline operation cannot be mutually paired")
                continue
            for side, operation in (("target", target_operations[key]), ("baseline", baseline_operations[key])):
                if _failed_semantics(operation):
                    self._add(trial_reasons, trial, "invalid", "semantic_extraction_failed", "%s operation mapping contains an extraction failure marker" % side)

        target_events = self._events_by_operation(target["events"])
        baseline_events = self._events_by_operation(baseline["events"])
        for key in set(target_operations) & set(baseline_operations):
            target_sequence = [item["status"] for item in target_events.get(key, [])]
            baseline_sequence = [item["status"] for item in baseline_events.get(key, [])]
            if target_sequence != baseline_sequence:
                self._add(trial_reasons, key[:3], "suspect", "lifecycle_or_input_sequence_mismatch", "target/baseline event status sequence differs")

        target_frames = self._frames_by_operation(target["frames"])
        baseline_frames = self._frames_by_operation(baseline["frames"])
        for key in set(target_operations) & set(baseline_operations):
            target_coverage = self._gpu_coverage(target_frames.get(key, []))
            baseline_coverage = self._gpu_coverage(baseline_frames.get(key, []))
            if abs(target_coverage - baseline_coverage) > GPU_COVERAGE_DELTA_POINTS:
                self._add(trial_reasons, key[:3], "suspect", "gpu_submission_coverage_imbalance", "target/baseline is_display coverage differs by more than %.0f points" % GPU_COVERAGE_DELTA_POINTS)

        self._detect_repeated_input(target_events, baseline_events, trial_reasons)
        self._detect_global_environment_shift(target_frames, baseline_frames, trial_reasons)

        trials = sorted(set(key[:3] for key in all_operation_keys))
        results = [self._trial_result(key, trial_reasons.get(key, [])) for key in trials]
        counts = {status: sum(item["status"] == status for item in results) for status in ("valid", "suspect", "invalid")}
        overall = "invalid" if counts["invalid"] else "suspect" if counts["suspect"] else "valid"
        return {
            "schema_version": self.schema_version,
            "overall_status": overall,
            "thresholds": {
                "practical_delta_ms": PRACTICAL_DELTA_MS,
                "gpu_coverage_delta_points": GPU_COVERAGE_DELTA_POINTS,
                "input_repeat_mad_multiplier": 3.0,
                "input_repeat_baseline_ratio": 1.5,
                "environment_min_apps": 2,
                "environment_min_operation_ratio": 0.60,
                "environment_min_metrics": 3,
            },
            "summary": {"trial_count": len(results), **counts},
            "trials": results,
        }

    @staticmethod
    def _events_by_operation(rows: Iterable[Mapping[str, Any]]) -> Dict[Tuple[Any, ...], List[Mapping[str, Any]]]:
        result: Dict[Tuple[Any, ...], List[Mapping[str, Any]]] = defaultdict(list)
        for row in rows:
            result[_operation_key(row)].append(row)
        for values in result.values():
            values.sort(key=lambda item: (float(item["timestamp"]), float(item["end_timestamp"]), str(item["thread_name"])))
        return result

    @staticmethod
    def _frames_by_operation(rows: Iterable[Mapping[str, Any]]) -> Dict[Tuple[Any, ...], List[Mapping[str, Any]]]:
        result: Dict[Tuple[Any, ...], List[Mapping[str, Any]]] = defaultdict(list)
        for row in rows:
            result[_operation_key(row)].append(row)
        return result

    @staticmethod
    def _gpu_coverage(rows: Iterable[Mapping[str, Any]]) -> float:
        rows = list(rows)
        if not rows:
            return 0.0
        return 100.0 * sum("is_display" in row and row["is_display"] is not None for row in rows) / len(rows)

    @staticmethod
    def _add(store: Dict[Tuple[Any, ...], List[Dict[str, str]]], key: Tuple[Any, ...], severity: str, code: str, message: str) -> None:
        if not any(item["code"] == code for item in store[key]):
            store[key].append({"severity": severity, "code": code, "message": message})

    @staticmethod
    def _trial_result(key: Tuple[Any, ...], reasons: List[Dict[str, str]]) -> Dict[str, Any]:
        status = "invalid" if any(item["severity"] == "invalid" for item in reasons) else "suspect" if reasons else "valid"
        return {
            "app_name": key[0], "test_scene_name": key[1], "test_scene_trial_id": key[2],
            "status": status, "included_in_formal_statistics": status != "invalid",
            "requires_sensitivity_analysis": status == "suspect", "reasons": reasons,
        }

    def _detect_repeated_input(self, target_events: Mapping[Tuple[Any, ...], List[Mapping[str, Any]]], baseline_events: Mapping[Tuple[Any, ...], List[Mapping[str, Any]]], trial_reasons: Dict[Tuple[Any, ...], List[Dict[str, str]]]) -> None:
        input_counts = {
            key: sum(event["status"] == "input" for event in events)
            for key, events in target_events.items()
        }
        by_semantic_operation: Dict[Tuple[Any, ...], List[float]] = defaultdict(list)
        for key, count in input_counts.items():
            by_semantic_operation[(key[0], key[1], key[3])].append(float(count))
        for key, count in input_counts.items():
            history = by_semantic_operation[(key[0], key[1], key[3])]
            if len(history) < 3:
                continue
            center, spread = _median(history), _mad(history)
            baseline_count = sum(event["status"] == "input" for event in baseline_events.get(key, []))
            repeated = count > center + 3 * spread if spread else count > center
            if repeated and count > baseline_count * 1.5:
                self._add(trial_reasons, key[:3], "suspect", "repeated_input", "input event count exceeds historical robust range and baseline by 1.5x")

    def _detect_global_environment_shift(self, target_frames: Mapping[Tuple[Any, ...], List[Mapping[str, Any]]], baseline_frames: Mapping[Tuple[Any, ...], List[Mapping[str, Any]]], trial_reasons: Dict[Tuple[Any, ...], List[Dict[str, str]]]) -> None:
        paired = []
        for key in set(target_frames) & set(baseline_frames):
            target_rows, baseline_rows = target_frames[key], baseline_frames[key]
            if not target_rows or not baseline_rows:
                continue
            deltas = {
                metric: _median(row[metric] for row in target_rows) - _median(row[metric] for row in baseline_rows)
                for metric in BASE_METRICS
            }
            paired.append((key, deltas))
        if not paired:
            return
        positive_metrics = {
            metric for metric in BASE_METRICS
            if sum(deltas[metric] > PRACTICAL_DELTA_MS for _, deltas in paired) / len(paired) >= 0.60
        }
        impacted_apps = {key[0] for key, deltas in paired if sum(deltas[metric] > PRACTICAL_DELTA_MS for metric in positive_metrics) >= 3}
        if len(impacted_apps) < 2 or len(positive_metrics) < 3:
            return
        for key, deltas in paired:
            if sum(deltas[metric] > PRACTICAL_DELTA_MS for metric in positive_metrics) >= 3:
                self._add(trial_reasons, key[:3], "suspect", "global_environment_shift", "multiple independent base metrics shift across unrelated applications")
