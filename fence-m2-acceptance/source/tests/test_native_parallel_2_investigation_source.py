"""Static linkage checks for the task-2 native behavior harness."""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BEHAVIOR = ROOT / "tests" / "native_parallel_2_investigation.cpp"


def test_native_behavior_harness_covers_task2_contracts():
    source = BEHAVIOR.read_text(encoding="utf-8")
    for scenario in (
        "assert_resource_contract",
        "assert_constraints_and_complete_finding",
        "assert_candidate_facts_are_emitted_when_model_is_disabled",
        "assert_budget_is_not_defaulted",
        "assert_absolute_and_relative_results_are_independent",
        "assert_multiple_mechanisms_keep_separate_support",
        "assert_startup_and_fence_scopes_share_the_frame_rules",
        "assert_incremental_profiles_and_identity",
        "assert_joint_cohort_is_recomputed",
    ):
        assert f"{scenario}();" in source

