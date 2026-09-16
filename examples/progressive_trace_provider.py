"""Synthetic raw-tree provider used only by the public progressive demo."""
from __future__ import annotations

from typing import Any, Dict, Mapping

from perfsage.trace_context import TraceQueryResult


def _frame_key(row: Mapping[str, Any]) -> str:
    return "%s::%s" % (row.get("trace_path_id", ""), row.get("function_name", ""))


class DemoProgressiveTraceProvider:
    """Derive raw Trace facts from fixture inputs, never prebuild IssueCases."""

    def __init__(self, operation_context: Mapping[str, Any]) -> None:
        self.rows: Dict[Any, Mapping[str, Any]] = {}
        for side in ("target", "baseline"):
            source = operation_context.get(side) or {}
            frames = source.get("frames", [])
            jank_frames = source.get("jank_frames", [])
            if hasattr(frames, "to_dict"):
                frames = frames.to_dict("records")
            if hasattr(jank_frames, "to_dict"):
                jank_frames = jank_frames.to_dict("records")
            for row in frames:
                self.rows[(side, _frame_key(row))] = row
            for row in jank_frames:
                self.rows[(side, _frame_key(row))] = row

    def capabilities(self):
        return ["frame_call_tree", "frame_wakeup_tree"]

    def query_batch(self, queries):
        output = []
        for query in queries:
            key = "%s::%s" % (query.frame_key.get("trace_path_id", ""),
                              query.frame_key.get("function_name", ""))
            row = self.rows.get((query.side, key))
            if row is None:
                output.append(TraceQueryResult(query.query_id, "error", error_code="fixture_frame_missing"))
                continue
            payload = (self._call_tree(query, row) if query.fact_type == "frame_call_tree"
                       else self._wakeup_tree(query, row))
            output.append(TraceQueryResult(
                query.query_id, "available", [payload],
                source={"mode": "pre_extracted" if query.side == "target" else "on_demand_trace"},
                coverage={"complete": True},
            ))
        return output

    @staticmethod
    def _category(row: Mapping[str, Any]) -> str:
        context = row.get("perfsage_context") or {}
        causes = context.get("root_causes", []) if isinstance(context, Mapping) else []
        return str(causes[0].get("perfsage_category") or "") if causes else ""

    def _call_tree(self, query, row):
        start = float(query.parameters.get("start_time_us") or 0)
        total = max(100.0, float(row.get("function_cost") or 1) * 1000)
        category = self._category(row)
        event_by_category = {
            "high_load": "UI_Measure", "shader_compilation": "ShaderPipeline::compile",
            "jit_compilation": "JitCodeCache::compile", "io_blocking": "ConfigStore::read",
            "gpu_long_task": "RenderThread::drawFrame", "binder_blocking": "BinderProxy::transact",
        }
        event = event_by_category.get(category, "DemoFrameCoordinator::prepareFrame")
        child_duration = total * (0.58 if query.side == "target" else 0.18)
        return {"schema_version": "frame_call_tree/0.1", "threads": [{
            "thread_role": "main", "thread_id": row.get("thread_id", 101), "thread_name": "main",
            "roots": [{"node_id": "%s-root" % query.query_id, "event_name": "Choreographer#doFrame",
                       "start_time_us": start, "duration_us": total, "children": [{
                           "node_id": "%s-child" % query.query_id, "event_name": event,
                           "start_time_us": start + 100, "duration_us": child_duration, "children": [],
                       }]}],
        }]}

    def _wakeup_tree(self, query, row):
        start = float(query.parameters.get("start_time_us") or 0)
        category = self._category(row)
        thread_by_category = {
            "priority_inversion": "RenderWorker_7", "binder_blocking": "binder_3",
            "sleep_blocking": "AssetLoader_2", "lock_contention": "CacheWorker_4",
            "io_blocking": "StorageWorker_1",
        }
        dependency = thread_by_category.get(category, "FrameWorker_1")
        duration = 2200.0 if query.side == "target" else 300.0
        state = "runnable" if category == "priority_inversion" else "io" if category == "io_blocking" else "running"
        return {"schema_version": "frame_wakeup_tree/0.1",
                "direction": "blocked_thread_to_upstream_dependency", "roots": [{
            "node_id": "%s-main" % query.query_id, "thread_id": row.get("thread_id", 101),
            "thread_name": "main", "dependency_start_time_us": start,
            "dependency_end_time_us": start + duration + 100,
            "scheduler_slices": [{"state": "sleep", "start_time_us": start,
                                  "duration_us": duration + 100}],
            "children": [{
                "node_id": "%s-worker" % query.query_id, "thread_id": 200,
                "thread_name": dependency, "dependency_start_time_us": start + 100,
                "dependency_end_time_us": start + 100 + duration,
                "scheduler_slices": [{"state": state, "start_time_us": start + 100,
                                      "duration_us": duration}], "children": [],
            }],
        }]}
