"""Joint phase alignment on generated traces, using the production native ABI."""
import pytest

from test_native_cleanup_matching_sync import execute, frame, match_for


@pytest.mark.parametrize("platform", ["guest", "aosp", "harmony"])
@pytest.mark.parametrize("gap_frames", [4, 26])
def test_single_gap_does_not_divide_continuous_drawing(tmp_path, platform, gap_frames):
    lane = "harmony" if platform == "harmony" else "aosp"

    def series(offset, interrupted):
        return [frame(offset + i, 1 + i * .01, .065 if i == 80 else .003, platform=lane)
                for i in range(500) if not (80 < i < 87 or interrupted and 203 < i <= 203 + gap_frames)]

    result = execute(tmp_path, series(100, True), series(900, False),
                     selected_platform=platform, application_name="com.example.app",
                     operation_windows=[(1, 1000000, 6100000)])
    doc, _, _ = match_for(result, 180)
    interval, = doc["drawing_stages"]
    assert len(interval["target"]) == len(interval["baseline"]) == 1


@pytest.mark.parametrize("reverse", [False, True])
def test_event_cluster_with_different_transition_rates(tmp_path, reverse):
    def series(first, fast):
        # Sparse opening, a burst spanning two events, then sustained drawing.
        times = [0, .38, .91]
        times += [1.03 + i * (.026 if fast else .05) for i in range(36 if fast else 18)]
        times += [(2.25 if fast else 2.05) + i / 60 for i in range(280)]
        return [frame(first+i, 1+t, .060 if i == 1 else .003) for i, t in enumerate(times)]

    events = [(100, "ActivityResume", 1.94, 1.941),
              (100, "MSG_WINDOW_FOCUS_CHANGED", 2.32, 2.321)]
    result = execute(tmp_path, series(100, reverse), series(900, not reverse),
                     selected_platform="guest", application_name="com.example.app",
                     target_calls=events, baseline_calls=events,
                     operation_windows=[(1, 1000000, 8000000)])
    doc, _, _ = match_for(result, 101)
    interval, = doc["drawing_stages"]
    for side, fast in (("target", reverse), ("baseline", not reverse)):
        opening, burst, stable = interval[side]
        assert opening[1] == burst[0] == 940000
        assert burst[1] == stable[0] == (2250000 if fast else 2050000)
        assert 0 < burst[3] < stable[3]
    assert [s[3] for s in interval["target"]] == [s[3] for s in interval["baseline"]]
