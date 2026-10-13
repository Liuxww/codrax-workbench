"""Measure modular kernels on saved real facts; excludes Trace parsing."""
import argparse
import json
from statistics import median
from time import perf_counter
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from perfsage.vnext.result_store import read_result
from perfsage.analysis import function_load,function_load_kernel
from perfsage.analysis import frequency_kernel,rules
from perfsage.analysis.rules import _merged_duration
from perfsage.interval_ops import StateDurationOperator


def timed(call,repeat):
    times=[]
    for _ in range(repeat):
        started=perf_counter();result=call();times.append(perf_counter()-started)
    return median(times),result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source');parser.add_argument('output');parser.add_argument('--repeat',type=int,default=5)
    parser.add_argument('--trace',action='append',default=[])
    args=parser.parse_args();output=Path(args.output)
    if output.exists():parser.error('preserve existing measurements; choose a new output')
    rows=read_result(args.source)['findings'];facts=[r.get('result') or {} for r in rows]
    numeric=function_load_kernel.exclusive_values;fused=function_load_kernel.fused_aggregate_values;measurements=[]
    try:
        values=[]
        for native in (False,True):
            function_load_kernel.exclusive_values=numeric if native else lambda *args:None
            function_load_kernel.fused_aggregate_values=fused if native else lambda *args:None
            elapsed,value=timed(lambda:[function_load.aggregate_exclusive_load(
                fact.get('functions') or [],(fact.get('resource_context') or {}).get('target_running_intervals') or [],
                _merged_duration) for fact in facts],args.repeat)
            values.append(value);measurements.append(dict(kernel='exclusive_load',native=native,seconds=elapsed))
        assert values[0]==values[1]
    finally:
        function_load_kernel.exclusive_values=numeric
        function_load_kernel.fused_aggregate_values=fused
    supply=frequency_kernel.running_supply;values=[]
    def supply_queries():
        result=[]
        for fact in facts:
            context=fact.get('resource_context') or {}
            running=sum(max(0,r['end_ns']-r['start_ns']) for r in context.get('target_running_intervals') or [])
            result.append(rules._running_supply(context,running,running,33.3))
        return result
    try:
        for native in (False,True):
            frequency_kernel.running_supply=supply if native else lambda *args:None
            elapsed,value=timed(supply_queries,args.repeat)
            values.append(value);measurements.append(dict(kernel='frequency_supply',native=native,seconds=elapsed))
        assert values[0]==values[1]
    finally:frequency_kernel.running_supply=supply
    # Real target scheduler intervals, repeated querying measured separately from
    # preparation; same full-state facts and query ordering for each backend.
    for fact in facts:
        states=(fact.get('resource_context') or {}).get('target_running_intervals') or []
        if len(states)<10:continue
        spans=sorted((int(r['start_ns']),int(r['end_ns']),'running') for r in states)
        if any(a[1]>b[0] for a,b in zip(spans,spans[1:])):continue
        queries=[(a,b) for a,b,_ in spans]*20
        outputs=[]
        for backend in ('numpy','cpp'):
            operator=StateDurationOperator(spans,('running','runnable','sleep','d','io'))
            elapsed,value=timed(lambda:operator.query_state(queries,'running',backend),args.repeat)
            outputs.append(value.tolist());measurements.append(dict(kernel='selected_state',backend=backend,
                intervals=len(spans),queries=len(queries),seconds=elapsed))
        assert outputs[0]==outputs[1];break
    if args.trace:
        from perfsage import thread_name_kernel,trace_thread_names
        original=thread_name_kernel.recorded_names
        tids={int(track['thread_key']) for fact in facts
              for track in (fact.get('frame_trace_window') or {}).get('tracks',[])
              if str(track.get('thread_key','')).isdigit()}
        try:
            for path in args.trace:
                values=[]
                for native in (False,True):
                    thread_name_kernel.recorded_names=original if native else lambda *args:None
                    elapsed,value=timed(lambda:trace_thread_names.recover_thread_names(path,tids,{}),args.repeat)
                    values.append(value);measurements.append(dict(kernel='thread_names',trace=path,
                        native=native,threads=len(tids),seconds=elapsed))
                assert values[0]==values[1]
        finally:thread_name_kernel.recorded_names=original
    result=dict(source=args.source,findings=len(rows),equal=True,measurements=measurements,
                scope='existing real queried facts; not full task throughput')
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(result,indent=2),encoding='utf8');print(json.dumps(result,indent=2))


if __name__=='__main__':main()
