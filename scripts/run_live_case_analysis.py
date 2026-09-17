"""Run the new engine for one real case; no demo fallback, no model calls."""
import argparse
import importlib
import json
import logging
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from perfsage.case_analysis_batch import CaseAnalysisBatch,CaseJob
from perfsage.live_case_input import load_live_case
from perfsage.diagnostics import configure_debug_logging
from perfsage.live_case_audit import source_inventory,audit_live_result
from perfsage.report_recovery import atomic_text


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--module',required=True)
    parser.add_argument('--engineering-root',required=True,type=Path)
    parser.add_argument('--app-name',required=True)
    parser.add_argument('--test-scene-name',required=True)
    parser.add_argument('--dataset-id',required=True,help='Stable ID for exactly this version comparison')
    parser.add_argument('--mode',choices=['difference','optimization'],default='difference')
    parser.add_argument('--output',type=Path,default=ROOT/'outputs/live_case_analysis')
    parser.add_argument('--state',type=Path,default=ROOT/'data/live_case_analysis.sqlite3')
    args=parser.parse_args()
    configure_debug_logging()
    try:
        sys.path.insert(0,str(args.engineering_root.resolve()))
        module=importlib.import_module(args.module)
        operation=module.create_operation_context_provider()
        trace=module.create_trace_context_provider()
        for obj,methods in ((operation,('load_operation_catalog','load_test_case_batch')),
                            (trace,('capabilities','query_batch'))):
            for method in methods:
                if not callable(getattr(obj,method,None)): raise ValueError('provider missing callable '+method)
        runner=CaseAnalysisBatch(args.state,args.output,args.dataset_id,trace,workers=1,
            trace_workers=1,scan_workers=1,review_frames=True,analyzer_options={'mode':args.mode})
        inventory={}
        def load():
            context=load_live_case(operation,args.app_name,args.test_scene_name,args.mode)
            inventory.update(source_inventory(context))
            return context
        result=runner.run([CaseJob(args.app_name+'::'+args.test_scene_name,load)])
        audit=audit_live_result(result,inventory) if inventory else {
            'status':'FAIL','issues':[{'code':'INPUT_LOAD_FAILED','message':'Inspect live_case_input/case_batch traceback'}]}
        audit_path=Path(result['index_path']).parent/'acceptance.json'
        atomic_text(audit_path,json.dumps(audit,ensure_ascii=False,indent=2))
        print(json.dumps({k:result[k] for k in ('completed_cases','failed_cases','report_path','index_path')},ensure_ascii=False),flush=True)
        print(json.dumps({'acceptance_status':audit['status'],'acceptance_path':str(audit_path)},ensure_ascii=False),flush=True)
        return 1 if result['failed_cases'] or audit['status']!='PASS' else 0
    except Exception:
        logging.getLogger('perfsage.pipeline').exception('stage=live_case_analysis status=failed')
        return 1


if __name__=='__main__': raise SystemExit(main())
