from __future__ import annotations

from typing import Dict, List, Sequence

from .frame_data import CauseAggregate
from .trace_context import TraceQuery


_CATEGORY_REQUIREMENTS = {
    "io_blocking": [("io_top_file", "io", "aggregate", {"by": "path", "metrics": ["count"]})],
    "lock_contention": [("blocking_threads", "lock", "project", {"fields": ["thread_name", "cost", "running_time", "runnable_time", "sleep_time", "d_time", "io_time", "waiting_lock", "caller"]})],
    "sleep_blocking": [("blocking_threads", "thread_state", "project", {"fields": ["thread_name", "cost", "running_time", "runnable_time", "sleep_time", "d_time", "io_time", "waiting_lock", "caller"]})],
    "synchronous_binder": [("binder_calls", "binder", "project", {"fields": ["caller", "server", "transaction", "wait_ms"]})],
    "priority_inversion": [("top_blocking_thread", "thread_state", "project", {"fields": ["thread_name", "running_time", "runnable_time", "sleep_time", "io_time", "priority"]})],
    "cpu_scheduling_delay": [("top_cpu_competitors", "thread_state", "aggregate", {"by": "thread_name", "metrics": ["cpu_load"]})],
    "phase_high_load": [("phase_names", "render_stage", "project", {"fields": ["phase_name"]})],
}


class TraceQueryPlanner:
    """Plan one safe, deterministic, non-root-cause-discovering query round."""

    def plan(self, candidates: Sequence[CauseAggregate]) -> List[TraceQuery]:
        output: List[TraceQuery] = []
        for candidate in candidates:
            requirements = _CATEGORY_REQUIREMENTS.get(candidate.category, [])
            for context_key, fact_type, operation, parameters in requirements:
                if candidate.context_summary.get(context_key):
                    continue
                trace_id, _, function_name = candidate.frame_key.partition("::")
                query_id = "%s:%s:%s" % (candidate.frame_key, candidate.root_cause_id, fact_type)
                output.append(TraceQuery(
                    query_id=query_id,
                    frame_key={"trace_path_id": trace_id, "function_name": function_name},
                    fact_type=fact_type,
                    operation=operation,
                    parameters=parameters,
                ))
        return output
