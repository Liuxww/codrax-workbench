"""PerfSage-led analysis entry. Source configuration belongs to the provider."""
import argparse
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
from perfsage.diagnostics import configure_debug_logging
from perfsage.live_case_audit import source_inventory, audit_live_batch
from perfsage.report_recovery import atomic_text


def run(provider, output, *, mode='auto', workers=8):
    if isinstance(workers,bool) or not isinstance(workers,int) or workers<1:
        raise ValueError('workers must be a positive integer')
    output = Path(output)
    # A fresh namespace is essential: source selection is deliberately opaque.
    output = output / uuid4().hex
    session = ProviderSession(provider)
    session.list_applications()  # Organization only: never a restrictive app filter.
    catalog = session.list_operations()
    if mode == 'auto': mode = 'difference' if 'baseline' in catalog else 'optimization'
    bridge = ProviderV2Bridge(session)
    cases = sorted({r['test_case_name'] for r in catalog['target']})
    if not cases: raise ValueError('target operation catalog contains no cases')
    results = []
    output.mkdir(parents=True, exist_ok=True)

    def publish():
        atomic_text(output/'index.json', json.dumps(results, ensure_ascii=False, indent=2))
        links = []
        for item in results:
            name = html.escape(item['test_case_name'])
            label = html.escape(item['status'])
            report = item.get('report_path')
            href = Path(report).relative_to(output).as_posix() if report else None
            links.append('<li>'+name+' — '+label+
                         (f' <a href="{html.escape(href, quote=True)}">查看报告</a>' if href else '')+'</li>')
        atomic_text(output/'report.html', '<!doctype html><meta charset="utf-8"><title>用例分析报告</title>'
                    '<h1>用例分析报告</h1><ul>'+''.join(links)+'</ul>')

    for case_name in cases:
        try:
            loaded = session.load_case(case_name, mode=mode)
            contexts = engine_contexts(loaded)
            inventories, jobs = {}, []
            for app, context in contexts.items():
                key = fingerprint([case_name,app])
                inventories[key] = source_inventory(context)
                jobs.append(CaseJob(key, lambda context=context: context))
            options = {'mode':mode, 'interaction_matching':True}
            for method, option in (('load_function_statistics','function_statistics_provider'),
                                   ('load_blocking_thread_statistics','blocking_statistics_provider')):
                if callable(getattr(provider,method,None)): options[option]=bridge
                else: logging.getLogger('perfsage.pipeline').warning('stage=provider_setup method=%s status=unsupported',method)
            runner = CaseAnalysisBatch(output/'state.sqlite3', output, case_name, bridge,
                workers=workers, trace_workers=workers, scan_workers=workers, review_frames=True, analyzer_options=options)
            result = runner.run(jobs)
            audit = audit_live_batch(result,inventories,[j.case_id for j in jobs])
            atomic_text(Path(result['index_path']).parent/'acceptance.json', json.dumps(audit,ensure_ascii=False,indent=2))
            results.append(dict(test_case_name=case_name,status=audit['status'],report_path=result['report_path'],
                                completed_cases=result['completed_cases'],failed_cases=result['failed_cases']))
        except Exception as exc:
            logging.getLogger('perfsage.pipeline').error('stage=provider_case status=failed case=%s error_type=%s',case_name,type(exc).__name__)
            results.append(dict(test_case_name=case_name,status='FAIL',error_type=type(exc).__name__))
        publish()  # Failed later cases cannot erase earlier reports.
        session.release_case(case_name)
    return dict(report_path=str(output/'report.html'), results=results,
                status='PASS' if all(r['status']=='PASS' for r in results) else 'FAIL')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--module', required=True, help='Module exporting create_provider()')
    parser.add_argument('--provider-root', type=Path, help='Optional import root for the provider module')
    parser.add_argument('--mode', choices=['auto','difference','optimization'], default='auto')
    parser.add_argument('--output', type=Path, default=ROOT/'outputs/live_case_analysis')
    parser.add_argument('--workers', type=int, default=8, help='Concurrency within a loaded case; use 1 for debugging')
    args = parser.parse_args()
    configure_debug_logging()
    try:
        if args.provider_root: sys.path.insert(0,str(args.provider_root.resolve()))
        module = importlib.import_module(args.module)
        result = run(module.create_provider(),args.output,mode=args.mode,workers=args.workers)
        print(json.dumps(result,ensure_ascii=False),flush=True)
        return 0 if result['status']=='PASS' else 1
    except Exception:
        logging.getLogger('perfsage.pipeline').exception('stage=live_case_analysis status=failed')
        return 1


if __name__=='__main__': raise SystemExit(main())
