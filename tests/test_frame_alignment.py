from perfsage.frame_alignment import MonotoneFrameAligner


def frame(name, start, cost, running=2, runnable=1, display=True):
    return {
        "trace_path_id": "trace", "function_name": name, "kernel_time": start,
        "function_cost": cost, "is_display": display,
        "running_time": running, "runnable_time": runnable, "sleep_time": 0,
        "interrupt_sleep_time": 0, "io_cost": 0, "rt_running_time": 1,
        "rt_runnable_time": 0, "rt_sleep_time": 0, "rt_interrupt_sleep_time": 0,
    }


def test_alignment_preserves_sequence_when_target_inserts_a_frame():
    baseline = [frame("frame_1", 0, 10), frame("frame_2", 16000, 11), frame("frame_3", 32000, 12)]
    target = [frame("frame_1", 0, 10), frame("inserted", 8000, 35, runnable=12, display=False),
              frame("frame_2", 16000, 11), frame("frame_3", 32000, 12)]
    result = MonotoneFrameAligner().align(target, baseline)
    pairs = [(item["target_frame_key"], item["baseline_frame_key"]) for item in result["matches"]]
    assert pairs == [
        ("trace::frame_1", "trace::frame_1"),
        ("trace::frame_2", "trace::frame_2"),
        ("trace::frame_3", "trace::frame_3"),
    ]
    assert result["unmatched_target_frame_keys"] == ["trace::inserted"]


def test_alignment_is_deterministic_and_reports_explainable_reasons():
    rows = [frame("frame_1", 0, 10), frame("frame_2", 16000, 11)]
    first = MonotoneFrameAligner().align(rows, rows)
    second = MonotoneFrameAligner().align(rows, rows)
    assert first == second
    assert first["matches"][0]["quality"] == "high"
    assert "送显状态一致" in first["matches"][0]["reasons"]


def test_long_operation_uses_a_bounded_alignment_band():
    baseline = [frame("frame_%d" % index, index * 16667, 10 + index % 3)
                for index in range(1200)]
    target = baseline[:600] + [frame("extra_%d" % index, (600 + index) * 16667, 30,
                                           runnable=12, display=False) for index in range(5)] + baseline[600:]
    result = MonotoneFrameAligner(band_width=32).align(target, baseline)
    assert result["algorithm"]["name"] == "banded_monotone_global_alignment"
    assert result["algorithm"]["band_width"] < 64
    assert len(result["matches"]) == 1200
    assert len(result["unmatched_target_frame_keys"]) == 5


def test_lifecycle_occurrence_is_a_strong_explainable_anchor():
    target = [frame("target_a", 0, 10), frame("target_b", 16000, 10)]
    baseline = [frame("baseline_a", 0, 10), frame("baseline_b", 16000, 10)]
    target[0]["_lifecycle_anchor"] = ("resume", 1)
    target[1]["_lifecycle_anchor"] = ("resume", 2)
    baseline[0]["_lifecycle_anchor"] = ("resume", 1)
    baseline[1]["_lifecycle_anchor"] = ("resume", 2)
    result = MonotoneFrameAligner().align(target, baseline)
    assert all("生命周期阶段及顺序一致" in item["reasons"] for item in result["matches"])


def test_click_occurrence_and_relative_position_outweigh_duration_change():
    target = [frame("target_a", 10000, 40), frame("target_b", 26000, 8)]
    baseline = [frame("baseline_a", 10000, 8), frame("baseline_b", 26000, 40)]
    for rows in (target, baseline):
        rows[0]["_interaction_anchor"] = ("input", 1)
        rows[0]["_interaction_offset_us"] = 2000
        rows[1]["_interaction_anchor"] = ("input", 2)
        rows[1]["_interaction_offset_us"] = 2500
    result = MonotoneFrameAligner().align(target, baseline)
    assert [(item["target_index"], item["baseline_index"]) for item in result["matches"]] == [(0, 0), (1, 1)]
    assert all("输入事件类型及出现顺序一致" in item["reasons"] for item in result["matches"])


def test_existing_pair_is_a_strong_explainable_prior():
    target = [frame("target_a", 0, 80), frame("target_b", 16000, 5)]
    baseline = [frame("baseline_a", 0, 5), frame("baseline_b", 16000, 80)]
    target[0]["_prior_baseline_frame_key"] = "trace::baseline_a"
    result = MonotoneFrameAligner().align(target, baseline)
    pairs = {(item["target_frame_key"], item["baseline_frame_key"]): item for item in result["matches"]}
    assert ("trace::target_a", "trace::baseline_a") in pairs
    assert "已有匹配结果作为强先验" in pairs[("trace::target_a", "trace::baseline_a")]["reasons"]
