import json
import unittest

from perfsage.frame_data import FrameDataAdapter, parse_impact_ms


def row(frame, app, test, atom, cause, impact, source="codrax_validated"):
    return {
        "trace_path_id": "trace-1",
        "function_name": frame,
        "matched_trace_path_id": "base-1",
        "matched_function_name": "base-" + frame,
        "app_name": app,
        "test_scene_name": test,
        "atom_scene_operation": atom,
        "function_cost": 30,
        "matched_function_cost": 15,
        "matched_status": "基线未丢帧",
        "codrax_cause_1": cause,
        "root_cause_id_1": "ROOT-IO",
        "perfsage_category_1": "io_blocking",
        "evidence_1": "频繁IO打断（影响时差%sms）" % impact,
        "codrax_impact_ms_1": impact,
        "cause_source_1": source,
    }


class FrameDataTest(unittest.TestCase):
    def test_accepts_v2_and_structured_context_overrides_flat_facts(self):
        context = {
            "schema_version": "2.0",
            "analysis_mode": "version_comparison",
            "frame_key": {"trace_path_id": "trace-v2", "function_name": "frame-v2"},
            "scene": {"app_name": "app-v2"},
            "root_causes": [{
                "root_cause_id": "ROOT-V2", "perfsage_category": "io_blocking",
                "rank": 1, "cause": "v2根因", "evidence": "证据", "impact_ms": 5.0,
                "source": "rule_confirmed",
            }],
            "frame_metrics": {"function_cost_ms": 20.0},
            "diagnostic_context": {},
            "comparison": {
                "matched_status": "基线丢帧", "comparison_status": "completed",
                "baseline_frame_key": {"trace_path_id": "base-v2", "function_name": "base-frame-v2"},
                "baseline_cost_ms": 12.0,
            },
        }
        result = FrameDataAdapter().build([{
            "perfsage_context": json.dumps(context),
            "trace_path_id": "wrong-flat-value", "function_cost": 999,
        }])
        frame = result.frames[0]
        self.assertEqual("trace-v2::frame-v2", frame.frame_key)
        self.assertEqual(20.0, frame.function_cost_ms)
        self.assertEqual("base-v2", frame.matched_trace_path_id)

    def test_v2_fallback_is_separate_and_non_actionable(self):
        context = {
            "schema_version": "2.0", "analysis_mode": "single_version",
            "frame_key": {"trace_path_id": "trace-v2", "function_name": "frame-v2"},
            "scene": {}, "root_causes": [],
            "fallback_root_cause": {"cause": "OSS原始结论", "evidence": "仅供参考", "source": "oss_fallback"},
            "frame_metrics": {"function_cost_ms": 20.0}, "diagnostic_context": {},
            "comparison": {"matched_status": "未匹配", "comparison_status": "not_applicable"},
        }
        result = FrameDataAdapter().build([{"perfsage_context": json.dumps(context)}])
        self.assertEqual([], result.cause_aggregates)
        self.assertEqual("oss_fallback", result.frames[0].causes[0].source)

    def test_v2_contract_error_reports_exact_json_path(self):
        context = {
            "schema_version": "2.0", "analysis_mode": "single_version",
            "frame_key": {"trace_path_id": "trace-v2", "function_name": "frame-v2"},
            "scene": {},
            "root_causes": [{
                "root_cause_id": "ROOT", "perfsage_category": "io_blocking",
                "rank": 1, "cause": "IO", "evidence": "e", "impact_ms": 1.0,
                "source": "oss_fallback",
            }],
            "frame_metrics": {"function_cost_ms": 20.0}, "diagnostic_context": {},
            "comparison": {"matched_status": "未匹配", "comparison_status": "not_applicable"},
        }
        with self.assertRaisesRegex(Exception, r"\$\.root_causes\[0\]\.source"):
            FrameDataAdapter().build([{"perfsage_context": json.dumps(context)}])

    def test_accepts_single_perfsage_context_json_field(self):
        context = {
            "schema_version": "1.0",
            "frame_key": {"trace_path_id": "trace-a", "function_name": "42"},
            "scene": {"app_name": "app-a", "test_scene_name": "启动", "atom_scene_operation": "点击图标"},
            "root_causes": [{
                "root_cause_id": "ROOT-IO", "perfsage_category": "io_blocking",
                "rank": 1, "cause": "主线程IO阻塞", "evidence": "读取配置文件（影响时差8ms）",
                "impact_ms": 8.0, "source": "codrax",
            }],
            "frame_metrics": {"function_cost_ms": 25.0, "matched_function_name": "base-42", "matched_function_cost_ms": 16.0},
            "diagnostic_context": {
                "frame_func_info": [{"function_name": "android.app.Foo.loadState", "running_time": 1.0, "total_time": 8.0}],
                "main_thread_blocked_function": "android.app.Foo.loadState",
                "io_file": [{"path": "/data/system/state.xml", "count": 4}],
                "blocking_threads": [{
                    "thread_name": "worker", "cost": 3.0, "running_time": 1.0,
                    "runnable_time": 2.0, "priority": 120, "mean_supply": 0.4,
                    "caller": "internal-caller"
                }],
                "device": {"model": "public-device", "gpu_model": "public-gpu"},
            },
            "comparison": {"matched_status": "基线未丢帧", "matched_trace_path_id": "base-a", "match_reason": "同事件匹配"},
        }
        result = FrameDataAdapter().build([{"perfsage_context": json.dumps(context)}])
        frame = result.frames[0]
        self.assertEqual("trace-a::42", frame.frame_key)
        self.assertEqual("ROOT-IO", frame.causes[0].root_cause_id)
        self.assertEqual("codrax_validated", frame.causes[0].source)
        self.assertEqual("/data/system/state.xml", result.cause_aggregates[0].context_summary["io_top_file"]["path"])
        summary = result.cause_aggregates[0].context_summary
        self.assertEqual(["android.app.Foo.loadState"], summary["frame_function_names"])
        self.assertEqual("android.app.Foo.loadState", summary["main_blocked_functions"][0])
        self.assertEqual(3.0, summary["top_blocking_thread"]["cost"])
        self.assertNotIn("executing_function", summary["top_blocking_thread"])

    def test_parses_legacy_impact_suffix(self):
        self.assertEqual(12.4, parse_impact_ms("证据（影响时差12.4ms）"))
        self.assertEqual(8.0, parse_impact_ms("证据(影响时长: 8 ms)"))

    def test_aggregates_causes_independently_per_frame(self):
        rows = [
            row("1", "app-a", "scene", "tap", "主线程IO阻塞", 10),
            row("2", "app-b", "scene", "tap", "主线程IO阻塞", 8),
        ]
        result = FrameDataAdapter(jank_threshold_ms=16.67).build(rows)
        self.assertEqual(2, len(result.cause_aggregates))
        self.assertTrue(
            all(item.scope_level == "frame" for item in result.cause_aggregates)
        )
        self.assertEqual(
            [10, 8], [item.total_attributed_ms for item in result.cause_aggregates]
        )

    def test_oss_fallback_is_display_only(self):
        rows = [row("1", "app-a", "scene", "tap", "OSS弱根因", 0, "oss_fallback")]
        result = FrameDataAdapter().build(rows)
        self.assertEqual([], result.cause_aggregates)
        self.assertFalse(result.frames[0].causes[0].actionable)

    def test_supports_historical_misspelled_cost_alias(self):
        value = row("1", "app-a", "scene", "tap", "IO阻塞", 5)
        value["fucntion_cost"] = value.pop("function_cost")
        result = FrameDataAdapter().build([value])
        self.assertEqual(30, result.frames[0].function_cost_ms)

    def test_prefers_perfsage_category_and_aggregates_context_limits(self):
        value = row("1", "app-a", "scene", "tap", "主线程IO阻塞", 5)
        value["perfsage_category_1"] = "io_blocking"
        value["io_files_json_1"] = '[{"path":"/data/a.xml","count":2},{"path":"/data/b.log","count":5}]'
        value["blocking_threads_json_1"] = '[{"thread_name":"worker-a","blocked_main_ms":7},{"thread_name":"worker-b","blocked_main_ms":3}]'
        value["high_load_threads_json_1"] = "[" + ",".join(
            '{"thread_name":"cpu-%d","cpu_load_ms":%d}' % (index, index)
            for index in range(1, 8)
        ) + "]"
        result = FrameDataAdapter().build([value])
        aggregate = result.cause_aggregates[0]
        self.assertEqual("io_blocking", aggregate.category)
        self.assertEqual("ROOT-IO", aggregate.root_cause_id)
        self.assertEqual("/data/b.log", aggregate.context_summary["io_top_file"]["path"])
        self.assertEqual(
            "worker-a",
            aggregate.context_summary["top_blocking_thread"]["thread_name"],
        )
        self.assertEqual(5, len(aggregate.context_summary["top_cpu_competitors"]))

    def test_treats_wakeup_chain_input_as_unordered_blocker_statistics(self):
        value = row("1", "app-a", "scene", "tap", "优先级翻转", 7)
        value["perfsage_category_1"] = "priority_inversion"
        value["wakeup_chain_json_1"] = (
            '[{"thread_name":"worker-a","blocked_main_ms":6.0},'
            '{"thread_name":"worker-b","blocked_main_ms":2.0}]'
        )

        result = FrameDataAdapter().build([value])
        context = result.cause_aggregates[0].context_summary

        self.assertEqual(2, len(context["wakeup_blocking_threads"]))
        self.assertFalse(context["wakeup_relationship_available"])

    def test_requires_unified_perfsage_category(self):
        value = row("1", "app-a", "scene", "tap", "IO阻塞", 5)
        value.pop("perfsage_category_1")
        value["codrax_category_1"] = "io_blocking"

        with self.assertRaisesRegex(Exception, "perfsage_category_1"):
            FrameDataAdapter().build([value])


if __name__ == "__main__":
    unittest.main()
