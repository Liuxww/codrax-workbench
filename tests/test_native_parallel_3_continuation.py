"""Static contract checks for task 3's native continuation behavior source."""

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "native_parallel" / "3" / "continuation-chain.json"
BEHAVIOR = ROOT / "tests" / "native_parallel_3_continuation.cpp"


def test_synthetic_fixture_covers_exact_scope_and_incremental_grants():
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert fixture["schema"] == "native-parallel-3-fixture/1"
    assert fixture["root_scope_ns"] == [100, 300]
    assert fixture["exact_scopes_ns"] == [[100, 160], [240, 300]]
    assert fixture["thread_lifetimes"] == [
        {"tid": 10, "start_ns": 0, "end_ns": 200},
        {"tid": 10, "start_ns": 220, "end_ns": 400},
    ]
    assert fixture["continuation_grants"][:2] == [1, 1]
    assert fixture["expected"]["changed_snapshot_rejected"] is True


def test_native_behavior_source_names_required_resume_scenarios():
    source = BEHAVIOR.read_text(encoding="utf-8")
    for scenario in (
        "incremental_resume_matches_uninterrupted_and_grants_once",
        "cancellation_preserves_receipt_and_allows_same_grant_retry",
        "unselected_observation_retains_old_result",
        "changed_snapshot_and_non_exact_lifecycle_scopes_are_rejected",
        "same_tid_disjoint_lifetimes_are_persisted_as_exact_graphs",
        "no_frontier_cannot_be_granted_again",
    ):
        assert f"test_{scenario}" in source

