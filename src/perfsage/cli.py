from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .code_index import CodeIndex
from .config import DEFAULT_CONFIG_PATH, Settings
from .model import MockModelClient, OpenAICompatibleClient
from .schemas import IssueCard
from .solution_mining import SolutionMiningWorkflow
from .workflow import OptimizationWorkflow
from .diagnostics import configure_debug_logging


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="perfsage")
    subparsers = parser.add_subparsers(dest="command")
    vnext = subparsers.add_parser(
        "vnext", help="explicitly run the isolated vNext batch Trace engine"
    )
    vnext.add_argument(
        "vnext_args", nargs=argparse.REMAINDER,
        help="vNext command and arguments, for example: run TRACE_DIR --workspace OUTPUT",
    )
    analyze = subparsers.add_parser("analyze", help="analyze one IssueCard JSON")
    analyze.add_argument("input", type=Path)
    analyze.add_argument("--output", type=Path)
    analyze.add_argument("--mock", action="store_true", help="use offline smoke-test model")
    analyze.add_argument("--pretty", action="store_true")
    analyze.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    render = subparsers.add_parser("render-report", help="render one offline HTML report")
    render.add_argument("input", type=Path, help="ReportData JSON")
    render.add_argument("output", type=Path, help="output HTML")
    render.add_argument("--title", default="codrax分析报告")
    render.add_argument("--debug", action="store_true", help="emit safe structured pipeline logs")
    render.add_argument("--log-file", type=Path, help="write safe structured pipeline logs to this file")
    render.add_argument(
        "--solutions", type=Path, help="optional PerfSage solution portfolio JSON"
    )
    render.add_argument(
        "--operation-mining", type=Path, help="optional operation_mining_result JSON for six-page report"
    )
    frames = subparsers.add_parser(
        "analyze-frames", help="mine optimization solutions from frame records JSON"
    )
    frames.add_argument("input", type=Path)
    frames.add_argument("--output", type=Path)
    frames.add_argument("--threshold-ms", type=float, default=None)
    frames.add_argument("--mock", action="store_true")
    frames.add_argument("--pretty", action="store_true")
    frames.add_argument("--debug", action="store_true", help="emit safe structured pipeline logs")
    frames.add_argument("--log-file", type=Path, help="write safe structured pipeline logs to this file")
    frames.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    frames.add_argument(
        "--knowledge-platform", choices=["android16", "harmony"], default="android16",
        help="knowledge package; harmony is public mechanism advice only and rejects code roots",
    )
    frames.add_argument(
        "--code-root", type=Path, action="append", default=[], help="local source root; repeatable"
    )
    frames.add_argument("--code-index", type=Path, help="optional persistent source symbol index")
    index_code = subparsers.add_parser(
        "index-code", help="build or incrementally refresh a local source symbol index"
    )
    index_code.add_argument(
        "--code-root", type=Path, action="append", help="maintenance override; normally read from PerfSage config"
    )
    index_code.add_argument(
        "--index", type=Path, help="maintenance override; normally read from PerfSage config"
    )
    index_code.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    index_code.add_argument(
        "--include-non-production",
        action="store_true",
        help="also index tests, benchmarks, samples, fuzzers and mocks",
    )
    index_code.add_argument(
        "--workers", type=int,
        help="maintenance override; normally read from workflow.cpu_concurrency",
    )
    sanitize = subparsers.add_parser(
        "sanitize-frames", help="create a lossy frame JSON for approved external validation"
    )
    sanitize.add_argument("input", type=Path)
    sanitize.add_argument("output", type=Path)
    sanitize.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    verify = subparsers.add_parser(
        "verify-internal-stage", help="verify Codax Engineering black-box stage artifacts"
    )
    verify.add_argument("--stage", type=int, required=True, choices=range(0, 8))
    verify.add_argument("--artifacts", type=Path, required=True)
    validate_context = subparsers.add_parser(
        "validate-context", help="validate v2.1 contexts before invoking PerfSage"
    )
    validate_context.add_argument("input", type=Path)
    operations = subparsers.add_parser("analyze-operations", help="run operation-level deterministic mining")
    operations.add_argument("input", type=Path, help="operation_context JSON (DataFrames are used by direct API integration)")
    operations.add_argument("--output", type=Path, required=True)
    operations.add_argument("--report-dir", type=Path, help="optional offline file:// report directory")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "vnext":
        from .vnext.cli import main as vnext_main
        if not args.vnext_args:
            return vnext_main(["--help"])
        return vnext_main(args.vnext_args)
    if args.command == "analyze-operations":
        try:
            from .operation_pattern_mining import OperationPatternMiner
            raw = json.loads(args.input.read_text(encoding="utf-8"))
            result = OperationPatternMiner().analyze(raw)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(str(args.output))
            return 0
        except Exception as exc:
            print("PerfSage operation mining failed: %s" % exc, file=sys.stderr)
            return 1
    if args.command == "validate-context":
        try:
            from .frame_data import FrameDataAdapter

            raw = json.loads(args.input.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and raw.get("schema_version"):
                rows = [{"perfsage_context": raw}]
            elif isinstance(raw, dict):
                rows = raw.get("frames", [])
            elif isinstance(raw, list):
                rows = raw
            else:
                raise ValueError("input must be a context, frame array, or object containing frames")
            analysis = FrameDataAdapter().build(rows)
            print(json.dumps({
                "status": "PASS",
                "schema_version": "2.1",
                "frame_count": analysis.frame_count,
                "formal_cause_count": len(analysis.cause_aggregates),
                "warning_count": len(analysis.warnings),
            }, ensure_ascii=False, indent=2))
            return 0
        except Exception as exc:
            print("PerfSage context validation failed: %s" % exc, file=sys.stderr)
            return 1
    if args.command == "verify-internal-stage":
        try:
            from .internal_acceptance import verify_internal_stage

            result = verify_internal_stage(args.stage, args.artifacts)
            print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
            return 0
        except Exception as exc:
            print("PerfSage internal acceptance failed: %s" % exc, file=sys.stderr)
            return 1
    if args.command == "index-code":
        try:
            settings = Settings.from_file(args.config)
            code_roots = args.code_root or [Path(path) for path in settings.code_roots]
            index_path = args.index or (Path(settings.code_index_path) if settings.code_index_path else None)
            if not code_roots:
                raise ValueError("workflow.code_roots must be configured for index-code")
            if index_path is None:
                raise ValueError("workflow.code_index_path must be configured for index-code")
            stats = CodeIndex(index_path).build(
                code_roots,
                progress=lambda message: print("PerfSage index: " + message, flush=True),
                include_non_production=args.include_non_production,
                max_workers=max(1, args.workers or settings.cpu_concurrency),
            )
            print(json.dumps(stats.to_dict(), ensure_ascii=False, indent=2))
            return 0
        except Exception as exc:
            print("PerfSage failed: %s" % exc, file=sys.stderr)
            return 1
    if args.command == "render-report":
        try:
            configure_debug_logging(debug=args.debug, log_file=args.log_file)
            from .reporting import ReportRenderer

            renderer = ReportRenderer()
            if args.solutions or args.operation_mining:
                from .report_integration import attach_solution_portfolio

                report_data = json.loads(args.input.read_text(encoding="utf-8"))
                if args.solutions:
                    portfolio = json.loads(args.solutions.read_text(encoding="utf-8"))
                    report_data = attach_solution_portfolio(report_data, portfolio)
                if args.operation_mining:
                    from .report_integration import attach_operation_mining
                    operation_result = json.loads(args.operation_mining.read_text(encoding="utf-8"))
                    report_data = attach_operation_mining(report_data, operation_result)
                html = renderer.render(report_data, report_title=args.title)
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(html, encoding="utf-8")
                output = args.output
            else:
                output = renderer.render_file(args.input, args.output, report_title=args.title)
            print(str(output))
            return 0
        except Exception as exc:
            print("PerfSage failed: %s" % exc, file=sys.stderr)
            return 1
    if args.command == "analyze-frames":
        try:
            configure_debug_logging(debug=args.debug, log_file=args.log_file)
            raw = json.loads(args.input.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                frame_rows = raw
                report_context = {}
                threshold = args.threshold_ms if args.threshold_ms is not None else 16.67
            elif isinstance(raw, dict):
                frame_rows = raw.get("frames", [])
                report_context = raw.get("report_context", {})
                threshold = (
                    args.threshold_ms
                    if args.threshold_ms is not None
                    else float(raw.get("jank_threshold_ms", 16.67))
                )
            else:
                raise ValueError("frame input must be an array or object containing frames")
            settings = Settings.load(args.config)
            model = MockModelClient() if args.mock else OpenAICompatibleClient(settings)
            result = SolutionMiningWorkflow(
                model, settings, knowledge_platform=args.knowledge_platform
            ).run(
                frame_rows,
                jank_threshold_ms=threshold,
                report_context=report_context,
                code_roots=args.code_root,
                code_index_path=args.code_index,
            )
            rendered = json.dumps(result, ensure_ascii=False, indent=2 if args.pretty else None)
            if args.output:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(rendered + "\n", encoding="utf-8")
            else:
                print(rendered)
            return 0
        except Exception as exc:
            print("PerfSage failed: %s" % exc, file=sys.stderr)
            return 1
    if args.command == "sanitize-frames":
        try:
            from .external_validation import sanitize_frame_records_for_external_validation
            from .config import load_redaction_salt

            raw = json.loads(args.input.read_text(encoding="utf-8"))
            frames = raw if isinstance(raw, list) else raw.get("frames", [])
            salt = load_redaction_salt(args.config)
            sanitized = sanitize_frame_records_for_external_validation(frames, salt=salt)
            payload = {
                "jank_threshold_ms": (
                    raw.get("jank_threshold_ms", 16.67) if isinstance(raw, dict) else 16.67
                ),
                "report_context": {
                    "target_version": "redacted-target",
                    "baseline_version": "redacted-baseline",
                    "external_validation": True,
                },
                "frames": sanitized,
            }
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            print(str(args.output))
            return 0
        except Exception as exc:
            print("PerfSage failed: %s" % exc, file=sys.stderr)
            return 1
    if args.command != "analyze":
        build_parser().print_help()
        return 2
    try:
        raw = json.loads(args.input.read_text(encoding="utf-8"))
        issue = IssueCard.from_dict(raw)
        settings = Settings.load(args.config)
        model = MockModelClient() if args.mock else OpenAICompatibleClient(settings)
        result = OptimizationWorkflow(model=model, settings=settings).run(issue).to_dict()
        rendered = json.dumps(result, ensure_ascii=False, indent=2 if args.pretty else None)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(rendered + "\n", encoding="utf-8")
        else:
            print(rendered)
        return 0
    except Exception as exc:
        print("PerfSage failed: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
