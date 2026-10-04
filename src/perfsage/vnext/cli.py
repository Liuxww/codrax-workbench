"""Command line entry for the isolated PerfSage vNext engine."""
import argparse
import importlib
import importlib.util
import json
import logging
from pathlib import Path
import sys
from .engine import (create_run,revise_run,analyze_run,continue_investigation,render_run,
                     compare_results,probe_inputs,run_status,request_cancel)
from .benchmark import benchmark_run
from .doctor import diagnose
from .verification import verify
from .reconciliation import build_reconciliation
from .stress import run_stress
from .trace_benchmark import benchmark_traces


def main(argv=None):
    parser=argparse.ArgumentParser(prog='perfsage-vnext',description=__doc__)
    parser.add_argument('--verbose',action='store_true')
    commands=parser.add_subparsers(dest='command',required=True)
    doctor=commands.add_parser('doctor',help='check deployment, assets and optional native acceleration')
    doctor.add_argument('--workspace',default='outputs/vnext');doctor.add_argument('--require-native',action='store_true')
    doctor.add_argument('--config',help='validate merged runtime and external-tool configuration')
    verification=commands.add_parser('verify',help='run the installed end-to-end smoke verification')
    verification.add_argument('--workspace',default='outputs/vnext-verification')
    verification.add_argument('--workers',type=int,default=2)
    probe=commands.add_parser('probe');probe.add_argument('inputs',nargs='+');probe.add_argument('--output');probe.add_argument('--config');probe.add_argument('--metrics')
    imp=commands.add_parser('import');imp.add_argument('inputs',nargs='+');imp.add_argument('--baseline',action='append',default=[])
    imp.add_argument('--workspace',default='outputs/vnext');imp.add_argument('--metrics');imp.add_argument('--run-id')
    imp.add_argument('--backend',choices=['python','numpy','cpp']);imp.add_argument('--workers',type=int);imp.add_argument('--refresh-hz',type=float);imp.add_argument('--config');imp.add_argument('--source-index')
    imp.add_argument('--history-run',action='append',default=[])
    imp.add_argument('--jank-mode',choices=['trace_marker','frame_duration','frame_interval','present_fence','external'])
    imp.add_argument('--jank-marker',help='Trace marker name for trace_marker mode; advanced rules use --config')
    imp.add_argument('--tool-dir',type=Path,help='local auxiliary scripts; defaults to project local_tools/')
    imp.add_argument('--provider-module',help='optional module exporting create_provider(); external mode also loads jank frame identities')
    imp.add_argument('--provider-root',type=Path,help='optional import root for --provider-module')
    imp.add_argument('--provider',help='provider module name or Python file; replaces --provider-module/--provider-root')
    analyze=commands.add_parser('analyze');analyze.add_argument('run_dir');analyze.add_argument('--workers',type=int);analyze.add_argument('--backend',choices=['python','numpy','cpp'])
    resume=commands.add_parser('resume');resume.add_argument('run_dir');resume.add_argument('--workers',type=int);resume.add_argument('--backend',choices=['python','numpy','cpp'])
    continuation=commands.add_parser('continue');continuation.add_argument('run_dir');continuation.add_argument('--additional-nodes',type=int,default=256)
    continuation.add_argument('--observation-id',action='append',default=[])
    revision=commands.add_parser('revise',help='create a new immutable run with revised constraints')
    revision.add_argument('run_dir');revision.add_argument('--constraints',required=True)
    revision.add_argument('--run-id');revision.add_argument('--workers',type=int)
    revision.add_argument('--backend',choices=['python','numpy','cpp']);revision.add_argument('--import-only',action='store_true')
    render=commands.add_parser('render');render.add_argument('run_dir')
    status=commands.add_parser('status');status.add_argument('run_dir')
    cancel=commands.add_parser('cancel',help='request a durable cooperative stop for an active run')
    cancel.add_argument('run_dir');cancel.add_argument('--reason',default='user_requested')
    full=commands.add_parser('run');full.add_argument('inputs',nargs='+',help='target Trace file(s) or directory');full.add_argument('--baseline',action='append',default=[],help='baseline Trace file or directory');full.add_argument('--workspace',default='outputs/vnext',help='report output directory');full.add_argument('--metrics',help=argparse.SUPPRESS);full.add_argument('--run-id',help=argparse.SUPPRESS);full.add_argument('--workers',type=int,help='parallel Trace workers');full.add_argument('--backend',choices=['python','numpy','cpp'],help=argparse.SUPPRESS);full.add_argument('--refresh-hz',type=float,help=argparse.SUPPRESS);full.add_argument('--config',help=argparse.SUPPRESS);full.add_argument('--source-index',help=argparse.SUPPRESS)
    full.add_argument('--history-run',action='append',default=[],help=argparse.SUPPRESS)
    full.add_argument('--jank-mode',choices=['trace_marker','frame_duration','frame_interval','present_fence','external'])
    full.add_argument('--jank-marker',help='Trace marker name for trace_marker mode; advanced rules use --config')
    full.add_argument('--tool-dir',type=Path,help='local auxiliary scripts; defaults to project local_tools/')
    full.add_argument('--provider-module',help=argparse.SUPPRESS)
    full.add_argument('--provider-root',type=Path,help=argparse.SUPPRESS)
    full.add_argument('--provider',help='provider module name or Python file; replaces --provider-module/--provider-root')
    windows=commands.add_parser('run-windows',help='analyze Trace-local intervals listed in an Excel workbook')
    windows.add_argument('excel',help='xlsx with Trace路径、开始时间、结束时间')
    windows.add_argument('--kind',required=True,choices=['fence-gap','startup'],
                         help='fence gap or application startup; separate workbooks may use the same columns')
    windows.add_argument('--frame-platform',choices=['all','aosp','harmony'],default='all',
                         help='which application frame markers to analyze (default: all)')
    windows.add_argument('--workspace',default='outputs/window-analysis')
    windows.add_argument('--app-name',help='application name for all rows; optional when Excel has 应用名')
    windows.add_argument('--download-workers',type=int,default=4)
    windows.add_argument('--workers',type=int,default=2,help='parallel Trace parsing workers')
    windows.add_argument('--backend',choices=['python','numpy','cpp'],default='numpy')
    windows.add_argument('--config',help='vNext config for non-.sys binary Trace conversion')
    compare=commands.add_parser('compare');compare.add_argument('left');compare.add_argument('right');compare.add_argument('--output')
    reconcile=commands.add_parser('reconcile',help='export the D4 analysis reconciliation package')
    reconcile.add_argument('run_dir');reconcile.add_argument('--output');reconcile.add_argument('--feedback')
    bench=commands.add_parser('benchmark');bench.add_argument('run_dir');bench.add_argument('--repeat',type=int,default=5)
    trace_bench=commands.add_parser('trace-benchmark',help='measure first-parse throughput without PerfSage cache reuse')
    trace_bench.add_argument('inputs',nargs='+');trace_bench.add_argument('--repeat',type=int,default=1)
    trace_bench.add_argument('--backend',choices=['python','numpy','cpp'],default='numpy')
    trace_bench.add_argument('--max-trace-bytes',type=int,default=1024*1024*1024)
    trace_bench.add_argument('--max-events',type=int,default=20000000);trace_bench.add_argument('--output')
    stress=commands.add_parser('stress',help='run a separate distinct-content synthetic batch pressure test')
    stress.add_argument('--workspace',default='outputs/vnext-stress');stress.add_argument('--traces',type=int,default=100)
    stress.add_argument('--cycles',type=int,default=20);stress.add_argument('--workers',type=int,default=8)
    stress.add_argument('--backend',choices=['python','numpy','cpp'],default='numpy')
    stress.add_argument('--warm-repeats',type=int,default=0)
    args=parser.parse_args(argv);logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,format='%(asctime)s %(levelname)s %(message)s')
    if args.command=='doctor':
        result=diagnose(args.workspace,args.require_native,args.config)
    elif args.command=='verify':
        result=verify(args.workspace,args.workers)
    elif args.command=='probe':
        result=probe_inputs(args.inputs,output=args.output,config_path=args.config,metrics=args.metrics)
    elif args.command=='run-windows':
        from .window_analysis import run_window_workbook
        report=run_window_workbook(args.excel,args.workspace,kind=args.kind,
            download_workers=args.download_workers,trace_workers=args.workers,
            backend=args.backend,config_path=args.config,app_name=args.app_name,
            frame_platform=args.frame_platform)
        summary=json.loads((report.parent/'result.json').read_text(encoding='utf-8'))
        result=dict(status=summary.get('status','completed'),report=str(report),
                    result=str(report.parent/'result.json'))
        if args.kind=='startup':
            result.update(startup_count=len(summary.get('startups',[])),
                          unresolved_count=sum(item.get('status')=='application_unresolved'
                                               for item in summary.get('windows',[])))
        elif args.kind=='fence-gap':
            from collections import Counter
            result['diagnostic_reasons']=dict(Counter(
                row.get('diagnostic_reason','unknown') for row in summary.get('windows',[])))
            result['unresolved_windows']=[dict(
                row=row['window']['row'],
                start_ms=row['window']['start_ms'],end_ms=row['window']['end_ms'],
                conclusion=row.get('conclusion'),
                diagnostic_reason=row.get('diagnostic_reason'),
                diagnostic_detail=row.get('diagnostic_detail'),
                frame_decision=(row.get('frame_decision') or {}).get('kind'),
                unresolved_diagnostics=row.get('unresolved_diagnostics') or [])
                for row in summary.get('windows',[])
                if row.get('diagnostic_reason') in (
                    'buffer_submitted_fence_cause_unlinked','frame_cause_not_supported',
                    'scheduler_evidence_missing','long_frame_query_empty',
                    'supported_mechanism_title_unmapped','render_frame_id_unavailable',
                    'application_renderthread_unmatched','application_frame_not_found')]
            result['renderthread_unmatched_details']=dict(Counter(
                row.get('diagnostic_detail','unknown') for row in summary.get('windows',[])
                if row.get('diagnostic_reason')=='application_renderthread_unmatched'))
    elif args.command in ('import','run'):
        provider=None
        if args.provider and (args.provider_module or args.provider_root):
            parser.error('--provider cannot be combined with --provider-module/--provider-root')
        if args.provider or args.provider_module:
            if args.provider and Path(args.provider).is_file():
                path=Path(args.provider).resolve()
                spec=importlib.util.spec_from_file_location('_perfsage_user_provider',path)
                if spec is None or spec.loader is None:parser.error('cannot load provider file: '+str(path))
                module=importlib.util.module_from_spec(spec)
                sys.path.insert(0,str(path.parent))
                sys.modules[spec.name]=module
                spec.loader.exec_module(module)
            elif args.provider:
                module=importlib.import_module(args.provider)
            else:
                if args.provider_root:sys.path.insert(0,str(args.provider_root.resolve()))
                module=importlib.import_module(args.provider_module)
            factory=getattr(module,'create_provider',None)
            if not callable(factory):parser.error('provider must export create_provider()')
            provider=factory()
        run=create_run(args.inputs,args.workspace,baseline=args.baseline,metrics=args.metrics,refresh_hz=args.refresh_hz,run_id=args.run_id,backend=args.backend,workers=args.workers,config_path=args.config,source_index=args.source_index,history_runs=args.history_run,jank_mode=args.jank_mode,jank_marker=args.jank_marker,provider=provider,tool_dir=args.tool_dir)
        if args.command=='import':result=dict(run_dir=str(run),next='analyze')
        else:
            data=analyze_run(run);result=dict(run_dir=str(run),status=data['status'],report=str(run/'report.html'))
    elif args.command in ('analyze','resume'):
        data=analyze_run(args.run_dir,workers=args.workers,backend=args.backend,resume=args.command=='resume');result=dict(status=data['status'],report=str(Path(args.run_dir)/'report.html'))
    elif args.command=='continue':
        data=continue_investigation(args.run_dir,additional_nodes=args.additional_nodes,
                                    observation_ids=args.observation_id or None)
        result=dict(status=data['status'],generation=data.get('analysis_generation',1),
                    continuation=data.get('continuations',[])[-1],report=str(Path(args.run_dir)/'report.html'))
    elif args.command=='revise':
        constraints_path=Path(args.constraints)
        constraints=json.loads(constraints_path.read_text(encoding='utf-8'))
        if not isinstance(constraints,dict):parser.error('--constraints must contain a JSON object')
        run=revise_run(args.run_dir,constraints,run_id=args.run_id,workers=args.workers,backend=args.backend)
        if args.import_only:result=dict(run_dir=str(run),parent_run_dir=str(Path(args.run_dir).resolve()),next='analyze')
        else:
            data=analyze_run(run);result=dict(run_dir=str(run),parent_run_dir=str(Path(args.run_dir).resolve()),
                                               status=data['status'],report=str(run/'report.html'))
    elif args.command=='render':result=dict(report=str(render_run(args.run_dir)))
    elif args.command=='status':result=run_status(args.run_dir)
    elif args.command=='cancel':result=request_cancel(args.run_dir,args.reason)
    elif args.command=='compare':
        result=compare_results(args.left,args.right)
        if args.output:Path(args.output).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    elif args.command=='reconcile':
        result=build_reconciliation(args.run_dir,args.output,args.feedback)
    elif args.command=='benchmark':
        result=benchmark_run(args.run_dir,args.repeat)
    elif args.command=='trace-benchmark':
        result=benchmark_traces(args.inputs,args.repeat,args.backend,args.max_trace_bytes,args.max_events)
        if args.output:Path(args.output).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    else:
        result=run_stress(args.workspace,args.traces,args.cycles,args.workers,args.backend,args.warm_repeats)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 1 if args.command in ('doctor','verify') and not result['ok'] else 0
