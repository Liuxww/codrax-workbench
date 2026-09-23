"""PerfSage-led analysis entry. Source configuration belongs to the provider."""
import argparse
from concurrent.futures import ThreadPoolExecutor, ProcessPoolExecutor, as_completed
import html
import importlib
import json
import logging
import multiprocessing
from pathlib import Path
import sys
from threading import BoundedSemaphore
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from perfsage.provider_v2 import ProviderSession
from perfsage.analysis_progress import AnalysisProgress
from perfsage.diagnostics import configure_debug_logging
from perfsage.live_case_audit import source_inventory
from perfsage.report_recovery import atomic_text
from perfsage.problem_history import ProblemHistory
from perfsage.live_report import publish_six_page_report
from perfsage.live_case_execution import analyze_case, initialize_case_process, analyze_case_in_process
from perfsage.trace_fact_cache import TraceFactCache, cache_options
from perfsage.analysis_focus import load_focus_policy
from dataclasses import asdict


def run(provider, output, *, mode='auto', workers=8, case_workers=1, stage='all', history_ids=(), history_database=None,
        case_executor='thread', provider_module=None, provider_root=None, test_case_name=None,
        trace_cache_config=None, focus_config=None):
    focus_policy = asdict(load_focus_policy(focus_config))
    if stage not in ('first', 'all'):
        raise ValueError('stage must be first or all')
    if isinstance(workers,bool) or not isinstance(workers,int) or workers<1:
        raise ValueError('workers must be a positive integer')
    if isinstance(case_workers,bool) or not isinstance(case_workers,int) or case_workers<1:
        raise ValueError('case_workers must be a positive integer')
    if case_executor not in ('thread', 'process'):
        raise ValueError('case_executor must be thread or process')
    if case_executor == 'process' and not provider_module:
        raise ValueError('process execution requires provider_module exporting create_provider()')
    if test_case_name is not None and (not isinstance(test_case_name, str) or not test_case_name.strip()):
        raise ValueError('test_case_name must be a nonempty exact case name')
    output = Path(output)
    session = ProviderSession(provider)
    session.list_applications()  # Organization only: never a restrictive app filter.
    catalog = session.list_operations()
    if mode == 'auto': mode = 'difference' if 'baseline' in catalog else 'optimization'
    cases = sorted({r['test_case_name'] for r in catalog['target']})
    if not cases: raise ValueError('target operation catalog contains no cases')
    available_case_count = len(cases)
    if test_case_name is not None:
        if test_case_name not in cases:
            raise ValueError(
                f'test_case_name={test_case_name!r} not found in target operation catalog; '
                f'exact match required; available_cases={len(cases)}, examples={cases[:10]!r}; '
                'no cases scheduled')
        # Select before loading frame tables or submitting any tasks. Keep the
        # full catalog so baseline data and every execution of this case survive.
        cases = [test_case_name]
    history = ProblemHistory(history_database or output/'problem_history.sqlite3', history_ids)
    # A fresh namespace is essential: source selection is deliberately opaque.
    run_id = uuid4().hex
    fact_cache_options = cache_options(output, run_id,
        ['target', 'baseline'] if mode == 'difference' else ['target'], trace_cache_config)
    session.trace_fact_cache = TraceFactCache(**fact_cache_options)
    output = output / run_id
    results = []
    analyzed_scopes = []
    output.mkdir(parents=True, exist_ok=True)
    atomic_text(output/'trace_cache.json', json.dumps(fact_cache_options, ensure_ascii=False, indent=2))
    logging.getLogger('perfsage.pipeline').info(
        'stage=trace_cache event=configured status=ready directory=%s sources=%s',
        fact_cache_options['root'], json.dumps(fact_cache_options['sources'], ensure_ascii=False))
    # A single gate bounds actual evidence calls across all cases/processes.
    # Never multiply the configured budget by nested case/Trace executors.
    mp_context = multiprocessing.get_context('spawn') if case_executor == 'process' else None
    trace_gate = mp_context.BoundedSemaphore(workers) if mp_context else BoundedSemaphore(workers)

    def publish():
        atomic_text(output/'index.json', json.dumps(results, ensure_ascii=False, indent=2))
        links = []
        for item in results:
            name = html.escape(item['test_case_name'])
            label = html.escape(item['status'])
            if item.get('reason'): label += ' · '+html.escape(item['reason'])
            report = item.get('report_path')
            href = Path(report).relative_to(output).as_posix() if report else None
            links.append('<li>'+name+' — '+label+
                         (f' <a href="{html.escape(href, quote=True)}">查看报告</a>' if href else '')+'</li>')
        atomic_text(output/'index.html', '<!doctype html><meta charset="utf-8"><title>用例分析报告</title>'
                    '<h1>用例分析报告</h1><ul>'+''.join(links)+'</ul>'+
                    ('<h2>尚无法核查的所选历史问题</h2><ul>'+''.join(
                        '<li>'+html.escape(r['title'])+'：'+html.escape(r['reason'])+'</li>'
                        for r in history.unvisited(analyzed_scopes))+'</ul>' if history.unvisited(analyzed_scopes) else ''))

    def run_case(case_name):
        return analyze_case(case_name, session=session, provider=provider, output=output,
                            mode=mode, workers=workers, stage=stage, history=history,
                            trace_gate=trace_gate, inventory_fn=source_inventory, focus_policy=focus_policy)

    active_case_workers=min(case_workers,len(cases))
    logging.getLogger('perfsage.pipeline').info(
        'stage=case_scheduler event=started status=started cases=%d case_workers=%d inner_workers=%d '
        'executor=%s global_evidence_workers=%d available_cases=%d test_case_name=%r',
        len(cases),active_case_workers,workers,case_executor,workers,available_case_count,test_case_name)
    completed={}
    progress=AnalysisProgress('case_analysis_progress',len(cases))

    def record_completion(name, item, scopes):
        completed[name]=item
        progress.advance(failed=item['status'] not in {'PASS','SKIPPED'})
        analyzed_scopes.extend(scopes)
        results[:]=[completed[key] for key in cases if key in completed]
        publish()  # Failed or unfinished siblings cannot erase completed reports.
        logging.getLogger('perfsage.pipeline').info(
            'stage=case_scheduler event=completed case=%s status=%s completed=%d total=%d '
            'load_seconds=%s prepare_seconds=%s analysis_seconds=%s total_seconds=%s',
            name,item['status'],len(completed),len(cases),
            *(item.get('timings',{}).get(key,'-') for key in
              ('load_seconds','prepare_seconds','analysis_seconds','total_seconds')))

    if case_executor == 'process':
        options = dict(output=str(output), mode=mode, workers=workers, stage=stage,
                       history_ids=list(history_ids), history_database=str(history.path),
                       trace_fact_cache_options=fact_cache_options, focus_policy=focus_policy)
        pool = ProcessPoolExecutor(max_workers=active_case_workers, mp_context=mp_context,
            initializer=initialize_case_process,
            initargs=(provider_module, str(provider_root) if provider_root else None, options, trace_gate))
        task = analyze_case_in_process
    else:
        pool = ThreadPoolExecutor(max_workers=active_case_workers,thread_name_prefix='perfsage-test-case')
        task = run_case
    with pool:
        futures={}
        submission_error=None
        for name in cases:
            if submission_error is None:
                try:
                    futures[pool.submit(task,name)]=name
                    continue
                except Exception as exc:
                    submission_error=type(exc).__name__
                    logging.getLogger('perfsage.pipeline').exception(
                        'stage=case_scheduler status=failed action=collect_submitted_tasks case=%s',name)
            record_completion(name, dict(test_case_name=name,status='FAIL',error_type=submission_error), [])
        for future in as_completed(futures):
            name=futures[future]
            try:
                item,scopes=future.result()
            except Exception as exc:
                logging.getLogger('perfsage.pipeline').exception(
                    'stage=case_scheduler status=failed case=%s executor=%s',name,case_executor)
                item,scopes=dict(test_case_name=name,status='FAIL',error_type=type(exc).__name__),[]
            record_completion(name, item, scopes)
    report_progress=AnalysisProgress('report_publish_progress',1)
    publish_six_page_report(output, [r['report_inputs'] for r in results if r.get('report_inputs')])
    report_progress.advance()
    return dict(report_path=str(output/'report.html'), index_path=str(output/'index.html'), results=results, analysis_stage=stage,
                trace_cache=fact_cache_options,
                status='PASS' if all(r['status'] in {'PASS','SKIPPED'} for r in results) else 'FAIL')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--module', required=True, help='Module exporting create_provider()')
    parser.add_argument('--analysis-type', choices=['frame','startup'], default='frame',
                        help='frame: existing analysis; startup: scan_startups metadata and local ftrace analysis')
    parser.add_argument('--provider-root', type=Path, help='Optional import root for the provider module')
    parser.add_argument('--test-case-name', help='Analyze only this exact target case name, keeping its executions and baseline; omitted: all cases')
    parser.add_argument('--mode', choices=['auto','difference','optimization'], default='auto')
    parser.add_argument('--output', type=Path, default=ROOT/'outputs/live_case_analysis')
    parser.add_argument('--workers', type=int, default=8,
                        help='Global concurrent evidence-call limit, also bounds per-case work; use 1 for debugging')
    parser.add_argument('--case-workers', type=int, default=1,
                        help='Concurrent cases (default 1); process mode also parallelizes CPU work')
    parser.add_argument('--case-executor', choices=['thread','process'], default='thread',
                        help='process: independent provider per worker and CPU parallelism; thread: compatible shared provider (default)')
    parser.add_argument('--stage', choices=['first','all'], default='all',
                        help='first: complete cross-frame analysis including Trace evidence; all: also perform frame review (default)')
    parser.add_argument('--history-id', action='append', default=[], help='Historical problem archive ID; repeat to select several')
    parser.add_argument('--history-database', type=Path, help='Local problem archive database; defaults to OUTPUT/problem_history.sqlite3')
    args = parser.parse_args()
    configure_debug_logging()
    try:
        if args.provider_root: sys.path.insert(0,str(args.provider_root.resolve()))
        module = importlib.import_module(args.module)
        if args.analysis_type == 'startup':
            from perfsage.startup_pipeline import run_startup_analysis
            result = run_startup_analysis(module.create_provider(analysis_type='startup'),
                                          args.output, workers=args.workers)
            print(json.dumps(result,ensure_ascii=False),flush=True)
            return 0 if result['status']=='PASS' else 1
        result = run(module.create_provider(),args.output,mode=args.mode,workers=args.workers,
                     case_workers=args.case_workers,stage=args.stage,
                     history_ids=args.history_id,history_database=args.history_database,
                     case_executor=args.case_executor,provider_module=args.module,provider_root=args.provider_root,
                     test_case_name=args.test_case_name)
        print(json.dumps(result,ensure_ascii=False),flush=True)
        return 0 if result['status']=='PASS' else 1
    except Exception:
        logging.getLogger('perfsage.pipeline').exception('stage=live_case_analysis status=failed')
        return 1


if __name__=='__main__': raise SystemExit(main())
