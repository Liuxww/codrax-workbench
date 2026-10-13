"""Compare function-window planning and full queried facts on existing Trace.

Reference only replaces planning with HEAD's interval-pair implementation.
All other evidence collectors and budgets are identical; inputs are read-only.
"""
import argparse
import ast
import json
from pathlib import Path
from statistics import median
import subprocess
import sys
from time import perf_counter

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from perfsage import trace_pipeline_vnext as pipeline
from perfsage.fact_query_index import FactQueryIndex
from perfsage.vnext.artifact_io import write_json


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--trace',type=Path,action='append',required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--limit',type=int,default=40)
    parser.add_argument('--repeat',type=int,default=2)
    parser.add_argument('--max-events',type=int,default=5000000)
    args=parser.parse_args()
    if min(args.limit,args.repeat,args.max_events)<1:parser.error('positive sizes required')
    if args.output.exists():parser.error('preserve prior measurement; choose a new output')
    source=subprocess.check_output(['git','show','HEAD:src/perfsage/trace_pipeline_vnext.py'],cwd=str(ROOT)).decode('utf8')
    node=next(row for row in ast.parse(source).body if isinstance(row,ast.FunctionDef) and row.name=='_plan_function_windows')
    namespace=dict(pipeline.__dict__)
    exec(compile(ast.Module(body=[node],type_ignores=[]),'<HEAD-function-windows>','exec'),namespace)
    original=namespace['_plan_function_windows'];current=pipeline._plan_function_windows
    def reference(functions,windows,backend,**kwargs):return original(functions,windows,backend)
    rows=[]
    for path in args.trace:
        print('stage=parse file='+path.name,flush=True)
        t=perf_counter();raw=pipeline.snapshot(path,pipeline.file_digest(path),dict(max_events=args.max_events))
        parse_seconds=perf_counter()-t
        frames=[(tid,row) for tid,functions in raw['functions'].items() for row in functions
                if ('doFrame' in row['name'] or 'ReceiveVsync' in row['name']) and row['end_ns']>row['start_ns']]
        frames.sort(key=lambda item:-(item[1]['end_ns']-item[1]['start_ns']))
        frames=frames[:args.limit]
        if not frames:raise ValueError('no frame windows found')
        queries=[dict(thread_id=int(tid),start_time_us=row['start_ns']//1000,
            end_time_us=max(row['start_ns']//1000+1,(row['end_ns']+999)//1000),
            analysis_depth='deep',investigation_profile='all',include_scheduler_transitions=True)
            for tid,row in frames]
        values=[];durations=[]
        for planner in (reference,current):
            raw['_fact_query_index']=FactQueryIndex()
            pipeline._plan_function_windows=planner
            samples=[]
            try:
                for _ in range(args.repeat):
                    t=perf_counter();value=pipeline.query_snapshot(raw,queries,'numpy')
                    samples.append(perf_counter()-t)
                values.append(value);durations.append(median(samples))
            finally:
                pipeline._plan_function_windows=current
        assert values[0]==values[1],'queried facts changed'
        rows.append(dict(trace=path.name,windows=len(queries),parse_seconds=parse_seconds,
            query_before_seconds=durations[0],query_after_seconds=durations[1],
            facts_equal=True,repeat=args.repeat))
        print(json.dumps(rows[-1]),flush=True)
    write_json(args.output,dict(measurements=rows,scope='full fact queries; parsing excluded; not total task throughput'))


if __name__=='__main__':main()
