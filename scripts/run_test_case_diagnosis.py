"""Run single-test-case active diagnosis and write offline JSON/HTML, without LLM calls."""
from __future__ import annotations

import argparse
import importlib
import json
from pathlib import Path
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]
for import_root in (PROJECT_ROOT, PROJECT_ROOT / "src"):
    if str(import_root) not in sys.path:
        sys.path.insert(0, str(import_root))

from examples.progressive_trace_provider import DemoProgressiveTraceProvider  # noqa: E402
from examples.service_generate_e2e_fixture import build_service_generate_inputs  # noqa: E402
from perfsage.diagnosis_orchestrator import DiagnosisInputError  # noqa: E402
from perfsage.active_diagnosis import ActiveDiagnosisOrchestrator  # noqa: E402
from perfsage.diagnostics import configure_debug_logging  # noqa: E402


TABLES = ("operations", "frames", "jank_frames", "events", "trace_metadata")


def _records(value):
    if hasattr(value, "to_dict"):
        value = value.to_dict("records")
    return [dict(row) for row in (value or [])]


def _filter_case(context, app_name, test_scene_name):
    output = {"schema_version": "operation_context/0.1",
              "analysis": dict(context.get("analysis") or {})}
    for side in ("target", "baseline"):
        output[side] = {}
        for table in TABLES:
            rows = _records((context.get(side) or {}).get(table, []))
            output[side][table] = [row for row in rows if
                                   str(row.get("app_name") or "") == app_name and
                                   str(row.get("test_scene_name") or "") == test_scene_name]
        trace_ids = {str(row.get("trace_path_id")) for row in output[side]["frames"]}
        output[side]["trace_metadata"] = [row for row in _records(context.get(side, {}).get("trace_metadata", []))
                                          if str(row.get("trace_path_id")) in trace_ids]
    return output


def _first_scope(context):
    frames = _records((context.get("target") or {}).get("frames", []))
    scopes = sorted({(str(row.get("app_name") or ""),
                      str(row.get("test_scene_name") or "")) for row in frames})
    if not scopes:
        raise DiagnosisInputError("target.frames contains no test case")
    return scopes[0]


def _from_provider(module_name, app_name, test_scene_name):
    if not app_name or not test_scene_name:
        raise DiagnosisInputError("--provider-module requires --app-name and --test-scene-name")
    module = importlib.import_module(module_name)
    operation_provider = module.create_operation_context_provider()
    trace_provider = module.create_trace_context_provider()
    catalog = operation_provider.load_operation_catalog()
    selected = {}
    for side in ("target", "baseline"):
        rows = [row for row in _records(catalog.get(side, []))
                if str(row.get("app_name") or "") == app_name and
                str(row.get("test_scene_name") or "") == test_scene_name]
        if not rows and side == "target":
            raise DiagnosisInputError("provider catalog has no %s rows for requested test case" % side)
        selected[side] = rows
    raw = operation_provider.load_test_case_batch(
        app_name=app_name, test_scene_name=test_scene_name,
        target_trial_ids=sorted({row["test_scene_trial_id"] for row in selected["target"]}, key=str),
        baseline_trial_ids=sorted({row["test_scene_trial_id"] for row in selected["baseline"]}, key=str),
    )
    context = {"schema_version": "operation_context/0.1",
               "analysis": {"pipeline_type": "android_app"}}
    for side in ("target", "baseline"):
        context[side] = {"operations": selected[side]}
        for table in TABLES[1:]:
            context[side][table] = (raw.get(side) or {}).get(table, [])
    return context, trace_provider


def main() -> int:
    # Keep Chinese reasoning logs readable on Windows terminals without
    # requiring callers to set PYTHONIOENCODING manually.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, help="JSON containing one operation_context")
    parser.add_argument("--provider-module", help="Module exposing the two real provider factories")
    parser.add_argument("--app-name")
    parser.add_argument("--test-scene-name")
    parser.add_argument("--output", type=Path,
                        default=PROJECT_ROOT / "outputs" / "test_case_diagnosis.json")
    parser.add_argument("--max-hypotheses", type=int, default=3)
    parser.add_argument("--max-representatives", type=int, default=3)
    parser.add_argument("--mode", choices=["difference", "optimization"], default="difference")
    parser.add_argument("--max-trace-queries", type=int, default=128)
    parser.add_argument("--history-db", type=Path)
    parser.add_argument("--history-id", action="append", default=[])
    args = parser.parse_args()
    if args.input and args.provider_module:
        parser.error("use either --input or --provider-module")

    configure_debug_logging()
    if args.provider_module:
        context, trace_provider = _from_provider(
            args.provider_module, args.app_name, args.test_scene_name
        )
    elif args.input:
        context = json.loads(args.input.read_text(encoding="utf-8"))
        if "operation_context" in context:
            context = context["operation_context"]
        app, scene = ((args.app_name, args.test_scene_name)
                      if args.app_name and args.test_scene_name else _first_scope(context))
        context = _filter_case(context, app, scene)
        trace_provider = None
    else:
        full = build_service_generate_inputs(as_dataframes=False)["operation_context"]
        app, scene = ((args.app_name, args.test_scene_name)
                      if args.app_name and args.test_scene_name else _first_scope(full))
        context = _filter_case(full, app, scene)
        trace_provider = DemoProgressiveTraceProvider(context)

    history = None
    if args.history_id:
        if not args.history_db:
            parser.error("--history-id requires --history-db")
        from perfsage.history_store import HistoryStore
        from perfsage.history_comparison import HistoricalComparisonAnalyzer
        history = HistoricalComparisonAnalyzer(HistoryStore(args.history_db), args.history_id)
    result = ActiveDiagnosisOrchestrator(
        trace_provider,
        analysis_mode=args.mode, max_trace_queries=args.max_trace_queries,
        history_analyzer=history,
        max_hypotheses=args.max_hypotheses,
        max_representatives=args.max_representatives,
    ).analyze_test_case(context)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True),
                           encoding="utf-8")
    from perfsage.active_diagnosis_report import render_active_report
    html_path = args.output.with_suffix(".html")
    html_path.write_text(render_active_report(result), encoding="utf-8")
    print("HTML: %s" % html_path.resolve())
    print(json.dumps({"output": str(args.output.resolve()), **result["summary"]},
                     ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
