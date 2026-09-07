import unittest

from perfsage.cross_scope_contract import (
    CrossScopeContractError,
    validate_cross_scope_input,
    validate_difference_lens_result,
    validate_insight_card,
    validate_oss_fact_request,
)


def _identity(trial="trial-1", ordinal=1):
    return {
        "test_version": "target", "test_date": "2026-09-06", "app_name": "com.example.app",
        "test_scene_name": "启动首页", "test_scene_trial_id": trial, "operation_ordinal": ordinal,
        "atom_scene_operation": "点击入口", "atom_scene_operate_id": "target-op-%s" % trial,
    }


def _operation(trial="trial-1", ordinal=1):
    value = _identity(trial, ordinal)
    value.update({
        "thread_id": 123, "atom_scene_operate_begin_time": 1000,
        "atom_scene_duration": 1.0, "current_page": "首页", "operation_type": "click", "next_page": "详情页",
    })
    return value


def _frame(trial="trial-1", name="doFrame"):
    value = _identity(trial)
    value.update({
        "trace_path_id": "trace-%s" % trial, "function_name": name, "thread_id": 123,
        "kernel_time": 1000, "function_cost": 18.0,
        "running_time": 4.0, "runnable_time": 1.0, "sleep_time": 2.0,
        "interrupt_sleep_time": 0.0, "io_cost": 0.0,
        "rt_running_time": 2.0, "rt_runnable_time": 0.0, "rt_sleep_time": 0.0,
        "rt_interrupt_sleep_time": 0.0, "is_display": True,
    })
    return value


def _side(version):
    operation = _operation()
    operation["test_version"] = version
    frame = _frame()
    frame["test_version"] = version
    event = _identity()
    event.update({"test_version": version, "timestamp": 1000, "end_timestamp": 1001, "thread_name": "main", "status": "resume"})
    jank = _identity()
    jank.update({"test_version": version, "trace_path_id": frame["trace_path_id"], "function_name": frame["function_name"]})
    return {
        "operations": [operation], "frames": [frame], "jank_frames": [jank], "events": [event],
        "trace_metadata": [{"test_version": version, "test_date": "2026-09-06", "trace_path_id": frame["trace_path_id"], "trace_begin_time": 0, "trace_duration": 2.0}],
    }


def cross_scope_input():
    return {
        "schema_version": "cross_scope_input/0.1",
        "analysis": {"analysis_run_id": "cross-scope-test", "pipeline_type": "android_app"},
        "target": _side("target"), "baseline": _side("baseline"),
    }


class CrossScopeContractTest(unittest.TestCase):
    def test_cross_scope_input_accepts_gpu_submission_and_lifecycle_status(self):
        validate_cross_scope_input(cross_scope_input())

    def test_cross_scope_input_rejects_legacy_event_type_and_string_display(self):
        payload = cross_scope_input()
        event = payload["target"]["events"][0]
        event.pop("status")
        event["type"] = "resume"
        payload["target"]["frames"][0]["is_display"] = "false"
        with self.assertRaisesRegex(CrossScopeContractError, "is_display"):
            validate_cross_scope_input(payload)

    def test_cross_scope_input_rejects_jank_without_full_frame(self):
        payload = cross_scope_input()
        payload["target"]["jank_frames"][0]["function_name"] = "not-in-frames"
        with self.assertRaisesRegex(CrossScopeContractError, "cannot be found"):
            validate_cross_scope_input(payload)

    def test_lens_checks_coverage_arithmetic(self):
        lens = {
            "schema_version": "difference_lens_result/0.1", "lens": "gpu_submission", "scope": "operation",
            "statistical_unit": "frame", "target_coverage": {"available_count": 4, "total_count": 3},
            "baseline_coverage": {"available_count": 3, "total_count": 3}, "availability": "available",
            "changes": [], "affected_jank_count": 0, "counterexamples": [], "conclusion": "无显著变化", "recommendation_route": "none",
        }
        with self.assertRaisesRegex(CrossScopeContractError, "cannot exceed"):
            validate_difference_lens_result(lens)

    def test_insight_requires_closed_recommendation_route(self):
        insight = {
            "insight_id": "i-1", "algorithm": "paired_regression", "scope": "operation", "statistical_unit": "trial",
            "title": "稳定回归", "evidence_summary": "2/2次回归", "effect": {}, "sample_size": {}, "coverage": {},
            "uncertainty": [], "counterexamples": [], "data_quality": "valid", "causal_claim": False,
            "mechanism_candidates": [], "recommendation_level": "direct", "recommendation": None,
            "expected_affected_frames": 2, "estimated_optimization_ms": None, "next_evidence_request": None,
            "source_references": [], "drilldown_keys": {},
        }
        with self.assertRaisesRegex(CrossScopeContractError, "required for direct"):
            validate_insight_card(insight)
        insight["recommendation"] = {"action": "cache a verified repeated read"}
        validate_insight_card(insight)

    def test_oss_request_requires_a_positive_time_window(self):
        request = {
            "request_id": "q-1", "trace_path": "trace-1", "thread_id": 123,
            "start_time": 1000, "end_time": 1000, "fact_type": "io_file", "filters": {},
            "requested_fields": ["path", "count"], "reason": "distinguish cacheable file reads",
            "decision_branches": [{"when": "same file repeats", "route": "direct"}],
        }
        with self.assertRaisesRegex(CrossScopeContractError, "greater than"):
            validate_oss_fact_request(request)


if __name__ == "__main__":
    unittest.main()
