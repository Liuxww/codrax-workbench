"""PerfSage-led analysis entry. Source configuration belongs to the provider."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import html
import importlib
import json
import logging
from pathlib import Path
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from perfsage.provider_v2 import ProviderSession
from perfsage.provider_v2_bridge import ProviderV2Bridge, engine_contexts
from perfsage.case_analysis_batch import CaseAnalysisBatch, CaseJob
from perfsage.analysis_state import fingerprint
from perfsage.analysis_progress import AnalysisProgress
from perfsage.diagnostics import configure_debug_logging
from perfsage.live_case_audit import source_inventory, audit_live_batch
from perfsage.report_recovery import atomic_text
from perfsage.problem_history import ProblemHistory
from perfsage.live_report import save_report_inputs, publish_six_page_report


def run(provider, output, *, mode='auto', workers=8, case_workers=1, stage='all', history_ids=(), history_database=None):
    if stage not in ('first', 'all'):
        raise ValueError('stage must be first or all')
    if isinstance(workers,bool) or not isinstance(workers,int) or workers<1:
        raise ValueError('workers must be a positive integer')
    if isinstance(case_workers,bool) or not isinstance(case_workers,int) or case_workers<1:
        raise ValueError('case_workers must be a positive integer')
    output = Path(output)
    history = ProblemHistory(history_database or output/'problem_history.sqlite3', history_ids)
    # A fresh namespace is essential: source selection is deliberately opaque.
    output = output / uuid4().hex
    session = ProviderSession(provider)
    session.list_applications()  # Organization only: never a restrictive app filter.
    catalog = session.list_operations()
    if mode == 'auto': mode = 'difference' if 'baseline' in catalog else 'optimization'
    cases = sorted({r['test_case_name'] for r in catalog['target']})
    if not cases: raise ValueError('target operation catalog contains no cases')
    results = []
    analyzed_scopes = []
    output.mkdir(parents=True, exist_ok=True)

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

    def analyze_case(case_name):
        # Heavy frame tables and identities are isolated per case.  Only the
        # validated, immutable catalogs are reused, so one completed case can be
        # released while siblings continue running.
        case_session = session.fork_catalogs()
        try:
            loaded = case_session.load_case(case_name, mode=mode, skip_without_target_jank=True)
            if loaded.get('skip_reason') == 'target_no_jank':
                return (dict(test_case_name=case_name,analysis_stage=stage,status='SKIPPED',
                    reason='目标无丢帧',completed_cases=0,failed_cases=0),[])
            if not loaded['target']['frames']:
                logging.getLogger('perfsage.pipeline').warning(
                    'stage=case_analysis status=skipped case=%s reason=target_no_frames',case_name)
                return (dict(test_case_name=case_name,analysis_stage=stage,status='SKIPPED',
                    reason='目标无帧数据',completed_cases=0,failed_cases=0),[])
            bridge = ProviderV2Bridge(case_session)
            contexts = engine_contexts(loaded, session=case_session)
            inventories, jobs = {}, []
            for app, context in contexts.items():
                key = fingerprint([case_name,app])
                inventories[key] = source_inventory(context)
                jobs.append(CaseJob(key, lambda context=context: context))
            logging.getLogger('perfsage.pipeline').info(
                'stage=analysis_setup case=%s requested_stage=%s frame_review_enabled=%s',
                case_name, stage, stage == 'all')
            options = {'mode':mode, 'interaction_matching':True, 'problem_history':history}
            for method, option in (('load_function_statistics','function_statistics_provider'),
                                   ('load_blocking_thread_statistics','blocking_statistics_provider')):
                if callable(getattr(provider,method,None)): options[option]=bridge
                else: logging.getLogger('perfsage.pipeline').warning('stage=provider_setup method=%s status=unsupported',method)
            runner = CaseAnalysisBatch(output/('state-'+fingerprint(case_name)[:16]+'.sqlite3'), output, case_name, bridge,
                workers=workers, trace_workers=workers, scan_workers=workers, review_frames=stage == 'all', analyzer_options=options)
            result = runner.run(jobs)
            scopes=[]
            for case in result.get('cases',[]):
                path=case.get('stages',{}).get('analysis')
                if path:
                    scopes.append(json.loads(Path(path).read_text(encoding='utf-8'))['scope'])
            audit = audit_live_batch(result,inventories,[j.case_id for j in jobs], analysis_stage=stage)
            atomic_text(Path(result['index_path']).parent/'acceptance.json', json.dumps(audit,ensure_ascii=False,indent=2))
            report_inputs = save_report_inputs(Path(result['index_path']).parent, loaded, result)
            return (dict(test_case_name=case_name,analysis_stage=stage,status=audit['status'],report_path=result['report_path'],
                         report_inputs=report_inputs,
                         completed_cases=result['completed_cases'],failed_cases=result['failed_cases']),scopes)
        except Exception as exc:
            logging.getLogger('perfsage.pipeline').exception('stage=provider_case status=failed case=%s error_type=%s',case_name,type(exc).__name__)
            return (dict(test_case_name=case_name,status='FAIL',error_type=type(exc).__name__),[])
        finally:
            case_session.release_case(case_name)

    active_case_workers=min(case_workers,len(cases))
    logging.getLogger('perfsage.pipeline').info(
        'stage=case_scheduler status=started cases=%d case_workers=%d inner_workers=%d',
        len(cases),active_case_workers,workers)
    completed={}
    progress=AnalysisProgress('case_analysis_progress',len(cases))
    with ThreadPoolExecutor(max_workers=active_case_workers,thread_name_prefix='perfsage-test-case') as pool:
        futures={pool.submit(analyze_case,name):name for name in cases}
        for future in as_completed(futures):
            name=futures[future]
            item,scopes=future.result()
            completed[name]=item
            progress.advance(failed=item['status'] not in {'PASS','SKIPPED'},pending=item['status']=='SKIPPED')
            analyzed_scopes.extend(scopes)
            results[:]=[completed[key] for key in cases if key in completed]
            publish()  # Failed or unfinished siblings cannot erase completed reports.
            logging.getLogger('perfsage.pipeline').info(
                'stage=case_scheduler case=%s status=%s completed=%d total=%d',
                name,item['status'],len(completed),len(cases))
    report_progress=AnalysisProgress('report_publish_progress',1)
    publish_six_page_report(output, [r['report_inputs'] for r in results if r.get('report_inputs')])
    report_progress.advance()
    return dict(report_path=str(output/'report.html'), index_path=str(output/'index.html'), results=results, analysis_stage=stage,
                status='PASS' if all(r['status'] in {'PASS','SKIPPED'} for r in results) else 'FAIL')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--module', required=True, help='Module exporting create_provider()')
    parser.add_argument('--provider-root', type=Path, help='Optional import root for the provider module')
    parser.add_argument('--mode', choices=['auto','difference','optimization'], default='auto')
    parser.add_argument('--output', type=Path, default=ROOT/'outputs/live_case_analysis')
    parser.add_argument('--workers', type=int, default=8, help='Concurrency within a loaded case; use 1 for debugging')
    parser.add_argument('--case-workers', type=int, default=1,
                        help='Concurrent case loaders (default 1: matching/scanning are CPU-bound; increase only for I/O-bound providers)')
    parser.add_argument('--stage', choices=['first','all'], default='all',
                        help='first: complete cross-frame analysis including Trace evidence; all: also perform frame review (default)')
    parser.add_argument('--history-id', action='append', default=[], help='Historical problem archive ID; repeat to select several')
    parser.add_argument('--history-database', type=Path, help='Local problem archive database; defaults to OUTPUT/problem_history.sqlite3')
    args = parser.parse_args()
    configure_debug_logging()
    try:
        if args.provider_root: sys.path.insert(0,str(args.provider_root.resolve()))
        module = importlib.import_module(args.module)
        result = run(module.create_provider(),args.output,mode=args.mode,workers=args.workers,
                     case_workers=args.case_workers,stage=args.stage,
                     history_ids=args.history_id,history_database=args.history_database)
        print(json.dumps(result,ensure_ascii=False),flush=True)
        return 0 if result['status']=='PASS' else 1
    except Exception:
        logging.getLogger('perfsage.pipeline').exception('stage=live_case_analysis status=failed')
        return 1


if __name__=='__main__': raise SystemExit(main())
