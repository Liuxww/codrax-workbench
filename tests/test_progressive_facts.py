import pytest

from perfsage.progressive_facts import (
    ProgressiveFactError, call_tree_features, canonicalize_dynamic_name,
    validate_wakeup_tree, wakeup_tree_features,
)


def test_dynamic_names_keep_raw_values_and_protect_semantic_numbers():
    result = canonicalize_dynamic_name("thread_12 prepare source with 300 GLES3")
    assert result["raw"] == "thread_12 prepare source with 300 GLES3"
    assert result["template"] == "thread_<instance> prepare source with <number> GLES3"
    assert [item["value"] for item in result["dynamic_tokens"]] == [12, 300]


def test_call_tree_features_preserve_paths_and_repeated_calls():
    payload = {
        "schema_version": "frame_call_tree/0.1",
        "threads": [{
            "thread_role": "main", "thread_id": 1, "thread_name": "main",
            "roots": [{
                "node_id": "r", "event_name": "doFrame", "start_time_us": 0,
                "duration_us": 500, "children": [
                    {"node_id": "a", "event_name": "prepare source with 300",
                     "start_time_us": 10, "duration_us": 100, "children": []},
                    {"node_id": "b", "event_name": "prepare source with 400",
                     "start_time_us": 120, "duration_us": 150, "children": []},
                ],
            }],
        }],
    }
    features = call_tree_features(payload)
    leaf = [item for item in features if item["path"][-1] == "prepare source with <number>"][0]
    assert leaf["count"] == 2
    assert leaf["total_duration_us"] == 250
    assert len(leaf["raw_examples"]) == 2


def test_wakeup_tree_uses_raw_scheduler_slices_and_keeps_repeated_nodes():
    payload = {"schema_version": "frame_wakeup_tree/0.1",
               "direction": "blocked_thread_to_upstream_dependency", "roots": [{
        "node_id": "root", "thread_id": 1, "thread_name": "main",
        "dependency_start_time_us": 0, "dependency_end_time_us": 400,
        "scheduler_slices": [{"state": "sleep", "start_time_us": 0, "duration_us": 400}],
        "children": [
            {"node_id": "w1", "thread_id": 2, "thread_name": "worker_1",
             "dependency_start_time_us": 20, "dependency_end_time_us": 120,
             "scheduler_slices": [{"state": "runnable", "start_time_us": 20, "duration_us": 100}],
             "children": []},
            {"node_id": "w2", "thread_id": 2, "thread_name": "worker_1",
             "dependency_start_time_us": 200, "dependency_end_time_us": 350,
             "scheduler_slices": [{"state": "running", "start_time_us": 200, "duration_us": 150}],
             "children": []},
        ],
    }]}
    features = wakeup_tree_features(payload)
    worker = [item for item in features if item["dependency_thread"] == "worker_<number>"][0]
    assert worker["occurrences"] == 2
    assert worker["dependency_duration_us"] == 250
    assert worker["scheduler_state_us"] == {"runnable": 100.0, "running": 150.0}


def test_wakeup_tree_rejects_overlapping_scheduler_slices():
    payload = {"schema_version": "frame_wakeup_tree/0.1",
               "direction": "blocked_thread_to_upstream_dependency", "roots": [{
        "node_id": "root", "thread_id": 1, "thread_name": "main",
        "dependency_start_time_us": 0, "dependency_end_time_us": 400,
        "scheduler_slices": [
            {"state": "sleep", "start_time_us": 0, "duration_us": 200},
            {"state": "running", "start_time_us": 100, "duration_us": 100},
        ], "children": [],
    }]}
    with pytest.raises(ProgressiveFactError, match="overlap"):
        validate_wakeup_tree(payload)


def test_tree_contract_rejects_missing_version_and_direction():
    with pytest.raises(ProgressiveFactError, match="schema_version"):
        call_tree_features({"threads": []})
    with pytest.raises(ProgressiveFactError, match="schema_version"):
        validate_wakeup_tree({"roots": []})
