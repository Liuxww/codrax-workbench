"""General coverage and ordered alignment using native production requests."""
import pytest

from test_native_cleanup_matching_sync import execute, frame, match_for


@pytest.mark.parametrize("platform", ["guest", "aosp", "harmony"])
@pytest.mark.parametrize("peer", ["continuous", "same_pause", "truncated"])
def test_coverage_is_required_before_blocking_an_internal_gap(tmp_path, platform, peer):
    lane = "harmony" if platform == "harmony" else "aosp"

    def series(first, sparse, count):
        rows = []
        for i in range(count):
            if sparse and 60 <= i < 100 and i % 10:
                continue
            if not sparse and i in (81, 82):
                continue
            rows.append(frame(first+i, 1+i*.025, .065 if i == 80 else .003, platform=lane))
        return rows

    result = execute(tmp_path, series(100, True, 161),
                     series(400, peer == "same_pause", 74 if peer == "truncated" else 161),
                     selected_platform=platform, application_name="com.example.app",
                     operation_windows=[(1, 1000000, 5100000)])
    doc, row, ref = match_for(result, 180)
    blocked = [s for span in doc["drawing_stages"] for s in span["target"] if s[4]]
    if peer == "continuous":
        assert ref is None and row["route_reason"] == "operation_behavior_mismatch"
        assert len(blocked) == 1 and blocked[0][0] <= 2000000 < blocked[0][1]
    else:
        assert not blocked
        if peer == "same_pause":
            assert ref["frame_identity"] == 480


@pytest.mark.parametrize("platform", ["guest", "aosp", "harmony"])
def test_shared_restart_stays_on_same_side_of_density_boundary(tmp_path, platform):
    lane = "harmony" if platform == "harmony" else "aosp"

    def series(first, restart):
        times = [0, .11, restart-.38, restart, restart+.055, restart+.08]
        times.extend(restart+.10+i*.016 for i in range(69))
        return [frame(first+i, 1+t, {2: .35, 3: .051}.get(i, .003),
                      ("DrawContent",), platform=lane) for i, t in enumerate(times)]

    resume = "H:JsUIAbility::OnForeground" if lane == "harmony" else "ActivityResume"
    focus = "H:JsUIAbility::OnForeground" if lane == "harmony" else "MSG_WINDOW_FOCUS_CHANGED"
    result = execute(tmp_path, series(100, .85), series(400, .68),
                     selected_platform=platform, application_name="com.example.app",
                     target_calls=[(100, resume, 1.21, 1.211), (100, focus, 1.94, 1.941)],
                     baseline_calls=[(100, resume, 1.21, 1.211), (100, focus, 1.77, 1.771)],
                     operation_windows=[(1, 1000000, 3300000)])
    doc, _, ref = match_for(result, 103)
    span, = doc["drawing_stages"]
    assert span["target"][1][0] == 850000
    assert span["baseline"][1][0] == 680000
    assert ref and ref["frame_identity"] == 403


@pytest.mark.parametrize("platform", ["guest", "aosp", "harmony"])
@pytest.mark.parametrize("pause", [False, True])
def test_short_event_keeps_continuous_drawing_together(tmp_path, platform, pause):
    lane = "harmony" if platform == "harmony" else "aosp"
    resume = "H:JsUIAbility::OnForeground" if lane == "harmony" else "ActivityResume"
    focus = "H:JsUIAbility::OnForeground" if lane == "harmony" else "MSG_WINDOW_FOCUS_CHANGED"
    events = [(100, resume, 1.15, 1.151), (100, focus, 1.69, 1.691)]

    def series(first, initial):
        times = [.02*i for i in range(initial)]
        times.extend(.21+.02*i for i in range(9))
        times.extend(.45+.1*i for i in range(7) if not pause or i >= 2)
        return [frame(first+i, 1+t, .06 if i == len(times)-2 else .004, platform=lane)
                for i, t in enumerate(times)]

    target_rows = series(100, 3)
    result = execute(tmp_path, target_rows, series(400, 8),
                     selected_platform=platform, application_name="com.example.app",
                     target_calls=events, baseline_calls=events,
                     operation_windows=[(1, 1000000, 2400000)])
    doc, _, _ = match_for(result, target_rows[-2][2])
    span, = doc["drawing_stages"]
    if pause:
        assert len(span["baseline"]) > 1
    else:
        target, = span["target"]
        baseline, = span["baseline"]
        assert target[3] == baseline[3] > 0
