import json
import unittest
from copy import deepcopy
from pathlib import Path

from perfsage.contract_validation import ContractValidationError, validate_perfsage_context
from perfsage.frame_data import FrameDataAdapter, FrameDataError


ROOT = Path(__file__).resolve().parents[1]


class ContractV21Test(unittest.TestCase):
    def setUp(self):
        self.context = json.loads(
            (ROOT / "examples" / "perfsage_context_internal.json").read_text(encoding="utf-8")
        )

    def test_reference_example_passes(self):
        validate_perfsage_context(self.context)
        analysis = FrameDataAdapter().build([{"perfsage_context": self.context}])
        self.assertEqual(1, analysis.frame_count)

    def test_complete_three_cause_comparison_example_passes(self):
        context = json.loads(
            (ROOT / "examples" / "perfsage_context_v21_complete.json").read_text(
                encoding="utf-8"
            )
        )
        validate_perfsage_context(context)
        analysis = FrameDataAdapter().build([{"perfsage_context": context}])
        self.assertEqual(1, analysis.frame_count)
        self.assertEqual(3, len(analysis.frames[0].causes))

    def test_rank_must_be_contiguous_and_ordered(self):
        self.context["root_causes"][1]["rank"] = 3
        with self.assertRaisesRegex(ContractValidationError, "rank must be contiguous"):
            validate_perfsage_context(self.context)

    def test_available_fact_requires_non_empty_data(self):
        del self.context["root_causes"][0]["context"]["io_file"]
        with self.assertRaisesRegex(ContractValidationError, "availability=available"):
            validate_perfsage_context(self.context)

    def test_validation_log_identifies_frame_path_and_rule_without_values(self):
        del self.context["root_causes"][0]["context"]["io_file"]
        with self.assertLogs("perfsage.pipeline", level="ERROR") as captured:
            with self.assertRaises(ContractValidationError):
                validate_perfsage_context(self.context, context_index=2)
        events = [json.loads("{" + line.split("{", 1)[1]) for line in captured.output]
        event = next(item for item in events if item["rule_code"] == "AVAILABLE_REQUIRES_DATA")
        self.assertEqual(2, event["context_index"])
        self.assertEqual(3, event["context_number"])
        self.assertEqual("$.root_causes[0].context.io_file", event["json_path"])
        self.assertEqual("AVAILABLE_REQUIRES_DATA", event["rule_code"])
        self.assertNotIn("startup.xml", "\n".join(captured.output))

    def test_missing_field_log_names_exact_field_and_fix(self):
        del self.context["scene"]["app_name"]
        with self.assertLogs("perfsage.pipeline", level="ERROR") as captured:
            with self.assertRaises(ContractValidationError):
                validate_perfsage_context(self.context, context_index=4)
        events = [json.loads("{" + line.split("{", 1)[1]) for line in captured.output]
        event = next(item for item in events if item["rule_code"] == "REQUIRED_FIELD_MISSING")
        self.assertEqual("$.scene.app_name", event["json_path"])
        self.assertEqual("missing", event["actual_type"])
        self.assertIn("真实上游数据", event["remediation"])
        self.assertEqual("REQUIRED_FIELD_MISSING", event["reason_code"])

    def test_unknown_field_log_names_exact_field_without_value(self):
        self.context["scene"]["unexpected_field"] = "private-value"
        with self.assertLogs("perfsage.pipeline", level="ERROR") as captured:
            with self.assertRaises(ContractValidationError):
                validate_perfsage_context(self.context, context_index=0)
        events = [json.loads("{" + line.split("{", 1)[1]) for line in captured.output]
        event = next(item for item in events if item["rule_code"] == "UNKNOWN_FIELD")
        self.assertEqual("$.scene.unexpected_field", event["json_path"])
        self.assertIn("删除未声明字段", event["remediation"])
        self.assertNotIn("private-value", "\n".join(captured.output))

    def test_type_mismatch_log_has_expected_and_actual_type(self):
        self.context["frame_metrics"]["function_cost_ms"] = "1600"
        with self.assertLogs("perfsage.pipeline", level="ERROR") as captured:
            with self.assertRaises(ContractValidationError):
                validate_perfsage_context(self.context, context_index=1)
        events = [json.loads("{" + line.split("{", 1)[1]) for line in captured.output]
        event = next(item for item in events if item["rule_code"] == "TYPE_MISMATCH")
        self.assertEqual("$.frame_metrics.function_cost_ms", event["json_path"])
        self.assertEqual("number", event["expected"])
        self.assertEqual("string", event["actual_type"])
        self.assertNotIn("18800", "\n".join(captured.output))

    def test_malformed_context_json_logs_actionable_error(self):
        with self.assertLogs("perfsage.pipeline", level="ERROR") as captured:
            with self.assertRaisesRegex(FrameDataError, "not valid JSON"):
                FrameDataAdapter().build([{"perfsage_context": "{broken"}])
        events = [json.loads("{" + line.split("{", 1)[1]) for line in captured.output]
        event = next(item for item in events if item["rule_code"] == "INVALID_JSON")
        self.assertEqual("$.perfsage_context", event["json_path"])
        self.assertEqual("JSON object", event["expected"])
        self.assertIn("双重编码", event["remediation"])

    def test_missing_schema_version_is_not_silently_accepted(self):
        del self.context["schema_version"]
        with self.assertLogs("perfsage.pipeline", level="ERROR") as captured:
            with self.assertRaises(ContractValidationError):
                validate_perfsage_context(self.context, context_index=0)
        events = [json.loads("{" + line.split("{", 1)[1]) for line in captured.output]
        self.assertTrue(any(
            item["json_path"] == "$.schema_version"
            and item["rule_code"] == "REQUIRED_FIELD_MISSING"
            for item in events
        ))

    def test_io_blocking_requires_at_least_one_io_file(self):
        cause_context = self.context["root_causes"][0]["context"]
        cause_context["availability"]["io_file"] = "empty"
        cause_context["io_file"] = []
        with self.assertRaisesRegex(ContractValidationError, "io_blocking requires"):
            validate_perfsage_context(self.context)

    def test_io_file_only_accepts_path_and_count(self):
        self.context["root_causes"][0]["context"]["io_file"][0]["extensions"] = {
            "operation": "read"
        }
        with self.assertRaisesRegex(ContractValidationError, "extensions"):
            validate_perfsage_context(self.context)

    def test_non_io_category_may_have_explicit_empty_io_file(self):
        cause = self.context["root_causes"][0]
        cause["perfsage_category"] = "phase_high_load"
        cause["context"]["availability"]["io_file"] = "empty"
        cause["context"]["io_file"] = []
        validate_perfsage_context(self.context)
        cpu_cause = self.context["root_causes"][2]
        cpu_cause["perfsage_category"] = "cpu_scheduling_delay"
        cpu_cause["context"]["availability"]["high_load_threads"] = "empty"
        cpu_cause["context"]["high_load_threads"] = []
        with self.assertRaisesRegex(
            ContractValidationError, "cpu_scheduling_delay requires"
        ):
            validate_perfsage_context(self.context)

    def test_d_dominant_blocking_thread_requires_kernel_caller(self):
        cause_context = self.context["root_causes"][0]["context"]
        cause_context["availability"]["blocking_threads"] = "available"
        cause_context["blocking_threads"] = [{
            "thread_name": "worker", "cost": 7, "d_time": 6,
            "running_time": 1, "runnable_time": 0, "sleep_time": 0, "io_time": 0,
        }]
        with self.assertRaisesRegex(ContractValidationError, "lock-holder kernel function"):
            validate_perfsage_context(self.context)
        cause_context["blocking_threads"][0]["caller"] = "mm_lock"
        validate_perfsage_context(self.context)

    def test_not_extracted_fact_cannot_carry_data(self):
        self.context["root_causes"][0]["context"]["availability"]["io_file"] = "not_extracted"
        with self.assertRaisesRegex(ContractValidationError, "availability=not_extracted"):
            validate_perfsage_context(self.context)

    def test_comparison_delta_is_checked(self):
        self.context["comparison"]["delta_cost_ms"] = 999
        with self.assertRaisesRegex(ContractValidationError, "delta_cost_ms"):
            validate_perfsage_context(self.context)

    def test_probable_microsecond_value_is_rejected(self):
        self.context["root_causes"][2]["context"]["high_load_threads"][0]["cpu_load"] = 8630
        with self.assertRaisesRegex(ContractValidationError, "check us→ms conversion"):
            validate_perfsage_context(self.context)

    def test_high_load_thread_does_not_accept_running_time(self):
        self.context["root_causes"][2]["context"]["high_load_threads"][0]["running_time"] = 4.8
        with self.assertRaisesRegex(ContractValidationError, "running_time"):
            validate_perfsage_context(self.context)

    def test_unknown_context_field_must_use_extensions(self):
        self.context["root_causes"][0]["context"]["trace_point"] = "measure"
        with self.assertRaisesRegex(ContractValidationError, "trace_point"):
            validate_perfsage_context(self.context)

    def test_batch_rejects_duplicate_frame_key(self):
        with self.assertRaisesRegex(FrameDataError, "frame_key must be unique"):
            FrameDataAdapter().build([
                {"perfsage_context": deepcopy(self.context)},
                {"perfsage_context": deepcopy(self.context)},
            ])

    def test_batch_rejects_one_root_id_mapping_to_multiple_categories(self):
        second = deepcopy(self.context)
        second["frame_key"]["function_name"] = "another-frame"
        second["root_causes"][0]["perfsage_category"] = "lock_contention"
        with self.assertRaisesRegex(FrameDataError, "maps to multiple perfsage_category"):
            FrameDataAdapter().build([
                {"perfsage_context": self.context},
                {"perfsage_context": second},
            ])


if __name__ == "__main__":
    unittest.main()
