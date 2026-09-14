from perfsage.history_comparison import HistoricalComparisonAnalyzer
from perfsage.history_store import HistoryStore


def snapshot(version, costs, jank_count=0):
    common = {"test_version": version, "test_date": "2026-09-01", "app_name": "app",
              "test_scene_name": "打开详情", "test_scene_trial_id": "trial-1",
              "operation_ordinal": 1, "atom_scene_operation": "tap"}
    frames = [{**common, "trace_path_id": version, "function_name": "frame-%d" % index,
               "kernel_time": index * 16667, "function_cost": cost, "is_display": True}
              for index, cost in enumerate(costs)]
    return {"operations": [common], "frames": frames,
            "jank_frames": frames[:jank_count], "events": [], "trace_metadata": []}


def test_three_stable_history_snapshots_detect_current_sudden_shift(tmp_path):
    store = HistoryStore(tmp_path / "history.sqlite3")
    ids = [store.import_snapshot(snapshot("v%d" % i, [10, 11, 12]), label="v%d" % i)
           for i in range(1, 4)]
    current = {"target": snapshot("v4", [22, 24, 26], jank_count=3)}
    result = HistoricalComparisonAnalyzer(store, ids).analyze(current)
    case = next(item for item in result["issue_cases"]
                if item["metrics"]["metric"] == "median_frame_cost_ms")
    assert case["status"] == "suspected"
    assert case["metrics"]["history_median"] == 11
    assert case["metrics"]["current"] == 24
    assert "3 个历史快照" in case["why"]


def test_two_history_snapshots_do_not_claim_a_stable_historical_break(tmp_path):
    store = HistoryStore(tmp_path / "history.sqlite3")
    ids = [store.import_snapshot(snapshot("v%d" % i, [10, 11, 12])) for i in range(1, 3)]
    result = HistoricalComparisonAnalyzer(store, ids).analyze(
        {"target": snapshot("v3", [30, 30, 30])}
    )
    assert result["issue_cases"] == []
    assert result["diagnostics"]["status"] == "insufficient_history"


def test_gradual_history_increase_is_not_mislabeled_as_stable_baseline(tmp_path):
    store = HistoryStore(tmp_path / "history.sqlite3")
    ids = [store.import_snapshot(snapshot("v1", [10, 10, 10])),
           store.import_snapshot(snapshot("v2", [14, 14, 14])),
           store.import_snapshot(snapshot("v3", [18, 18, 18]))]
    result = HistoricalComparisonAnalyzer(store, ids).analyze(
        {"target": snapshot("v4", [20, 20, 20])}
    )
    assert not any(item["metrics"]["metric"] == "median_frame_cost_ms"
                   for item in result["issue_cases"])
