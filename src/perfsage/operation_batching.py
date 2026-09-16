"""Bounded-memory operation analysis driven by a test-case batch provider."""
from __future__ import annotations

from collections import defaultdict
import json
import logging
from typing import Any, Dict, Iterable, List, Mapping, Sequence, Tuple

from .difference_lens import DifferenceLensAnalyzer
from .diagnostics import LOGGER_NAME
from .operation_pattern_mining import (
    OPERATION_REQUIRED, OperationContractError, OperationPatternMiner,
)
from .quality_gate import BASE_METRICS, PRACTICAL_DELTA_MS, TestRunQualityGate
from .system_insight_mining import CrossScopeInsightMiner


LOGGER = logging.getLogger(LOGGER_NAME)
TABLES = ("frames", "jank_frames", "events", "trace_metadata")


class OperationBatchProviderError(ValueError):
    """The provider interface or a returned batch is incomplete."""


def _records(value: Any, label: str) -> List[Dict[str, Any]]:
    if hasattr(value, "to_dict"):
        value = value.to_dict("records")
    if not isinstance(value, list) or any(not isinstance(row, Mapping) for row in value):
        raise OperationBatchProviderError("%s must be a DataFrame or list[dict]" % label)
    return [dict(row) for row in value]


def _operation_key(row: Mapping[str, Any]) -> Tuple[Any, ...]:
    return (row["app_name"], row["test_scene_name"], row["test_scene_trial_id"], row["operation_ordinal"])


def _case_key(row: Mapping[str, Any]) -> Tuple[str, str]:
    return (str(row["app_name"]), str(row["test_scene_name"]))


def _validate_catalog(rows: Sequence[Mapping[str, Any]], side: str) -> None:
    if not rows:
        raise OperationBatchProviderError("operation catalog %s is empty" % side)
    missing_by_row = {
        index: [name for name in OPERATION_REQUIRED if name not in row or row[name] is None]
        for index, row in enumerate(rows)
    }
    missing_by_row = {index: names for index, names in missing_by_row.items() if names}
    if missing_by_row:
        missing = sorted({name for names in missing_by_row.values() for name in names})
        raise OperationBatchProviderError(
            "operation catalog %s missing fields %s in %d rows"
            % (side, ", ".join(missing), len(missing_by_row))
        )
    keys = [_operation_key(row) for row in rows]
    if len(keys) != len(set(keys)):
        raise OperationBatchProviderError("operation catalog %s contains duplicate pairing keys" % side)


def _merge_quality(results: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    trials = [dict(item) for result in results for item in result.get("trials", [])]
    seen = set()
    for item in trials:
        key = (item["app_name"], item["test_scene_name"], item["test_scene_trial_id"])
        if key in seen:
            raise OperationBatchProviderError("provider returned the same test trial in multiple batches")
        seen.add(key)
    counts = {status: sum(item.get("status") == status for item in trials)
              for status in ("valid", "suspect", "invalid")}
    overall = "invalid" if counts["invalid"] else "suspect" if counts["suspect"] else "valid"
    return {"schema_version": "test_run_quality_result/0.1", "overall_status": overall,
            "thresholds": dict(results[0].get("thresholds", {})) if results else {},
            "summary": {"trial_count": len(trials), **counts}, "trials": trials}


def _apply_global_environment_shift(quality: Dict[str, Any], pairs: Sequence[Mapping[str, Any]]) -> None:
    """Preserve the original cross-application quality gate after batching."""
    paired = []
    for pair in pairs:
        target, baseline = pair.get("target") or {}, pair.get("baseline") or {}
        if not target or not baseline:
            continue
        target_medians = target.get("state_medians_ms") or {}
        baseline_medians = baseline.get("state_medians_ms") or {}
        deltas = {"function_cost": float((target.get("function_cost") or {}).get("median") or 0)
                  - float((baseline.get("function_cost") or {}).get("median") or 0)}
        for metric in BASE_METRICS:
            if metric != "function_cost":
                deltas[metric] = float(target_medians.get(metric, 0)) - float(baseline_medians.get(metric, 0))
        paired.append((target, deltas))
    if not paired:
        return
    positive_metrics = {
        metric for metric in BASE_METRICS
        if sum(delta[metric] > PRACTICAL_DELTA_MS for _, delta in paired) / len(paired) >= 0.60
    }
    impacted_apps = {
        target.get("app_name") for target, delta in paired
        if sum(delta[metric] > PRACTICAL_DELTA_MS for metric in positive_metrics) >= 3
    }
    if len(impacted_apps) < 2 or len(positive_metrics) < 3:
        return
    affected_trials = {
        (target.get("app_name"), target.get("test_scene_name"), target.get("trial_id"))
        for target, delta in paired
        if sum(delta[metric] > PRACTICAL_DELTA_MS for metric in positive_metrics) >= 3
    }
    for trial in quality.get("trials", []):
        key = (trial.get("app_name"), trial.get("test_scene_name"), trial.get("test_scene_trial_id"))
        if key not in affected_trials:
            continue
        reasons = trial.setdefault("reasons", [])
        if not any(reason.get("code") == "global_environment_shift" for reason in reasons):
            reasons.append({"severity": "suspect", "code": "global_environment_shift",
                            "message": "multiple independent base metrics shift across unrelated applications"})
        if trial.get("status") != "invalid":
            trial["status"] = "suspect"
            trial["included_in_formal_statistics"] = True
            trial["requires_sensitivity_analysis"] = True
    counts = {status: sum(item.get("status") == status for item in quality.get("trials", []))
              for status in ("valid", "suspect", "invalid")}
    quality["summary"] = {"trial_count": len(quality.get("trials", [])), **counts}
    quality["overall_status"] = "invalid" if counts["invalid"] else "suspect" if counts["suspect"] else "valid"


def _merge_operation_results(results: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    pairs = [item for result in results for item in result.get("operation_pair_summaries", [])]
    insights = [item for result in results for item in result.get("canonical_insights", [])]
    solutions = [item for result in results for item in result.get("canonical_solutions", [])]
    insights.sort(key=lambda item: (-item.get("affected_jank_frames", 0),
                                    -item.get("affected_trial_count", 0), item.get("canonical_insight_id", "")))
    solutions.sort(key=lambda item: (-item.get("affected_jank_frames", 0), item.get("canonical_solution_id", "")))
    return {
        "schema_version": "operation_mining_result/0.1",
        "manifest": {"frame_budget_ms": 16.6667, "model_calls": 0,
                     "batched": True, "batch_count": len(results)},
        "contract_diagnostics": [{"stage": "batch_operation_pipeline", "status": "completed",
                                  "batch_count": len(results), "pair_count": len(pairs)}],
        "operation_pair_summaries": pairs,
        "canonical_insights": insights,
        "canonical_solutions": solutions,
        "visual_evidence": OperationPatternMiner._visual_evidence(pairs, insights),
        "solution_portfolios": [],
        "oss_query_diagnostics": {"status": "not_requested", "planned_query_count": 0},
        "code_retrieval_diagnostics": {"status": "not_requested", "retrieval_count": 0},
    }


def _merge_insights(results: Sequence[Mapping[str, Any]], quality: Mapping[str, Any]) -> Dict[str, Any]:
    insights = [dict(item) for result in results for item in result.get("insights", [])]
    severity = {"valid": 0, "suspect": 1, "invalid": 2}
    for insight in insights:
        keys = insight.get("drilldown_keys") or {}
        statuses = [trial.get("status", "valid") for trial in quality.get("trials", [])
                    if trial.get("app_name") == keys.get("app_name")
                    and trial.get("test_scene_name") == keys.get("test_scene_name")
                    and (keys.get("test_scene_trial_id") is None
                         or trial.get("test_scene_trial_id") == keys.get("test_scene_trial_id"))]
        if statuses:
            insight["data_quality"] = max(statuses, key=lambda value: severity.get(value, 0))
    return {
        "schema_version": "cross_scope_insight_result/0.1", "quality_gate": dict(quality),
        "thresholds": dict(results[0].get("thresholds", {})) if results else {},
        "insights": insights,
        "diagnostics": {
            "eligible_operation_pair_count": sum(
                int((result.get("diagnostics") or {}).get("eligible_operation_pair_count", 0))
                for result in results
            ),
            "insight_count": len(insights), "model_calls": 0, "batched": True,
        },
    }


def analyze_operation_batches(provider: Any, progressive_analyzer: Any = None, *, on_checkpoint=None) -> Dict[str, Any]:
    """Pull and analyze one complete app/test-case at a time.

    The provider owns database access only.  PerfSage derives partitions from
    the full operation catalog and owns validation, ordering and all analysis.
    """
    load_catalog = getattr(provider, "load_operation_catalog", None)
    load_batch = getattr(provider, "load_test_case_batch", None)
    if not callable(load_catalog) or not callable(load_batch):
        raise OperationBatchProviderError(
            "provider must implement load_operation_catalog() and load_test_case_batch(...)"
        )
    catalog = load_catalog()
    if not isinstance(catalog, Mapping):
        raise OperationBatchProviderError("load_operation_catalog() must return a mapping")
    target_operations = _records(catalog.get("target"), "catalog.target")
    baseline_operations = _records(catalog.get("baseline"), "catalog.baseline")
    _validate_catalog(target_operations, "target")
    _validate_catalog(baseline_operations, "baseline")
    target_keys = {_operation_key(row) for row in target_operations}
    baseline_keys = {_operation_key(row) for row in baseline_operations}
    if target_keys != baseline_keys:
        raise OperationBatchProviderError("target/baseline operation catalogs do not pair exactly")
    baseline_by_key = {_operation_key(row): row for row in baseline_operations}
    semantic_mismatch_count = sum(
        row["atom_scene_operation"]
        != baseline_by_key[_operation_key(row)]["atom_scene_operation"]
        for row in target_operations
    )
    if semantic_mismatch_count:
        raise OperationBatchProviderError(
            "target/baseline operation catalogs contain %d semantic-name mismatches"
            % semantic_mismatch_count
        )

    target_by_case: Dict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)
    baseline_by_case: Dict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)
    for row in target_operations:
        target_by_case[_case_key(row)].append(row)
    for row in baseline_operations:
        baseline_by_case[_case_key(row)].append(row)
    if set(target_by_case) != set(baseline_by_case):
        raise OperationBatchProviderError("target/baseline test-case catalogs differ")

    operation_results, quality_results, insight_results, progressive_results = [], [], [], []
    exact_lenses = {"test_case": [], "operation": []}
    aggregate_states = {"version": [], "application": []}
    analyzer = DifferenceLensAnalyzer()
    case_keys = sorted(target_by_case)
    source_counts = {
        "target": {"operations": len(target_operations), "frames": 0, "jank_frames": 0,
                   "events": 0, "trace_metadata": 0},
        "baseline": {"operations": len(baseline_operations), "frames": 0, "jank_frames": 0,
                     "events": 0, "trace_metadata": 0},
    }
    LOGGER.info(json.dumps({"stage": "operation_batch_processing", "status": "started",
                            "test_case_count": len(case_keys)}, ensure_ascii=False, sort_keys=True))
    max_batch_counts = {
        "target_frames": 0, "baseline_frames": 0,
        "target_jank_frames": 0, "baseline_jank_frames": 0,
    }
    def checkpoint(stage, index):
        return _batch_snapshot(operation_results, quality_results, insight_results, progressive_results,
            exact_lenses, aggregate_states, analyzer, source_counts, max_batch_counts,
            index, len(case_keys), stage)
    for batch_index, (app_name, test_scene_name) in enumerate(case_keys, 1):
        target_ops = target_by_case[(app_name, test_scene_name)]
        baseline_ops = baseline_by_case[(app_name, test_scene_name)]
        target_trials = sorted({row["test_scene_trial_id"] for row in target_ops}, key=str)
        baseline_trials = sorted({row["test_scene_trial_id"] for row in baseline_ops}, key=str)
        raw = load_batch(
            app_name=app_name, test_scene_name=test_scene_name,
            target_trial_ids=target_trials, baseline_trial_ids=baseline_trials,
        )
        if not isinstance(raw, Mapping):
            raise OperationBatchProviderError("load_test_case_batch() must return a mapping")
        context = {"schema_version": "operation_context/0.1",
                   "analysis": {"pipeline_type": "android_app"}}
        for side, operations in (("target", target_ops), ("baseline", baseline_ops)):
            source = raw.get(side)
            if not isinstance(source, Mapping):
                raise OperationBatchProviderError(
                    "batch %d missing %s mapping" % (batch_index, side)
                )
            context[side] = {"operations": operations}
            for table in TABLES:
                context[side][table] = source.get(table, [])
                source_counts[side][table] += len(context[side][table])
        max_batch_counts["target_frames"] = max(
            max_batch_counts["target_frames"], len(context["target"]["frames"])
        )
        max_batch_counts["baseline_frames"] = max(
            max_batch_counts["baseline_frames"], len(context["baseline"]["frames"])
        )
        max_batch_counts["target_jank_frames"] = max(
            max_batch_counts["target_jank_frames"], len(context["target"]["jank_frames"])
        )
        max_batch_counts["baseline_jank_frames"] = max(
            max_batch_counts["baseline_jank_frames"], len(context["baseline"]["jank_frames"])
        )
        operation_result = OperationPatternMiner().analyze(context)
        quality = TestRunQualityGate().evaluate(context)
        insight = CrossScopeInsightMiner().analyze(context, quality)
        operation_results.append(operation_result)
        quality_results.append(quality)
        insight_results.append(insight)
        for scope in exact_lenses:
            exact_lenses[scope].extend(analyzer.analyze(context, scope=scope, quality_result=quality)["results"])
        for scope in aggregate_states:
            aggregate_states[scope].extend(analyzer.aggregate_states(context, scope, quality))
        if on_checkpoint:
            on_checkpoint(checkpoint("case_statistics", batch_index))
        if progressive_analyzer is not None:
            progressive_results.append(progressive_analyzer.analyze(context))
            if on_checkpoint:
                on_checkpoint(checkpoint("case_investigation", batch_index))
        LOGGER.info(json.dumps({"stage": "operation_batch_processing", "status": "running",
                                "batch_index": batch_index, "test_case_count": len(case_keys),
                                "target_frame_count": len(context["target"]["frames"]),
                                "baseline_frame_count": len(context["baseline"]["frames"])},
                               ensure_ascii=False, sort_keys=True))

    result = checkpoint("operation_complete", len(case_keys))
    LOGGER.info(json.dumps({"stage": "operation_batch_processing", "status": "completed",
                            "batch_count": len(case_keys)}, ensure_ascii=False, sort_keys=True))
    return result


def _batch_snapshot(operation_results, quality_results, insight_results, progressive_results,
                    exact_lenses, aggregate_states, analyzer, source_counts, max_batch_counts,
                    completed_count, total_count, stage):
    operation_mining_result = _merge_operation_results(operation_results)
    quality = _merge_quality(quality_results)
    _apply_global_environment_shift(quality, operation_mining_result["operation_pair_summaries"])
    lenses = {
        "version": analyzer.finalize_states(aggregate_states["version"], "version"),
        "application": analyzer.finalize_states(aggregate_states["application"], "application"),
        "test_case": {"schema_version": analyzer.schema_version, "scope": "test_case",
                      "quality_gate": quality, "results": exact_lenses["test_case"],
                      "diagnostics": {"result_count": len(exact_lenses["test_case"]), "model_calls": 0, "batched": True}},
        "operation": {"schema_version": analyzer.schema_version, "scope": "operation",
                      "quality_gate": quality, "results": exact_lenses["operation"],
                      "diagnostics": {"result_count": len(exact_lenses["operation"]), "model_calls": 0, "batched": True}},
    }
    result = {"operation_mining_result": operation_mining_result,
              "quality_result": quality,
              "insight_result": _merge_insights(insight_results, quality),
              "lenses_by_scope": lenses,
              "batch_count": completed_count, "source_counts": source_counts,
              "max_batch_counts": max_batch_counts,
              "checkpoint": {"stage": stage, "completed_test_cases": completed_count, "total_test_cases": total_count}}
    if progressive_results:
        if progressive_results[0].get("schema_version") == "active_diagnosis_batch/0.1":
            from .active_diagnosis import merge_active_results
            result["progressive_result"] = merge_active_results(progressive_results)
        else:
            from .cross_frame_diagnosis import merge_progressive_results
            result["progressive_result"] = merge_progressive_results(progressive_results)
    return result


class InMemoryOperationProvider:
    """Route an already supplied context through the same case-by-case pipeline."""
    def __init__(self, context):
        self.context = context

    def load_operation_catalog(self):
        return {side: self.context.get(side, {}).get("operations", []) for side in ("target", "baseline")}

    def load_test_case_batch(self, *, app_name, test_scene_name, target_trial_ids, baseline_trial_ids):
        result = {}
        for side, trial_ids in (("target", target_trial_ids), ("baseline", baseline_trial_ids)):
            source = self.context.get(side, {})
            selected = {}
            for name in ("frames", "jank_frames", "events"):
                selected[name] = [r for r in _records(source.get(name, []), side + "." + name)
                    if r.get("app_name") == app_name and r.get("test_scene_name") == test_scene_name
                    and r.get("test_scene_trial_id") in trial_ids]
            trace_ids = {r.get("trace_path_id") for r in selected["frames"]}
            selected["trace_metadata"] = [r for r in _records(source.get("trace_metadata", []), "trace_metadata")
                if r.get("trace_path_id") in trace_ids]
            result[side] = selected
        return result
