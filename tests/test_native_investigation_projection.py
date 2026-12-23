"""Production investigation before and after native card compaction."""
import hashlib

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_frame_difference import trace
from test_native_frame_matching_parity import _native
from test_native_parallel_1_sources_scopes import _config, _source


@pytest.fixture(autouse=True)
def marker_history(tmp_path, monkeypatch):
    monkeypatch.setenv("PERFSAGE_FRAME_MARKER_STATS", str(tmp_path / "markers.sqlite"))


@pytest.mark.parametrize("platform", ["aosp", "guest", "harmony"])
def test_standalone_absolute_audit_matches_independent_pair_validation(tmp_path, platform):
    target, base = tmp_path / "target.ftrace", tmp_path / "base.ftrace"
    trace(target, duration=.080, platform=platform, work=[(1.005, 1.032, "BusinessWork")])
    trace(base, duration=.032, platform=platform, work=[(1.005, 1.031, "BusinessWork")])
    config = dict(_config(), frame_platform=platform)
    config["jank_detection"]["frame_duration_ms"] = 50
    sources = [_source(side, path, side=side, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
               for side, path in (("target", target), ("baseline", base))]

    def investigate(selected):
        manifest = dict(run_id="audit", config=config, sources=selected, metrics=[],
                        local_scopes=[], comparison_context={})
        request = _request(manifest, "audit", "audit", native_unit.implementation_identity())
        request.update(frame_fact_window_ms=200, execution_slots=2, input_assets=[
            dict(s, cache_directory=str(tmp_path / "facts" / s["source_id"])) for s in selected])
        rows = native_unit.execute(request)["analysis"]["findings"]
        frame, = [row for row in rows if row["side"] == "target" and row.get("metric_kind") == "jank"]
        return frame

    standalone = investigate(sources[:1])
    paired = investigate(sources)
    assert paired["comparison"]["frame_match"]["status"] == "baseline_normal"
    assert standalone["states_ns"]["sleep"] == 0
    audit = standalone["validation_hypotheses"]
    assert audit and audit == paired["validation_hypotheses"]
    load, = audit
    assert load["root_cause_id"] == "function_load"
    if platform == "harmony":
        assert load["function"] == "H:ReceiveVsync name:WM_<number> now:<number> vsyncId:<number>"
        assert load["function_detail"]["exclusive_running_ns"] == 52_950_000
    else:
        assert load["function"] == "BusinessWork"
        assert load["function_detail"]["exclusive_running_ns"] == 27_000_000
    assert "scope_identity" not in load and "decision_audit" not in load
    assert standalone["hypotheses"][0]["scope_identity"] == standalone["scope_identity"]
    assert standalone["result"]["validation_hypotheses"] == audit


@pytest.mark.parametrize("platform", ["aosp", "guest", "harmony"])
@pytest.mark.parametrize("window", [None, 200])
def test_paired_candidates_reuse_only_the_matching_baseline(tmp_path, platform, window):
    target, base = tmp_path / "target.ftrace", tmp_path / "base.ftrace"
    trace(target, duration=.080, platform=platform, work=[(1.005, 1.030, "JSON.parse")])
    trace(base, duration=.032, platform=platform, work=[(1.005, 1.025, "JSON.parse")])
    sources = [
        _source(side, path, side=side, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        for side, path in (("target", target), ("baseline", base))
    ]
    config = dict(_config("frame_duration"), frame_platform=platform)
    if window:
        config.update(analysis_intensity="low", frame_fact_window_ms=window)
    manifest = dict(run_id="paired", config=config, sources=sources, metrics=[], local_scopes=[], comparison_context={})
    request = _request(manifest, "paired", "paired", native_unit.implementation_identity())
    if window:
        request["frame_fact_window_ms"] = window
    request["input_assets"] = [dict(s, cache_directory=str(tmp_path / "facts" / s["source_id"])) for s in sources]
    full = native_unit.execute(request)["analysis"]["findings"]
    request.update(output_profile="report", final_frame_results=True, frame_cards_only=True)
    direct = native_unit.execute(request)["analysis"]["findings"]
    with native_unit.execute_owned(dict(request, defer_frame_explanations=True)) as owned:
        deferred = owned.finalize_frames(manifest, lambda: False)["analysis"]["findings"]

    for side, kind, duration in (("target", "jank", 25_000_000), ("baseline", "jank_reference", 20_000_000)):
        projected = []
        for findings in (full, direct, deferred):
            frame, = [f for f in findings if f.get("side") == side and f.get("metric_kind") == kind]
            cause, = [c for c in frame["native_frame_explanations"] if c["root_cause_id"] == "json_parse"]
            assert cause["impact_duration_ns"] == duration
            assert "_card_context_calls" not in frame.get("native_frame_work_facts", {})
            assert "_card_preview" not in frame and "_card_preview" not in frame["result"]
            preview = frame["frame_trace_window"]
            assert preview["event_count"] > 0
            for track in preview["tracks"]:
                assert not {"_calls", "_start", "_end"}.intersection(track)
            assert frame["result"]["frame_trace_window"] == preview
            projected.append((frame["observation_id"], cause["evidence"], cause.get("trace_markers"), preview))
        assert projected[0] == projected[1] == projected[2]
        card, oracle = [
            next(f for f in findings if f.get("side") == side and f.get("metric_kind") == kind)
            for findings in (direct, deferred)
        ]
        assert "_paired_function_groups" not in card
        # The final envelope freezes the pre-explanation decision, whereas the
        # top-level verdict may be enriched. Compare each with its own oracle.
        for key in ("scope_identity", "hypotheses", "primary_conclusion", "completed_evidence_checks"):
            assert card.get(key) == oracle.get(key), key
        assert card["result"].get("primary_conclusion") == oracle["result"].get("primary_conclusion")
        for record in (card, card["result"]):
            assert "continuation" not in record and "dependency_continuation" not in record
        for cause in card["hypotheses"]:
            if "scope_identity" in cause:
                assert cause["scope_identity"] == card["scope_identity"]
        assert any(group["name"] == "JSON.parse" for group in card["functions"])
        assert all("start_ns" not in group and "end_ns" not in group for group in card["functions"])
        for key in ("functions", "validation_hypotheses", "resource_context", "frame_timeline", "source_status"):
            assert card["result"].get(key) == card.get(key), key
            assert oracle["result"].get(key) == oracle.get(key), key
            if key == "resource_context":
                # Each execution times its own contention query.
                for row in (card, oracle):
                    measurements = row[key].get("resource_measurements", {})
                    measurements.get("runnable_contention", {}).pop("elapsed_ns", None)
            assert card.get(key) == oracle.get(key), key
        if side == "target":
            assert card["comparison"]["investigation"] == oracle["comparison"]["investigation"]


@pytest.mark.parametrize("platform", ["aosp", "guest", "harmony"])
@pytest.mark.parametrize("second_worker", [200, 201], ids=["repeated", "ambiguous"])
def test_page_scheduler_preserves_cross_trace_preemptor_identity(tmp_path, platform, second_worker):
    from perfsage.report_frame_info import display_ledger
    from perfsage.vnext.frame_card_records import _page_ledger

    sources = []
    for side, duration, worker, first_end, second in (
        ("target", .080, 200, 1.006, second_worker),
        ("baseline", .040, 300, 1.004, 300),
    ):
        path = tmp_path / f"{side}.ftrace"
        # Only the first part of the first ready span overlaps the successor.
        # All workers share a name, but a second TID on one side breaks pairing.
        trace(path, duration=duration, platform=platform, switches=[
            (1.002, 100, worker, "R+", 99), (first_end, worker, 400, "S", 99),
            (1.009, 400, 100, "S", 99), (1.012, 100, second, "R+", 99),
            (1.014, second, 100, "S", 99),
        ])
        sources.append(_source(side, path, side=side, sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    config = dict(_config(), frame_platform=platform, analysis_intensity="low")
    config["jank_detection"]["frame_duration_ms"] = 50
    manifest = dict(run_id="switches", config=config, sources=sources, metrics=[],
                    local_scopes=[], comparison_context={})
    request = _request(manifest, "switches", "switches", native_unit.implementation_identity())
    request.update(output_profile="report", final_frame_results=True, frame_cards_only=True,
                   execution_slots=2, frame_fact_window_ms=200, input_assets=[
                       dict(s, cache_directory=str(tmp_path / "facts" / s["source_id"])) for s in sources])
    full = native_unit.execute(request)["analysis"]["findings"]
    page = native_unit.execute(dict(request, marker_learning_transport="native-frame-card-projection/1"))
    compact = page["analysis"]["findings"]
    assert [r["observation_id"] for r in compact] == [r["observation_id"] for r in full]
    for saved, original in zip(compact, full):
        if original.get("frame_attribution"):
            ledger = saved["frame_attribution"]
            assert "scheduler" not in ledger
            assert _page_ledger(ledger) == display_ledger(original["frame_attribution"])
        assert saved.get("frame_attribution_difference") == original.get("frame_attribution_difference")
    target, = [r for r in compact if r["side"] == "target" and r.get("metric_kind") == "jank"]
    assert target["comparison"]["frame_match"]["status"] == "baseline_normal"
    changes = target["frame_attribution_difference"]["preemptor_changes"]
    if second_worker != 200:
        assert not changes
    else:
        change, = changes
        assert (change["target"]["thread_id"], change["baseline"]["thread_id"]) == (200, 300)
        assert change["target_ready_us"] == change["baseline_ready_us"] == 9_000
        assert (change["target_us"], change["baseline_us"]) == (6_000, 4_000)


def test_preview_limit_keeps_equal_duration_calls_in_source_order(tmp_path):
    target, base = tmp_path / "target.ftrace", tmp_path / "base.ftrace"
    work = [(1.002 + i * .0003, 1.0022 + i * .0003, f"Chunk {i}") for i in range(85)]
    trace(target, duration=.080, work=work)
    trace(base, duration=.032, work=work)
    rows = _native(tmp_path, target, base, raw=True)["analysis"]["findings"]
    frame, = [f for f in rows if f.get("side") == "target" and f.get("metric_kind") == "jank"]
    preview = frame["frame_trace_window"]
    calls = [event for track in preview["tracks"] if track["thread_id"] == 100 and track["kind"] == "slice"
             for event in track["events"]]
    assert preview["truncated"] and len(calls) == 80
    chunks = [event["name"] for event in calls if event["name"].startswith("Chunk ")]
    assert chunks and chunks == [f"Chunk {i}" for i in range(len(chunks))]
    ids = {event["id"] for event in calls}
    assert all(event["parent_event_id"] is None or event["parent_event_id"] in ids for event in calls)


@pytest.mark.parametrize("platform", ["aosp", "guest", "harmony"])
def test_repeated_calls_keep_order_states_and_preview_references(tmp_path, platform):
    target, base = tmp_path / "target.ftrace", tmp_path / "base.ftrace"
    work = [(1.002, 1.004, "RepeatedWork"), (1.005, 1.007, "OtherWork"),
            (1.008, 1.014, "RepeatedWork")]
    trace(target, duration=.080, work=work, platform=platform)
    trace(base, duration=.032, work=work, platform=platform)
    rows = _native(tmp_path, target, base, raw=True,
                   config_overrides={"frame_platform": platform})["analysis"]["findings"]
    assert all("_frame_measurements" not in row for row in rows)
    frame, = [r for r in rows if r.get("side") == "target" and r.get("metric_kind") == "jank"]
    group, = [g for g in frame["functions"] if g["name"] == "RepeatedWork"]
    calls = [f for f in frame["native_frame_work_facts"]["functions"] if f["name"] == group["name"]]
    assert [f["start_ns"] for f in calls] == [1_002_000_000, 1_008_000_000]
    assert group["source_call_ids"] == [f["id"] for f in calls]
    assert group["measurement_complete"] and group["running_ns"] == 8_000_000
    for call in calls:
        assert call["thread_id"] == 100 and call["complete"] and call["marker_complete"]
        assert call["state_intervals_ns"]["running"] == [[call["start_ns"], call["end_ns"]]]
        assert call["states_ns"]["running"] == call["end_ns"] - call["start_ns"]
    preview = frame["frame_trace_window"]
    assert preview["event_count"] == sum(len(t["events"]) for t in preview["tracks"])
    tracks = [t for t in preview["tracks"] if t["thread_id"] == 100]
    assert all("states" not in t and "functions" not in t for t in tracks)
    events = [e for t in tracks if t["kind"] == "slice" for e in t["events"] if e["name"] == group["name"]]
    assert [e["source_call_index"] for e in events] == group["source_call_ids"]


def test_pair_keeps_worker_verdict_and_segment_count_without_exposing_private_rows(tmp_path):
    target, base = tmp_path / "target.ftrace", tmp_path / "base.ftrace"
    for path, duration, wake in ((target, .080, 1.035), (base, .040, 1.015)):
        trace(path, duration=duration, switches=[(1.005, 100, 200, "S", 120), (wake, 200, 100, "S", 120)],
              points=[(1.006, "print: B|100|WorkerTask", 200), (wake - .001, "print: E", 200)])
    detection = dict(_config()["jank_detection"], frame_duration_ms=60)
    rows = _native(tmp_path, target, base, raw=True,
                   config_overrides={"jank_detection": detection})["analysis"]["findings"]
    frame, = [r for r in rows if r.get("side") == "target" and r.get("metric_kind") == "jank"]
    sleep = frame["sleep_investigation"]
    worker = sleep["top_blocker"]["result"]
    ranked = next(r for r in sleep["blocker_ranking"] if r["thread_id"] == 200)
    observed = frame["comparison"]["investigation"]["local_observations"]
    detail = next(c["sleep_detail"] for c in observed if c["state"] == "sleep")
    assert detail["blocker_thread_id"] == 200 and detail["blocker_thread_name"] == "Worker"
    assert detail["sleep_segment_count"] == len(ranked["segment_contributions"]) == 1
    assert detail["contribution_ns"] == 30_000_000 and detail["baseline_contribution_ns"] == 10_000_000
    assert detail["blocker_state_observation"] == worker.get("blocker_state_observation")
    for key in ("mechanism", "status", "impact_duration_ns"):
        assert detail["root_cause"].get(key) == worker["primary_conclusion"].get(key)
    assert any(f["name"] == "WorkerTask" for f in worker["functions"])
    assert all("_frame_measurements" not in row for row in rows)


def test_direct_card_preserves_preframe_and_renderer_tail_evidence(tmp_path):
    from test_aosp16_native_p0 import tail_trace, target_frame

    path = tail_trace(tmp_path / "tail.ftrace")
    source = _source("p0", path, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config = dict(_config("frame_duration"), frame_platform="aosp")
    manifest = dict(run_id="p0", config=config, sources=[source], metrics=[], local_scopes=[], comparison_context={})
    request = _request(manifest, "p0", "p0", native_unit.implementation_identity())
    request["input_assets"] = [dict(source, cache_directory=str(tmp_path / "facts"))]
    full = target_frame(native_unit.execute(request)["analysis"])
    # The joint frame can already include the previous UI work and render
    # tail. Compare the two measured contributions across all three outputs.
    assert full["scope"]["do_frame_vsync_id"] == 42
    request.update(output_profile="report", final_frame_results=True, frame_cards_only=True)
    direct = target_frame(native_unit.execute(request)["analysis"])
    with native_unit.execute_owned(dict(request, defer_frame_explanations=True)) as owned:
        deferred = target_frame(owned.finalize_frames(manifest, lambda: False)["analysis"])
    assert "aosp_frame_context_components" not in direct
    assert "_card_context_calls" not in direct.get("native_frame_work_facts", {})
    for key in ("primary_conclusion", "hypotheses", "frame_trace_window", "native_frame_explanations",
                "native_frame_explanation_evidence", "completed_evidence_checks", "frame_attribution"):
        assert direct.get(key) == deferred.get(key), key
    for result in (full, direct, deferred):
        for mechanism, duration in (("json_parse", 35_000_000), ("shader_compile", 60_000_000)):
            cause, = [row for row in result["native_frame_explanations"] if row["root_cause_id"] == mechanism]
            assert cause["impact_duration_ns"] == duration


def test_direct_card_uses_renderers_own_sleep_graph(tmp_path):
    from test_native_frame_joint_analysis import execute, joint_supply_trace, selected

    path = joint_supply_trace(tmp_path / "render-sleep.ftrace")
    rows = path.read_text(encoding="utf8").splitlines(keepends=True)
    for start in (1.03, 1.63):
        rows.extend([
            f"RenderThread-101 (100) [001] .... {start:.9f}: sched_switch: prev_comm=RenderThread prev_pid=101 "
            "prev_prio=120 prev_state=S ==> next_comm=Worker next_pid=202 next_prio=120\n",
            f"Worker-202 (100) [001] .... {start+.015:.9f}: sched_wakeup: comm=RenderThread pid=101 "
            "prio=120 success=1 target_cpu=1\n",
            f"Worker-202 (100) [001] .... {start+.015:.9f}: sched_switch: prev_comm=Worker prev_pid=202 "
            "prev_prio=120 prev_state=S ==> next_comm=RenderThread next_pid=101 next_prio=120\n",
        ])
    rows.sort(key=lambda line: float(line.split(".... ")[1].split(":")[0]))
    path.write_text("".join(rows), encoding="utf8")
    outcome, manifest, request = execute(tmp_path, path, final=True)
    direct = selected(outcome["analysis"])
    with native_unit.execute_owned(dict(request, defer_frame_explanations=True)) as owned:
        deferred = selected(owned.finalize_frames(manifest, lambda: False)["analysis"])
    render = direct["frame_components"][0]["finding"]
    expected = deferred["frame_components"][0]["finding"]
    assert render["thread_id"] == 101
    assert render["sleep_investigation"]["top_blocker"]["thread_id"] == 202
    assert render["sleep_investigation"] == expected["sleep_investigation"]
    assert render["frame_trace_window"] == expected["frame_trace_window"]
    for envelope in (direct, direct["result"]):
        child = envelope["frame_components"][0]["finding"]
        assert "_card_preview" not in envelope and "_card_preview" not in child
        assert child["frame_trace_window"] == expected["frame_trace_window"]
    assert "_sleep_from_finding" not in render.get("native_frame_work_facts", {})
    assert "_card_context_calls" not in direct.get("native_frame_work_facts", {})
    assert direct["frame_trace_window"] == deferred["frame_trace_window"]
    assert direct.get("native_frame_explanations") == deferred.get("native_frame_explanations")
