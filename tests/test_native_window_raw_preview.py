"""Bounded requested-window facts through the actual native Fence entry."""
import hashlib
import re
import pytest
from test_native_fence_window_boundaries import trace
from test_native_parallel_1_sources_scopes import _execute, _source, _make_official_export


def run(tmp_path, *, source_id="raw", serial_delta=100, wake=False):
    path=trace(tmp_path/(source_id+".ftrace"),fence_serial_delta=serial_delta)
    if wake:
        rows=path.read_text(encoding="utf-8").splitlines(True)
        rows += [
            "com.example.app-100 (100) [100] .... 1.070000000: sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120\n",
            "RenderThread-101 (100) [101] .... 1.080000000: sched_wakeup: comm=com.example.app pid=100 prio=120 target_cpu=100\n",
            "com.example.app-100 (100) [100] .... 1.082000000: sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120\n",
        ]
        rows.sort(key=lambda line:float(re.search(r" (\d+\.\d+):",line).group(1)))
        path.write_text("".join(rows),encoding="utf-8")
    source=_source(source_id,path,platform="guest",sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row=dict(row=2,source_id=source_id,kind="fence-gap",start_ms=1060,end_ms=1160,
             thread_id=100,application_name="com.example.app",platform="guest")
    result=_execute(tmp_path,[source],kind="fence-gap",rows=[row])["analysis"]
    return result,result["window_calculations"][0]


def test_no_associated_frame_still_has_real_main_and_render_stack(tmp_path):
    analysis,window=run(tmp_path)
    assert window["frame_decision"]["candidate_frames"]==[]
    assert analysis["scope_findings"]==[]
    assert window["details"]==[]
    assert all("raw_trace_window" not in row for row in analysis.get("external_frame_resolution",[]))
    preview=window["raw_trace_window"]
    assert preview["context_kind"]=="requested_window_raw_facts"
    assert (preview["start_ns"],preview["end_ns"])==(1060000000,1160000000)
    tracks={t["thread_id"]:t for t in preview["tracks"] if t["kind"]=="slice"}
    assert {100,101}<=set(tracks)
    root=next(e for e in tracks[100]["events"] if "doFrame" in e["name"])
    child=next(e for e in tracks[100]["events"] if e["name"]=="shader_compile")
    assert child["parent_event_id"]==root["id"]
    assert root["original_start_ns"]==1055000000
    assert root["start_ns"]==1060000000 and root["clipped"] and root["closed"]
    assert preview["relations"]==[]
    assert all(e["source_id"]=="raw" and e["thread_id"]==t["thread_id"]
               for t in preview["tracks"] for e in t["events"])


def test_observed_wake_has_source_lines_and_real_state_anchors(tmp_path):
    _,window=run(tmp_path,wake=True)
    preview=window["raw_trace_window"]
    wake=next(e for e in preview["relations"] if e["target_thread"]=="100")
    assert wake["source_ns"]==1080000000 and wake["target_ns"]==1080000000
    assert wake["source_id"]=="raw" and wake["association"]=="recorded_sched_wakeup"
    assert wake["causal_claim"] is False
    assert len(wake["source_lines"])==2
    assert wake["target_anchor_status"]=="observed"
    assert any(e["id"]==wake["target_event_id"] for t in preview["tracks"] for e in t["events"])


def test_sql_row_id_and_store_position_are_kept_distinct(tmp_path):
    path=tmp_path/"facts.db";_make_official_export(path)
    source=_source("sql",path,format="openharmony_sys_export",platform="aosp",sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row=dict(row=2,source_id="sql",kind="fence-gap",start_ms=1000,end_ms=1100,
             thread_id=1000,application_name="com.example.app")
    window=_execute(tmp_path,[source],kind="fence-gap",rows=[row])["analysis"]["window_calculations"][0]
    slices=[e for t in window["raw_trace_window"]["tracks"] if t["kind"]=="slice" for e in t["events"]]
    child=next(e for e in slices if e["name"]=="measure")
    assert child["source_row_id"]==12
    assert child["source_call_index"]!=12
    assert child["refkind"]=="sqlite_row_id"
    assert child["source_id"]=="sql"


def test_many_recorded_calls_are_bounded_before_preview_materialization(tmp_path):
    path=tmp_path/"many.ftrace"
    lines=["com.example.app-100 (100) [000] .... 1.000000000: print: B|100|Choreographer#doFrame 1\n"]
    for i in range(500):
        a=1000001000+i*10000;b=a+5000
        lines += [f"com.example.app-100 (100) [000] .... {a/1e9:.9f}: print: B|100|work-{i}\n",
                  f"com.example.app-100 (100) [000] .... {b/1e9:.9f}: print: E\n"]
    lines += ["com.example.app-100 (100) [000] .... 1.010000000: print: E\n",
              "com.example.app-100 (100) [000] .... 1.020000000: print: C|100|tail|1\n"]
    path.write_text("".join(lines),encoding="utf-8")
    source=_source("many",path,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row=dict(row=2,source_id="many",kind="fence-gap",start_ms=1000,end_ms=1020,thread_id=100,application_name="com.example.app")
    window=_execute(tmp_path,[source],kind="fence-gap",rows=[row])["analysis"]["window_calculations"][0]
    raw=window["raw_trace_window"]
    assert raw["truncated"] and raw["status"]=="partial"
    assert all(len(t["events"])<= (80 if t["kind"]=="slice" else 180) for t in raw["tracks"])
    assert sum(len(t["events"]) for t in raw["tracks"] if t["kind"]=="slice")<=80


def test_same_thread_and_call_positions_remain_namespaced_between_sources(tmp_path):
    sources=[];rows=[]
    for number,source_id in enumerate(("A","B"),2):
        path=trace(tmp_path/(source_id+".ftrace"),fence_serial_delta=100)
        sources.append(_source(source_id,path,platform="guest",sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
        rows.append(dict(row=number,source_id=source_id,kind="fence-gap",start_ms=1060,end_ms=1160,
                         thread_id=100,application_name="com.example.app"))
    windows=_execute(tmp_path,sources,kind="fence-gap",rows=rows)["analysis"]["window_calculations"]
    assert len(windows)==2
    by_source={w["raw_trace_window"]["source_id"]:w["raw_trace_window"] for w in windows}
    assert set(by_source)=={"A","B"}
    for source_id,raw in by_source.items():
        assert all(e["source_id"]==source_id for t in raw["tracks"] for e in t["events"])
    assert {e["id"] for t in by_source["A"]["tracks"] for e in t["events"]} & {e["id"] for t in by_source["B"]["tracks"] for e in t["events"]}


def test_wake_overflow_has_explicit_relation_truncation(tmp_path):
    path=tmp_path/"wakes.ftrace"
    events=[]
    def event(ns,tid,text):
        name="com.example.app" if tid==100 else "RenderThread"
        events.append((ns,len(events),f"{name}-{tid} (100) [000] .... {ns/1e9:.9f}: {text}\n"))
    event(1000000000,100,"print: B|100|Choreographer#doFrame 1")
    event(1000000000,100,"sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120")
    for index in range(66):
        ns=1001000000+index*1000000
        event(ns,100,"sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=101 next_prio=120")
        event(ns+200000,101,"sched_wakeup: comm=com.example.app pid=100 prio=120 target_cpu=0")
        event(ns+400000,101,"sched_switch: prev_pid=101 prev_prio=120 prev_state=S ==> next_pid=100 next_prio=120")
    event(1100000000,100,"print: E")
    event(1101000000,100,"print: C|100|tail|1")
    path.write_text("".join(row[2] for row in sorted(events)),encoding="utf-8")
    source=_source("wakes",path,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row=dict(row=2,source_id="wakes",kind="fence-gap",start_ms=1000,end_ms=1100,thread_id=100,application_name="com.example.app")
    raw=_execute(tmp_path,[source],kind="fence-gap",rows=[row])["analysis"]["window_calculations"][0]["raw_trace_window"]
    assert len(raw["relations"])==64
    assert raw["relations_truncated"] and raw["status"]=="partial"


def test_unclosed_source_marker_is_an_explicit_gap_never_a_synthetic_function(tmp_path):
    path=tmp_path/"open.ftrace"
    path.write_text("\n".join([
        "com.example.app-100 (100) [000] .... 1.000000000: print: B|100|Choreographer#doFrame 1",
        "com.example.app-100 (100) [000] .... 1.010000000: print: E",
        "com.example.app-100 (100) [000] .... 1.015000000: print: B|100|recorded_open",
        "com.example.app-100 (100) [000] .... 1.020000000: print: C|100|tail|1",
    ])+"\n",encoding="utf-8")
    source=_source("open",path,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row=dict(row=2,source_id="open",kind="fence-gap",start_ms=1012,end_ms=1020,thread_id=100,application_name="com.example.app")
    raw=_execute(tmp_path,[source],kind="fence-gap",rows=[row])["analysis"]["window_calculations"][0]["raw_trace_window"]
    # The current Store intentionally omits unclosed ftrace calls, so preserve
    # that fact boundary instead of guessing an end from the user's window.
    assert not any(e["name"]=="recorded_open" for t in raw["tracks"] for e in t["events"])
    assert raw["source_open_marker_count"]==1
    assert raw["source_gap"]=="unclosed_source_markers_not_localized_in_fact_store"
    assert raw["status"]=="partial"


def test_trace_entry_does_not_emit_requested_fence_raw_previews(tmp_path):
    path=trace(tmp_path/"ordinary.ftrace")
    source=_source("ordinary",path,platform="guest",sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    analysis=_execute(tmp_path,[source],kind="trace")["analysis"]
    def visit(value):
        if isinstance(value,dict):
            assert "raw_trace_window" not in value
            for item in value.values():visit(item)
        elif isinstance(value,list):
            for item in value:visit(item)
    visit(analysis)


def test_external_waker_state_is_recorded_and_keeps_original_identity(tmp_path):
    path=trace(tmp_path/"external-waker.ftrace",fence_serial_delta=100)
    lines=path.read_text(encoding="utf-8").splitlines(True)
    lines += [
        "com.example.app-100 (100) [100] .... 1.070000000: sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120\n",
        "IPCWorker-200 (200) [200] .... 1.075000000: sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=200 next_prio=120\n",
        "IPCWorker-200 (200) [200] .... 1.080000000: sched_wakeup: comm=com.example.app pid=100 prio=120 target_cpu=100\n",
        "com.example.app-100 (100) [100] .... 1.082000000: sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120\n",
        "IPCWorker-200 (200) [200] .... 1.090000000: sched_switch: prev_pid=200 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120\n",
    ]
    lines.sort(key=lambda line:float(re.search(r" (\d+\.\d+):",line).group(1)))
    path.write_text("".join(lines),encoding="utf-8")
    source=_source("external",path,platform="guest",sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row=dict(row=2,source_id="external",kind="fence-gap",start_ms=1060,end_ms=1160,thread_id=100,application_name="com.example.app")
    raw=_execute(tmp_path,[source],kind="fence-gap",rows=[row])["analysis"]["window_calculations"][0]["raw_trace_window"]
    edge=next(e for e in raw["relations"] if e["source_thread"]=="200" and e["target_thread"]=="100")
    assert edge["source_anchor_status"]=="observed"
    saved=next(e for t in raw["tracks"] for e in t["events"] if e["id"]==edge["source_event_id"])
    assert saved["source_id"]=="external" and saved["thread_id"]==200
    assert saved["refkind"]=="state_index" and saved["source_state_index"]>=0
    assert saved["original_start_ns"]==1075000000 and saved["original_end_ns"]==1090000000
    assert len(saved["source_lines"])==2
    assert not any(e["name"]=="unknown" for t in raw["tracks"] for e in t["events"])
