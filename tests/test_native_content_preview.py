"""Real native participants and original calls, never a synthetic Buffer slice."""
import hashlib

import pytest

from test_native_content_paths import content_trace, guest_fence_trace
from test_native_parallel_1_sources_scopes import _execute, _source


def source(path, identity="video"):
    return _source(identity, path, platform="guest", sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def no_frame_video_trace(path):
    from test_native_fence_window_boundaries import trace
    trace(path, fence_serial_delta=100)
    text = path.read_text(encoding="utf-8")
    text += "".join([
        "VideoOutput-102 (100) [102] .... 1.070000000: print: B|100|onFrameAvailable - SurfaceView[com.example.app/Activity]#13(f:0,a:1)\n",
        "VideoOutput-102 (100) [102] .... 1.071000000: print: B|100|ProducerSurfaceDelegator::QueueBuffer mSurfaceViewId: 2\n",
        "VideoOutput-102 (100) [102] .... 1.074000000: print: E\n",
        "VideoOutput-102 (100) [102] .... 1.075000000: print: E\n",
    ])
    import re
    lines = text.splitlines(True)
    lines.sort(key=lambda line: float(re.search(r" (\d+\.\d+):", line).group(1)))
    path.write_text("".join(lines), encoding="utf-8")
    return path


def functions(preview, tid):
    return [event for track in preview["tracks"] if track["kind"] == "slice" and track["thread_id"] == tid
            for event in track["events"]]


def assert_original_video(preview, identity="video"):
    events = functions(preview, 102)
    callback = next(e for e in events if "onFrameAvailable" in e["name"])
    queue = next(e for e in events if "QueueBuffer" in e["name"])
    assert queue["parent_event_id"] == callback["id"]
    assert queue["source_id"] == callback["source_id"] == identity
    assert queue["source_call_index"] != queue["source_line"]
    assert queue["refkind"] == "thread_function_index"
    assert queue["closed"] and not queue["open_end"]
    assert queue["original_start_ns"] < queue["original_end_ns"]
    assert len(events) <= 80
    assert len({t["thread_id"] for t in preview["tracks"]}) <= 8
    return events


@pytest.mark.parametrize("identity", ["video", "other-source"])
def test_ordinary_saved_content_proof_adds_real_video_stack(tmp_path, identity):
    path = content_trace(tmp_path / "video.ftrace")
    finding = _execute(tmp_path, [source(path, identity)], mode="jank_event_sync")["analysis"]["findings"][0]
    preview = finding["result"]["frame_trace_window"]
    assert_original_video(preview, identity)
    assert finding["content_submission_summaries"][0]["submitted_frame_count"] == 1
    assert finding["content_path_validation"]["presentation_claim"] is False
    assert preview["selection_events"]
    assert all(e["source_id"] == identity for t in preview["tracks"] for e in t["events"])
    assert finding["primary_conclusion"]["root_cause_id"] != "target_content_presented"


def test_no_content_path_does_not_add_video_participant(tmp_path):
    path = content_trace(tmp_path / "ordinary.ftrace", independent=False)
    finding = _execute(tmp_path, [source(path)], mode="jank_event_sync")["analysis"]["findings"][0]
    assert "content_path_validation" not in finding
    assert functions(finding["result"]["frame_trace_window"], 102) == []
    assert "content_preview_audit" not in finding["result"]["frame_trace_window"]


def test_window_keeps_only_producer_started_inside_half_open_scope(tmp_path):
    path = no_frame_video_trace(tmp_path / "window.ftrace")
    row = dict(row=2, source_id="video", kind="fence-gap", start_ms=1060, end_ms=1160,
               thread_id=100, application_name="com.example.app", platform="guest")
    window = _execute(tmp_path, [source(path)], kind="fence-gap", rows=[row])["analysis"]["window_calculations"][0]
    assert_original_video(window["raw_trace_window"])
    assert window["frame_decision"]["content_submission_summaries"][0]["submitted_frame_count"] == 1
    assert window["frame_decision"]["content_submission_summaries"][0]["presentation_claim"] is False
    assert window["frame_decision"]["kind"] == "no_frame"
    classification = window["native_window_conclusion"]
    assert classification["root_cause_id"] == "window_presentation"
    assert classification["summary"] == "应用未送显"
    assert "VideoOutput" in classification["reason"]
    assert window["conclusion"] == classification["summary"]
    assert classification["presentation_claim"] is classification["causal_claim"] is False
    assert classification["members"][0]["submitted_frame_count"] == 1
    assert classification["source_id"] == "video"
    row.update(start_ms=1072, row=3)
    outside = _execute(tmp_path / "outside", [source(path)], kind="fence-gap", rows=[row])["analysis"]["window_calculations"][0]
    assert outside["frame_decision"].get("content_submission_summaries", []) == []
    assert functions(outside["raw_trace_window"], 102) == []
    assert outside.get("native_window_conclusion", {}).get("root_cause_id") != "content_submission_observed"
    assert outside.get("native_window_conclusion", {}).get("summary") != "应用未送显"


def test_unrelated_process_submission_cannot_classify_selected_application(tmp_path):
    path = no_frame_video_trace(tmp_path / "foreign.ftrace")
    text = path.read_text(encoding="utf-8")
    text = "".join(line.replace(" (100) ", " (999) ").replace("B|100|", "B|999|")
                   if "VideoOutput-102 " in line else line for line in text.splitlines(True))
    path.write_text(text, encoding="utf-8")
    row = dict(row=2, source_id="video", kind="fence-gap", start_ms=1060, end_ms=1160,
               thread_id=100, application_name="com.example.app", platform="guest")
    window = _execute(tmp_path, [source(path)], kind="fence-gap", rows=[row])["analysis"]["window_calculations"][0]
    assert window["frame_decision"].get("content_submission_summaries", []) == []
    assert window.get("native_window_conclusion", {}).get("root_cause_id") != "content_submission_observed"
    assert window.get("native_window_conclusion", {}).get("summary") != "应用未送显"


def test_many_early_video_children_cannot_displace_real_submission(tmp_path):
    path = content_trace(tmp_path / "crowded.ftrace")
    text = path.read_text(encoding="utf-8")
    lines = []
    for n in range(100):
        a = 1020010000 + n * 5000
        lines += [f"VideoOutput-102 (100) [001] .... {a / 1e9:.9f}: print: B|100|work-{n}\n",
                  f"VideoOutput-102 (100) [001] .... {(a + 2000) / 1e9:.9f}: print: E\n"]
    text = text.replace("VideoOutput-102 (100) [000] .... 1.021000000", "".join(lines) + "VideoOutput-102 (100) [000] .... 1.021000000")
    path.write_text(text, encoding="utf-8")
    preview = _execute(tmp_path, [source(path)], mode="jank_event_sync")["analysis"]["findings"][0]["result"]["frame_trace_window"]
    assert_original_video(preview)
    track = next(t for t in preview["tracks"] if t["kind"] == "slice" and t["thread_id"] == 102)
    assert track["calls_truncated"] and preview["truncated"]


def test_more_than_eight_observed_producers_reports_omission(tmp_path):
    path = content_trace(tmp_path / "many-threads.ftrace")
    text = path.read_text(encoding="utf-8")
    original = "".join(line for line in text.splitlines(True) if "VideoOutput-102 " in line)
    additions = "".join(original.replace("VideoOutput-102 ", f"VideoOutput-{tid} ") for tid in range(103, 113))
    lines = (text + additions).splitlines(True)
    import re
    lines.sort(key=lambda line: float(re.search(r" (\d+\.\d+):", line).group(1)))
    path.write_text("".join(lines), encoding="utf-8")
    finding = _execute(tmp_path, [source(path)], mode="jank_event_sync")["analysis"]["findings"][0]
    preview = finding["result"]["frame_trace_window"]
    assert len({t["thread_id"] for t in preview["tracks"]}) <= 8
    assert preview["threads_truncated"] and preview["truncated"]
    assert preview["content_preview_audit"]["omitted_proof_count"] > 0
    assert len(finding["content_path_validation"]["paths"]) == 11


def test_same_tid_multiple_sources_preserves_preview_namespace(tmp_path):
    paths = [content_trace(tmp_path / (identity + ".ftrace")) for identity in ("A", "B")]
    findings = _execute(tmp_path, [source(path, identity) for identity, path in zip(("A", "B"), paths)],
                        mode="jank_event_sync")["analysis"]["findings"]
    assert len(findings) == 2
    for finding in findings:
        preview = finding["result"]["frame_trace_window"]
        assert_original_video(preview, finding["source_id"])


def test_raw_proof_marks_use_source_thread_and_saved_position_without_sql_rowid_alias():
    from perfsage.vnext.window_preview import project_window_preview
    event = dict(id="function:102:153", name="recorded", source_id="SQL", thread_id=102,
                 refkind="sqlite_row_id", source_call_index=1, source_row_id=153,
                 start_ms=0, end_ms=1)
    raw = dict(context_kind="requested_window_raw_facts", source_id="SQL", start_ns=1000000,
               end_ns=2000000, tracks=[dict(kind="slice", thread_key="102", thread_id=102,
                                          events=[event])], relations=[])
    proof = dict(thread_id=102, refkind="sqlite_row_id", source_call_index=1, source_line=153,
                 start_ns=1000000, end_ns=2000000)
    row = dict(window=dict(source_id="SQL", start_ms=1, end_ms=2),
               frame_decision=dict(observed_content_paths=[dict(producer=proof)]))
    marked = project_window_preview(row, raw)
    assert marked["selection_events"][0]["id"] == event["id"]
    proof["source_call_index"] = 153
    mismatch = project_window_preview(row, raw)
    assert not mismatch.get("selection_events")
    proof.update(source_call_index=1, source_id="other-source")
    foreign = project_window_preview(row, raw)
    assert not foreign.get("selection_events")
    assert "selection_events" not in raw


def test_cancelled_native_preview_recovers_without_partial_cached_participants(tmp_path):
    from perfsage import native_unit
    from perfsage.vnext.native_execution import _request
    from test_native_parallel_1_sources_scopes import _config
    path = content_trace(tmp_path / "cancel.ftrace")
    asset = source(path)
    manifest = dict(run_id="video-cancel", config=_config("jank_event_sync"), sources=[asset],
                    metrics=[], local_scopes=[], comparison_context={})
    request = _request(manifest, "video-cancel", "video-cancel", native_unit.implementation_identity())
    request["input_assets"] = [dict(asset, cache_directory=str(tmp_path / "facts"))]
    with pytest.raises(native_unit.NativeUnitCancelled):
        native_unit.execute(request, cancelled=lambda: True)
    first = native_unit.execute(request)["analysis"]["findings"][0]["result"]["frame_trace_window"]
    second = native_unit.execute(request)["analysis"]["findings"][0]["result"]["frame_trace_window"]
    assert_original_video(first)
    assert first == second


@pytest.mark.parametrize("valid_sequence", [True, False])
def test_prior_submission_classification_requires_exact_current_fence_batch(tmp_path, valid_sequence):
    path = guest_fence_trace(tmp_path / "prior.ftrace")
    if not valid_sequence:
        path.write_text(path.read_text(encoding="utf-8").replace("seq = 8.", "seq = 999."), encoding="utf-8")
    row = dict(row=2, source_id="video", kind="fence-gap", start_ms=1180, end_ms=1251,
               platform="guest", application_name="com.example.app", refresh_hz=15)
    window = _execute(tmp_path, [source(path)], kind="fence-gap", rows=[row])["analysis"]["window_calculations"][0]
    assert window["frame_decision"]["kind"] == "short_frames"
    assert window["frame_decision"].get("content_submission_summaries", []) == []
    classification = window.get("native_window_conclusion", {})
    if valid_sequence:
        assert classification["root_cause_id"] == "content_submission_observed"
        assert classification["conclusion_scope"] == "selected_application_prior_submission_linked_to_requested_fence_batch"
        assert classification["presentation_claim"] is classification["causal_claim"] is False
        member = classification["members"][0]
        assert member["submitted_frame_count"] == 0 and member["linked_prior_submission_count"] == 1
        assert member["submit_end_ns"] <= 1180000000
        assert member["producer_ref"]["source_call_index"] >= 0
        assert member["present_fence_ref"]["end_ns"] == 1250000000
        assert_original_video(window["raw_trace_window"])
    else:
        assert classification.get("root_cause_id") != "content_submission_observed"
