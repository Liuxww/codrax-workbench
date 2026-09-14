from copy import deepcopy

from perfsage.cross_frame_diagnosis import ProgressiveCrossFrameAnalyzer
from perfsage.report_integration import attach_progressive_diagnosis
from perfsage.trace_context import TraceQueryResult


def _frame(side, index, *, cost, trial="trial-1", runnable=1.0):
    return {
        "test_version": "target" if side == "target" else "baseline",
        "test_date": "2026-09-01", "app_name": "DemoApp",
        "test_scene_name": "打开详情", "test_scene_trial_id": trial,
        "operation_ordinal": 1, "atom_scene_operation": "点击详情",
        "atom_scene_operate_id": "%s-op" % side,
        "trace_path_id": "%s-trace" % side, "function_name": "frame_%d" % index,
        "thread_id": 100, "kernel_time": index * 16667, "function_cost": cost,
        "is_display": True, "running_time": 3.0, "runnable_time": runnable,
        "sleep_time": 1.0, "interrupt_sleep_time": 0.0, "io_cost": 0.0,
        "rt_running_time": 2.0, "rt_runnable_time": 0.5, "rt_sleep_time": 0.0,
        "rt_interrupt_sleep_time": 0.0,
    }


def _context():
    target_frames = [_frame("target", 0, cost=24, runnable=8),
                     _frame("target", 1, cost=25, runnable=9),
                     _frame("target", 2, cost=10)]
    baseline_frames = [_frame("baseline", 0, cost=12),
                       _frame("baseline", 1, cost=13),
                       _frame("baseline", 2, cost=10)]
    target_jank = [deepcopy(target_frames[0]), deepcopy(target_frames[1])]
    for row in target_jank:
        row["perfsage_context"] = {"root_causes": [{
            "cause": "RenderWorker线程优先级反转", "perfsage_category": "priority_inversion",
            "source": "rule_confirmed",
        }]}
    return {
        "schema_version": "operation_context/0.1", "analysis": {"pipeline_type": "android_app"},
        "target": {"frames": target_frames, "jank_frames": target_jank},
        "baseline": {"frames": baseline_frames, "jank_frames": []},
    }


def _call_tree(side):
    children = []
    if side == "target":
        children.append({"node_id": "measure", "event_name": "UI_Measure",
                         "start_time_us": 100, "duration_us": 1300, "children": []})
    return {"schema_version": "frame_call_tree/0.1", "threads": [{
        "thread_role": "main", "thread_id": 100, "thread_name": "main",
        "roots": [{"node_id": "root", "event_name": "Choreographer#doFrame",
                   "start_time_us": 0, "duration_us": 2000, "children": children}],
    }]}


def _wakeup_tree(side):
    children = []
    if side == "target":
        children.append({
            "node_id": "worker", "thread_id": 222, "thread_name": "RenderWorker_7",
            "dependency_start_time_us": 100, "dependency_end_time_us": 2100,
            "scheduler_slices": [{"state": "runnable", "start_time_us": 100,
                                  "duration_us": 2000}], "children": [],
        })
    return {"schema_version": "frame_wakeup_tree/0.1",
            "direction": "blocked_thread_to_upstream_dependency", "roots": [{
        "node_id": "main", "thread_id": 100, "thread_name": "main",
        "dependency_start_time_us": 0, "dependency_end_time_us": 2200,
        "scheduler_slices": [{"state": "sleep", "start_time_us": 0, "duration_us": 2200}],
        "children": children,
    }]}


class SyntheticTraceProvider:
    def __init__(self, fail_target_function=""):
        self.fail_target_function = fail_target_function
        self.queries = []

    def capabilities(self):
        return ["frame_call_tree", "frame_wakeup_tree"]

    def query_batch(self, queries):
        self.queries.extend(queries)
        results = []
        for query in queries:
            if query.side == "target" and query.frame_key["function_name"] == self.fail_target_function:
                results.append(TraceQueryResult(query.query_id, "error", error_code="fixture_failure"))
                continue
            payload = _call_tree(query.side) if query.fact_type == "frame_call_tree" else _wakeup_tree(query.side)
            results.append(TraceQueryResult(query.query_id, "available", [payload],
                                            source={"mode": "pre_extracted" if query.side == "target"
                                                    else "on_demand_trace"}))
        return results


def test_full_sidecar_discovers_cross_frame_and_tree_patterns_from_raw_facts():
    provider = SyntheticTraceProvider()
    result = ProgressiveCrossFrameAnalyzer(provider).analyze(_context())
    assert result["summary"]["target_jank_count"] == 2
    assert result["summary"]["aligned_target_jank_count"] == 2
    kinds = {item["kind"] for item in result["issue_cases"]}
    assert {"existing_cause", "frame_duration_shift", "scheduler_shift",
            "frame_call_tree", "frame_wakeup_tree"}.issubset(kinds)
    call_case = next(item for item in result["issue_cases"] if item["kind"] == "frame_call_tree"
                     and "UI_Measure" in item["title"])
    assert call_case["impact"]["affected_jank_frames"] == 2
    assert call_case["impact"]["exact"] is True
    assert call_case["reproduction"]["observed_trials"] == 1
    assert "仅一次执行" in call_case["reproduction"]["label"]
    assert any(query.side == "baseline" for query in provider.queries)


def test_failed_deep_query_blocks_exact_impact_but_not_lightweight_results():
    result = ProgressiveCrossFrameAnalyzer(
        SyntheticTraceProvider(fail_target_function="frame_1")
    ).analyze(_context())
    deep = [item for item in result["issue_cases"] if item["kind"] == "frame_call_tree"
            and "UI_Measure" in item["title"]]
    assert deep
    assert deep[0]["status"] != "confirmed"
    assert deep[0]["impact"]["exact"] is False
    assert deep[0]["impact"]["unknown_jank_frames"] == 1
    assert any(item["kind"] == "frame_duration_shift" for item in result["issue_cases"])


def test_progressive_result_attaches_without_replacing_legacy_report_sections():
    progressive = ProgressiveCrossFrameAnalyzer(SyntheticTraceProvider()).analyze(_context())
    original = {"overview": {"legacy": True}, "frame": {"items": []},
                "solutions": {"overview": []}}
    attached = attach_progressive_diagnosis(original, progressive)
    assert attached["overview"] == original["overview"]
    assert attached["solutions"] == original["solutions"]
    assert attached["progressive_diagnosis"]["issue_cases"]


def test_structural_scan_finds_lifecycle_and_main_thread_identity_changes():
    context = _context()
    common = {"app_name": "DemoApp", "test_scene_name": "打开详情",
              "test_scene_trial_id": "trial-1", "operation_ordinal": 1}
    context["target"]["events"] = [
        {**common, "status": "resume", "timestamp": 0},
        {**common, "status": "pause", "timestamp": 1},
        {**common, "status": "resume", "timestamp": 2},
    ]
    context["baseline"]["events"] = [{**common, "status": "resume", "timestamp": 0}]
    context["target"]["frames"][1]["thread_id"] = 101
    result = ProgressiveCrossFrameAnalyzer(SyntheticTraceProvider()).analyze(context)
    kinds = {item["kind"] for item in result["issue_cases"]}
    assert "lifecycle_shape_change" in kinds
    assert "main_thread_identity_change" in kinds
    assert result["summary"]["explained_jank_count"] == 2
    assert result["summary"]["unresolved_jank_count"] == 0


def test_lifecycle_events_are_numbered_within_each_operation():
    frames = [_frame("target", 0, cost=10), _frame("target", 1, cost=10),
              _frame("target", 2, cost=10)]
    frames[0]["kernel_time"], frames[1]["kernel_time"], frames[2]["kernel_time"] = 150, 250, 350
    base = {name: frames[0][name] for name in (
        "app_name", "test_scene_name", "test_scene_trial_id", "operation_ordinal"
    )}
    events = [{**base, "status": "resume", "timestamp": 100},
              {**base, "status": "pause", "timestamp": 200},
              {**base, "status": "resume", "timestamp": 300}]
    annotated = ProgressiveCrossFrameAnalyzer._annotate_lifecycle(frames, events)
    assert [row.get("_lifecycle_anchor") for row in annotated] == [
        ("resume", 1), ("pause", 1), ("resume", 2)
    ]
