"""Validate interval-set kernel and supplementary decisions on existing Trace."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
from statistics import median
import sys
from time import perf_counter

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from perfsage import trace_pipeline_vnext as pipeline
from perfsage.analysis import network,gc,explanations
from perfsage.analysis.pipeline import analyze_observation,frame_mechanism_results
from perfsage.vnext.artifact_io import write_json


def reference(left,right):
    return network._union([(max(a,c),min(b,d)) for a,b in left for c,d in right if min(b,d)>max(a,c)])


def timed(call):
    samples=[]
    for _ in range(3):
        started=perf_counter();value=call();samples.append(perf_counter()-started)
    return median(samples),value


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--trace',type=Path,action='append',required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.output.exists():parser.error('choose a new output; preserve prior measurements')
    reports=[];current=network._intersections
    for path in args.trace:
        raw=pipeline.snapshot(path,pipeline.file_digest(path))
        tids=[tid for tid in raw['functions'] if raw['states'].get(tid)]
        tid=max(tids,key=lambda tid:len(raw['functions'][tid])*len(raw['states'][tid]))
        left=[(r['start_ns'],r['end_ns']) for r in raw['functions'][tid]]
        right=[(r[0],r[1]) for r in raw['states'][tid] if r[2]=='running']
        before,old=timed(lambda:reference(left,right));after,new=timed(lambda:current(left,right))
        assert old==new
        frames=[(tid,r) for tid,functions in raw['functions'].items() for r in functions
                if ('doFrame' in r['name'] or 'ReceiveVsync' in r['name']) and r['end_ns']>r['start_ns']]
        frames.sort(key=lambda item:-(item[1]['end_ns']-item[1]['start_ns']));frames=frames[:20]
        queries=[dict(thread_id=int(tid),start_time_us=r['start_ns']//1000,
            end_time_us=max(r['start_ns']//1000+1,(r['end_ns']+999)//1000),analysis_depth='deep',investigation_profile='all')
            for tid,r in frames]
        facts=pipeline.query_snapshot(raw,queries,'numpy')
        findings=[dict(observation_id=str(i),source_id='trace',side='target',metric_kind='jank',
            thread_id=int(tid),start_ns=r['start_ns'],end_ns=r['end_ns'],scope={},result=fact)
            for i,((tid,r),fact) in enumerate(zip(frames,facts))]
        for row in findings:row['hypotheses']=analyze_observation(row,row)[0]
        outputs=[];times=[]
        for implementation in (reference,current):
            for module in (network,gc,explanations):module._intersections=implementation
            try:
                elapsed,value=timed(lambda:frame_mechanism_results(deepcopy(findings)))
                times.append(elapsed);outputs.append(value)
            finally:
                for module in (network,gc,explanations):module._intersections=current
        assert outputs[0]==outputs[1]
        report=dict(trace=path.name,function_intervals=len(left),running_intervals=len(right),windows=len(frames),
            intersection_before_seconds=before,intersection_after_seconds=after,
            explanations_before_seconds=times[0],explanations_after_seconds=times[1],outputs_equal=True)
        reports.append(report);print(json.dumps(report),flush=True)
    write_json(args.output,dict(measurements=reports,scope='real interval kernel and supplementary decisions; parse/query excluded'))


if __name__=='__main__':main()
