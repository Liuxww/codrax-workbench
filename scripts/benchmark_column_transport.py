"""Real bounded scopes: compare worker transport with/without encoded columns."""
import argparse
import json
import pickle
from pathlib import Path
from statistics import median
from time import perf_counter

from perfsage.analysis import core
from perfsage.aosp_frame_identity import frame_id
from perfsage.trace_pipeline_vnext import snapshot,file_digest,query_snapshot


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('traces',type=Path,nargs='+')
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--repeat',type=int,default=15)
    args=parser.parse_args()
    if args.output.exists():parser.error('use a fresh measurement path')
    output=[]
    for path in args.traces:
        raw=snapshot(path,file_digest(path));raw['_analysis_platform']='zhuoyitong'
        frames=[(int(tid),row) for tid,rows in raw['functions'].items() for row in rows
                if frame_id(row.get('name')) is not None and row.get('marker_complete',True)]
        frames.sort(key=lambda pair:-(pair[1]['end_ns']-pair[1]['start_ns']))
        queries=[dict(thread_id=tid,start_time_us=max(raw.get('first_ns',0),row['start_ns']-20000000)//1000,
            end_time_us=(row['end_ns']+999)//1000,frame_vsync_id=frame_id(row['name']),analysis_depth='deep')
            for tid,row in frames[:12]]
        facts=query_snapshot(raw,queries,'numpy')
        scopes=[fact for fact in facts if getattr(fact['functions'],'_native_scope',None) is not None]
        times={False:[],True:[]};sizes={};expected=None
        for iteration in range(args.repeat):
            for encoded in ((False,True) if iteration%2==0 else (True,False)):
                begin=perf_counter();results=[];size=0
                for fact in scopes:
                    rows=fact['functions'] if encoded else list(fact['functions'])
                    payload=pickle.dumps(rows,protocol=4);size+=len(payload)
                    restored=pickle.loads(payload)
                    result=core.analyze_function_scope(restored,
                        fact['resource_context'].get('target_running_intervals') or [],{},
                        sum(fact['states_ns'].values()),{})
                    if result is None:
                        packet=core.prepare_function_scope(restored,fact['resource_context'].get('target_running_intervals') or [],{},sum(fact['states_ns'].values()),{})
                        import ctypes
                        from perfsage.interval_ops import native_library
                        from perfsage.analysis.decision_kernel import _bound
                        buffers=core._function_buffers(packet)
                        function=_bound(native_library(),'perfsage_analyze_function_scope',(ctypes.POINTER(core._Scope),ctypes.POINTER(core._Result)))
                        code=function(ctypes.byref(buffers[0]),ctypes.byref(buffers[1]))
                        individual=[]
                        for thread in {r.get('thread_id') for r in restored}:
                            r=[row for row in restored if row.get('thread_id')==thread]
                            runs=[row for row in fact['resource_context'].get('target_running_intervals') or [] if row.get('thread_id')==thread]
                            individual.append((thread,core.analyze_function_scope(r,runs,{},sum(fact['states_ns'].values()),{}) is not None))
                        raise RuntimeError('expected bounded native scope: '+str(dict(encoded=encoded,
                            functions=len(restored),prepared=packet is not None,
                            status=code,calls_min=packet.calls.min(axis=0).tolist(),calls_max=packet.calls.max(axis=0).tolist(),
                            participants=individual,names=len(packet.names),ranks=packet.ranks.tolist(),
                            cpp_counts=(buffers[0].call_count,buffers[0].scheduler_count,buffers[0].name_count),
                            states=fact['states_ns'],threads=list({r.get('thread_id') for r in restored}))))
                    results.append(result.leaves)
                times[encoded].append(perf_counter()-begin);sizes[encoded]=size
                if expected is None:expected=results
                assert results==expected,'transport changed exclusive facts'
        output.append(dict(trace=path.name,scopes=len(scopes),equal=True,
            plain_seconds=median(times[False]),column_seconds=median(times[True]),
            plain_pickle_bytes=sizes[False],column_pickle_bytes=sizes[True]))
    result=dict(measurements=output,caveat='pickle round trip plus native Running function decision; excludes parse and fact query; not whole-task throughput')
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps(result,indent=2))


if __name__=='__main__':main()
