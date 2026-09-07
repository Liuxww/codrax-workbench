import unittest

from perfsage.system_insight_mining import CrossScopeInsightMiner


def _identity(trial="t1"):
    return {
        "test_version": "v", "test_date": "2026-09-06", "app_name": "app",
        "test_scene_name": "scene", "test_scene_trial_id": trial, "operation_ordinal": 1,
        "atom_scene_operation": "tap", "atom_scene_operate_id": "op-%s" % trial,
    }


def _operation(trial="t1"):
    row = _identity(trial)
    row.update({"thread_id": 7, "atom_scene_operate_begin_time": 1000, "atom_scene_duration": 2.0, "current_page": "A", "operation_type": "click", "next_page": "B"})
    return row


def _frame(trial, index, cost, display=True):
    row = _identity(trial)
    row.update({
        "trace_path_id": "trace-%s" % trial, "function_name": "frame-%s" % index, "thread_id": 7,
        "kernel_time": 1000 + index * 16667, "function_cost": cost,
        "running_time": 2.0, "runnable_time": 0.5, "sleep_time": 0.0, "interrupt_sleep_time": 0.0, "io_cost": 0.0,
        "rt_running_time": 1.0, "rt_runnable_time": 0.0, "rt_sleep_time": 0.0, "rt_interrupt_sleep_time": 0.0,
        "is_display": display,
    })
    return row


def _side(version, trial_costs, jank_selector=None):
    operations, frames, jank, events, traces = [], [], [], [], []
    for trial, costs in trial_costs.items():
        operation = _operation(trial); operation["test_version"] = version; operations.append(operation)
        events.append(dict(_identity(trial), test_version=version, timestamp=1000, end_timestamp=1001, thread_name="main", status="input"))
        for index, item in enumerate(costs):
            cost, display = item if isinstance(item, tuple) else (item, True)
            frame = _frame(trial, index, cost, display); frame["test_version"] = version; frames.append(frame)
            if jank_selector and jank_selector(frame):
                jank_row = {name: frame[name] for name in _identity(trial)}
                jank_row.update({"test_version": version, "trace_path_id": frame["trace_path_id"], "function_name": frame["function_name"]})
                jank.append(jank_row)
        traces.append({"test_version": version, "test_date": "2026-09-06", "trace_path_id": "trace-%s" % trial, "trace_begin_time": 0, "trace_duration": 2.0})
    return {"operations": operations, "frames": frames, "jank_frames": jank, "events": events, "trace_metadata": traces}


def _context(target, baseline, jank_selector=lambda frame: frame["function_cost"] > 16.6667):
    return {
        "schema_version": "cross_scope_input/0.1",
        "analysis": {"analysis_run_id": "insight-test", "pipeline_type": "android_app"},
        "target": _side("target", target, jank_selector), "baseline": _side("baseline", baseline),
    }


class SystemInsightMiningTest(unittest.TestCase):
    def test_repeated_paired_regression_has_an_oss_closure(self):
        result = CrossScopeInsightMiner().analyze(_context({"t1": [20], "t2": [22]}, {"t1": [10], "t2": [10]}))
        insight = next(item for item in result["insights"] if item["algorithm"] == "paired_regression")
        self.assertEqual("oss_query", insight["recommendation_level"])
        self.assertEqual("repeated_regression", insight["effect"]["pattern_type"])
        self.assertIn("app「scene」第1步“tap”", insight["title"])
        self.assertIn("2/2次测试中都劣化", insight["title"])
        self.assertNotIn("同语义", insight["title"])
        self.assertNotIn("trial", insight["title"])
        self.assertIn("丢帧净增", insight["evidence_summary"])
        self.assertIn("增幅最大的前三个函数", insight["next_evidence_request"]["reason"])

    def test_priority_check_uses_the_measured_bottleneck_instead_of_algorithm_template(self):
        context = _context({"t1": [20], "t2": [22]}, {"t1": [10], "t2": [10]})
        for frame in context["target"]["frames"]:
            frame["runnable_time"] = 6.5
        result = CrossScopeInsightMiner().analyze(context)
        insight = next(item for item in result["insights"] if item["algorithm"] == "paired_regression")
        reason = insight["next_evidence_request"]["reason"]
        self.assertIn("app「scene」第1步“tap”", reason)
        self.assertIn("UI线程Runnable", reason)
        self.assertIn("目标版本中位6.500ms", reason)
        self.assertIn("基线版本中位0.500ms", reason)
        self.assertIn("Top负载线程", reason)

    def test_priority_check_uses_the_current_frame_advanced_fact(self):
        context = _context({"t1": [20], "t2": [22]}, {"t1": [10], "t2": [10]})
        for row in context["target"]["jank_frames"]:
            row["perfsage_context"] = {
                "root_causes": [{
                    "root_cause_id": "io-1", "perfsage_category": "io_blocking",
                    "context": {"io_file": [{"path": "/data/demo/config.xml", "count": 7}]},
                }]
            }
        result = CrossScopeInsightMiner().analyze(context)
        insight = next(item for item in result["insights"] if item["algorithm"] == "paired_regression")
        reason = insight["next_evidence_request"]["reason"]
        self.assertIn("/data/demo/config.xml（7次）", reason)
        self.assertIn("绘制关键路径同步访问", reason)

    def test_robust_outlier_detects_non_maximum_scope_break(self):
        target = {"t1": [10, 10.2, 9.9, 10.1, 10, 10.2, 10.1, 30]}
        baseline = {"t1": [10] * 8}
        result = CrossScopeInsightMiner().analyze(_context(target, baseline))
        insights = [item for item in result["insights"] if item["algorithm"] == "robust_outlier"]
        self.assertEqual(1, len(insights))
        self.assertEqual("frame-7", insights[0]["drilldown_keys"]["function_name"])

    def test_sequence_break_does_not_redefine_official_jank(self):
        no_official_jank = lambda frame: False
        result = CrossScopeInsightMiner().analyze(_context({"t1": [18, 19, 20]}, {"t1": [10, 10, 10]}, no_official_jank))
        insight = next(item for item in result["insights"] if item["algorithm"] == "sequence_break")
        self.assertEqual(0, insight["expected_affected_frames"])
        self.assertEqual("pipeline_overrun", insight["effect"]["signal"])

    def test_gpu_not_submitted_lift_is_an_association_not_causation(self):
        target = {"t1": [(20, False)] * 5 + [(10, True)] * 5}
        baseline = {"t1": [(10, True)] * 10}
        selector = lambda frame: not frame["is_display"] or frame["function_name"] == "frame-5"
        result = CrossScopeInsightMiner().analyze(_context(target, baseline, selector))
        insight = next(item for item in result["insights"] if item["algorithm"] == "signal_lift")
        self.assertFalse(insight["causal_claim"])
        self.assertGreaterEqual(insight["effect"]["lift"], 1.5)


if __name__ == "__main__":
    unittest.main()
