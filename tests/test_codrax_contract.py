import json
import unittest

from perfsage.codrax_contract import CodraxContractError, load_codrax_root_causes


AVAILABLE = {
    "artifact_schema_version": 1,
    "status": "available",
    "trace_root_causes": {
        "schema_version": 2,
        "root_causes": [
            {
                "rank": 1,
                "category": "cpu_scheduling_delay",
                "thread_name": "RenderThread",
                "impact_seconds": 0.0124,
                "summary": "RenderThread线程CPU调度延迟",
                "evidence": ["runnable 12.4 ms", "目标窗口未获得 CPU"],
            }
        ],
    },
}


class CodraxContractTest(unittest.TestCase):
    def test_available_envelope_projects_legacy_and_lossless_fields(self):
        artifact = load_codrax_root_causes(AVAILABLE)
        fields = artifact.to_frame_fields()
        self.assertTrue(artifact.available)
        self.assertEqual("RenderThread线程CPU调度延迟", fields["codrax_cause_1"])
        self.assertEqual(12.4, fields["codrax_impact_ms_1"])
        self.assertEqual("", fields["codrax_cause_2"])
        complete = json.loads(fields["codrax_root_causes_json"])
        self.assertEqual("cpu_scheduling_delay", complete["root_causes"][0]["category"])

    def test_unavailable_is_not_treated_as_empty_conclusion(self):
        artifact = load_codrax_root_causes(
            {
                "artifact_schema_version": 1,
                "status": "unavailable",
                "reason_code": "valid_root_cause_selection_unavailable",
            }
        )
        self.assertFalse(artifact.available)
        self.assertEqual("unavailable", artifact.to_frame_fields()["codrax_root_cause_status"])

    def test_bare_sidecar_is_supported_but_marked_optional(self):
        artifact = load_codrax_root_causes(AVAILABLE["trace_root_causes"])
        self.assertEqual("optional_sidecar", artifact.delivery)

    def test_contract_rejects_non_contiguous_rank(self):
        invalid = json.loads(json.dumps(AVAILABLE))
        invalid["trace_root_causes"]["root_causes"][0]["rank"] = 2
        with self.assertRaises(CodraxContractError):
            load_codrax_root_causes(invalid)

    def test_contract_preserves_extensible_internal_category(self):
        value = json.loads(json.dumps(AVAILABLE))
        value["trace_root_causes"]["root_causes"][0]["category"] = "internal_animation_stall"
        artifact = load_codrax_root_causes(value)
        self.assertEqual("internal_animation_stall", artifact.root_causes[0].category)


if __name__ == "__main__":
    unittest.main()
