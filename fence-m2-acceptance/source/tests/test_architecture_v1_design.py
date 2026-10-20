"""Static target-design checks; not runtime or performance acceptance."""
import json
import re
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1] / "docs" / "architecture-v1"
MODEL = json.loads((ROOT / "uml-model.json").read_text(encoding="utf-8"))
ACCEPTANCE = json.loads((ROOT / "acceptance-cases.json").read_text(encoding="utf-8"))
PROFILE = json.loads((ROOT / "performance-profile.json").read_text(encoding="utf-8"))
CASES = {row["id"]: row for row in ACCEPTANCE["cases"]}


def test_same_contract_revision():
    assert MODEL["contract_revision"] == ACCEPTANCE["contract_revision"]
    assert MODEL["status"] == "target-design-review"
    assert "not production test results" in ACCEPTANCE["scope"]


@pytest.mark.parametrize("requirement", ACCEPTANCE["requirements"], ids=lambda r: r["id"])
def test_requirements_have_model_contract_and_acceptance_cases(requirement):
    members = []
    for name in requirement["classes"]:
        assert name in MODEL["classes"]
        members.extend(MODEL["classes"][name]["members"])
    for token in requirement["required_members"]:
        assert any(re.search(r"\b" + re.escape(token) + r"\b", member) for member in members)
    assert any(row["requirement"] == requirement["id"] for row in ACCEPTANCE["cases"])


def test_view_references_and_interface_realizations():
    assert len({v["id"] for v in MODEL["views"]}) == len(MODEL["views"])
    for view in MODEL["views"]:
        assert len(set(view["nodes"])) == len(view["nodes"])
        assert set(view["nodes"]) <= set(MODEL["classes"])
        for source, target, kind, _ in view["edges"]:
            assert source in view["nodes"] and target in view["nodes"]
            if kind == "realization":
                assert MODEL["classes"][target]["kind"] == "interface"
                assert set(MODEL["classes"][target]["members"]) <= set(MODEL["classes"][source]["members"])


def test_scenarios_are_unique_and_explicitly_not_runtime_results():
    assert len(CASES) == len(ACCEPTANCE["cases"])
    for case in CASES.values():
        assert case["status"] == "implementation_acceptance_spec"
        assert case["input"] and case["expected"]


def test_measurement_completeness_scenarios():
    assert CASES["M01"]["expected"]["improvement"] == 10
    assert CASES["M01"]["expected"]["baseline_detection_required"]
    assert not CASES["M01"]["expected"]["baseline_deep_required"]
    assert CASES["M03"]["expected"]["net_delta"] is None
    assert not CASES["M03"]["expected"]["complete_net_delta"]


def test_resource_and_budget_scenarios_are_separate():
    assert CASES["B02"]["expected"]["grants"] == 1
    assert CASES["B02"]["expected"]["attempt_cpu_accounted_separately"]
    assert not CASES["L01"]["expected"]["cpu_capacity_reusable"]
    assert CASES["L02"]["expected"]["resident_grant_bytes"] > 0
    assert not CASES["L03"]["expected"]["admit_next"]


def test_publication_and_snapshot_scenarios():
    assert CASES["S01"]["expected"]["authority"] == "postgresql"
    assert CASES["S01"]["expected"]["republish_count"] == 0
    assert not CASES["S02"]["expected"]["publish_allowed"]
    assert CASES["S03"]["expected"]["unit_asset_retained"]
    assert CASES["S04"]["expected"]["task_status"] == "completed"
    assert CASES["H01"]["expected"]["count_at_snapshot"] == 1
    assert CASES["H02"]["expected"]["count_at_snapshot"] == 2
    expected = CASES["H03"]["expected"]
    assert expected["report_snapshot"] == expected["chart_snapshot"] == expected["export_snapshot"]


def test_causal_independence_and_evolution_scenarios():
    assert not CASES["V01"]["expected"]["mechanism_supported"]
    assert not CASES["V05"]["expected"]["compare_allowed"]
    assert not CASES["E01"]["expected"]["release_allowed"]
    assert not CASES["E03"]["expected"]["improvement_proven"]
    assert CASES["C01"]["expected"]["app_code_allowed"]
    assert not CASES["C01"]["expected"]["rs_code_supported"]


def test_user_performance_targets_and_time_boundary():
    assert PROFILE["scale"]["nominal_total_traces"] == 4000
    assert PROFILE["scale"]["target_traces"] + PROFILE["scale"]["baseline_traces"] == 4000
    assert PROFILE["targets"]["single_machine_max_seconds"] == 8 * 3600
    assert PROFILE["targets"]["distributed_ideal_max_seconds"] == 4 * 3600
    assert PROFILE["targets"]["distributed_aspirational_seconds"] == 2 * 3600
    assert PROFILE["timing"]["start"] == "task_accepted"
    assert "queue" in PROFILE["timing"]["include"]
    assert "report_publication" in PROFILE["timing"]["include"]
    assert PROFILE["status"] == "business_time_targets_confirmed_environment_pending"
    assert PROFILE["environment"]["single_machine_hardware"] is None
    assert not CASES["F02"]["expected"]["single_machine_pass"]


def test_worker_loss_is_not_user_cancellation_or_invalid_input():
    assert not CASES["D01"]["expected"]["task_auto_cancel"]
    assert CASES["D01"]["expected"]["retry_only_uncommitted"]
    assert CASES["D02"]["expected"]["classification"] == "worker_lost"
    assert not CASES["D02"]["expected"]["invalid_trace"]
