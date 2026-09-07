from perfsage.optimization_policy import policy_metadata, strategy_preference
from perfsage.solution_mining import BATCH_SYSTEM_PROMPT
from perfsage.expert_playbooks import _score_matching_branches


def test_preference_is_explicit_not_keyword_based():
    assert strategy_preference("eliminate_repeated_measure_passes")[0] == 0
    assert strategy_preference("repair_profile_packaging_and_compilation")[0] == 1
    assert strategy_preference("restore_running_supply_to_baseline_boundary")[0] == 3
    assert strategy_preference("remove_unknown_normal_business") == (2, "unclassified")
    assert policy_metadata("fix_artifact_miss_or_rebuild")["power_effect"] == "unverified"


def test_generation_requires_specific_evidence_and_tradeoffs():
    for text in ("不必要的证据", "不能泛化为降低负载", "不代表减少总工作", "资源重分配"):
        assert text in BATCH_SYSTEM_PROMPT


def test_equal_evidence_prefers_work_elimination():
    branches = [
        {"id": "supply", "when": {}, "code_strategy": "restore_running_supply_to_baseline_boundary"},
        {"id": "work", "when": {}, "code_strategy": "eliminate_repeated_measure_passes"},
    ]
    ranked = _score_matching_branches(branches, {}, [], [])
    assert ranked[0][0]["id"] == "work"
    branches[0]["recommendation_status"] = "confirmed"
    assert _score_matching_branches(branches, {}, [], [])[0][0]["id"] == "supply"
