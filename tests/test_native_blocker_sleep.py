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
        if source == "worker":
            assert "blocker_wakeup_unobserved" not in parts
            return
        assert parts["blocker_wakeup_unobserved"] == 92_000
        assert [r for r in ledger["trace_ranges_us"] if r[1] == "wakeup_unobserved"] == [
            ["sleep", "wakeup_unobserved", 200, 1_003_000, 1_095_000, 100]]
        card = {"target": {"frame_attribution": ledger}}
        project_heads([card])
        head = card["ledger_heads"]["single"]
        assert head["label"] == "同步等待·com.example.app被worker阻塞，未观测到下层唤醒"
        assert head["impact_us"] == 92_000
        assert "无法确认主动休眠" in head["evidence"]
        assert card["ledger_heads"]["difference"] is None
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


@pytest.mark.parametrize("baseline_gap", [True, False])
def test_missing_worker_wake_preserves_parent_wait_without_zero_baseline(tmp_path, baseline_gap):
    from perfsage.vnext.legacy_report_adapter import adapt
    from test_native_frame_difference import pair

    target = dict(duration=1.52974, work=[(1.001, 2.510, "H:InputMethodController::AttachWithTextConfig")],
                  switches=[(1.002, 100, 268, "S", 120), (1.003, 268, 300, "S", 120),
                            (2.503, 300, 268, "R", 120), (2.505112, 268, 100, "R", 120)])
    baseline = dict(duration=.04, switches=[(1.002, 100, 268, "S", 120),
                                             (1.003, 268, 300, "S", 120),
                                             (1.023, 300, 268, "R", 120),
                                             (1.025, 268, 100, "R", 120)] if baseline_gap else [])
    result, finding = pair(tmp_path, target, baseline)
    ledger = finding["frame_attribution"]
    assert ledger["impact_threshold_us"] == 76_487
    assert ledger["totals_us"]["sleep"] == 1_503_112
    assert ledger["breakdown_us"]["sleep"]["blocker_wakeup_unobserved"] == 1_500_000
    delta = finding["frame_attribution_difference"]
    assert sum(delta["totals_us"].values()) == delta["duration_us"]
    waits = [row for row in delta["wait_rows"]["sleep"] if row["part"] == "blocker_wakeup_unobserved"]
    card = next(item for item in adapt(result)["frame"]["items"] if item.get("baseline"))
    project_heads([card])
    single = card["ledger_heads"]["single"]
    assert single["impact_us"] == 1_500_000
    assert "AttachWithTextConfig被Worker阻塞，未观测到下层唤醒" in single["label"]
    if baseline_gap:
        change, = waits
        assert (change["target_us"], change["baseline_us"], change["impact_us"]) == (1_500_000, 20_000, 1_480_000)
        assert card["ledger_heads"]["difference"]["impact_us"] == 1_480_000
    else:
        assert not waits
        assert card["ledger_heads"]["difference"] is None


@pytest.mark.parametrize("platform", ["harmony", "guest", "aosp"])
@pytest.mark.parametrize("window", [None, 200])
def test_report_keeps_measured_blocker_when_only_its_last_run_is_visible(tmp_path, platform, window):
    import hashlib
    from perfsage import native_unit
    from perfsage.vnext.frame_card_records import prepare
    from perfsage.vnext.native_execution import _request
    from test_native_frame_difference import trace as frame_trace
    from test_native_parallel_1_sources_scopes import _config

    # TID 268 wakes the app after 1503.112 ms. Its last 2.112 ms of Running
    # must not hide the measured dependency or be counted a second time.
    path = tmp_path / "partial-worker.ftrace"
    frame_trace(path, platform=platform, duration=1.52974,
                work=[(1.001, 2.510, "H:InputMethodController::AttachWithTextConfig")],
                switches=[(1.002, 100, 300, "S", 120), (2.503, 300, 268, "R", 120),
                          (2.505112, 268, 100, "R", 120)])
    source = _source("s", path, platform="all", sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config = _config()
    config["frame_platform"] = platform
    manifest = dict(run_id="blocked", config=config, sources=[source], metrics=[], local_scopes=[], comparison_context={})
    request = _request(manifest, "blocked", "blocked", native_unit.implementation_identity(), output_profile="report")
    request.update(final_frame_results=True, frame_cards_only=True,
                   input_assets=[dict(source, cache_directory=str(tmp_path / "facts"))])
    if window:
        request["frame_fact_window_ms"] = window
    result = native_unit.execute(request)
    ledger, = [f["frame_attribution"] for f in result["analysis"]["findings"] if f.get("frame_attribution")]
    assert ledger["totals_us"]["sleep"] == 1_503_112
    assert ledger["breakdown_us"]["sleep"] == {"blocker_load": 2112, "blocker_unresolved": 1_501_000}
    assert sum(row["impact_us"] for row in ledger["wait_rows"]["sleep"]) == 1_503_112
    relation, = [r for r in ledger["wait_rows"]["sleep"] if r["part"] == "blocker_relation_only"]
    assert (relation["waiting_thread_id"], relation["thread_id"], relation["impact_us"]) == (100, 268, 1_501_000)
    card = next(r["frame_card"] for r in prepare(result, manifest)["analysis"]["findings"] if r.get("frame_card"))
    project_heads([card])
    head = card["ledger_heads"]["single"]
    assert head["label"].endswith("AttachWithTextConfig被Worker阻塞，阻塞线程根因待确认")
    assert head["impact_us"] == 1_501_000
    assert "无法确认阻塞线程自身的耗时原因" in head["evidence"]
    assert "主动休眠" not in head["label"]


@pytest.mark.parametrize("platform", ["aosp", "guest", "harmony"])
@pytest.mark.parametrize("peer,expected", [
    ("absent", 15000), ("hidden", 14000), ("short", 10000), ("equal", 0),
    ("missing_wake", None), ("same_worker_running", None), ("other_worker", 15000),
])
def test_measured_sleep_relation_needs_evidence_for_zero(tmp_path, platform, peer, expected):
    from test_native_frame_difference import trace as frame_trace, _native
    from test_native_parallel_1_sources_scopes import _config

    target, baseline = tmp_path / "target.ftrace", tmp_path / "baseline.ftrace"
    for path, duration, layout, other, wait in (
        (target, .055, .021, .011, .015),
        (baseline, .044, .005, .004, {"equal": .015, "hidden": .001}.get(peer, .005)),
    ):
        switches = [(1.024, 100, 300, "S", 120), (1.024 + wait, 300, 268, "R", 120),
                    (1.0245 + wait, 268, 100, "R", 120)]
        if path == baseline and peer == "absent":
            switches = []
        if path == baseline and peer in ("same_worker_running", "other_worker"):
            switches = [(1.024, 100, 268, "S", 120), (1.029, 268, 100, "R", 120)]
        start = 1.041 if path == target else 1.010
        frame_trace(path, platform=platform, duration=duration, frequency=[(.9, 2000)], switches=switches,
                    work=[(1.001, 1.001 + layout, "layout"), (start, start + other, "OtherWork")])
        text = path.read_text(encoding="utf8")
        if path == baseline and peer == "missing_wake":
            text = "".join(line for line in text.splitlines(True) if "sched_wakeup" not in line)
        if path == target or peer != "other_worker":
            text = text.replace("Worker", "pci ete rx")
        path.write_text(text, encoding="utf8")

    detection = dict(_config()["jank_detection"], frame_duration_ms=50)
    result = _native(tmp_path, target, baseline, config_overrides={"frame_platform": platform, "jank_detection": detection})
    frame = next(f for f in result["findings"] if f["side"] == "target")
    single = frame["frame_attribution"]
    relation, = [r for r in single["wait_rows"]["sleep"] if r["part"] == "blocker_relation_only"]
    assert (relation["thread_name"], relation["impact_us"]) == ("pci ete rx", 15000)
    delta = frame["frame_attribution_difference"]
    changes = [r for r in delta["wait_rows"]["sleep"] if r["part"] == "blocker_relation_only"]
    assert [r["impact_us"] for r in changes] == ([] if expected is None else [expected])
    assert sum(delta["totals_us"].values()) == delta["duration_us"]
    if expected is not None:
        assert (changes[0]["target_us"], changes[0]["baseline_us"]) == (15000, 15000 - expected)
    card = dict(target=frame, baseline=result["findings"][1], baseline_match={"matched": True})
    project_heads([card])
    if peer == "hidden":
        base = {"target": card["baseline"]}
        project_heads([base])
        assert all(key[-1] != "blocker_relation_only" for key in base["ledger_heads"]["single_keys"])
    keys = card["ledger_heads"]["difference_keys"]
    assert [i for i, key in enumerate(keys) if key[-1] == "blocker_relation_only"] == (
        [1] if expected else [])
