"""Run real analysis on two synthetic cases with independently saved stages."""
from pathlib import Path
import sys
import json
from copy import deepcopy
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'src'),str(ROOT)]
from examples.service_generate_e2e_fixture import build_service_generate_inputs
from examples.direction_scan_fixture import with_state_scenario
from examples.progressive_trace_provider import DemoProgressiveTraceProvider
from perfsage.case_analysis_batch import CaseAnalysisBatch, CaseJob
from perfsage.diagnostics import configure_debug_logging
from perfsage.history_store import HistoryStore
from perfsage.case_history import CaseHistoryReference
from run_test_case_diagnosis import _filter_case


def main():
    configure_debug_logging()
    full=build_service_generate_inputs(False)['operation_context']
    scopes=sorted({(r['app_name'],r['test_scene_name']) for r in full['target']['frames']})[:2]
    optimization='--optimization' in sys.argv
    def load(app,scene):
        data=with_state_scenario(_filter_case(full,app,scene),'mixed')
        if optimization: data['baseline']={}
        return data
    # Fixture data are small; production loaders should query one case lazily.
    jobs=[CaseJob('synthetic-case-'+str(i),
          lambda app=app,scene=scene:load(app,scene))
          for i,(app,scene) in enumerate(scopes)]
    provider=DemoProgressiveTraceProvider(full)
    options={'mode':'optimization' if optimization else 'difference'}
    if '--history' in sys.argv:
        # Synthetic raw history, not prefilled findings. Selection order is explicit.
        store=HistoryStore(ROOT/'outputs/case_batch_history_demo.sqlite3')
        ids=[]
        for index,factor in enumerate((0.98,1.0,1.02),1):
            snapshot=deepcopy(full['baseline'])
            for row in snapshot['frames']:
                row['function_cost']*=factor
            ids.append(store.import_snapshot(snapshot,label='模拟历史版本'+str(index)))
        options['history_reference']=CaseHistoryReference(store,ids)
    runner=CaseAnalysisBatch(ROOT/'outputs/case_batch_demo.sqlite3',ROOT/'outputs/case_batch_demo',
        'synthetic-batch-v1'+('-optimization' if optimization else '')+('-history' if '--history' in sys.argv else ''),provider,
        workers=2,trace_workers=2,review_frames=True,analyzer_options=options)
    result=runner.run(jobs)
    print(json.dumps({k:result[k] for k in ('completed_cases','failed_cases','index_path','report_path')}),flush=True)


if __name__=='__main__': main()
