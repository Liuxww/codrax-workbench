"""Read-only existing Trace validation of exclusive-load and root decisions.

Parse/query once, then compare HEAD's function accountant against the current
accountant on exactly the same facts. Timings exclude parsing and fact queries.
"""
import argparse
import ast
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from time import perf_counter
from statistics import median

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from perfsage.trace_pipeline_vnext import snapshot,file_digest,query_snapshot
from perfsage.analysis import function_load,rules
from perfsage.analysis import frequency_effects
from perfsage.analysis.pipeline import analyze_observation
from perfsage.vnext.artifact_io import write_json


def reference_accountant():
    source=subprocess.check_output(['git','show','HEAD:src/perfsage/analysis/function_load.py'],cwd=str(ROOT)).decode('utf8')
    namespace={}
    exec(compile(ast.parse(source),'<HEAD-function-load>','exec'),namespace)
    return namespace['aggregate_exclusive_load']


def reference_function(module,path,name):
    source=subprocess.check_output(['git','show','HEAD:'+path],cwd=str(ROOT)).decode('utf8')
    node=next(row for row in ast.parse(source).body if isinstance(row,ast.FunctionDef) and row.name==name)
    namespace=dict(module.__dict__)
    exec(compile(ast.Module(body=[node],type_ignores=[]),'<HEAD-'+name+'>','exec'),namespace)
    return namespace[name]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--trace',type=Path,action='append',required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--repeat',type=int,default=3)
    parser.add_argument('--limit',type=int,default=50)
    parser.add_argument('--max-events',type=int,default=1000000)
    args=parser.parse_args()
    if min(args.repeat,args.limit,args.max_events)<1:parser.error('positive repeat/limit/max-events required')
    if args.output.exists():parser.error('output already exists; preserve prior measurements')
    original=reference_accountant();current=rules.aggregate_exclusive_load
    current_supply=rules._running_supply;current_estimate=frequency_effects.estimate_savings
    original_supply=reference_function(rules,'src/perfsage/analysis/rules.py','_running_supply')
    original_estimate=reference_function(frequency_effects,'src/perfsage/analysis/frequency_effects.py','estimate_savings')
    measurements=[]
    for path in args.trace:
        print('stage=parse file='+path.name,flush=True)
        t=perf_counter();raw=snapshot(path,file_digest(path),dict(max_events=args.max_events));parse_seconds=perf_counter()-t
        frames=[(tid,row) for tid,rows in raw['functions'].items() for row in rows
                if ('doFrame' in row['name'] or 'ReceiveVsync' in row['name']) and row['end_ns']>row['start_ns']]
        frames.sort(key=lambda item:-(item[1]['end_ns']-item[1]['start_ns']))
        frames=frames[:args.limit]
        if not frames:raise ValueError('no application frame markers in '+str(path))
        queries=[dict(thread_id=int(tid),start_time_us=r['start_ns']//1000,
            end_time_us=max(r['start_ns']//1000+1,(r['end_ns']+999)//1000),
            analysis_depth='deep',investigation_profile='all',include_scheduler_transitions=True)
            for tid,r in frames]
        t=perf_counter();facts=query_snapshot(raw,queries,'numpy');query_seconds=perf_counter()-t
        observations=[dict(observation_id=str(i),metric_kind='jank',side='target',source_id='trace',
            start_ns=r['start_ns'],end_ns=r['end_ns'],thread_id=int(tid),scope={},result=fact)
            for i,((tid,r),fact) in enumerate(zip(frames,facts))]
        outputs=[];times=[];load_times=[]
        for accountant in (original,current):
            root_runs=[];account_runs=[]
            rules.aggregate_exclusive_load=accountant
            rules._running_supply=original_supply if accountant is original else current_supply
            frequency_effects.estimate_savings=original_estimate if accountant is original else current_estimate
            try:
                for _ in range(args.repeat):
                    fresh=deepcopy(observations)
                    t=perf_counter();loads=[rules.exclusive_function_load(
                        row['result'].get('functions') or [],
                        (row['result'].get('resource_context') or {}).get('target_running_intervals')) for row in fresh]
                    account_runs.append(perf_counter()-t)
                    t=perf_counter();decisions=[analyze_observation(row,row) for row in fresh]
                    root_runs.append(perf_counter()-t)
                outputs.append((loads,decisions))
            finally:
                rules.aggregate_exclusive_load=current
                rules._running_supply=current_supply
                frequency_effects.estimate_savings=current_estimate
            times.append(median(root_runs));load_times.append(median(account_runs))
        assert outputs[0]==outputs[1],'function facts or root decisions changed'
        measurements.append(dict(trace=path.name,frames=len(frames),parse_seconds=parse_seconds,
            frequency_index_eligible_frames=sum(len((r.get('resource_context') or {}).get('cpu_frequency_intervals') or [])>=32
                and len((r.get('resource_context') or {}).get('target_running_intervals') or [])>=4 for r in facts),
            query_seconds=query_seconds,accounting_before_seconds=load_times[0],accounting_after_seconds=load_times[1],
            decision_before_seconds=times[0],decision_after_seconds=times[1],outputs_equal=True))
        print(json.dumps(measurements[-1],ensure_ascii=False),flush=True)
    write_json(args.output,dict(measurements=measurements,repeat=args.repeat,
        scope='same real Trace facts; accounting and root decisions only, not full task throughput'))


if __name__=='__main__':main()
