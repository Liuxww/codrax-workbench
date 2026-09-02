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
        "codrax_category_1": "io_blocking",
        "evidence_1": "频繁IO打断（影响时差%sms）" % impact,
        "codrax_impact_ms_1": impact,
        "cause_source_1": source,
    }


class FrameDataTest(unittest.TestCase):
    def test_parses_legacy_impact_suffix(self):
        self.assertEqual(12.4, parse_impact_ms("证据（影响时差12.4ms）"))
        self.assertEqual(8.0, parse_impact_ms("证据(影响时长: 8 ms)"))

    def test_aggregates_same_cause_across_apps_to_overview(self):
        rows = [
            row("1", "app-a", "scene", "tap", "主线程IO阻塞", 10),
            row("2", "app-b", "scene", "tap", "主线程IO阻塞", 8),
        ]
        result = FrameDataAdapter(jank_threshold_ms=16.67).build(rows)
        aggregate = result.cause_aggregates[0]
        self.assertEqual("overview", aggregate.scope_level)
        self.assertEqual(2, aggregate.affected_frames)
        self.assertEqual(18, aggregate.total_attributed_ms)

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


if __name__ == "__main__":
    unittest.main()
