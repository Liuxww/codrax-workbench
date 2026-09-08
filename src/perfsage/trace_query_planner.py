from __future__ import annotations

from typing import Dict, List, Mapping, Sequence, Set

from .expert_playbooks import evaluate_expert_playbook
from .frame_data import CauseAggregate
from .trace_context import TraceQuery


_CATEGORY_REQUIREMENTS = {
    "io_blocking": [("io_semantics", "io_file", "aggregate", {
        "by": ["path", "operation"], "metrics": ["count", "duration_ms"],
        "purpose": "distinguish_read_write_and_dominant_file"})],
    "lock_contention": [("blocking_threads", "blocking_threads", "project", {"fields": ["thread_name", "cost", "running_time", "runnable_time", "sleep_time", "d_time", "io_time", "waiting_lock", "caller"]})],
    "sleep_blocking": [("blocking_threads", "blocking_threads", "project", {"fields": ["thread_name", "cost", "running_time", "runnable_time", "sleep_time", "d_time", "io_time", "waiting_lock", "caller"]})],
    "synchronous_binder": [("binder_calls", "binder_calls", "project", {"fields": ["caller", "server", "transaction", "wait_ms"]})],
    "priority_inversion": [("top_blocking_thread", "thread_scheduling", "project", {"fields": ["thread_name", "running_time", "runnable_time", "sleep_time", "io_time", "priority"]})],
    "cpu_scheduling_delay": [("top_cpu_competitors", "thread_scheduling", "aggregate", {"by": "thread_name", "metrics": ["cpu_load"], "limit": 5})],
    "phase_high_load": [("phase_names", "render_stage", "project", {"fields": ["phase_name"]})],
}

_CAPABILITY_ALIASES = {
    "io_file": {"io_file", "io"},
    "blocking_threads": {"blocking_threads", "lock", "thread_state"},
    "binder_calls": {"binder_calls", "binder"},
    "thread_scheduling": {"thread_scheduling", "thread_state"},
    "render_stage": {"render_stage"},
    "function_aggregate": {"function_aggregate", "function", "frame_func_info"},
}

_MEASURE_DETAIL_TOKENS = (
    "requestlayout", "onmeasure", "measurechild", "measurechildren", "textview",
    "constraintlayout", "linearlayout", "relativelayout", "recyclerview",
    "double taxation", "repeat measure", "重复测量", "多轮测量",
)


class TraceQueryPlanner:
    """Plan one bounded round only when another fact can change the action."""

    def __init__(self, *, max_fact_families_per_frame: int = 2):
        if max_fact_families_per_frame < 1:
            raise ValueError("max_fact_families_per_frame must be positive")
        self.max_fact_families_per_frame = max_fact_families_per_frame

    def plan(
        self, candidates: Sequence[CauseAggregate], *, capabilities: Sequence[str] = (),
        baseline_by_frame: Mapping[str, Mapping] | None = None,
    ) -> List[TraceQuery]:
        output: List[TraceQuery] = []
        capability_set = set(capabilities)
        baseline_by_frame = baseline_by_frame or {}
        per_frame: Dict[str, int] = {}
        for candidate in candidates:
            requirements = list(_CATEGORY_REQUIREMENTS.get(candidate.category, []))
            if self._needs_measure_detail(candidate):
                requirements.insert(0, (
                    "measure_responsibility_detail", "function_aggregate", "aggregate",
                    {"by": "function_name", "metrics": ["total_time", "running_time", "count"],
                     "within_phase": "measure", "purpose": "separate_repeat_measure_from_business_computation", "limit": 200},
                ))
            for context_key, fact_type, operation, parameters in requirements:
                if per_frame.get(candidate.frame_key, 0) >= self.max_fact_families_per_frame:
                    break
                if context_key == "io_semantics" and self._has_io_semantics(candidate.context_summary):
                    continue
                if context_key not in {"measure_responsibility_detail", "io_semantics"} and candidate.context_summary.get(context_key):
                    continue
                if capability_set and not self._supports(fact_type, capability_set):
                    continue
                trace_id, _, function_name = candidate.frame_key.partition("::")
                query_id = "%s:%s:%s" % (candidate.frame_key, candidate.root_cause_id, fact_type)
                query = TraceQuery(
                    query_id=query_id,
                    frame_key={"trace_path_id": trace_id, "function_name": function_name},
                    fact_type=fact_type,
                    operation=operation,
                    parameters=parameters,
                )
                output.append(query)
                baseline = baseline_by_frame.get(candidate.frame_key) or {}
                baseline_key = baseline.get("frame_key") or {}
                baseline_context = baseline.get("context") or {}
                if baseline_key.get("trace_path_id") and baseline_key.get("function_name") and not self._baseline_has_fact(fact_type, baseline_context):
                    output.append(TraceQuery(
                        query_id=query_id + ":baseline",
                        frame_key={
                            "trace_path_id": str(baseline_key["trace_path_id"]),
                            "function_name": str(baseline_key["function_name"]),
                        },
                        fact_type=fact_type,
                        operation=operation,
                        parameters=parameters,
                        side="baseline",
                    ))
                per_frame[candidate.frame_key] = per_frame.get(candidate.frame_key, 0) + 1
        return output

    @staticmethod
    def _supports(fact_type: str, capabilities: Set[str]) -> bool:
        return bool(_CAPABILITY_ALIASES.get(fact_type, {fact_type}) & capabilities)

    @staticmethod
    def _needs_measure_detail(candidate: CauseAggregate) -> bool:
        if candidate.category != "phase_high_load":
            return False
        decision = evaluate_expert_playbook(
            candidate.category, candidate.context_summary, candidate.sample_evidence,
            cause_name=candidate.cause_name, sources=candidate.sources,
        )
        intervention = decision.get("mechanism_intervention") or {}
        if intervention.get("intervention_id") != "phase-measure-object-unknown":
            return False
        values = candidate.context_summary.get("frame_func_info") or []
        text = " ".join(str(value).lower().replace("_", "") for value in values)
        return not any(token.replace("_", "") in text for token in _MEASURE_DETAIL_TOKENS)

    @staticmethod
    def _has_io_semantics(context: Dict) -> bool:
        values = context.get("io_files") or []
        return bool(values) and all(
            isinstance(value, dict) and str(value.get("operation") or "").lower() in {"read", "write"}
            for value in values
        )

    @staticmethod
    def _baseline_has_fact(fact_type: str, context: Mapping) -> bool:
        field = {
            "function_aggregate": "frame_func_info", "io_file": "io_file",
            "blocking_threads": "blocking_threads", "binder_calls": "binder_calls",
            "thread_scheduling": "high_load_threads", "render_stage": "phase_name",
        }.get(fact_type, fact_type)
        return bool(context.get(field))
