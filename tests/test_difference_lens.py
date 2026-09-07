import unittest

from perfsage.difference_lens import DifferenceLensAnalyzer


def _identity(version):
    return {
        "test_version": version, "test_date": "2026-09-06", "app_name": "app",
        "test_scene_name": "scene", "test_scene_trial_id": "trial", "operation_ordinal": 1,
        "atom_scene_operation": "tap", "atom_scene_operate_id": "%s-op" % version,
    }


def _frame(version, display):
    row = _identity(version)
    row.update({
        "trace_path_id": "%s-trace" % version, "function_name": "frame", "thread_id": 9,
        "kernel_time": 1000, "function_cost": 20.0, "running_time": 4.0, "runnable_time": 1.0,
        "sleep_time": 0.0, "interrupt_sleep_time": 0.0, "io_cost": 0.0,
        "rt_running_time": 1.0, "rt_runnable_time": 0.0, "rt_sleep_time": 0.0, "rt_interrupt_sleep_time": 0.0,
        "is_display": display,
    })
    return row


def _context_data(path, count):
    return {"root_causes": [{"context": {
        "availability": {"io_file": "available", "blocking_threads": "available", "high_load_threads": "available", "frame_func_info": "available"},
        "io_file": [{"path": path, "count": count}],
        "blocking_threads": [{"thread_name": "binder:9", "cost": 5, "running_time": 1, "mean_supply": .4, "caller": "mm_lock"}],
        "high_load_threads": [{"thread_name": "kworker", "cpu_load": 4}],
        "frame_func_info": [{"function_name": "UI_Measure", "running_time": 3, "total_time": 3}],
    }}]}


def _side(version, display, path, count):
    operation = _identity(version)
    operation.update({"thread_id": 9, "atom_scene_operate_begin_time": 1000, "atom_scene_duration": 1.0, "current_page": "A", "operation_type": "click", "next_page": "B"})
    frame = _frame(version, display)
    jank = _identity(version)
    jank.update({"trace_path_id": frame["trace_path_id"], "function_name": "frame", "perfsage_context": _context_data(path, count)})
    event = _identity(version)
    event.update({"timestamp": 1000, "end_timestamp": 1001, "thread_name": "main", "status": "resume"})
    trace = {"test_version": version, "test_date": "2026-09-06", "trace_path_id": frame["trace_path_id"], "trace_begin_time": 0, "trace_duration": 2.0}
    return {"operations": [operation], "frames": [frame], "jank_frames": [jank], "events": [event], "trace_metadata": [trace]}


def _context():
    return {
        "schema_version": "cross_scope_input/0.1", "analysis": {"analysis_run_id": "lens", "pipeline_type": "android_app"},
        "target": _side("target", False, "/data/target.db", 3), "baseline": _side("baseline", True, "/data/base.db", 1),
    }


class DifferenceLensTest(unittest.TestCase):
    def test_all_eight_lenses_are_coverage_aware(self):
        result = DifferenceLensAnalyzer().analyze(_context())
        self.assertEqual(8, len(result["results"]))
        gpu = next(item for item in result["results"] if item["lens"] == "gpu_submission")
        self.assertEqual("available", gpu["availability"])
        self.assertEqual("oss_query", gpu["recommendation_route"])

    def test_io_file_lens_shows_real_target_baseline_change(self):
        result = DifferenceLensAnalyzer().analyze(_context())
        io = next(item for item in result["results"] if item["lens"] == "io_file")
        self.assertEqual("available", io["availability"])
        self.assertEqual("/data/target.db", io["changes"][0]["item"])
        self.assertEqual(3.0, io["changes"][0]["delta"])
        # The report needs an explicit target/baseline table, not only a delta.
        rows = {row["item"]: row for row in io["comparison_rows"]}
        self.assertEqual(3.0, rows["/data/target.db"]["target_value"])
        self.assertEqual(0.0, rows["/data/target.db"]["baseline_value"])
        self.assertEqual(0.0, rows["/data/base.db"]["target_value"])
        self.assertEqual(1.0, rows["/data/base.db"]["baseline_value"])
        self.assertIn("IO文件", io["conclusion"])

    def test_lifecycle_lens_sums_callback_duration_in_milliseconds(self):
        payload = _context()
        payload["target"]["events"][0].update({"timestamp": 1000, "end_timestamp": 6500, "status": "resume"})
        payload["baseline"]["events"][0].update({"timestamp": 1000, "end_timestamp": 3000, "status": "resume"})
        result = DifferenceLensAnalyzer().analyze(payload)
        lifecycle = next(item for item in result["results"] if item["lens"] == "lifecycle")
        row = next(item for item in lifecycle["comparison_rows"] if item["item"] == "resume")
        self.assertEqual("lifecycle event duration ms", lifecycle["statistical_unit"])
        self.assertEqual(5.5, row["target_value"])
        self.assertEqual(2.0, row["baseline_value"])
        self.assertEqual(3.5, row["delta"])

    def test_input_events_are_not_counted_as_lifecycle_duration(self):
        payload = _context()
        payload["target"]["events"][0]["status"] = "input"
        payload["baseline"]["events"][0]["status"] = "input"
        result = DifferenceLensAnalyzer().analyze(payload)
        lifecycle = next(item for item in result["results"] if item["lens"] == "lifecycle")
        self.assertEqual("not_extracted", lifecycle["availability"])
        self.assertEqual([], lifecycle["comparison_rows"])

    def test_compute_supply_is_running_time_weighted_mean_not_sum(self):
        first = _context_data("/data/a", 1)
        second = _context_data("/data/b", 1)
        first_thread = first["root_causes"][0]["context"]["blocking_threads"][0]
        second_thread = second["root_causes"][0]["context"]["blocking_threads"][0]
        first_thread.update({"thread_name": "worker-a", "mean_supply": 0.2, "running_time": 1.0})
        second_thread.update({"thread_name": "worker-b", "mean_supply": 0.8, "running_time": 3.0})
        values, coverage = DifferenceLensAnalyzer()._advanced(
            "compute_supply", [{"perfsage_context": first}, {"perfsage_context": second}],
        )
        self.assertEqual(0.65, values["mean_supply"])
        self.assertLessEqual(values["mean_supply"], 1.0)
        self.assertEqual({"available_count": 2, "total_count": 2}, coverage)

    def test_missing_baseline_advanced_fact_is_not_zero(self):
        payload = _context()
        payload["baseline"]["jank_frames"][0].pop("perfsage_context")
        result = DifferenceLensAnalyzer().analyze(payload)
        io = next(item for item in result["results"] if item["lens"] == "io_file")
        self.assertEqual("partial", io["availability"])
        self.assertEqual([], io["changes"])
        self.assertEqual("none", io["recommendation_route"])


if __name__ == "__main__":
    unittest.main()
