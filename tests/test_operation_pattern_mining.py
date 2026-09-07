import unittest

from perfsage.operation_pattern_mining import OperationContractError, OperationPatternMiner
from perfsage.report_integration import attach_operation_mining


def operation(trial, ordinal=1, tid=100):
    return {
        "test_version": "v1", "test_date": "2026-01-01", "app_name": "app",
        "test_scene_name": "scene", "test_scene_trial_id": trial, "operation_ordinal": ordinal,
        "atom_scene_operation": "tap", "atom_scene_operate_id": "op-%s" % trial,
        "thread_id": tid, "atom_scene_operate_begin_time": 1000, "atom_scene_duration": 1.0,
        "current_page": "A", "operation_type": "click", "next_page": "B",
    }


def frame(trial, name, time_us, cost, tid=100):
    return {
        "test_version": "v1", "test_date": "2026-01-01", "app_name": "app",
        "test_scene_name": "scene", "test_scene_trial_id": trial, "operation_ordinal": 1,
        "atom_scene_operation": "tap", "atom_scene_operate_id": "op-%s" % trial,
        "trace_path_id": "trace-%s" % trial, "function_name": name, "thread_id": tid,
        "kernel_time": time_us, "function_cost": cost,
        "running_time": 2, "runnable_time": 1, "sleep_time": 0, "interrupt_sleep_time": 0, "io_cost": 0,
        "rt_running_time": 1, "rt_runnable_time": 0, "rt_sleep_time": 0, "rt_interrupt_sleep_time": 0,
    }


def event(trial):
    result = operation(trial)
    result.update({"timestamp": 1000, "end_timestamp": 1010, "thread_name": "main", "type": "click"})
    return result


def context(target_costs=(20, 22), baseline_costs=(15, 15), trials=(1,)):
    target_ops, base_ops, target_frames, base_frames, target_jank, base_jank = [], [], [], [], [], []
    for trial in trials:
        target_ops.append(operation(trial)); base_ops.append(operation(trial))
        for index, cost in enumerate(target_costs):
            item = frame(trial, "t-%s-%s" % (trial, index), 1000 + index * 16667, cost)
            target_frames.append(item)
            if cost > 16.67:
                target_jank.append(dict(item, perfsage_category_1="io_blocking"))
        for index, cost in enumerate(baseline_costs):
            item = frame(trial, "b-%s-%s" % (trial, index), 1000 + index * 16667, cost)
            base_frames.append(item)
            if cost > 16.67:
                base_jank.append(dict(item))
    trace = [{"test_version": "v1", "test_date": "2026-01-01", "trace_path_id": "trace-1", "trace_begin_time": 0, "trace_duration": 1.0}]
    return {"schema_version": "operation_context/0.1", "analysis": {"analysis_run_id": "test", "pipeline_type": "android_app"},
            "target": {"operations": target_ops, "frames": target_frames, "jank_frames": target_jank, "events": [event(t) for t in trials], "trace_metadata": trace},
            "baseline": {"operations": base_ops, "frames": base_frames, "jank_frames": base_jank, "events": [event(t) for t in trials], "trace_metadata": trace}}


class OperationPatternMiningTest(unittest.TestCase):
    def test_formal_jank_is_membership_not_cost(self):
        data = context(target_costs=(10, 10), baseline_costs=(10, 10))
        data["target"]["jank_frames"] = [dict(data["target"]["frames"][0])]
        result = OperationPatternMiner().analyze(data)
        self.assertEqual(1, result["operation_pair_summaries"][0]["target"]["jank_count"])
        self.assertEqual(0, result["operation_pair_summaries"][0]["target"]["pipeline_overrun_count"])

    def test_two_overruns_create_a_run_without_changing_jank(self):
        result = OperationPatternMiner().analyze(context())
        target = result["operation_pair_summaries"][0]["target"]
        self.assertEqual(1, len(target["consecutive_overrun_runs"]))
        self.assertEqual(2, target["consecutive_overrun_runs"][0]["length"])
        self.assertEqual([0.0, 16.667], [point["t_ms"] for point in target["timeline"]["points"]])
        self.assertTrue(all(point["is_pipeline_overrun"] for point in target["timeline"]["points"]))

    def test_distribution_evidence_uses_all_frames_and_budget_ratio(self):
        result = OperationPatternMiner().analyze(context(target_costs=(10, 12, 17, 19), baseline_costs=(10, 10, 11, 12)))
        evidence = result["operation_pair_summaries"][0]["target"]["distribution_evidence"]
        self.assertEqual(4, evidence["sample_count"])
        self.assertEqual(0.5, evidence["ecdf"]["under_budget_ratio"])
        self.assertEqual(10.0, evidence["boxplot"]["min"])
        self.assertEqual(19.0, evidence["boxplot"]["max"])

    def test_repeated_trials_promote_repeated_regression(self):
        result = OperationPatternMiner().analyze(context(trials=(1, 2)))
        self.assertEqual("repeated_regression", result["canonical_insights"][0]["pattern_type"])
        self.assertEqual(2, result["canonical_insights"][0]["affected_trial_count"])

    def test_visual_evidence_keeps_scope_specific_statistical_units(self):
        result = OperationPatternMiner().analyze(context(trials=(1, 2)))
        evidence = result["visual_evidence"]
        self.assertEqual(1, len(evidence["version_priority_frontier"]))
        priority = evidence["version_priority_frontier"][0]
        self.assertEqual(4, priority["target_jank_frames"])
        self.assertEqual(0, priority["baseline_jank_frames"])
        self.assertEqual(4, priority["jank_delta"])
        self.assertEqual(2, priority["comparable_trial_count"])
        self.assertEqual(2, len(evidence["application_scene_pairs"][0]["points"]))
        self.assertEqual("io_blocking", evidence["category_app_delta_matrix"][0]["category"])

    def test_overview_priority_collapses_operations_to_application_and_test_case(self):
        pairs = [
            {"pair_id": "p1", "direction": "regressed", "median_paired_delta_ms": 2.0,
             "target": {"app_name": "app", "test_scene_name": "scene", "operation_ordinal": 1, "operation_name": "tap", "trial_id": "t1", "jank_count": 2, "frame_count": 3, "function_cost": {"median": 20.0}, "categories": []},
             "baseline": {"jank_count": 1, "frame_count": 3, "function_cost": {"median": 18.0}, "categories": []}},
            {"pair_id": "p2", "direction": "regressed", "median_paired_delta_ms": 4.0,
             "target": {"app_name": "app", "test_scene_name": "scene", "operation_ordinal": 2, "operation_name": "scroll", "trial_id": "t1", "jank_count": 3, "frame_count": 4, "function_cost": {"median": 22.0}, "categories": []},
             "baseline": {"jank_count": 1, "frame_count": 4, "function_cost": {"median": 18.0}, "categories": []}},
            {"pair_id": "p3", "direction": "regressed", "median_paired_delta_ms": 6.0,
             "target": {"app_name": "app", "test_scene_name": "scene", "operation_ordinal": 1, "operation_name": "tap", "trial_id": "t2", "jank_count": 4, "frame_count": 5, "function_cost": {"median": 24.0}, "categories": []},
             "baseline": {"jank_count": 2, "frame_count": 5, "function_cost": {"median": 18.0}, "categories": []}},
        ]
        priority = OperationPatternMiner._visual_evidence(pairs, [])["version_priority_frontier"]
        self.assertEqual(1, len(priority))
        self.assertEqual("scene", priority[0]["test_scene_name"])
        self.assertEqual(9, priority[0]["affected_jank_frames"])
        self.assertEqual(4, priority[0]["baseline_jank_frames"])
        self.assertEqual(2, priority[0]["repeated_trial_count"])
        self.assertEqual(2, priority[0]["comparable_trial_count"])
        self.assertEqual(4.0, priority[0]["effect_ms"])

    def test_visual_evidence_is_preserved_for_the_offline_renderer(self):
        operation_result = OperationPatternMiner().analyze(context(trials=(1, 2)))
        report = attach_operation_mining({"overview": {}, "frame": {}}, operation_result)
        self.assertEqual(
            operation_result["visual_evidence"],
            report["operation_mining"]["visual_evidence"],
        )

    def test_unsorted_frames_are_rejected(self):
        data = context()
        data["target"]["frames"].reverse()
        with self.assertRaisesRegex(OperationContractError, "not stably sorted"):
            OperationPatternMiner().analyze(data)

    def test_missing_thread_id_is_rejected(self):
        data = context()
        data["target"]["operations"][0].pop("thread_id")
        with self.assertRaisesRegex(OperationContractError, "thread_id"):
            OperationPatternMiner().analyze(data)



if __name__ == "__main__":
    unittest.main()
