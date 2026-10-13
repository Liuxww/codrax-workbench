"""Profile complete fact queries on an existing Trace; never publish a report."""
import argparse
import cProfile
import json
from pathlib import Path
import pstats
import sys
from time import perf_counter
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from perfsage.trace_pipeline_vnext import snapshot,file_digest,query_snapshot


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('trace',type=Path);parser.add_argument('output',type=Path)
    parser.add_argument('--limit',type=int,default=10)
    parser.add_argument('--measure-supply',action='store_true',help='Measure the largest actual competitor investigations')
    args=parser.parse_args()
    if args.output.exists():parser.error('choose a fresh measurement')
    print('stage=parse file='+args.trace.name,flush=True);started=perf_counter()
    raw=snapshot(args.trace,file_digest(args.trace),dict(max_bytes=1024**3,max_events=20000000))
    parsed=perf_counter()-started
    frames=sorted([(tid,r) for tid,rows in raw['functions'].items() for r in rows
        if ('doFrame' in r['name'] or 'ReceiveVsync' in r['name']) and r['end_ns']>r['start_ns']],
        key=lambda item:-(item[1]['end_ns']-item[1]['start_ns']))[:args.limit]
    queries=[dict(thread_id=int(tid),start_time_us=r['start_ns']//1000,
        end_time_us=(r['end_ns']+999)//1000,analysis_depth='deep',investigation_profile='all',
        include_scheduler_transitions=True,include_frame_trace=True) for tid,r in frames]
    print('stage=fact_query windows='+str(len(queries)),flush=True)
    from perfsage import trace_pipeline_vnext as pipeline
    samples=[];original=pipeline._competitor_supply
    if args.measure_supply:
        def measured(*arguments):
            weight=len(arguments[1])*len(arguments[2])*len(arguments[3])
            if weight>=16384:
                samples.append((weight,arguments))
                samples.sort(key=lambda item:-item[0]);del samples[3:]
            return original(*arguments)
        pipeline._competitor_supply=measured
    profile=cProfile.Profile();started=perf_counter();profile.enable()
    try:values=query_snapshot(raw,queries,'numpy')
    finally:
        profile.disable();pipeline._competitor_supply=original
    elapsed=perf_counter()-started;stats=pstats.Stats(profile);hotspots=[]
    for (path,line,name),(primitive,calls,self_time,total_time,_) in sorted(stats.stats.items(),key=lambda item:-item[1][2]):
        if 'perfsage' not in path:continue
        hotspots.append(dict(file=path,line=line,function=name,calls=calls,self_seconds=self_time,total_seconds=total_time))
        if len(hotspots)==35:break
    result=dict(trace=str(args.trace),parse_seconds=parsed,windows=len(values),query_seconds=elapsed,hotspots=hotspots)
    if args.measure_supply:
        from statistics import median
        from perfsage.analysis import frequency_kernel
        saved=frequency_kernel.competitor_supply;measurements=[]
        try:
            for weight,arguments in samples:
                outputs=[];times=[]
                for native in (False,True):
                    frequency_kernel.competitor_supply=saved if native else lambda *args:None
                    durations=[]
                    for _ in range(3):
                        stamp=perf_counter();value=original(*arguments);durations.append(perf_counter()-stamp)
                    outputs.append(value);times.append(median(durations))
                assert outputs[0]==outputs[1]
                measurements.append(dict(state_rows=len(arguments[1]),windows=len(arguments[2]),
                    frequency_rows=len(arguments[3]),product=weight,reference_seconds=times[0],
                    native_seconds=times[1],equal=True))
        finally:frequency_kernel.competitor_supply=saved
        result['competitor_supply']=measurements
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2),encoding='utf8');print(json.dumps(result,indent=2))


if __name__=='__main__':main()
