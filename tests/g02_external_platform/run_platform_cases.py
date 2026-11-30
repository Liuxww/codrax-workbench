"""A16/G02 platform-window independent acceptance runner.

Executable now: input freeze checks, Excel-window decoding, the real window
task submission entries (with a declared engine-identity seam) and window-row
validation.  Native Trace/fence/startup cases are ``prepared_not_run`` unless a
source-bound current candidate is supplied.  No default DLL, Python analysis
fallback or service is started.
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
INPUTS = HERE / "inputs"
OUTPUT_ROOT = ROOT / "outputs/external-cooperation/G02-PLATFORM-CASES"
sys.path.insert(0, str(ROOT / "src"))


class FreezeViolation(RuntimeError):
    pass


class PreparedNotRun(RuntimeError):
    pass


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _within(path, parent):
    path = Path(path).resolve()
    parent = Path(parent).resolve()
    return path == parent or parent in path.parents


def freeze():
    path = HERE / "freeze.json"
    if not path.is_file():
        raise FreezeViolation("missing freeze.json; run make_freeze.py once and commit it")
    value = json.loads(path.read_text(encoding="utf-8"))
    if value.get("schema") != "g02-platform-freeze/1":
        raise FreezeViolation("unsupported freeze schema")
    for name, expected in value["files"].items():
        candidate = (INPUTS / name).resolve()
        if not _within(candidate, INPUTS) or not candidate.is_file() or digest(candidate) != expected:
            raise FreezeViolation("frozen input changed: " + name)
    for name, expected in value["existing_baselines"].items():
        candidate = (ROOT / name).resolve()
        if not _within(candidate, ROOT) or not candidate.is_file() or digest(candidate) != expected:
            raise FreezeViolation("existing frozen baseline changed: " + name)
    return value


def check_suite(suite):
    if suite.get("schema") != "g02-platform-suite/1":
        raise FreezeViolation("unsupported suite schema")
    identifiers = [case["id"] for case in suite["cases"]]
    if len(identifiers) != len(set(identifiers)):
        raise FreezeViolation("duplicated case id")
    for case in suite["cases"]:
        for field in ("id", "track", "adapter", "source_kind", "input", "expected", "expected_basis",
                      "negative_control", "product_path"):
            if field not in case:
                raise FreezeViolation("case %s misses %s" % (case.get("id"), field))
        if case["adapter"] not in suite["adapters"]:
            raise FreezeViolation("unknown adapter: " + case["adapter"])
        if case["source_kind"] not in suite["source_kinds"]:
            raise FreezeViolation("unknown source kind: " + case["source_kind"])
        if case["adapter"].startswith("native") and case["source_kind"] not in ("original_trace", "direct_facts"):
            raise FreezeViolation("native case %s requires Trace or direct facts" % case["id"])
        if case["adapter"] == "saved_result_projection" and case["source_kind"] != "saved_result_fixture":
            raise FreezeViolation("saved projection must stay a saved-result fixture")
        if case["source_kind"] == "saved_result_fixture" and case["adapter"] != "saved_result_projection":
            raise FreezeViolation("a saved fixture cannot masquerade as a parser/native case")
        if case["track"] == "window" and case["adapter"] == "native_trace":
            raise FreezeViolation("window entries use their declared adapter")
        file_fields = set(case["input"]) & {"file", "files"}
        for field in file_fields:
            values = case["input"][field]
            for value in values if isinstance(values, list) else [values]:
                if not (INPUTS / value).is_file():
                    raise FreezeViolation("missing case input: " + value)
    asserts = suite["thresholds"]["correctness"]
    if asserts["false_promotion_allowed"] != 0 or not asserts["half_open_right_endpoint_excluded"]:
        raise FreezeViolation("correctness thresholds weakened")


def load_configuration():
    from perfsage.vnext.configuration import load_configuration as load
    return load()


def make_config(case):
    config = load_configuration()
    config["trace_streamer"] = {"enabled": False}
    config["llm"] = {"enabled": False}
    config["codrax"] = {"enabled": False}
    config["window_llm"] = {"enabled": False}
    config.setdefault("jank_detection", {})["mode"] = case["input"].get("mode", "frame_duration")
    if "frame_duration_ms" in case["input"]:
        config["jank_detection"]["frame_duration_ms"] = case["input"]["frame_duration_ms"]
    if "thresholds_frame_duration_ms" in case["input"]:
        config.setdefault("thresholds", {})["frame_duration_ms"] = case["input"]["thresholds_frame_duration_ms"]
    if case["adapter"] == "native_fence_window":
        config["jank_detection"]["mode"] = "present_fence"
        config["jank_detection"]["fence_gap_ms"] = case["input"].get("fence_gap_threshold_ms", 33.3)
        config.setdefault("present_fence", {})["refresh_hz"] = 60
    if case["adapter"] == "native_startup":
        config["_native_startup_execution"] = {}
    return config


def source_row(case, path, index=0):
    return dict(source_id="g02-platform-source-%d" % index, path=str(path),
                format=case["input"].get("format", "text_ftrace"),
                sha256=digest(path), side="target", status="observed",
                platform=case["input"].get("platform", "aosp"))


def _request(manifest, unit, identity, **kwargs):
    from perfsage.vnext.native_execution import _request as build
    return build(manifest, unit, "g02-platform-fingerprint", identity, **kwargs)


def assemble(case, work, identity, kind):
    """Build the production request without executing native code."""
    name = case["input"]["file"]
    source_path = work / "source" / name
    source_path.parent.mkdir(parents=True, exist_ok=True)
    source_path.write_bytes((INPUTS / name).read_bytes())
    source = source_row(case, source_path)
    manifest = dict(run_id="g02-platform-" + case["id"].lower(), config=make_config(case),
                    sources=[source], metrics=[], local_scopes=[])
    rows = []
    if kind == "fence-gap":
        from perfsage.vnext.window_inputs import validate_window_rows
        window = dict(case["input"]["window"], trace=str(source_path))
        rows = validate_window_rows([window])
        for row in rows:
            row["source_id"] = source["source_id"]
        manifest["window_rows"] = rows
    request = _request(manifest, "unit-" + case["id"].lower(), identity, kind=kind, rows=rows)
    return manifest, source, request


def _execute(case, work, identity, kind):
    from perfsage import native_unit
    manifest, source, request = assemble(case, work, identity, kind)
    request["input_assets"] = [dict(source, cache_directory=str(work / "native-facts"))]
    return manifest, native_unit.execute(request)


def _forbid_native():
    """Disable fresh analysis for the duration of a saved-only projection."""
    from contextlib import contextmanager
    from perfsage import native_unit
    from perfsage.vnext import trace_display_names
    from perfsage import trace_thread_names

    @contextmanager
    def guard():
        saved = {
            "execute": native_unit.execute, "reduce": native_unit.reduce,
            "recover": trace_thread_names.recover_thread_names,
            "display": trace_display_names.recover_thread_names,
        }
        def forbidden(*args, **kwargs):
            raise AssertionError("saved projection performed fresh analysis or Trace IO")
        native_unit.execute = forbidden
        native_unit.reduce = forbidden
        trace_thread_names.recover_thread_names = forbidden
        trace_display_names.recover_thread_names = forbidden
        try:
            yield
        finally:
            native_unit.execute = saved["execute"]
            native_unit.reduce = saved["reduce"]
            trace_thread_names.recover_thread_names = saved["recover"]
            trace_display_names.recover_thread_names = saved["display"]
    return guard()


def _raw_event_count(report):
    counts = []
    for item in report.get("frame", {}).get("items", []):
        target = (item.get("trace_evidence") or {}).get("target") or {}
        count = target.get("event_count")
        if isinstance(count, int):
            counts.append(count)
            continue
        total = 0
        for track in target.get("tracks") or []:
            total += len(track.get("events") or [])
        counts.append(total)
    return min(counts) if counts else 0


def trace_view(case, manifest, analysis, report):
    findings = analysis.get("findings") or []
    metrics = analysis.get("metrics") or []
    platforms = sorted(str((row.get("scope") or {}).get("platform")) for row in metrics)
    states = sum(sum(int(value) for value in (finding.get("result") or {}).get("states_ns", {}).values())
                 for finding in findings)
    responsibilities = [finding.get("frame_responsibility") for finding in findings
                        if isinstance(finding.get("frame_responsibility"), dict)]
    responsibility = responsibilities[0] if responsibilities else {}
    intervals = responsibility.get("ownership_intervals") or []
    main_tid = responsibility.get("main_thread_id")
    owners = []
    if intervals:
        owners = [[0 if row.get("thread_id") == main_tid else 1 for row in intervals]]
    app_distribution = (report.get("overview") or {}).get("application_distribution") or []
    app_counts = {row["app_name"]: row["target_count"] for row in app_distribution}
    items = (report.get("frame") or {}).get("items") or []
    roots = [((item.get("target") or {}).get("root_cause")) for item in items]
    inventory = analysis.get("frame_inventory") or {}
    view = dict(
        metric_count=len(metrics), finding_count=len(findings),
        metric_platforms=platforms,
        harmony_scope_absent=not any(value in ("harmony", "openharmony") for value in platforms),
        aosp_scope_absent=not any(value in ("aosp", "android") for value in platforms),
        states_total_ns=states,
        supported_primary_count=sum(1 for finding in findings
                                    if (finding.get("primary_conclusion") or {}).get("status") == "supported"),
        top_functions=[finding.get("top_function") for finding in findings],
        frame_inventory_count=int(inventory.get("frame_count") or 0),
        frame_raw_retained=all(bool(finding.get("top_function")) for finding in findings),
        not_normal=all(value not in ("正常", "无丢帧", "未发现丢帧") for value in roots),
        report_target_frame_count=int((report.get("overview") or {}).get("version_comparison", {}).get("target_frame_count") or 0),
        report_frame_item_count=len(items),
        report_frame_overview_target=int((report.get("frame") or {}).get("overview", {}).get("target_frame_count") or 0),
        report_application_total=sum(int(row.get("target_count") or 0) for row in app_distribution),
        report_application_counts={key: value for key, value in app_counts.items() if value},
        report_unknown_item_count=sum(1 for value in roots if value == "原因待确认"),
        report_raw_event_count_min=_raw_event_count(report),
        responsibility_status=responsibility.get("status"),
        responsibility_accounting=responsibility.get("accounting"),
        main_owned_ns=responsibility.get("main_owned_ns"),
        render_owned_ns=responsibility.get("render_owned_ns"),
        responsibility_owners=owners,
        responsibility_owner_transfer_absent=not any(owner == 1 for row in owners for owner in row),
        parser_path_used=case["source_kind"] == "original_trace",
    )
    return view


def run_native_trace(case, work, identity):
    from perfsage.vnext.native_result_projection import trace_result
    from perfsage.vnext.result_store import write_result
    from perfsage.vnext.frame_explanation_assets import prepare
    from perfsage.vnext.external_report import project_report
    manifest, analysis = _execute(case, work, identity, "trace")
    projected = trace_result(analysis, manifest)
    path = work / "analysis.json"
    write_result(path, projected)
    prepare(path)
    with project_report(path) as (report, _result):
        return trace_view(case, manifest, analysis, report)


def run_native_fence(case, work, identity):
    from perfsage.vnext.native_result_projection import mode_result
    from perfsage.report_recovery import atomic_json
    from perfsage.vnext.window_report import build_fence_window_payload
    from perfsage.reporting import ReportRenderer
    manifest, analysis = _execute(case, work, identity, "fence-gap")
    result = mode_result(analysis, manifest, "fence-gap")
    path = work / "result.json"
    atomic_json(path, result, ensure_ascii=False, allow_nan=False)
    saved = json.loads(path.read_text(encoding="utf-8"))
    with _forbid_native():
        payload = build_fence_window_payload(saved)
        html = ReportRenderer().render(payload)
    windows = saved.get("windows") or []
    decisions = [row.get("frame_decision") or {} for row in windows]
    candidates = [[frame.get("frame_identity") for frame in (decision.get("candidate_frames") or [])]
                  for decision in decisions]
    gaps = [decision.get("present_fence_gap") or {} for decision in decisions]
    marker_threads = sorted({int(marker.get("thread_id")) for row in windows
                             for marker in (row.get("fence_markers") or [])
                             if marker.get("thread_id") is not None})
    identities = {identity_value for rows in candidates for identity_value in rows}
    return dict(
        window_statuses=[row.get("status") for row in windows],
        decision_kinds=[decision.get("kind") for decision in decisions],
        representative_identities=[(decision.get("representative") or {}).get("frame_identity")
                                   for decision in decisions if decision.get("representative")],
        frame_counts=[row.get("frame_count") for row in windows],
        candidate_identities=candidates,
        candidate_relations=[[frame.get("relation") for frame in (decision.get("candidate_frames") or [])]
                             for decision in decisions],
        time_fallback_used=[bool(decision.get("time_fallback_used")) for decision in decisions],
        matching_methods=[decision.get("matching_method") for decision in decisions],
        association_statuses=[decision.get("association_status") for decision in decisions
                              if decision.get("association_status") is not None],
        fallback_reasons=[decision.get("fallback_reason") for decision in decisions
                          if decision.get("fallback_reason") is not None],
        present_fence_gap_durations=[gap.get("duration_ns") for gap in gaps if gap],
        present_fence_gap_absent=all(not gap for gap in gaps),
        frame_search_sources=[decision.get("frame_search_source") for decision in decisions],
        anchor_thread_ids=marker_threads,
        excluded_frame_identity_absent=case["expected"].get("excluded_frame_identity_absent") not in identities,
        analysis_interval_absent=all(not decision.get("analysis_interval") for decision in decisions),
        report_target_count=int((payload.get("overview") or {}).get("version_comparison", {}).get("target_frame_count") or 0),
        report_item_count=len((payload.get("frame") or {}).get("items") or []),
        html_bytes=len(html),
    )


def run_native_startup(case, work, identity):
    from perfsage.vnext.native_result_projection import mode_result
    from perfsage.report_recovery import atomic_json
    from perfsage.startup_report import render_startup_report
    manifest, analysis = _execute(case, work, identity, "startup")
    result = mode_result(analysis, manifest, "startup")
    path = work / "result.json"
    atomic_json(path, result, ensure_ascii=False, allow_nan=False)
    saved = json.loads(path.read_text(encoding="utf-8"))
    with _forbid_native():
        html = render_startup_report(saved)
    startups = saved.get("startups") or []
    endpoint = [row.get("first_frame_endpoint") or {} for row in startups]
    text = json.dumps(analysis, ensure_ascii=False)
    return dict(
        startup_count=len(startups),
        startup_names=[row.get("application_name") for row in startups],
        startup_platforms=[row.get("startup_platform") for row in startups],
        start_evidence=[row.get("start_evidence") for row in startups],
        association_statuses=[(row.get("desktop_association") or {}).get("status") for row in startups],
        environments=[row.get("application_environment") for row in startups
                      if row.get("application_environment") is not None],
        first_frame_kinds=[row.get("first_frame_evidence") or item.get("kind") for row, item in zip(startups, endpoint)],
        desktop_platform_absent=not any(row.get("desktop_platform") for row in startups),
        presentation_claims=[item.get("presentation_claim", False) for item in endpoint],
        resolution_status_present="guest_focus_candidate_requires_unique_desktop_association" in text,
        execution_status=saved.get("status"),
        execution_status_present=bool(saved.get("status")),
        html_bytes=len(html),
    )


def _request_row(workspace, request_id):
    path = Path(workspace).resolve() / "window-tasks.sqlite"
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute("SELECT run_id,payload FROM window_task WHERE request_id=?", (request_id,)).fetchone()
    if not row:
        raise AssertionError("submitted request not found")
    return row[0], json.loads(row[1])


def _stub_identity():
    import perfsage.native_unit as native_unit
    return native_unit, native_unit.implementation_identity


def run_submission(case, work):
    from perfsage.vnext.window_inputs import read_window_kind, read_windows
    from perfsage.vnext.window_tasks import (lookup_window_task, submit_startup_task,
                                             submit_trace_task, submit_window_task)
    workspace = work / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    config = make_config(case)
    entry = case["input"]["entry"]
    native_unit, original = _stub_identity()
    native_unit.implementation_identity = lambda: dict(
        abi=1, artifact_sha256="g02-platform-submission-stub/1")
    try:
        if entry == "submit_window_task":
            workbook = INPUTS / case["input"]["file"]
            kind = read_window_kind(workbook)
            rows = read_windows(workbook, trace_root=INPUTS)
            first = submit_window_task(workspace, case["input"]["request_id"], rows,
                                       kind=case["input"]["kind"], configuration=config)
            second = submit_window_task(workspace, case["input"]["request_id"], rows,
                                        kind=case["input"]["kind"], configuration=config)
            run_id, request = _request_row(workspace, case["input"]["request_id"])
            lookup = lookup_window_task(workspace, case["input"]["request_id"]) or {}
            duplicate_rejected = False
            try:
                changed = [dict(rows[0], start_ms=rows[0]["start_ms"] + 1)] + rows[1:]
                submit_window_task(workspace, case["input"]["request_id"], changed,
                                   kind=case["input"]["kind"], configuration=config)
            except ValueError:
                duplicate_rejected = True
            source_ok = all(digest(path) == value for path, value in request["sources"].items())
            flags = {key: bool((request["configuration"].get(key) or {}).get("enabled"))
                     for key in ("trace_streamer", "llm", "codrax", "window_llm")}
            return dict(
                excel_kind=kind,
                excel_rows=[row["row"] for row in rows],
                excel_starts=[row["start_ms"] for row in rows],
                excel_ends=[row["end_ms"] for row in rows],
                excel_applications=[row["application_name"] for row in rows],
                request_kind=request["kind"], request_row_count=len(request["rows"]),
                request_source_count=len(request["sources"]), request_source_sha_match=source_ok,
                config_flags=flags,
                idempotent_run_id=first["run_id"] == second["run_id"] == run_id,
                lookup_matches=lookup.get("run_id") == run_id,
                duplicate_rejected=duplicate_rejected,
                engine_revision_basis="declared-test-seam",
                native_called=False,
            )
        paths = [str(INPUTS / name) for name in case["input"]["files"]]
        if entry == "submit_trace_task":
            first = submit_trace_task(workspace, case["input"]["request_id"], paths, configuration=config)
            second = submit_trace_task(workspace, case["input"]["request_id"], paths, configuration=config)
            submit = submit_trace_task
        elif entry == "submit_startup_task":
            first = submit_startup_task(workspace, case["input"]["request_id"], paths, configuration=config)
            second = submit_startup_task(workspace, case["input"]["request_id"], paths, configuration=config)
            submit = submit_startup_task
        else:
            raise AssertionError("unknown submission entry: " + entry)
        run_id, request = _request_row(workspace, case["input"]["request_id"])
        lookup = lookup_window_task(workspace, case["input"]["request_id"]) or {}
        duplicate_rejected = False
        try:
            submit(workspace, case["input"]["request_id"], paths[:1], configuration=config)
        except ValueError:
            duplicate_rejected = True
        source_ok = all(digest(path) == value for path, value in request["sources"].items())
        flags = {key: bool((request["configuration"].get(key) or {}).get("enabled"))
                 for key in ("trace_streamer", "llm", "codrax", "window_llm")}
        return dict(
            request_kind=request["kind"],
            request_input_count=len(request.get("inputs") or []),
            request_baseline_count=len(request.get("baseline") or []),
            request_source_count=len(request["sources"]),
            request_source_sha_match=source_ok,
            config_flags=flags,
            idempotent_run_id=first["run_id"] == second["run_id"] == run_id,
            lookup_matches=lookup.get("run_id") == run_id,
            duplicate_rejected=duplicate_rejected,
            engine_revision_basis="declared-test-seam",
            native_called=False,
        )
    finally:
        native_unit.implementation_identity = original


def run_validation(case):
    from perfsage.vnext.window_inputs import validate_window_rows
    base = dict(case["input"]["base"], trace=str(INPUTS / case["input"]["base"]["trace"]))
    valid = validate_window_rows([base])
    invalid = [
        dict(base, end_ms=base["start_ms"]),
        dict(base, unit="second"),
        dict(base, clock_domain="realtime"),
        dict(base, application_name=""),
    ]
    errors = 0
    for row in invalid:
        try:
            validate_window_rows([row])
        except ValueError:
            errors += 1
    try:
        validate_window_rows([base, dict(base)])
    except ValueError:
        errors += 1
    return dict(valid_count=len(valid), error_count=errors)


def run_projection(case, work, candidate):
    if candidate is None:
        raise PreparedNotRun("current source-bound candidate is required: saved report projection "
                             "uses the conclusion identity ABI and the default DLL is not current")
    from perfsage.vnext.result_store import write_result
    from perfsage.vnext.frame_explanation_assets import prepare
    from perfsage.vnext.external_report import project_report
    value = json.loads((INPUTS / case["input"]["file"]).read_text(encoding="utf-8"))
    path = work / "analysis.json"
    write_result(path, value)
    prepare(path)
    with _forbid_native():
        with project_report(path) as (report, _result):
            distribution = (report.get("overview") or {}).get("application_distribution") or []
            roots = [((item.get("target") or {}).get("root_cause"))
                     for item in (report.get("frame") or {}).get("items") or []]
            view = dict(
                overview_target=int((report.get("overview") or {}).get("version_comparison", {}).get("target_frame_count") or 0),
                frame_items=len((report.get("frame") or {}).get("items") or []),
                frame_overview_target=int((report.get("frame") or {}).get("overview", {}).get("target_frame_count") or 0),
                app_total=sum(int(row.get("target_count") or 0) for row in distribution),
                app_counts={row["app_name"]: row["target_count"] for row in distribution if row.get("target_count")},
                unknown_items=sum(1 for value in roots if value == "原因待确认"),
                supported_items=sum(1 for value in roots if value != "原因待确认"),
                raw_event_count_min=_raw_event_count(report),
            )
    return view


def verify_candidate(library, receipt):
    if library is None:
        raise PreparedNotRun("no source-bound current candidate supplied")
    library = Path(library).resolve()
    default = (ROOT / "build" / ("perfsage_vnext.dll" if sys.platform == "win32" else "libperfsage_vnext.so")).resolve()
    if library == default:
        raise FreezeViolation("the default library is not an independent current candidate")
    metadata = Path(receipt).resolve() if receipt else library.with_suffix(library.suffix + ".build.json")
    if not library.is_file() or not metadata.is_file():
        raise PreparedNotRun("candidate or its build receipt is missing")
    build = json.loads(metadata.read_text(encoding="utf-8"))
    if build.get("artifact_sha256") != digest(library):
        raise FreezeViolation("candidate bytes differ from its build receipt")
    sources = build.get("sources")
    required = {"analysis_unit.cpp", "unit_scopes.cpp", "unit_investigation.cpp",
                "fence_chain.cpp", "analysis_dependencies.cpp", "unit_population.cpp"}
    names = {Path(path).name for path in sources} if isinstance(sources, dict) else set()
    if not required <= names:
        raise FreezeViolation("candidate does not bind the platform/window production units: " +
                              ", ".join(sorted(required - names)))
    for name, expected in sources.items():
        path = Path(name).resolve()
        if (ROOT / "native").resolve() not in path.parents or not path.is_file() or digest(path) != expected:
            raise FreezeViolation("candidate source snapshot is stale: " + str(path))
    return dict(path=str(library), metadata_path=str(metadata),
                artifact_sha256=build["artifact_sha256"], metadata_sha256=digest(metadata),
                source_count=len(sources), compiler=build.get("compiler"))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--native-library", type=Path)
    parser.add_argument("--build-receipt", type=Path)
    args = parser.parse_args(argv)
    output = args.output.resolve()
    if not _within(output, OUTPUT_ROOT) or output.exists():
        parser.error("output must be a fresh child of outputs/external-cooperation/G02-PLATFORM-CASES")
    frozen = freeze()
    suite = json.loads((HERE / "suite.json").read_text(encoding="utf-8"))
    check_suite(suite)
    output.mkdir(parents=True)
    candidate = None
    if args.native_library:
        candidate = verify_candidate(args.native_library, args.build_receipt)
        os.environ["PERFSAGE_NATIVE_LIBRARY"] = candidate["path"]
        os.environ.pop("PERFSAGE_DISABLE_NATIVE", None)
    else:
        os.environ.pop("PERFSAGE_NATIVE_LIBRARY", None)
        os.environ["PERFSAGE_DISABLE_NATIVE"] = "1"
    identity = ({"abi": 1, "artifact_sha256": candidate["artifact_sha256"]} if candidate
                else {"abi": 1, "artifact_sha256": "not-bound"})
    before = {name: digest(ROOT / name) for name in frozen["existing_baselines"]}
    started = time.perf_counter()
    receipts = []
    for case in suite["cases"]:
        row = {"id": case["id"], "track": case["track"], "adapter": case["adapter"],
               "source_kind": case["source_kind"], "product_path": case["product_path"]}
        work = output / "work" / case["id"]
        work.mkdir(parents=True)
        try:
            if case["adapter"] == "native_trace":
                if candidate is None:
                    raise PreparedNotRun("requires source-bound current candidate; default DLL and "
                                         "Python fallback are forbidden")
                view = run_native_trace(case, work, identity)
            elif case["adapter"] == "native_fence_window":
                if candidate is None:
                    raise PreparedNotRun("requires source-bound current candidate")
                view = run_native_fence(case, work, identity)
            elif case["adapter"] == "native_startup":
                if candidate is None:
                    raise PreparedNotRun("requires source-bound current candidate")
                view = run_native_startup(case, work, identity)
            elif case["adapter"] == "submission_stub":
                view = run_submission(case, work)
            elif case["adapter"] == "python_window_validation":
                view = run_validation(case)
            elif case["adapter"] == "saved_result_projection":
                view = run_projection(case, work, candidate)
            else:
                raise AssertionError("unsupported adapter")
            expected = dict(case["expected"])
            mismatches = {key: {"expected": value, "actual": view.get(key)}
                          for key, value in expected.items() if view.get(key) != value}
            row["actual"] = view
            if mismatches:
                row["status"] = "failed"
                row["mismatches"] = mismatches
            else:
                row["status"] = "passed"
        except PreparedNotRun as exc:
            row.update(status="prepared_not_run", reason=str(exc), expected=case["expected"])
        except Exception as exc:
            row.update(status="failed", exception=type(exc).__name__, reason=str(exc))
        receipts.append(row)
    changed = [name for name, value in before.items()
               if not (ROOT / name).is_file() or digest(ROOT / name) != value]
    for row in receipts:
        if changed and row["status"] == "passed":
            row.update(status="invalidated_source_changed", changed_baselines=changed)
    counts = Counter(row["status"] for row in receipts)
    receipt = dict(
        schema="g02-platform-receipt/1", task="G02-PLATFORM-CASES",
        suite_identity=frozen["identity"], freeze_sha256=digest(HERE / "freeze.json"),
        candidate=candidate, results=receipts, counts=dict(counts),
        seconds=round(time.perf_counter() - started, 3),
        native_called=bool(candidate and any(row["status"] == "passed" for row in receipts
                                            if row["adapter"] in ("native_trace", "native_fence_window", "native_startup"))),
        correctness="per_case_results",
        performance="not_measured_by_this_suite",
        source_verification="not_a_source_research_review",
        real_business_gain="not_evaluated",
        production_approval="not_requested",
        product_end_to_end="not_claimed",
        engine_seam=("submission cases replace perfsage.native_unit.implementation_identity with a declared "
                     "test identity; no native analysis runs and no library is loaded"),
        baseline_regenerated=False,
    )
    (output / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n",
                                         encoding="utf-8")
    print(json.dumps({"task": receipt["task"], "counts": receipt["counts"],
                      "native_called": receipt["native_called"],
                      "receipt": str(output / "receipt.json")}, ensure_ascii=False))
    return int(bool(counts.get("failed") or changed))


if __name__ == "__main__":
    raise SystemExit(main())
