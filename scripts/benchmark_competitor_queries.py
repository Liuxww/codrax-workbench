"""Read-only real Trace comparison of fused competitor state batches."""
import argparse
import json
from pathlib import Path
from statistics import median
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
    parser.add_argument('--repeat',type=int,default=3)
    parser.add_argument('--limit',type=int,default=20)
    args=parser.parse_args()
    if args.output.exists():parser.error('choose a new output; prior measurements are preserved')
    if min(args.repeat,args.limit)<1:parser.error('positive sizes required')
    current=pipeline._measure_competitors
    import inspect
    source=inspect.getsource(current)
    source=source.replace('measured = _query_interval_batch(other_operator, deep_windows+runnable_windows, backend)',
        'measured = _query_interval_batch(other_operator, deep_windows, backend)')
    source=source.replace('runnable_values = measured[len(deep_windows):]',
        'runnable_values = _query_interval_batch(other_operator, runnable_windows, backend)')
    namespace=dict(pipeline.__dict__);exec(compile(source,'<separate-competitor-batches>','exec'),namespace)
    reference=namespace['_measure_competitors'];rows=[]
    for path in args.trace:
        print('stage=parse file='+path.name,flush=True)
        started=perf_counter();raw=pipeline.snapshot(path,pipeline.file_digest(path),dict(max_events=5000000))
        parse_seconds=perf_counter()-started
        frames=sorted([(tid,row) for tid,functions in raw['functions'].items() for row in functions
            if ('doFrame' in row['name'] or 'ReceiveVsync' in row['name']) and row['end_ns']>row['start_ns']],
            key=lambda item:-(item[1]['end_ns']-item[1]['start_ns']))[:args.limit]
        if not frames:raise ValueError('no frame windows')
        queries=[dict(thread_id=int(tid),start_time_us=row['start_ns']//1000,
            end_time_us=(row['end_ns']+999)//1000,analysis_depth='deep',
            investigation_profile='all',include_scheduler_transitions=True) for tid,row in frames]
        values=[];timings=[]
        try:
            for implementation in (reference,current):
                pipeline._measure_competitors=implementation
                raw['_fact_query_index']=FactQueryIndex();samples=[]
                for _ in range(args.repeat):
                    started=perf_counter();value=pipeline.query_snapshot(raw,queries,'numpy')
                    samples.append(perf_counter()-started)
                values.append(value);timings.append(median(samples))
        finally:pipeline._measure_competitors=current
        assert values[0]==values[1],'full queried facts changed'
        rows.append(dict(trace=path.name,windows=len(frames),parse_seconds=parse_seconds,
            before_seconds=timings[0],after_seconds=timings[1],facts_equal=True))
        print(json.dumps(rows[-1]),flush=True)
    write_json(args.output,dict(measurements=rows,scope='full queries; not whole task throughput'))


if __name__=='__main__':main()
