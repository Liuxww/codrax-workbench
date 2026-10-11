"""Command handlers with explicit runtime ports; no parser or root-cause rules."""
from dataclasses import dataclass
import json
from pathlib import Path
import sys
from types import MappingProxyType
from typing import Any, Callable, Dict, Mapping, NoReturn
from zipfile import BadZipFile
from .entry_support import completion_summary, window_command_result
from ..output_branding import report_path
from ..provider_loading import load_provider_file, import_provider_module, create_provider


@dataclass
class CommandContext:
    operations: Mapping[str, Callable[..., Any]]
    error: Callable[[str], NoReturn]
    prepare_inputs: Callable[[Any], None]
    prepare_windows: Callable[[Any], None]
    configuration: Dict[str, Any]

    def check(self, args, window=False):
        try:
            checks = self.operations['preflight'](
                args, window=window, config=self.configuration)
        except (OSError, ValueError, BadZipFile) as exc:
            self.error(str(exc))
        settings = self.operations['effective_configuration'](
            args, window=window, config=self.configuration)
        print('生效配置：' + json.dumps(settings, ensure_ascii=False), file=sys.stderr,flush=True)
        print('运行前检查：' + json.dumps(checks, ensure_ascii=False), file=sys.stderr,flush=True)


def execute_doctor(args, context):
    diagnose = context.operations['diagnose']
    result = diagnose(args.workspace, args.require_native, args.config)
    return result


def execute_verify(args, context):
    verify = context.operations['verify']
    result = verify(args.workspace, args.workers)
    return result


def execute_probe(args, context):
    probe_inputs = context.operations['probe_inputs']
    result = probe_inputs(args.inputs, output=args.output,
                          config_path=args.config, metrics=args.metrics)
    return result


def execute_run_windows(args, context):
    try:
        context.prepare_windows(args)
    except (OSError, ValueError) as exc:
        context.error(str(exc))
    args.trace_root = getattr(args, 'trace_root', None)
    context.check(args, window=True)
    from .window_analysis import run_window_workbook
    report = run_window_workbook(args.excel, args.workspace, kind=args.kind,
                                 download_workers=args.download_workers, trace_workers=args.workers,
                                 backend=args.backend, config_path=args.config, app_name=args.app_name,
                                 frame_platform=args.frame_platform, **({'trace_root': args.trace_root} if args.trace_root is not None else {}))
    summary = json.loads(
        (report.parent/'result.json').read_text(encoding='utf-8'))
    return window_command_result(summary, report, args.kind)


def _load_provider(args, error):
    provider = None
    if args.provider and (args.provider_module or args.provider_root):
        error('--provider cannot be combined with --provider-module/--provider-root')
    if args.provider or args.provider_module:
        if args.provider and Path(args.provider).is_file():
            module = load_provider_file(args.provider, error)
        elif args.provider:
            module = import_provider_module(args.provider)
        else:
            module = import_provider_module(args.provider_module, args.provider_root)
        provider = create_provider(module, error)
    return provider


def execute_import(args, context):
    create_run = context.operations['create_run']
    analyze_run = context.operations['analyze_run']
    try:
        context.prepare_inputs(args)
    except (OSError, ValueError) as exc:
        context.error(str(exc))
    if args.command == 'run':
        context.check(args)
    from .phase_progress import PhaseProgress
    with PhaseProgress('provider_load',enabled=bool(args.provider or args.provider_module)):
        provider = _load_provider(args, context.error)
    run = create_run(args.inputs, args.workspace, baseline=args.baseline, metrics=args.metrics, refresh_hz=args.refresh_hz, run_id=args.run_id, backend=args.backend, workers=args.workers,
                     config_path=args.config, source_index=args.source_index, history_runs=args.history_run, jank_mode=args.jank_mode, jank_marker=args.jank_marker, provider=provider, tool_dir=args.tool_dir,immutable_local=True)
    if args.command == 'import':
        result = dict(run_dir=str(run), next='analyze')
    else:
        data = analyze_run(run)
        result = dict(run_dir=str(run), status=data['status'], report=str(
            report_path(run)), summary=completion_summary(data))
    return result


def execute_analyze(args, context):
    analyze_run = context.operations['analyze_run']
    data = analyze_run(args.run_dir, workers=args.workers,
                       backend=args.backend, resume=args.command == 'resume')
    result = dict(status=data['status'], report=str(
        report_path(args.run_dir)), summary=completion_summary(data))
    return result


def execute_continue(args, context):
    continue_investigation = context.operations['continue_investigation']
    data = continue_investigation(args.run_dir, additional_nodes=args.additional_nodes,
                                  observation_ids=args.observation_id or None)
    result = dict(status=data['status'], generation=data.get('analysis_generation', 1),
                  continuation=data.get('continuations', [])[-1], report=str(report_path(args.run_dir)))
    return result


def execute_revise(args, context):
    analyze_run = context.operations['analyze_run']
    revise_run = context.operations['revise_run']
    constraints_path = Path(args.constraints)
    constraints = json.loads(constraints_path.read_text(encoding='utf-8'))
    if not isinstance(constraints, dict):
        context.error('--constraints must contain a JSON object')
    run = revise_run(args.run_dir, constraints, run_id=args.run_id,
                     workers=args.workers, backend=args.backend)
    if args.import_only:
        result = dict(run_dir=str(run), parent_run_dir=str(
            Path(args.run_dir).resolve()), next='analyze')
    else:
        data = analyze_run(run)
        result = dict(run_dir=str(run), parent_run_dir=str(Path(args.run_dir).resolve()),
                      status=data['status'], report=str(report_path(run)))
    return result


def execute_render(args, context):
    render_run = context.operations['render_run']
    result = dict(report=str(render_run(args.run_dir)))
    return result


def execute_status(args, context):
    run_status = context.operations['run_status']
    path = Path(args.run_dir)
    if not (path/'import.json').is_file() and (path/'result.json').is_file():
        data = json.loads((path/'result.json').read_text(encoding='utf-8'))
        result = dict(run_dir=str(path.resolve()), status=data.get('status', 'completed'),
                      report=str(report_path(path)), summary=completion_summary(data, window=True))
    else:
        result = run_status(args.run_dir)
    return result


def execute_cancel(args, context):
    request_cancel = context.operations['request_cancel']
    result = request_cancel(args.run_dir, args.reason)
    return result


def execute_compare(args, context):
    compare_results = context.operations['compare_results']
    result = compare_results(args.left, args.right)
    if args.output:
        Path(args.output).write_text(json.dumps(
            result, ensure_ascii=False, indent=2), encoding='utf-8')
    return result


def execute_reconcile(args, context):
    build_reconciliation = context.operations['build_reconciliation']
    result = build_reconciliation(args.run_dir, args.output, args.feedback)
    return result


def execute_benchmark(args, context):
    benchmark_run = context.operations['benchmark_run']
    result = benchmark_run(args.run_dir, args.repeat)
    return result


def execute_trace_benchmark(args, context):
    benchmark_traces = context.operations['benchmark_traces']
    result = benchmark_traces(
        args.inputs, args.repeat, args.backend, args.max_trace_bytes, args.max_events)
    if args.output:
        Path(args.output).write_text(json.dumps(
            result, ensure_ascii=False, indent=2), encoding='utf-8')
    return result


def execute_stress(args, context):
    run_stress = context.operations['run_stress']
    result = run_stress(args.workspace, args.traces, args.cycles,
                        args.workers, args.backend, args.warm_repeats)
    return result


COMMAND_HANDLERS = MappingProxyType({
    'doctor': execute_doctor,
    'verify': execute_verify,
    'probe': execute_probe,
    'run-windows': execute_run_windows,
    'import': execute_import,
    'run': execute_import,
    'analyze': execute_analyze,
    'resume': execute_analyze,
    'continue': execute_continue,
    'revise': execute_revise,
    'render': execute_render,
    'status': execute_status,
    'cancel': execute_cancel,
    'compare': execute_compare,
    'reconcile': execute_reconcile,
    'benchmark': execute_benchmark,
    'trace-benchmark': execute_trace_benchmark,
    'stress': execute_stress,
})


def execute_command(args, context):
    try:
        handler = COMMAND_HANDLERS[args.command]
    except KeyError:
        raise ValueError("unsupported command: " + args.command)
    return handler(args, context)
