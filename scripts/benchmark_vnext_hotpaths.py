"""Reproducible PerfSage vNext parser and interval-kernel benchmark."""
import argparse
import json
import os
import platform
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter,process_time

import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys_path=str(ROOT/'src')
import sys
if sys_path not in sys.path:sys.path.insert(0,sys_path)

from perfsage.interval_ops import StateDurationOperator,interval_pairs
from perfsage.native_trace import TextTraceSession
from perfsage.synthetic_trace import write_trace
from perfsage.trace_pipeline_vnext import file_digest,snapshot,query_snapshot


def measured(call,repeat):
    rows=[];value=None
    for _ in range(repeat):
        wall=perf_counter();cpu=process_time();value=call()
        rows.append(dict(wall_ms=(perf_counter()-wall)*1000,cpu_ms=(process_time()-cpu)*1000))
    return dict(wall_ms_median=round(median(row['wall_ms'] for row in rows),3),
                cpu_ms_median=round(median(row['cpu_ms'] for row in rows),3),raw=rows,value=value)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cycles',type=int,default=20_000)
    parser.add_argument('--intervals',type=int,default=100_000)
    parser.add_argument('--queries',type=int,default=10_000)
    parser.add_argument('--window-query-cap',type=int,default=10,
                        help='windows used for batched-vs-repeated end-to-end comparison; use 200 for the pressure comparison')
    parser.add_argument('--repeat',type=int,default=3)
    parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    if min(args.cycles,args.intervals,args.queries,args.repeat,args.window_query_cap)<1:parser.error('all sizes must be positive')
    with TemporaryDirectory(prefix='perfsage-vnext-bench-') as directory:
        trace=Path(directory)/'workload.trace';write_trace(trace,args.cycles,'nested','target')
        parser_result=measured(lambda:TextTraceSession(trace).event_count,args.repeat)
        parser_result['backend']='cpp_lexer' if os.environ.get('PERFSAGE_NATIVE_LIBRARY') else 'python'
        # The benchmark generator is independent of the production operators.
        starts=np.arange(args.intervals,dtype=np.int64)*20
        rows=[(int(start),int(start+10),('running','runnable','sleep','d')[index%4])
              for index,start in enumerate(starts)]
        windows=[(int(index*17),int(index*17+500)) for index in range(args.queries)]
        operator=StateDurationOperator(rows,('running','runnable','sleep','d'))
        backends=['numpy']+(['cpp'] if os.environ.get('PERFSAGE_INTERVAL_LIBRARY') else [])
        state={backend:measured(lambda backend=backend:operator.query(windows,backend).shape,args.repeat)
               for backend in backends}
        # Pair benchmark is smaller than state totals because it intentionally
        # materializes the sparse result and validates output size.
        pair_functions=[(index*31,index*31+19) for index in range(min(args.intervals,20_000))]
        pair_queries=[(index*47,index*47+211) for index in range(min(args.queries,2_000))]
        pairs={backend:measured(lambda backend=backend:len(interval_pairs(pair_functions,pair_queries,backend)),args.repeat)
               for backend in backends}
        raw=snapshot(trace,file_digest(trace))
        thread=max(raw['states'],key=lambda key:len(raw['states'][key]))
        begin=raw['first_ns']//1000;finish=max(begin+1,raw['last_ns']//1000)
        count=min(args.queries,args.window_query_cap);width=max(1,(finish-begin)//max(2,count//2))
        query_rows=[]
        for index in range(count):
            start=begin+(index*max(1,(finish-begin-width)//max(1,count-1)))
            query_rows.append(dict(thread_id=int(thread),start_time_us=start,
                                   end_time_us=min(finish,max(start+1,start+width)),analysis_depth='shallow'))
        query_backend='cpp' if 'cpp' in backends else 'numpy'
        query_batch=measured(lambda:len(query_snapshot(raw,query_rows,query_backend)),args.repeat)
        query_individual=measured(lambda:sum(len(query_snapshot(raw,[row],query_backend)) for row in query_rows),args.repeat)
        payload=dict(schema='perfsage-vnext-hotpath-benchmark/1',platform=platform.platform(),
            python=platform.python_version(),numpy=np.__version__,input=dict(cycles=args.cycles,
            trace_bytes=trace.stat().st_size,intervals=args.intervals,queries=args.queries),
            parser=parser_result,state_totals=state,interval_pairs=pairs,
            window_queries=dict(backend=query_backend,count=count,batched=query_batch,individual=query_individual,
                speedup=round(query_individual['wall_ms_median']/max(query_batch['wall_ms_median'],.000001),3)),
            note='synthetic input; generation excluded; OS file cache is not cleared')
    text=json.dumps(payload,ensure_ascii=False,indent=2)
    if args.output:args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(text,encoding='utf-8')
    print(text)


if __name__=='__main__':main()
