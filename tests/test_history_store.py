import sqlite3

import pytest

from perfsage.history_store import HistoryStore, HistoryStoreError


def snapshot(version="v1", cost=12):
    common = {"test_version": version, "test_date": "2026-09-01", "app_name": "app",
              "test_scene_name": "scene", "test_scene_trial_id": "trial-1",
              "operation_ordinal": 1}
    operation = {**common, "atom_scene_operation": "tap"}
    frame = {**common, "trace_path_id": "trace", "function_name": "frame-1",
             "kernel_time": 100, "function_cost": cost}
    return {"operations": [operation], "frames": [frame], "jank_frames": [],
            "events": [], "trace_metadata": []}


def test_snapshot_is_immutable_and_reimport_is_idempotent(tmp_path):
    store = HistoryStore(tmp_path / "history.sqlite3")
    first = store.import_snapshot(snapshot(), label="reference")
    second = store.import_snapshot(snapshot(), label="ignored duplicate label")
    changed = store.import_snapshot(snapshot(cost=13), label="same version different data")
    assert first == second
    assert changed != first
    assert store.load_snapshot(first)["frames"][0]["function_cost"] == 12
    assert len(store.list_datasets()) == 2


def test_selection_order_is_manual_and_selected_dataset_cannot_be_deleted(tmp_path):
    store = HistoryStore(tmp_path / "history.sqlite3")
    first = store.import_snapshot(snapshot("v1"))
    second = store.import_snapshot(snapshot("v2", 13))
    store.select_datasets([second, first])
    assert store.selected_dataset_ids() == [second, first]
    assert store.preview_delete_dataset(first)["can_delete"] is False
    with pytest.raises(HistoryStoreError, match="selected"):
        store.delete_dataset(first)


def test_delete_removes_only_exact_dataset_and_has_no_automatic_cleanup(tmp_path):
    path = tmp_path / "history.sqlite3"
    store = HistoryStore(path)
    first = store.import_snapshot(snapshot("v1"))
    second = store.import_snapshot(snapshot("v2", 13))
    result = store.delete_dataset(first)
    assert result["status"] == "deleted"
    assert [item["dataset_id"] for item in store.list_datasets()] == [second]
    with sqlite3.connect(str(path)) as connection:
        assert connection.execute("SELECT COUNT(*) FROM history_row WHERE dataset_id=?", (first,)).fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM history_dataset WHERE dataset_id=?", (second,)).fetchone()[0] == 1
