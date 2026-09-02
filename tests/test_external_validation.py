import unittest

from perfsage.external_validation import (
    ExternalDataSafetyError,
    assert_external_frame_is_safe,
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
                "codrax_category_1": "io_blocking",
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


if __name__ == "__main__":
    unittest.main()
