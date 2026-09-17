"""Exercise the new graph on synthetic raw facts, without touching production reports."""
import json
import argparse
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
sys.path.insert(0,str(ROOT))
from examples.service_generate_e2e_fixture import build_service_generate_inputs
from examples.progressive_trace_provider import DemoProgressiveTraceProvider
from run_test_case_diagnosis import _filter_case, _first_scope
from perfsage.analysis_state import AnalysisState
from perfsage.unified_case_analysis import UnifiedCaseAnalyzer
from perfsage.report_recovery import atomic_text
from perfsage.diagnostics import configure_debug_logging
from examples.direction_scan_fixture import with_state_scenario


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scenario', choices=['unchanged','workload','mixed'], default='unchanged')
    args = parser.parse_args()
    configure_debug_logging()
    full=build_service_generate_inputs(False)['operation_context']
    context=_filter_case(full,*_first_scope(full))
    context=with_state_scenario(context,args.scenario)
    # Synthetic event ownership is explicitly supplied, never inferred in the engine.
    for side in ('target','baseline'):
        for row in context[side]['frames']:
            row['process_name']='main'
    suffix = '' if args.scenario == 'unchanged' else '_'+args.scenario
    state=AnalysisState(ROOT/('outputs/unified_case_demo'+suffix+'.sqlite3'),'synthetic-case-v1')
    catalog=[dict(frame_key=str(r['trace_path_id'])+'::'+str(r['function_name']),
                  scope={k:r[k] for k in ('app_name','test_scene_name','test_scene_trial_id','operation_ordinal')})
             for r in context['target']['jank_frames']]
    state.register_frames(catalog)
    analyzer=UnifiedCaseAnalyzer(state,DemoProgressiveTraceProvider(context),interaction_matching=True)
    result=analyzer.run(context)
    for plan in result['frame_plan']:
        state.mark_frame(plan['frame_key'],'pending',plan['route'],{'reason':plan['reason']})
    result['coverage']=state.coverage()
    assert len(result['frame_plan'])==len(catalog)
    result['synthetic']=True
    output=ROOT/('outputs/unified_case_demo'+suffix+'.json')
    atomic_text(output,json.dumps(result,ensure_ascii=False,indent=2))
    print(json.dumps(dict(problems=len(result['problems']),planned_frames=len(result['frame_plan']),
                         trace_queries=result['trace_query_count'])),flush=True)
    print(output,flush=True)


if __name__=='__main__':
    main()
