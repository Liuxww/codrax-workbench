import unittest
import json
from pathlib import Path

from jsonschema import validate

from perfsage.expert_playbooks import evaluate_expert_playbook
from perfsage.mechanism_interventions import (
    load_android16_interventions,
    resolve_android16_intervention,
)


class MechanismInterventionTest(unittest.TestCase):
    def test_catalog_is_versioned_and_has_unique_cards(self):
        cards = load_android16_interventions()
        self.assertGreaterEqual(len(cards), 10)
        self.assertEqual(len(cards), len({card["id"] for card in cards}))

    def test_bundled_cards_follow_the_published_contract(self):
        root = Path(__file__).resolve().parents[1]
        schema = json.loads(
            (root / "contracts" / "android-intervention-card.schema.json").read_text(encoding="utf-8")
        )
        payload = json.loads(
            (root / "src" / "perfsage" / "knowledge" / "android16_interventions.json").read_text(encoding="utf-8")
        )
        validate(instance=payload, schema=schema)

    def test_same_phase_category_selects_different_mechanisms(self):
        measure = resolve_android16_intervention(
            "phase_high_load",
            {"render_phase": "measure"},
            evidence=["UI_Measure requestLayout caused repeat measure"],
        )
        buffer_queue = resolve_android16_intervention(
            "phase_high_load",
            {"render_phase": "dequeue_buffer"},
            evidence=["dequeueBuffer"],
        )
        self.assertEqual("phase-measure-known-repeat", measure["intervention_id"])
        self.assertEqual("modify", measure["mode"])
        self.assertEqual("ui_frame_traversal", measure["mechanism"]["id"])
        self.assertEqual("phase-bufferqueue-backpressure", buffer_queue["intervention_id"])
        self.assertEqual("inspect", buffer_queue["mode"])
        self.assertEqual("bufferqueue_and_fence", buffer_queue["mechanism"]["id"])

    def test_same_io_root_cause_changes_from_inspect_to_modify_only_with_read_evidence(self):
        facts = {"io_files_available": True, "io_is_dominant": True}
        unknown = resolve_android16_intervention(
            "io_blocking", facts, context={"io_files": [{"path": "/data/x/state.bin", "count": 3}]}
        )
        read = resolve_android16_intervention(
            "io_blocking", facts,
            evidence=["FileInputStream open read state.bin"],
            context={"io_files": [{"path": "/data/x/state.bin", "count": 3}]},
        )
        self.assertEqual("io-read-write-semantics-unknown", unknown["intervention_id"])
        self.assertEqual("inspect", unknown["mode"])
        self.assertEqual("io-versioned-read-snapshot", read["intervention_id"])
        self.assertEqual("modify", read["mode"])

    def test_normal_message_queue_idle_is_an_explicit_non_optimization(self):
        decision = evaluate_expert_playbook(
            "sleep_blocking",
            {"top_blocking_thread": {"thread_name": "main", "sleep_time": 8, "caller": "nativePollOnce"}},
            ["nativePollOnce"],
        )
        selected = decision["mechanism_intervention"]
        self.assertEqual("sleep-message-queue-idle", selected["intervention_id"])
        self.assertEqual("abstain", selected["mode"])
        self.assertEqual([], selected["actions"])

    def test_shader_intervention_requires_discriminating_evidence(self):
        generic = resolve_android16_intervention(
            "shader_compilation", {"build_time_spirv_candidate": False, "finite_variant_set": False}
        )
        spirv = resolve_android16_intervention(
            "shader_compilation", {"build_time_spirv_candidate": True, "finite_variant_set": False},
            evidence=["shaderc_compile_into_spv"],
        )
        self.assertEqual("no_card", generic["status"])
        self.assertEqual("shader-build-time-spirv", spirv["intervention_id"])
        self.assertEqual("modify", spirv["mode"])

    def test_cpu_competitor_workloads_do_not_share_a_generic_supply_action(self):
        reclaim = resolve_android16_intervention(
            "cpu_scheduling_delay",
            {"competitor_facts_available": True, "top_competitor_workload": "memory_reclaim"},
        )
        runtime = resolve_android16_intervention(
            "cpu_scheduling_delay",
            {"competitor_facts_available": True, "top_competitor_workload": "runtime_compilation"},
        )
        self.assertEqual("cpu-competitor-memory-reclaim", reclaim["intervention_id"])
        self.assertIn("分配", " ".join(reclaim["actions"]))
        self.assertEqual("cpu-competitor-runtime-compilation", runtime["intervention_id"])
        self.assertIn("Profile", " ".join(runtime["actions"]))

    def test_gpu_and_supply_cards_require_their_actual_mechanism_fact(self):
        upload = resolve_android16_intervention(
            "gpu_long_task", {"gpu_mode": "resource_upload"}
        )
        supply = resolve_android16_intervention(
            "compute_supply_shortage",
            {"supply_comparison": "target_lower", "periodic_render_work": True},
        )
        self.assertEqual("gpu-resource-upload-batching", upload["intervention_id"])
        self.assertEqual("supply-periodic-render-contract", supply["intervention_id"])
        self.assertNotIn("固定优先级", " ".join(supply["actions"]))


if __name__ == "__main__":
    unittest.main()
