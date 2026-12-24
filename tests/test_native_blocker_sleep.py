"""Exclusive Sleep of a worker that wakes a frame, through the production ABI."""
import pytest

from perfsage.vnext.ledger_overview import project_heads
from test_native_frame_local_conclusion import trace
from test_native_frame_report_parity import _source, execute


@pytest.mark.parametrize("platform", ["guest", "aosp", "harmony"])
@pytest.mark.parametrize("source", ["idle", "worker", "missing", "split"])
def test_blocker_sleep(tmp_path, platform, source):
    path = trace(tmp_path / "worker.ftrace", runnable=True)
    data = path.read_text("utf8").replace("prev_state=R ==> next_comm=worker", "prev_state=S ==> next_comm=worker")
    if platform == "harmony":
        data = data.replace("Choreographer#doFrame ", "H:ReceiveVsync name:WM_100 now:1000000000 vsyncId:")
    # Two individually sub-threshold Sleeps reach exactly 5% together.
    sleeps = [(3, 5), (91, 94)] if source == "split" else [(3, 94)]
    events = []
    for start, end in sleeps:
        events.append(f"worker-200 (200) [000] .... 1.{start:03}000000: sched_switch: prev_comm=worker "
                      "prev_pid=200 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120")
        if source != "missing":
            emitter = "Other-300 (300)" if source == "worker" else "swapper-0 (0)"
            events.append(f"{emitter} [001] .... 1.{end:03}000000: sched_wakeup: "
                          "comm=worker pid=200 prio=120 success=1 target_cpu=0")
        events.append(f"swapper-0 (0) [000] .... 1.{end+1:03}000000: sched_switch: prev_comm=swapper "
                      "prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=worker next_pid=200 next_prio=120")
    events.append("worker-200 (200) [000] .... 1.097000000: sched_wakeup: "
                  "comm=com.example.app pid=100 prio=120 success=1 target_cpu=0")
    marker = "worker-200 (200) [000] .... 1.098000000:"
    path.write_text(data.replace(marker, "\n".join([*events, marker])), encoding="utf8")
    result = execute(tmp_path, [_source("s", path, platform="all")], platform)
    ledger, = [f["frame_attribution"] for f in result["findings"] if f.get("frame_attribution")]
    assert sum(ledger["totals_us"].values()) == ledger["duration_us"]
    assert sum(ledger["breakdown_us"]["sleep"].values()) == ledger["totals_us"]["sleep"] == 95_000
    parts = ledger["breakdown_us"]["sleep"]
    if source in ("missing", "worker"):
        assert "blocker_active_sleep" not in parts
        worker = next(w for w in ledger["entry_blockers"]["sleep"] if w["thread_id"] == 200)
        assert worker["delegated_us"] == (91_000 if source == "worker" else 0)
        return
    expected = 5_000 if source == "split" else 91_000
    assert parts.get("blocker_active_sleep") == expected, parts
    row, = [r for r in ledger["wait_rows"]["sleep"] if r["part"] == "blocker_active_sleep"]
    assert (row["waiting_thread_id"], row["thread_id"], row["impact_us"]) == (100, 200, expected)
    assert [r[3:5] for r in ledger["trace_ranges_us"] if r[1] == "active_sleep"] == [
        [1_000_000 + start * 1000, 1_000_000 + end * 1000] for start, end in sleeps]
    if source == "split":
        assert row["impact_us"] == ledger["impact_threshold_us"]
        return
    assert ledger["display_titles"]["sleep"] == "com.example.app被worker阻塞，主动休眠"
    card = {"target": {"frame_attribution": ledger}}
    project_heads([card])
    head = card["ledger_heads"]["single"]
    assert head["label"] == "同步等待·com.example.app被worker阻塞，主动休眠"
    assert head["impact_us"] == 91_000
