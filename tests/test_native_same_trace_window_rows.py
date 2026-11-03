"""Small real-ABI regressions for independent Excel rows sharing one Trace.

These are legal synthetic guest traces, not injections of malformed query
results.  Native continuation assets are reused without changing row identity.
The suite deliberately stops at eight rows; it is not a stress benchmark or a
claim to reproduce every field failure reported by a device.
"""
import copy
import hashlib
import re

import pytest

from test_native_fence_window_boundaries import trace
from test_native_parallel_1_sources_scopes import _execute, _source


SOURCE = "same-trace-window-rows"
STABLE_FIELDS = (
    "window", "frame_decision", "native_window_conclusion", "conclusion",
    "frame_count", "details", "findings", "observations",
    "explanation_coverage", "pre_frame_analysis",
)


def _assert_recovered_equal(initial, cached, path=()):
    # The cache deliberately reports its execution state.  No analysis field,
    # nested function, original preview, scope or conclusion is excluded.
    if path[-3:] == ("source_status", "diagnostics", "recovery_status"):
        assert (initial, cached) in (("saved", "reused"), ("reused", "reused")), path
    elif isinstance(initial, dict):
        assert isinstance(cached, dict) and initial.keys() == cached.keys(), path
        for key in initial:
            if key=='elapsed_ns' and initial.get('schema')==cached.get('schema')=='runnable-contention/1':
                assert type(initial[key]) is int and type(cached[key]) is int
                assert initial[key]>=0 and cached[key]>=0
                continue  # Computation stopwatch; all Trace times remain exact below.
            _assert_recovered_equal(initial[key], cached[key], path + (key,))
    elif isinstance(initial, list):
        assert isinstance(cached, list) and len(initial) == len(cached), path
        for index, (left, right) in enumerate(zip(initial, cached)):
            _assert_recovered_equal(left, right, path + (index,))
    else:
        assert initial == cached, path


def _trace_source(tmp_path, scenario):
    path = trace(tmp_path / "guest.ftrace")
    lines = path.read_text(encoding="utf8").splitlines(True)
    if scenario == "no_frame":
        # Missing presentation association does not mean the app had no frame.
        # Remove the real main root and its complete nested call tree instead;
        # retain states, other threads and the genuine Fence boundaries.
        lines = [line for line in lines if not (
            "com.example.app-100 (100)" in line and
            ("print: B|100|" in line or "print: E" in line))]
    if scenario == "long_gap":
        events = (
            (1.029, "sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120"),
            (1.030, "print: B|100|Choreographer#doFrame 41"),
            (1.035, "print: E"),
            (1.036, "print: B|100|CompileBeforeFrame"),
            (1.054, "print: E"),
        )
        lines += ["com.example.app-100 (100) [000] .... %.9f: %s\n" % item
                  for item in events]
    if scenario == "short":
        lines = [re.sub(r"(\d+\.\d+):", lambda match: "%.9f:" %
                        (1 + (float(match.group(1)) - 1) * .3), line, count=1)
                 for line in lines]
    lines.sort(key=lambda line: float(re.search(r" (\d+\.\d+):", line).group(1)))
    path.write_text("".join(lines), encoding="utf8")
    return _source(SOURCE, path, platform="guest",
                   sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def _row(number, start=1060, end=1160):
    return dict(row=number, source_id=SOURCE, kind="fence-gap",
                start_ms=start, end_ms=end, platform="guest", thread_id=100,
                refresh_hz=60, application_name="com.example.app",
                test_case_name="one-trace-many-rows", operation_name="scroll-%d" % number)


def _run_and_recover(tmp_path, source, rows):
    before = copy.deepcopy((source, rows))
    first = _execute(tmp_path, [source], kind="fence-gap", rows=rows)
    assert (source, rows) == before
    calculations = first["analysis"]["window_calculations"]
    assert len(calculations) == len(rows)
    assert [item["row"] for item in calculations] == [row["row"] for row in rows]
    assert len({item["row"] for item in calculations}) == len(rows)
    identities = []
    for original, saved in zip(rows, calculations):
        assert saved["window"] == original
        for finding in saved["details"]:
            assert finding["source_id"] == SOURCE
            assert finding["scope"]["source_id"] == SOURCE
            assert finding["scope"]["window_row"] == original["row"]
            assert finding["scope"]["operation_name"] == original["operation_name"]
            assert finding["result"]["scope"] == finding["scope"]
            identities.append(finding["observation_id"])
        for observation in saved["observations"]:
            if "source_id" in observation:
                assert observation["source_id"] == SOURCE
                assert observation["scope_identity"]["observation"]["source_id"] == SOURCE
            else:
                # The existing window-level submission annotation is not a
                # separate scope; its evidence belongs to this exact window.
                assert observation["source"] == "window_submission"
                assert observation["evidence"] == saved["renderthread_submission"]
                assert saved["window"]["source_id"] == SOURCE
        for candidate in saved["frame_decision"]["candidate_frames"]:
            assert candidate["thread_id"] == 100
    assert len(identities) == len(set(identities))
    assets = first["continuation"]["assets"]
    assert assets
    recovered = _execute(tmp_path, [source], kind="fence-gap", rows=rows,
                         input_assets=assets)
    assert (source, rows) == before
    again = recovered["analysis"]["window_calculations"]
    assert len(again) == len(calculations)
    for initial, cached in zip(calculations, again):
        for field in STABLE_FIELDS:
            _assert_recovered_equal(initial.get(field), cached.get(field), (initial["row"], field))
    diagnostics = recovered["diagnostics"]["source_diagnostics"]
    assert len(diagnostics) == 1
    assert diagnostics[0]["diagnostics"]["recovery_status"] == "reused"
    return calculations


@pytest.mark.parametrize("count", [1, 2, 8])
@pytest.mark.parametrize("scenario,kind", [
    ("long_gap", "long_frame"), ("long_no_gap", "long_frame"),
    ("short", "short_frames"), ("no_frame", "no_frame"),
])
def test_same_trace_rows_keep_own_conclusion_and_cache_recovery(tmp_path, count, scenario, kind):
    source = _trace_source(tmp_path, scenario)
    start, end = (1018, 1048) if scenario == "short" else (1060, 1160)
    # Alternating rows have identical bounds or slightly overlapping bounds;
    # Every row remains labelled, but earlier chronological windows now own
    # candidate ends inside their range, including equal-start input ties.
    numbers = [2, 3, 17, 130, 317, 1024, 4096, 8192][:count]
    rows = [_row(number, start + (.1 if index % 2 else 0),
                 end - (.1 if index % 2 else 0))
            for index, number in enumerate(numbers)]
    calculations = _run_and_recover(tmp_path, source, rows)
    first_row=min(rows,key=lambda row:(row['start_ms'],rows.index(row)))['row']
    for saved in calculations:
        if saved['row']!=first_row and scenario!='no_frame':
            assert all(not start*1e6<=frame['end_ns']<end*1e6
                       for frame in saved['frame_decision']['candidate_frames'])
            selected=saved['frame_decision']['representative']
            assert selected is None or not start*1e6<=selected['end_ns']<end*1e6
            continue
        assert saved["frame_decision"]["kind"] == kind
        if scenario.startswith("long"):
            selected = saved["frame_decision"]["representative"]
            assert selected["thread_id"] == 100
            assert (selected["start_ns"], selected["end_ns"]) == (1055000000, 1105000000)
            main = next(item for item in saved["details"] if item["thread_id"] == 100)
            assert main["primary_conclusion"]["mechanism"] == "function_load"
            assert saved["native_window_conclusion"]["mechanism"] == "function_load"
        if scenario == "long_gap":
            assert not saved.get("pre_frame_analysis")
            assert (main["start_ns"], main["end_ns"]) == (1035000000, 1105000000)
            assert not any(item.get("analysis_purpose") == "pre_frame" for item in saved["details"])
        elif scenario == "long_no_gap":
            assert not saved.get("pre_frame_analysis")
        elif scenario == "no_frame":
            assert saved["frame_decision"]["candidate_frames"] == []
            assert saved["details"] == []


def test_same_trace_adjacent_rows_keep_half_open_fence_selection(tmp_path):
    source = _trace_source(tmp_path, "long_no_gap")
    rows = [_row(2, 1060, 1070), _row(3, 1070, 1160)]
    first, second = _run_and_recover(tmp_path, source, rows)
    assert first["window"]["end_ms"] == second["window"]["start_ms"]
    assert first["frame_decision"]["frame_match_paths"] == []
    boundary = first["frame_decision"]["fence_boundary"]
    assert (boundary["start_ns"], boundary["end_ns"]) == (1050000000, 1053000000)
    assert boundary["half_open"] is True
    assert second["frame_decision"]["kind"] == "long_frame"
    assert second["frame_decision"]["fence_boundary"]["end_ns"] == 1153000000
