"""Command line entry for the isolated PerfSage vNext engine."""
import argparse
import json
import logging
from pathlib import Path
import sys
from zipfile import BadZipFile
from .engine import (create_run, revise_run, analyze_run, continue_investigation, render_run,
                     compare_results, probe_inputs, run_status, request_cancel)
from .benchmark import benchmark_run
from .doctor import diagnose
from .verification import verify
from .reconciliation import build_reconciliation
from .stress import run_stress
from .trace_benchmark import benchmark_traces
from .commands import CommandContext, execute_command
from .entry_support import effective_configuration, preflight, completion_summary, completion_message, latest_run
from .jank_detection import JANK_MODES


def _window_arguments(parser, advanced=False, group=None):
    parser.add_argument(
        '--kind', choices=['fence-gap', 'startup'], help='窗口类型；文件已声明时可省略')
    group = group or parser.add_argument_group('高级及兼容参数（建议写入配置）')
    for name, kwargs, text in (
('--frame-platform', dict(choices=['all', 'aosp', 'harmony', 'guest']),
         '应用帧平台；配置 window_analysis.frame_platform'),
        ('--app-name', {}, '默认应用名；配置 window_analysis.app_name'),
            ('--download-workers', dict(type=int), '下载并发；配置 window_analysis.download_workers')):
        group.add_argument(
            name, help=text if advanced else argparse.SUPPRESS, **kwargs)


def _resolve_window_arguments(args, parser, config=None):
    """Both command spellings use CLI > config > the same defaults."""
    from .configuration import load_configuration
    from .window_inputs import read_window_kind
    config = load_configuration(args.config) if config is None else config
    settings = config.get('window_analysis', {})
    if not isinstance(settings, dict):
        parser.error('config.window_analysis must be a JSON object')
    try:
        declared = read_window_kind(args.excel)
    except (OSError, ValueError, BadZipFile) as exc:
        parser.error(str(exc))
    args.kind = args.kind or settings.get('kind') or declared
    if args.kind not in ('fence-gap', 'startup'):
        parser.error('窗口文件未声明分析类型；请指定 --kind fence-gap 或 --kind startup')
    if declared and declared != args.kind:
        parser.error('--kind 或配置类型与窗口文件声明不一致')
    for name, source, default in (
        ('workers', config, 8), ('backend', config, 'numpy'),
            ('download_workers', settings, 4), ('frame_platform', settings, 'all'), ('app_name', settings, None)):
        if getattr(args, name) is None:
            setattr(args, name, source.get(name, default))
    for name, maximum in (('workers', 32), ('download_workers', 16)):
        value = getattr(args, name)
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= maximum:
            parser.error('%s must be an integer between 1 and %d' %
                         (name, maximum))
    if args.backend not in ('python', 'numpy', 'cpp'):
        parser.error('backend must be python, numpy or cpp')
    if args.frame_platform not in ('all', 'aosp', 'harmony', 'guest'):
        parser.error('frame_platform must be all, aosp, harmony or guest')
    if args.app_name is not None and (not isinstance(args.app_name, str) or not args.app_name.strip()):
        parser.error('window_analysis.app_name must be a non-empty string')


def _run_arguments(parser, advanced=False):
    """Keep daily inputs visible while accepting deployed command lines."""
    parser.description = '分析 Trace 文件或目录；运行策略通过 --config 配置。'
    parser.epilog = '查看高级及兼容参数：perfsage-vnext run --help-all'
    parser.add_argument('inputs', nargs='*', help='目标 Trace 文件或目录；窗口模式可省略')
    parser.add_argument('--baseline', action='append',
                        default=[], help='基线文件或目录')
    parser.add_argument('--workspace', default='outputs/vnext', help='报告输出目录')
    parser.add_argument('--config', help='JSON 配置文件')
    parser.add_argument('--provider', help='Provider 模块名或 Python 文件路径')
    parser.add_argument('--windows', help='指定分析时间窗的 Excel 文件')
    parser.add_argument('--help-all', action='help', help=argparse.SUPPRESS)
    group = parser.add_argument_group('高级及兼容参数（建议写入配置）')

    def option(name, text, **kwargs):
        group.add_argument(
            name, help=text if advanced else argparse.SUPPRESS, **kwargs)
    option('--workers', '并发数；配置 workers', type=int)
    option('--backend', '计算后端；配置 backend', choices=['python', 'numpy', 'cpp'])
    option('--refresh-hz', '刷新率；配置 jank_detection.refresh_hz', type=float)
    option('--jank-mode', '丢帧口径；配置 jank_detection.mode',
           choices=JANK_MODES)
    option('--jank-marker', '标记名；配置 jank_detection.marker.name')
    option('--tool-dir', '辅助工具目录；配置 input.tool_dir', type=Path)
    option('--source-index', '源码索引；配置 source_index')
    option('--metrics', '兼容：外部指标文件')
    option('--history-run', '兼容：历史运行目录', action='append', default=[])
    option('--run-id', '兼容：指定运行 ID；默认自动生成')
    option('--provider-module', '兼容：优先使用 --provider')
    option('--provider-root', '兼容：模块搜索目录；优先使用 --provider 文件路径', type=Path)
    _window_arguments(parser, advanced, group)


def _configured_inputs(args, parser, config=None):
    from .configuration import load_configuration
    config = load_configuration(args.config) if config is None else config
    settings = config.get('input') or {}
    if not isinstance(settings, dict):
        parser.error('config.input must be a JSON object')
    base = Path(args.config).resolve().parent if args.config else Path.cwd()
    if not (args.provider or args.provider_module or args.provider_root):
        provider = settings.get('provider')
        if provider is not None:
            if not isinstance(provider, str) or not provider.strip():
                parser.error(
                    'config.input.provider must be a non-empty string')
            args.provider = str((base/provider).resolve()
                                ) if provider.endswith('.py') else provider
    if args.tool_dir is None and settings.get('tool_dir') is not None:
        value = settings['tool_dir']
        if not isinstance(value, str) or not value.strip():
            parser.error('config.input.tool_dir must be a non-empty string')
        args.tool_dir = (base/value).resolve()


def build_parser(advanced=False):
    parser = argparse.ArgumentParser(
        prog='perfsage-vnext', description=__doc__)
    parser.add_argument('--verbose', action='store_true')
    commands = parser.add_subparsers(dest='command', required=True)
    doctor = commands.add_parser(
        'doctor', help='check deployment, assets and optional native acceleration')
    doctor.add_argument('--workspace', default='outputs/vnext')
    doctor.add_argument('--require-native', action='store_true')
    doctor.add_argument(
        '--config', help='validate merged runtime and external-tool configuration')
    verification = commands.add_parser(
        'verify', help='run the installed end-to-end smoke verification')
    verification.add_argument(
        '--workspace', default='outputs/vnext-verification')
    verification.add_argument('--workers', type=int, default=2)
    probe = commands.add_parser('probe')
    probe.add_argument('inputs', nargs='+')
    probe.add_argument('--output')
    probe.add_argument('--config')
    probe.add_argument('--metrics')
    imp = commands.add_parser('import')
    imp.add_argument('inputs', nargs='+')
    imp.add_argument('--baseline', action='append', default=[])
    imp.add_argument('--workspace', default='outputs/vnext')
    imp.add_argument('--metrics')
    imp.add_argument('--run-id')
    imp.add_argument('--backend', choices=['python', 'numpy', 'cpp'])
    imp.add_argument('--workers', type=int)
    imp.add_argument('--refresh-hz', type=float)
    imp.add_argument('--config')
    imp.add_argument('--source-index')
    imp.add_argument('--history-run', action='append', default=[])
    imp.add_argument('--jank-mode', choices=JANK_MODES)
    imp.add_argument(
        '--jank-marker', help='Trace marker name for trace_marker mode; advanced rules use --config')
    imp.add_argument('--tool-dir', type=Path,
                     help='local auxiliary scripts; defaults to project local_tools/')
    imp.add_argument('--provider-module',
                     help='optional module exporting create_provider(); external mode also loads jank frame identities')
    imp.add_argument('--provider-root', type=Path,
                     help='optional import root for --provider-module')
    imp.add_argument(
        '--provider', help='provider module name or Python file; replaces --provider-module/--provider-root')
    analyze = commands.add_parser('analyze')
    analyze.add_argument('run_dir')
    analyze.add_argument('--workers', type=int)
    analyze.add_argument('--backend', choices=['python', 'numpy', 'cpp'])
    resume = commands.add_parser('resume')
    resume.add_argument('run_dir', nargs='?')
    resume.add_argument('--latest', action='store_true')
    resume.add_argument('--workspace', default='outputs/vnext')
    resume.add_argument('--workers', type=int)
    resume.add_argument('--backend', choices=['python', 'numpy', 'cpp'])
    continuation = commands.add_parser('continue')
    continuation.add_argument('run_dir')
    continuation.add_argument('--additional-nodes', type=int, default=256)
    continuation.add_argument('--observation-id', action='append', default=[])
    revision = commands.add_parser(
        'revise', help='create a new immutable run with revised constraints')
    revision.add_argument('run_dir')
    revision.add_argument('--constraints', required=True)
    revision.add_argument('--run-id')
    revision.add_argument('--workers', type=int)
    revision.add_argument('--backend', choices=['python', 'numpy', 'cpp'])
    revision.add_argument('--import-only', action='store_true')
    render = commands.add_parser('render')
    render.add_argument('run_dir')
    status = commands.add_parser('status')
    status.add_argument('run_dir', nargs='?')
    status.add_argument('--latest', action='store_true')
    status.add_argument('--workspace', default='outputs/vnext')
    cancel = commands.add_parser(
        'cancel', help='request a durable cooperative stop for an active run')
    cancel.add_argument('run_dir')
    cancel.add_argument('--reason', default='user_requested')
    full = commands.add_parser('run', help='分析 Trace 文件或目录')
    _run_arguments(full, advanced=advanced)
    windows = commands.add_parser('run-windows', help='兼容入口；推荐 run --windows')
    windows.epilog = '推荐 perfsage-vnext run --windows 窗口.xlsx；完整参数：run-windows --help-all'
    windows.add_argument('excel', help='xlsx with Trace路径、开始时间、结束时间')
    windows.add_argument('--workspace', default='outputs/vnext', help='报告输出目录')
    windows.add_argument('--config', help='JSON 配置文件')
    windows.add_argument('--help-all', action='help', help=argparse.SUPPRESS)
    _window_arguments(windows, advanced=advanced)
    windows.add_argument(
        '--workers', type=int, help='并发数；配置 workers' if advanced else argparse.SUPPRESS)
    windows.add_argument('--backend', choices=['python', 'numpy', 'cpp'],
                         help='计算后端；配置 backend' if advanced else argparse.SUPPRESS)
    compare = commands.add_parser('compare')
    compare.add_argument('left')
    compare.add_argument('right')
    compare.add_argument('--output')
    reconcile = commands.add_parser(
        'reconcile', help='export the D4 analysis reconciliation package')
    reconcile.add_argument('run_dir')
    reconcile.add_argument('--output')
    reconcile.add_argument('--feedback')
    bench = commands.add_parser('benchmark')
    bench.add_argument('run_dir')
    bench.add_argument('--repeat', type=int, default=5)
    trace_bench = commands.add_parser(
        'trace-benchmark', help='measure first-parse throughput without PerfSage cache reuse')
    trace_bench.add_argument('inputs', nargs='+')
    trace_bench.add_argument('--repeat', type=int, default=1)
    trace_bench.add_argument(
        '--backend', choices=['python', 'numpy', 'cpp'], default='numpy')
    trace_bench.add_argument(
        '--max-trace-bytes', type=int, default=1024*1024*1024)
    trace_bench.add_argument('--max-events', type=int, default=20000000)
    trace_bench.add_argument('--output')
    stress = commands.add_parser(
        'stress', help='run a separate distinct-content synthetic batch pressure test')
    stress.add_argument('--workspace', default='outputs/vnext-stress')
    stress.add_argument('--traces', type=int, default=100)
    stress.add_argument('--cycles', type=int, default=20)
    stress.add_argument('--workers', type=int, default=8)
    stress.add_argument(
        '--backend', choices=['python', 'numpy', 'cpp'], default='numpy')
    stress.add_argument('--warm-repeats', type=int, default=0)
    return parser


def _normalize_request(args, parser):
    trace_root = None
    if args.command in ('status', 'resume'):
        if args.latest and args.run_dir:
            parser.error('--latest 不能与运行目录同时指定')
        if args.latest:
            try:
                args.run_dir = str(latest_run(
                    args.workspace, resumable=args.command == 'resume'))
            except ValueError as exc:
                parser.error(str(exc))
        elif not args.run_dir:
            parser.error('请指定运行目录，或使用 --latest')
    if args.command == 'run':
        if not args.windows and len(args.inputs) == 1 and Path(args.inputs[0]).suffix.lower() == '.xlsx':
            args.windows = args.inputs.pop()
        if args.windows:
            if len(args.inputs) > 1 or (args.inputs and not Path(args.inputs[0]).is_dir()):
                parser.error('窗口模式的输入路径必须是一个目录；也可省略并使用 Excel 中的 Trace 路径')
            # Do not silently discard options belonging to full-Trace ingestion.
            incompatible = ['baseline', 'provider', 'provider_module', 'provider_root', 'metrics',
                            'history_run', 'run_id', 'source_index', 'tool_dir', 'jank_mode', 'jank_marker', 'refresh_hz']
            if any(getattr(args, name) not in (None, [], '') for name in incompatible):
                parser.error('窗口模式不支持基线、Provider 或全量帧检测参数；请使用窗口及配置指定分析范围')
            trace_root = Path(
                args.inputs[0]).resolve() if args.inputs else None
            args.excel = args.windows
            args.command = 'run-windows'
        elif not args.inputs:
            parser.error('请提供 Trace 文件或目录，或使用 --windows 指定窗口文件')
        elif args.kind or args.frame_platform or args.app_name or args.download_workers is not None:
            parser.error(
                '--kind、--frame-platform、--app-name、--download-workers 需要 --windows')
    return trace_root


def _command_context(args, parser):
    from .configuration import load_configuration
    try:
        configuration = load_configuration(args.config) if args.command in (
            'run', 'import', 'run-windows') else {}
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    context = CommandContext(
        operations=dict(
            diagnose=diagnose,
            verify=verify,
            probe_inputs=probe_inputs,
            create_run=create_run,
            analyze_run=analyze_run,
            continue_investigation=continue_investigation,
            revise_run=revise_run,
            render_run=render_run,
            run_status=run_status,
            request_cancel=request_cancel,
            compare_results=compare_results,
            build_reconciliation=build_reconciliation,
            benchmark_run=benchmark_run,
            benchmark_traces=benchmark_traces,
            run_stress=run_stress,
            preflight=preflight,
            effective_configuration=effective_configuration,
        ),
        error=parser.error,
        prepare_inputs=lambda request: _configured_inputs(
            request, parser, configuration),
        prepare_windows=lambda request: _resolve_window_arguments(
            request, parser, configuration),
        configuration=configuration,
    )
    return context


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser(advanced='--help-all' in argv)
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format='%(asctime)s %(levelname)s %(message)s',
    )
    args.trace_root = _normalize_request(args, parser)
    result = execute_command(args, _command_context(args, parser))
    # Probe/diagnostic inventories also have summaries, but do not describe
    # analysed frames/windows and must not be formatted as analysis outcomes.
    if isinstance(result.get('summary'),dict) and result['summary'].get('unit'):
        print(completion_message(result['summary']), file=sys.stderr)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if args.command in ('doctor', 'verify') and not result['ok'] else 0
