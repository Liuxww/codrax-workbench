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
    # Serial-mismatch fixture proves only the saved wait boundary at 1.050s;
    # its earlier composition is not an identified boundary seed.
    assert (preview["start_ns"],preview["end_ns"])==(1050000000,1160000000)
    assert (preview["analysis_range"]["start_ns"],preview["analysis_range"]["end_ns"])==(1060000000,1160000000)
    assert preview["display_range"]["start_ns"]==preview["start_ns"]
    tracks={t["thread_id"]:t for t in preview["tracks"] if t["kind"]=="slice"}
    assert {100,101}<=set(tracks)
    root=next(e for e in tracks[100]["events"] if "doFrame" in e["name"])
    child=next(e for e in tracks[100]["events"] if e["name"]=="shader_compile")
    assert child["parent_event_id"]==root["id"]
    assert root["original_start_ns"]==1055000000
    assert root["start_ns"]==1055000000 and not root["clipped"] and root["closed"]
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
    assert raw["start_ns"]==1012000000  # no closed key seed: no invented prefix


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


def _crowded_window(tmp_path,source_id="crowded",*,other_process=False):
    path=trace(tmp_path/(source_id+".ftrace"),fence_serial_delta=100)
    rows=path.read_text(encoding="utf-8").splitlines(True)
    def call(tid,name,a,b,pid=100,comm=None):
        comm=comm or ("com.example.app" if tid==100 else "RenderThread")
        rows.extend([f"{comm}-{tid} ({pid}) [{tid:03}] .... {a:.9f}: print: B|{pid}|{name}\n",
                     f"{comm}-{tid} ({pid}) [{tid:03}] .... {b:.9f}: print: E\n"])
    # Both initial envelopes contain more children than the display budget.
    # A later independent main/draw pair must survive as real observed work.
    for i in range(140):
        a=1.061+i*0.00015
        call(100,f"main-child-{i}",a,a+0.00005)
        call(101,f"render-child-{i}",a+0.00006,a+0.00010)
    call(100,"Choreographer#doFrame 77",1.110,1.119)
    call(100,"second-frame-child",1.111,1.112)
    call(101,"DrawFrames 77",1.113,1.118)
    if other_process:call(999,"DrawFrames 77",1.113,1.118,pid=999,comm="RenderThread")
    rows.sort(key=lambda line:float(re.search(r" (\d+\.\d+):",line).group(1)))
    path.write_text("".join(rows),encoding="utf-8")
    source=_source(source_id,path,platform="guest",sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row=dict(row=2,source_id=source_id,kind="fence-gap",start_ms=1060,end_ms=1160,
             thread_id=100,application_name="com.example.app")
    return source,row


def test_later_main_and_render_frames_survive_front_loaded_children(tmp_path):
    source,row=_crowded_window(tmp_path,other_process=True)
    analysis=_execute(tmp_path,[source],kind="fence-gap",rows=[row])["analysis"]
    window=analysis["window_calculations"][0];raw=window["raw_trace_window"]
    assert window["frame_decision"]["kind"]=="no_frame"
    assert window["frame_decision"]["candidate_frames"]==[] and window["details"]==[]
    tracks={t["thread_id"]:t for t in raw["tracks"] if t["kind"]=="slice"}
    assert 999 not in tracks
    assert {"Choreographer#doFrame 42","Choreographer#doFrame 77"}<=set(e["name"] for e in tracks[100]["events"])
    assert {"DrawFrames 42","DrawFrames 77"}<=set(e["name"] for e in tracks[101]["events"])
    for tid in (100,101):
        track=tracks[tid];assert len(track["events"])<=80
        assert track["calls_truncated"] and track["context_coverage"]=="partial_not_evidence_of_absence"
        assert track["pinned_call_count"]>=2
        ids={e["id"] for e in track["events"]}
        assert all(e["parent_event_id"] is None or e["parent_event_id"] in ids for e in track["events"])
    observed=raw["window_application_observations"]
    assert observed["domain"]=="requested_window" and not observed["presentation_claim"]
    assert {x["frame_identity"] for x in observed["items"]}=={42,77}
    assert all(x["association"]=="temporal_overlap_only" and not x["fence_causal_claim"] for x in observed["items"])


def test_crowded_frame_seeds_do_not_cross_sources(tmp_path):
    pairs=[_crowded_window(tmp_path,name) for name in ("seed-A","seed-B")]
    analysis=_execute(tmp_path,[p[0] for p in pairs],kind="fence-gap",rows=[dict(p[1],row=i+2) for i,p in enumerate(pairs)])["analysis"]
    for window in analysis["window_calculations"]:
        raw=window["raw_trace_window"];sid=raw["source_id"]
        assert all(e["source_id"]==sid for t in raw["tracks"] for e in t["events"])
        assert all(e["source_id"]==sid for e in raw["window_application_observations"]["items"])


def test_draw_after_selected_composition_stays_unassociated(tmp_path):
    # Raw drawing is present, but the next actual composition after drawing is
    # outside this selected bracket. No time-nearest or matching-name fallback.
    path=trace(tmp_path/"outside-cycle.ftrace")
    rows=path.read_text(encoding="utf-8").splitlines(True)
    for index,line in enumerate(rows):
        if "H:CommitLayers " in line:rows[index]=line.replace("H:CommitLayers ","H:CommitLayers rate:90,")
    path.write_text("".join(rows),encoding="utf-8")
    source=_source("outside",path,platform="guest",sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row=dict(row=2,source_id="outside",kind="fence-gap",start_ms=1060,end_ms=1100,thread_id=100,application_name="com.example.app")
    window=_execute(tmp_path,[source],kind="fence-gap",rows=[row])["analysis"]["window_calculations"][0]
    assert window["frame_decision"]["candidate_frames"]==[]
    assert window["frame_decision"]["frame_match_paths"]==[]
    observed=window["raw_trace_window"]["window_application_observations"]
    assert observed["items"] and all(not x["presentation_claim"] for x in observed["items"])


def test_33ms_wait_return_and_90hz_marker_do_not_become_30hz_claim(tmp_path):
    path=trace(tmp_path/"different-rate-domains.ftrace")
    rows=[]
    for line in path.read_text(encoding="utf-8").splitlines(True):
        stamp=float(re.search(r" (\d+\.\d+):",line).group(1))
        if 1.12<=stamp<=1.14001:
            value=1.07+(stamp-1.12)*0.5
            line=re.sub(r" (\d+\.\d+):",lambda _:f" {value:.9f}:",line)
        elif 1.15<=stamp<=1.153:
            value=1.083284+(stamp-1.15)
            line=re.sub(r" (\d+\.\d+):",lambda _:f" {value:.9f}:",line)
        line=line.replace("PresentFence_0 5","PresentFence_0 2")
        if "H:CommitLayers " in line:line=line.replace("H:CommitLayers ","H:CommitLayers rate:90,")
        rows.append(line)
    rows.sort(key=lambda line:float(re.search(r" (\d+\.\d+):",line).group(1)))
    path.write_text("".join(rows),encoding="utf-8")
    source=_source("rate-domains",path,platform="guest",sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row=dict(row=2,source_id="rate-domains",kind="fence-gap",start_ms=1060,end_ms=1100,thread_id=100,application_name="com.example.app")
    window=_execute(tmp_path,[source],kind="fence-gap",rows=[row])["analysis"]["window_calculations"][0]
    decision=window["frame_decision"];raw=window["raw_trace_window"]
    assert decision["present_fence_gap"]["duration_ns"]==33284000
    assert decision["present_fence_gap"]["timestamp_semantics"]=="wait_return_upper_bound"
    assert decision["refresh_period_ns"]==16666667 and decision["threshold_ns"]==33333334
    assert decision["kind"]=="no_frame" and decision["candidate_frames"]==[]
    assert any("rate:90" in e["name"] for t in raw["tracks"] for e in t["events"])
    assert all(not e["presentation_claim"] and not e["fence_causal_claim"] for e in raw["window_application_observations"]["items"])


def test_prefix_queries_real_children_and_states_but_is_hard_bounded(tmp_path):
    path=trace(tmp_path/"bounded-prefix.ftrace",fence_serial_delta=100)
    lines=path.read_text(encoding="utf-8").splitlines(True)
    lines=[line.replace("1.055000000:","0.900000000:") if "Choreographer#doFrame" in line else line for line in lines]
    lines += [
        "com.example.app-100 (100) [100] .... 1.020000000: sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120\n",
        "com.example.app-100 (100) [100] .... 1.025000000: print: B|100|actual-prefix-child\n",
        "com.example.app-100 (100) [100] .... 1.026000000: print: E\n",
        "com.example.app-100 (100) [100] .... 1.050000000: sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120\n",
    ]
    lines.sort(key=lambda line:float(re.search(r" (\d+\.\d+):",line).group(1)))
    path.write_text("".join(lines),encoding="utf-8")
    source=_source("bounded-prefix",path,platform="guest",sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row=dict(row=2,source_id="bounded-prefix",kind="fence-gap",start_ms=1060,end_ms=1160,
             thread_id=100,application_name="com.example.app",refresh_hz=60)
    window=_execute(tmp_path,[source],kind="fence-gap",rows=[row])["analysis"]["window_calculations"][0]
    raw=window["raw_trace_window"]
    assert raw["start_ns"]==1060000000-3*16666667
    assert raw["display_range"]["pre_context_limit_ns"]==3*16666667
    assert raw["display_range"]["trace_origin_ns"]==900000000
    assert raw["analysis_range"]["start_ns"]==1060000000 and raw["end_ns"]==1160000000
    assert raw["analysis_range"]["unit"]=="ns" and raw["analysis_range"]["interval"]=="half_open"
    slices=[e for t in raw["tracks"] if t["kind"]=="slice" for e in t["events"]]
    assert next(e for e in slices if e["name"]=="actual-prefix-child")["original_start_ns"]==1025000000
    root=next(e for e in slices if "doFrame" in e["name"])
    assert root["original_start_ns"]==900000000 and root["start_ns"]==raw["start_ns"] and root["clipped"]
    assert any(e["start_ns"]==1020000000 for t in raw["tracks"] if t["kind"]=="state" for e in t["events"])
    assert all(x["start_ns"]>=1060000000 for x in raw["window_application_observations"]["items"])
    assert all(len(t["events"])<=(80 if t["kind"]=="slice" else 180) for t in raw["tracks"])


def test_analysis_wake_endpoints_keep_priority_over_dense_prefix(tmp_path):
    path=tmp_path/"prefix-wakes.ftrace";rows=[]
    def event(ns,tid,text):
        name="com.example.app" if tid==100 else "RenderThread"
        rows.append((ns,len(rows),f"{name}-{tid} (100) [000] .... {ns/1e9:.9f}: {text}\n"))
    event(1000000000,100,"print: B|100|Choreographer#doFrame 1")
    for stamp in [1011000000+i*500000 for i in range(70)]+[1070000000,1080000000]:
        event(stamp-100000,100,"sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=101 next_prio=120")
        event(stamp,101,"sched_wakeup: comm=com.example.app pid=100 prio=120 target_cpu=0")
        event(stamp+100000,101,"sched_switch: prev_pid=101 prev_prio=120 prev_state=S ==> next_pid=100 next_prio=120")
    event(1100000000,100,"print: E")
    event(1111000000,100,"print: C|100|tail|1")
    path.write_text("".join(row[2] for row in sorted(rows)),encoding="utf-8")
    source=_source("prefix-wakes",path,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row=dict(row=2,source_id="prefix-wakes",kind="fence-gap",start_ms=1060,end_ms=1110,
             thread_id=100,application_name="com.example.app",refresh_hz=60)
    raw=_execute(tmp_path,[source],kind="fence-gap",rows=[row])["analysis"]["window_calculations"][0]["raw_trace_window"]
    assert raw["start_ns"]==1009999999 and len(raw["relations"])==64 and raw["relations_truncated"]
    analysis=[edge for edge in raw["relations"] if edge["target_ns"]>=1060000000]
    assert {edge["target_ns"] for edge in analysis}=={1070000000,1080000000}
    assert all(edge["target_anchor_status"]=="observed" for edge in analysis)
    assert all(edge["association"]=="recorded_sched_wakeup" for edge in raw["relations"])


def test_core_boundary_threads_survive_more_than_eight_actual_participants(tmp_path):
    path=trace(tmp_path/"many-render-threads.ftrace")
    lines=path.read_text(encoding="utf-8").splitlines(True)
    for tid in range(102,113):
        lines.extend([
            f"RenderThread-{tid} (100) [000] .... 1.065000000: print: B|100|DrawFrames 42\n",
            f"RenderThread-{tid} (100) [000] .... 1.070000000: print: E\n",
        ])
    lines.sort(key=lambda line:float(re.search(r" (\d+\.\d+):",line).group(1)))
    path.write_text("".join(lines),encoding="utf-8")
    source=_source("core-cap",path,platform="guest",sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row=dict(row=2,source_id="core-cap",kind="fence-gap",start_ms=1060,end_ms=1160,
             thread_id=100,application_name="com.example.app")
    raw=_execute(tmp_path,[source],kind="fence-gap",rows=[row])["analysis"]["window_calculations"][0]["raw_trace_window"]
    tids={track["thread_id"] for track in raw["tracks"]}
    assert {100,101,302,303}<=tids and len(tids)<=8
    assert raw["threads_truncated"] and raw["status"]=="partial"
