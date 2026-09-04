import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from perfsage.internal_acceptance import InternalAcceptanceError, verify_internal_stage


ROOT = Path(__file__).resolve().parents[1]


class InternalAcceptanceTest(unittest.TestCase):
    def test_all_eight_stage_contracts_accept_reference_artifacts(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            for stage in range(8):
                (target / ("stage%d.json" % stage)).write_text(
                    json.dumps(_valid_payload(stage), ensure_ascii=False), encoding="utf-8"
                )
                result = verify_internal_stage(stage, target)
                self.assertEqual("PASS", result.to_dict()["status"])

    def test_failed_gate_returns_non_ambiguous_error(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            (target / "stage2.json").write_text(
                json.dumps({"cases": []}), encoding="utf-8"
            )
            with self.assertRaisesRegex(InternalAcceptanceError, "missing cases"):
                verify_internal_stage(2, target)


def _valid_payload(stage):
    if stage == 0:
        names = ["oss", "codrax", "post_validation", "version_matching", "version_diff", "final_dataframe", "report_generate", "template"]
        return {"integration_points": {name: {"file": "internal/path.py", "symbol": name} for name in names}, "code_modified": False}
    if stage == 1:
        base = json.loads((ROOT / "examples" / "perfsage_context_internal.json").read_text(encoding="utf-8"))
        top3 = deepcopy(base)
        while len(top3["root_causes"]) < 3:
            cause = deepcopy(top3["root_causes"][0])
            cause["root_cause_id"] += "-%d" % len(top3["root_causes"])
            cause["rank"] = len(top3["root_causes"]) + 1
            top3["root_causes"].append(cause)
        empty = deepcopy(base); empty["root_causes"] = []; empty.pop("fallback_root_cause", None)
        fallback = deepcopy(empty); fallback["fallback_root_cause"] = {"cause": "fallback", "source": "oss_fallback", "evidence": "display only"}
        validated = deepcopy(base); validated["root_causes"][0]["source"] = "codrax_validated"
        return {"cases": [{"case_id": "formal_top3", "perfsage_context": top3}, {"case_id": "empty", "perfsage_context": empty}, {"case_id": "fallback_only", "perfsage_context": fallback}, {"case_id": "codrax_validated", "perfsage_context": validated}], "cpu_load_unit": "ms", "structured_json_precedence": True}
    if stage == 2:
        return {"cases": [{"case_id": "formal_frame", "recommendation_count": 1}, {"case_id": "fallback_frame", "recommendation_count": 1, "status": "reference_only", "aggregated": False, "benefit_ms": 0}, {"case_id": "model_timeout", "recommendation_count": 1, "generation_source": "deterministic_pattern"}, {"case_id": "hierarchy_sort", "affected_frame_counts": [9, 4, 1]}], "html_generated": True, "browser_console_errors": 0}
    if stage == 3:
        ids = ["io", "thread_state", "lock", "binder", "function", "render_stage"]
        cases = [{"case_id": value, "statuses": ["available", "unsupported"]} for value in ids]
        cases.append({"case_id": "dedup", "statuses": ["available"], "duplicate_query_count": 2, "underlying_call_count": 1})
        return {"cases": cases, "batch_query_rounds": 1, "empty_is_only_negative": True}
    if stage == 4:
        categories = ["io_blocking", "lock_contention", "synchronous_binder", "priority_inversion", "gc_long_pause", "jit_compilation", "shader_compilation", "sleep_blocking", "cpu_scheduling_delay", "compute_supply_shortage", "phase_high_load", "gpu_long_task"]
        return {"category_mappings": [{"perfsage_category": value} for value in categories], "unknown_category_degrades": True, "pending_card_used_for_formal_output": False, "verified_card_regression_passed": True}
    if stage == 5:
        return {"cases": [{"result": "hit", "source_id": "s1", "relative_path": "a/A.java", "symbol": "A", "line": 1}, {"result": "not_found"}, {"result": "no_access"}], "persistent_index_reused": True, "source_body_exported": False}
    if stage == 6:
        return {"cases": [{"case_id": "internal_endpoint", "allowed": True}, {"case_id": "public_endpoint_rejected", "rejected_before_send": True}, {"case_id": "model_timeout", "report_generated": True}, {"case_id": "manifest_link", "html_manifest_id": "m1", "audit_manifest_id": "m1"}], "model_calls_per_version": 1, "sensitive_body_in_normal_log": False}
    return {"development_frame_count": 20, "heldout_frame_count": 10, "dataset_overlap_count": 0, "metrics": {"formal_output_rate": 1.0, "stability_rate": 1.0, "human_refinable_rate": 0.8, "fabricated_fact_count": 0, "fabricated_source_count": 0}, "priority_improvements": ["improve coverage"]}


if __name__ == "__main__":
    unittest.main()
