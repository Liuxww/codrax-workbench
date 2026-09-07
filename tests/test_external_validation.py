import unittest

from perfsage.external_validation import (
    ExternalDataSafetyError,
    assert_external_frame_is_safe,
    assert_public_synthetic_frame_is_safe,
    sanitize_frame_records_for_external_validation,
)


class ExternalValidationTest(unittest.TestCase):
    def test_removes_business_identity_urls_and_raw_evidence(self):
        rows = [
            {
                "trace_path_id": "secret-trace",
                "function_name": "secret-frame",
                "app_name": "secret-app",
                "test_scene_name": "secret-scene",
                "atom_scene_operation": "secret-operation",
                "function_cost": 25,
                "matched_status": "未匹配",
                "trace_url": "https://secret/trace",
                "codrax_original_answer": "secret answer",
                "codrax_cause_1": "SecretThread线程IO阻塞",
                "root_cause_id_1": "internal-root-1",
                "perfsage_category_1": "io_blocking",
                "codrax_impact_ms_1": 8,
                "cause_source_1": "codrax_validated",
                "evidence_1": "secret evidence",
            }
        ]
        output = sanitize_frame_records_for_external_validation(rows, salt="private")
        serialized = str(output)
        for secret in ("secret-trace", "secret-app", "secret evidence", "https://secret"):
            self.assertNotIn(secret, serialized)
        self.assertEqual("线程IO阻塞", output[0]["codrax_cause_1"])

    def test_rejects_raw_evidence(self):
        with self.assertRaises(ExternalDataSafetyError):
            assert_external_frame_is_safe({"evidence_1": "raw"})

    def test_rejects_internal_structured_context(self):
        with self.assertRaises(ExternalDataSafetyError):
            assert_external_frame_is_safe(
                {"io_files_json_1": '[{"path":"/data/internal/file"}]'}
            )

    def test_allows_bundled_synthetic_structured_context(self):
        assert_public_synthetic_frame_is_safe(
            {
                "trace_path_id": "synthetic-target-001",
                "matched_trace_path_id": "synthetic-base-001",
                "app_name": "synthetic-app-001",
                "function_name": "frame-001",
                "matched_function_name": "base-frame-001",
                "function_cost": 24.0,
                "matched_function_cost": 14.0,
                "matched_status": "基线未丢帧",
                "codrax_cause_1": "线程IO阻塞",
                "root_cause_id_1": "PUBLIC_EVAL_001",
                "perfsage_category_1": "io_blocking",
                "codrax_impact_ms_1": 6.0,
                "cause_source_1": "rule_confirmed",
                "evidence_1": "公开合成证据（影响时长6.0ms）",
                "cause_context_json_1": {
                    "io_files": [{"path": "synthetic-cache.bin", "count": 3}]
                },
            }
        )

    def test_rejects_non_synthetic_identity_in_rich_external_data(self):
        with self.assertRaises(ExternalDataSafetyError):
            assert_public_synthetic_frame_is_safe(
                {"trace_path_id": "real-trace", "cause_context_json_1": {}}
            )

    def test_allows_canonical_bundled_synthetic_context(self):
        from examples.service_generate_e2e_fixture import _frame_context

        assert_public_synthetic_frame_is_safe(
            {"perfsage_context": _frame_context(1, "io_blocking", "合成IO阻塞", "rule_confirmed")}
        )


if __name__ == "__main__":
    unittest.main()
