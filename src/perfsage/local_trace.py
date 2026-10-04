"""Bounded, local-only extraction for offline Trace evidence views.

Input timestamps are microseconds. Perfetto SQL timestamps are nanoseconds.
The output contains only relative milliseconds and selected named slices;
neither paths nor unrestricted Trace args are copied to the HTML.
"""
from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from pathlib import Path


_COUNTER_NAME=re.compile(r'^\s*(?:H:\s*)?(?:print\s*:?\s*C\b|C\s*\|)')
_ASYNC_NAME=re.compile(r'^\s*(?:H:\s*)?(?:print\s*:?\s*[SF]\b|[SF]\s*\|)')


def is_counter_event(row):
    return (row.get('kind')=='counter' or row.get('marker_type')=='C' or row.get('ph')=='C' or
            bool(_COUNTER_NAME.match(str(row.get('name') or ''))))


def is_non_stack_marker(row):
    return (is_counter_event(row) or bool(row.get('async_marker')) or
            row.get('kind')=='async' or row.get('marker_type') in ('S','F') or
            row.get('ph') in ('S','F') or
            bool(_ASYNC_NAME.match(str(row.get('name') or ''))))


def build_trace_window(rows, *, start_us, end_us, title="局部Trace", max_events=3000,
                       source_kind="oss_slices", focus_us=None):
    start_us, end_us = float(start_us), float(end_us)
    if not all(math.isfinite(v) for v in (start_us, end_us)) or end_us <= start_us:
        raise ValueError("invalid trace window")
    if max_events < 1:
        raise ValueError("max_events must be positive")
    tracks = defaultdict(list)
    available = 0
    for row in rows:
        if is_non_stack_marker(row):continue
        ts, dur = float(row["ts_us"]), float(row["dur_us"])
        if not math.isfinite(ts) or not math.isfinite(dur) or dur < 0:
            continue
        if ts >= end_us or ts + dur <= start_us:
            continue
        available += 1
        if available > max_events:
            continue
        track = (str(row.get("thread_key", row.get("thread_id", ""))),
                 str(row.get("thread_name", "未知线程")), str(row.get("kind", "slice")))
        tracks[track].append({
            "id": str(row.get("id", available)), "name": str(row.get("name", "")),
            "start_ms": (max(ts, start_us) - start_us) / 1000,
            "end_ms": (min(ts + dur, end_us) - start_us) / 1000,
            "duration_ms": None if row.get("open_end") else dur / 1000, "depth": max(0, int(row.get("depth", 0))),
            "open_end": bool(row.get("open_end")),
            "clipped": ts < start_us or ts + dur > end_us,
            "parent_event_id": row.get("parent_event_id"),
        })
    result = {"schema_version": "1.0", "title": title, "source_kind": source_kind,
              "duration_ms": (end_us-start_us)/1000, "truncated": available > max_events,
              "event_count": min(available, max_events), "observed_event_count": available,
              "tracks": [{"thread_key": key[0], "thread_name": key[1], "kind": key[2],
                          "events": sorted(events, key=lambda e: (e["start_ms"], e["depth"]))}
                         for key, events in sorted(tracks.items())]}
    if focus_us:
        lo, hi = max(start_us, float(focus_us[0])), min(end_us, float(focus_us[1]))
        if hi > lo:
            result["focus"] = {"start_ms": (lo-start_us)/1000, "end_ms": (hi-start_us)/1000}
    result["missing_tracks"] = [kind for kind in ("slice", "state")
                                if not any(t["kind"] == kind for t in result["tracks"])]
    return result


def extract_chrome_trace(path, *, thread_ids, start_us, end_us, **options):
    """Read complete (X) events and paired B/E events from Chrome JSON.

    The perfsage.thread_state category is an explicit OSS/demo export format,
    not a state inferred from function duration. Unsupported phases are counted.
    """
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return extract_chrome_events(data, thread_ids=thread_ids, start_us=start_us, end_us=end_us, **options)


def extract_chrome_events(data, *, thread_ids, start_us, end_us, **options):
    """Same extractor for an in-memory raw Chrome event document."""
    events = data.get("traceEvents", []) if isinstance(data, dict) else data
    names, stacks, rows = {}, defaultdict(list), []
    ignored = 0
    wanted = {int(tid) for tid in thread_ids}
    for event in events:
        key = (event.get("pid", 0), event.get("tid", 0))
        if event.get("ph") == "M" and event.get("name") == "thread_name":
            names[key] = event.get("args", {}).get("name", str(key[1]))
    for index, event in enumerate(events):
        tid = int(event.get("tid", 0))
        if tid not in wanted or event.get("ph") == "M":
            continue
        key = (event.get("pid", 0), tid)
        phase = event.get("ph")
        if phase == "B":
            stacks[key].append((event, len(stacks[key])))
            continue
        if phase == "E":
            if not stacks[key]:
                ignored += 1
                continue
            begin, depth = stacks[key].pop()
            event = dict(begin, dur=float(event["ts"])-float(begin["ts"]), depth=depth)
        elif phase != "X":
            if phase in ("s", "f") or (phase == "i" and event.get("cat") == "perfsage.sched_wakeup"):
                continue
            ignored += 1
            continue
        rows.append({"id": index, "thread_key": "%s:%s" % key, "thread_id": tid,
                     "thread_name": names.get(key, str(tid)), "ts_us": event["ts"],
                     "dur_us": event["dur"], "depth": event.get("depth", 0),
                     "kind": "state" if event.get("cat") == "perfsage.thread_state" else "slice",
                     "name": event.get("name", "")})
    # Infer nesting only for complete function events, within each thread.
    by_thread = defaultdict(list)
    for row in rows:
        if row["kind"] == "slice":
            by_thread[row["thread_key"]].append(row)
    for values in by_thread.values():
        stack = []
        for row in sorted(values, key=lambda r: (r["ts_us"], -r["dur_us"])):
            while stack and row["ts_us"] >= stack[-1]:
                stack.pop()
            if stack and row["ts_us"] + row["dur_us"] > stack[-1]:
                ignored += 1
                row["unsupported_overlap"] = True
                continue
            row["depth"] = len(stack)
            stack.append(row["ts_us"] + row["dur_us"])
    result = build_trace_window([r for r in rows if not r.get("unsupported_overlap")], start_us=start_us, end_us=end_us, **options)
    result["unsupported_event_count"] = ignored + sum(len(stack) for stack in stacks.values())
    flow_starts, relations = {}, []
    for event in sorted(events, key=lambda e: float(e.get("ts", 0))):
        if event.get("ph") not in ("s", "f"):
            continue
        flow_key = (event.get("cat", ""), event.get("id"))
        if event.get("id") is None:
            continue
        if event["ph"] == "s":
            flow_starts[flow_key] = event
        elif flow_key in flow_starts:
            begin = flow_starts.pop(flow_key)
            if int(begin.get("tid", 0)) not in wanted or int(event.get("tid", 0)) not in wanted:
                continue
            relations.append({"kind": "flow", "label": begin.get("name", "事件关联"),
                "source_thread": "%s:%s" % (begin.get("pid", 0), begin["tid"]),
                "target_thread": "%s:%s" % (event.get("pid", 0), event["tid"]),
                "source_us": float(begin["ts"]), "target_us": float(event["ts"]),
                "evidence_id": "chrome-flow:%s:%s" % flow_key})
    for event in events:
        # Explicit OSS/exporter scheduling event, never inferred from a flow.
        if event.get("cat") != "perfsage.sched_wakeup" or event.get("ph") != "i":
            continue
        args = event.get("args", {})
        waker, wakee = args.get("waker_tid"), args.get("target_tid")
        if waker not in wanted or wakee not in wanted:
            continue
        relations.append({"kind": "wakeup", "label": "唤醒", "source_thread": "%s:%s" % (event.get("pid", 0), waker),
            "target_thread": "%s:%s" % (args.get("target_pid", event.get("pid", 0)), wakee),
            "source_us": float(event["ts"]), "target_us": float(event["ts"]), "evidence_id": "sched_wakeup:%s" % event["ts"]})
    attach_relations(result, relations, start_us=start_us, end_us=end_us)
    return result


def attach_relations(window, relations, *, start_us, end_us, max_relations=100):
    """Only show explicit, in-window links whose two threads are visible."""
    threads = {t["thread_key"] for t in window["tracks"]}
    accepted = []
    for r in relations:
        if r.get("kind") not in ("flow", "wakeup") or not r.get("evidence_id"):
            continue
        if r.get("source_thread") not in threads or r.get("target_thread") not in threads:
            continue
        a, b = float(r["source_us"]), float(r["target_us"])
        if not (float(start_us) <= a <= b < float(end_us)):
            continue
        accepted.append({"kind": r["kind"], "label": str(r.get("label", "事件关联")),
                         "source_thread": r["source_thread"], "target_thread": r["target_thread"],
                         "source_ms": (a-float(start_us))/1000, "target_ms": (b-float(start_us))/1000,
                         "evidence_id": str(r["evidence_id"])})
    window["relations"] = accepted[:max_relations]
    window["relations_truncated"] = len(accepted) > max_relations
    return window


def extract_perfetto_trace(path, *, binary_path, thread_ids, start_us, end_us, **options):
    """Use an explicitly provisioned local processor. No automatic downloads."""
    if not Path(path).is_file() or not Path(binary_path).is_file():
        raise ValueError("Trace and processor must be existing local files")
    from perfetto.trace_processor import TraceProcessor, TraceProcessorConfig
    ids = ",".join(str(int(value)) for value in thread_ids)
    if not ids:
        raise ValueError("thread_ids required")
    lo, hi = int(float(start_us)*1000), int(float(end_us)*1000)
    if hi <= lo:
        raise ValueError("invalid trace window")
    limit = int(options.get("max_events", 3000)) + 1
    if limit < 2:
        raise ValueError("invalid max_events")
    processor = TraceProcessor(trace=str(Path(path).resolve()),
                               config=TraceProcessorConfig(bin_path=str(Path(binary_path).resolve())))
    try:
        rows = []
        for kind, table, join, name, depth in (
            ("slice", "slice", "JOIN thread_track tt ON tt.id = s.track_id JOIN thread t ON t.utid = tt.utid", "s.name", "s.depth"),
            ("state", "thread_state", "JOIN thread t ON t.utid = s.utid", "s.state", "0"),
        ):
            sql = ("SELECT s.id, s.ts, s.dur, %s AS name, %s AS depth, t.utid, t.tid, t.name AS thread_name "
                   "FROM %s s %s WHERE t.tid IN (%s) AND s.ts < %d AND "
                   "(s.dur = -1 OR s.ts + s.dur > %d) ORDER BY s.ts LIMIT %d") % (name, depth, table, join, ids, hi, lo, limit)
            for row in processor.query(sql):
                rows.append({"id": "%s:%s" % (kind, row.id), "ts_us": row.ts/1000,
                             "dur_us": (hi-row.ts if row.dur == -1 else row.dur)/1000,
                             "open_end": row.dur == -1,
                             "name": row.name or "", "depth": row.depth,
                             "thread_key": str(row.utid), "thread_id": row.tid,
                             "thread_name": row.thread_name or str(row.tid), "kind": kind})
        window = build_trace_window(rows, start_us=start_us, end_us=end_us,
                                    source_kind="perfetto_local", **options)
        relations = []
        window["relation_extraction"] = {}
        queries = {
            "flow": ("SELECT f.id, a.ts AS source_ts, b.ts AS target_ts, ta.utid AS source_utid, tb.utid AS target_utid "
                     "FROM flow f JOIN slice a ON a.id=f.slice_out JOIN slice b ON b.id=f.slice_in "
                     "JOIN thread_track xa ON xa.id=a.track_id JOIN thread ta ON ta.utid=xa.utid "
                     "JOIN thread_track xb ON xb.id=b.track_id JOIN thread tb ON tb.utid=xb.utid "
                     "WHERE ta.tid IN (%s) AND tb.tid IN (%s) AND a.ts >= %d AND b.ts < %d ORDER BY a.ts LIMIT 101") % (ids, ids, lo, hi),
            "wakeup": ("SELECT s.id, s.ts AS source_ts, s.ts AS target_ts, s.waker_utid AS source_utid, s.utid AS target_utid "
                       "FROM thread_state s JOIN thread t ON t.utid=s.utid JOIN thread w ON w.utid=s.waker_utid "
                       "WHERE t.tid IN (%s) AND w.tid IN (%s) AND s.state IN ('R','R+') AND s.ts >= %d AND s.ts < %d "
                       "AND (s.irq_context IS NULL OR s.irq_context=0) ORDER BY s.ts LIMIT 101") % (ids, ids, lo, hi),
        }
        for kind, sql in queries.items():
            try:
                found = list(processor.query(sql))
            except Exception:
                # Older processors may not expose these tables/columns. Never
                # replace missing relationships with overlap-based inference.
                window["relation_extraction"][kind] = "unavailable"
                continue
            window["relation_extraction"][kind] = "available"
            for r in found:
                relations.append({"kind": kind, "label": "唤醒" if kind == "wakeup" else "Trace事件关联",
                                  "source_thread": str(r.source_utid), "target_thread": str(r.target_utid),
                                  "source_us": r.source_ts/1000, "target_us": r.target_ts/1000,
                                  "evidence_id": "%s:%s" % (kind, r.id)})
        return attach_relations(window, relations, start_us=start_us, end_us=end_us)
    finally:
        processor.close()
