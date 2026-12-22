"""System-only operations use the real native report path without adding frames."""
import pytest

from test_native_cleanup_matching_sync import execute, frame


@pytest.mark.parametrize("platform,layer,marker", [
    ("harmony", "harmony", "H:[SCB]consumeEvent ENTER_RECENT"),
    ("guest", "host", "H:[SCB]consumeEvent ENTER_RECENT"),
    ("guest", "guest", "J<LAUNCHER_OPEN_ALL_APPS>"),
    ("aosp", "android", "J<LAUNCHER_OPEN_ALL_APPS>"),
])
@pytest.mark.parametrize("paired", [False, True])
def test_system_clock_without_application_frames(tmp_path, platform, layer, marker, paired):
    def frames(tid):
        return [frame(i, t, .007, tid=tid, platform="harmony" if platform == "harmony" else "aosp")
                for i, t in enumerate([1.01, 1.1, 1.2, 4.1], 1)]

    result = execute(tmp_path, frames(100), frames(300) if paired else None,
                     selected_platform=platform, application_name="com.example.app",
                     frame_cards=True, operation_windows=[(1, 1000000, 2000000), (2, 2000000, 3000000),
                                                          (3, 3000000, 4000000)],
                     target_calls=[(100, marker, 2., 2.01), (100, "UnrelatedLayout", 3.05, 3.1)])
    rows = result["analysis"]["user_operation_replays"]
    system, = [r for r in rows if r["stage_basis"] == "system_events"]
    assert system["side"] == "target" and str(system["operation_index"]) == "2"
    assert system["thread_id"] is None and not system["frames"] and not system["stages"]
    assert system["start_ns"] == 2000000000 and system["end_ns"] == 3000000000
    assert any(e[:3] == [0, "system_interaction", layer] for e in system["events"])
    assert not any(str(r["operation_index"]) == "3" for r in rows)
    assert len([r for r in rows if r["side"] == "target" and str(r["operation_index"]) == "1"]) == 1
