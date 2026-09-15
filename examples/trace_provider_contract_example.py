"""Shape-only example for the production TraceContextProvider adapter.

The values are deliberately synthetic and must never be imported by a
production adapter. Production implementations call the existing frame
locator and OSS extraction functions for every query.
"""
from perfsage.trace_context import TraceQuery, TraceQueryResult


QUERY_EXAMPLE = TraceQuery(
    query_id="opaque-query-id",
    frame_key={"trace_path_id": "trace-id", "function_name": "frame-id"},
    fact_type="frame_call_tree",
    operation="traverse",
    side="target",
    parameters={
        "start_time_us": 1000000,
        "end_time_us": 1018000,
        "thread_roles": ["main", "render_thread"],
        "min_duration_us": 100,
    },
)


CALL_TREE_FACT_EXAMPLE = {
    "schema_version": "frame_call_tree/0.1",
    "threads": [
        {
            "thread_role": "main",
            "thread_id": 1234,
            "thread_name": "main",
            "roots": [
                {
                    "node_id": "call-1",
                    "event_name": "Choreographer#doFrame",
                    "start_time_us": 1000000,
                    "duration_us": 18000,
                    "children": [
                        {
                            "node_id": "call-2",
                            "event_name": "UI_Measure",
                            "start_time_us": 1000200,
                            "duration_us": 6300,
                            "children": [],
                        }
                    ],
                }
            ],
        }
    ],
}


WAKEUP_TREE_FACT_EXAMPLE = {
    "schema_version": "frame_wakeup_tree/0.1",
    "direction": "blocked_thread_to_upstream_dependency",
    "roots": [
        {
            "node_id": "wait-1",
            "thread_id": 1234,
            "thread_name": "main",
            "dependency_start_time_us": 1001000,
            "dependency_end_time_us": 1005700,
            "scheduler_slices": [
                {"state": "sleep", "start_time_us": 1001000, "duration_us": 4700}
            ],
            "children": [
                {
                    "node_id": "wait-2",
                    "thread_id": 2234,
                    "thread_name": "RenderWorker_7",
                    "dependency_start_time_us": 1001200,
                    "dependency_end_time_us": 1005500,
                    "scheduler_slices": [
                        {"state": "runnable", "start_time_us": 1001200, "duration_us": 3100},
                        {"state": "running", "start_time_us": 1004300, "duration_us": 1200},
                    ],
                    "children": [],
                }
            ],
        }
    ],
}


RESULT_EXAMPLE = TraceQueryResult(
    query_id=QUERY_EXAMPLE.query_id,
    status="available",
    facts=[CALL_TREE_FACT_EXAMPLE],
    coverage={
        "complete": True,
        "start_time_us": 1000000,
        "end_time_us": 1018000,
    },
    source={
        "mode": "pre_extracted",
        "extractor": "real_oss_extractor_name",
        "extractor_version": "real-version",
    },
)
