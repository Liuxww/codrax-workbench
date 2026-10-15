"""Explicit old/new public C ABI comparison on existing Trace query facts.

This is a bounded kernel regression/performance probe, not whole-task timing or
ground truth for the newly introduced mechanisms. No Trace data is exported.
"""
import argparse
import ctypes
import json
import os
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))


def measure(library,finding,repeats):
    import numpy as np
    from perfsage.analysis.public_mechanisms import _Function,_IP
    from perfsage.analysis.decision_kernel import _bound
    from perfsage.trace_markers import is_non_stack_marker
    rows=[];keep=[]
    for f in finding['result'].get('functions') or []:
        states=np.asarray([(code,a,b) for code,key in enumerate(('running','runnable','sleep','d','io'))
            for a,b in (f.get('state_intervals_ns') or {}).get(key) or []],dtype=np.int64).reshape(-1,3)
        name=str(f.get('name') or '').encode();keep.extend((states,name))
        rows.append(_Function(f['start_ns'],f['end_ns'],f.get('thread_id',finding['thread_id']),
            int(f.get('marker_complete',True) and f.get('complete',True) and not is_non_stack_marker(f)),
            name,states.ctypes.data_as(_IP),len(states)))
    packed=(_Function*len(rows))(*rows);out=np.empty(32+len(rows)*7,dtype=np.int64);written=ctypes.c_size_t()
    abi=library.perfsage_public_mechanisms_abi()
    if abi not in (1,2):raise ValueError('unsupported public ABI')
    call=_bound(library,'perfsage_public_mechanisms',(ctypes.POINTER(_Function),ctypes.c_size_t,
        *([ctypes.c_int64]*(6 if abi==1 else 7)),_IP,ctypes.c_size_t,ctypes.POINTER(ctypes.c_size_t)))
    args=[packed,len(rows),finding['start_ns'],finding['end_ns'],1_000_000,-1,-1,-1]
    if abi==2:args.append(finding['thread_id'])
    args.extend((out.ctypes.data_as(_IP),len(out),ctypes.byref(written)))
    if call(*args):raise RuntimeError('native public call failed')
    begin=time.perf_counter()
    for _ in range(repeats):
        if call(*args):raise RuntimeError('native public repeat failed')
    elapsed=time.perf_counter()-begin
    position=1;result={}
    for _ in range(int(out[0])):
        code,impact,count=map(int,out[position:position+3]);position+=3
        result[code]=(impact,tuple(int(x) for x in out[position:position+count]));position+=count
    return result,elapsed


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--trace',type=Path,action='append',required=True)
    parser.add_argument('--reference',type=Path,required=True)
    parser.add_argument('--candidate',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--samples',type=int,default=16);parser.add_argument('--repeats',type=int,default=100)
    parser.add_argument('--lifecycle',action='store_true',help='Also probe source-owned public lifecycle registration and observations')
    args=parser.parse_args()
    if not 1<=args.samples<=128 or not 1<=args.repeats<=10000:parser.error('invalid probe bounds')
    if args.output.exists():parser.error('output exists; preserve previous verification')
    os.environ['PERFSAGE_NATIVE_LIBRARY']=str(args.candidate.resolve())
    from perfsage.trace_pipeline_vnext import snapshot,file_digest,query_snapshot
    old=ctypes.CDLL(str(args.reference.resolve()));new=ctypes.CDLL(str(args.candidate.resolve()))
    results=[]
    for path in args.trace:
        begin=time.perf_counter();raw=snapshot(path,file_digest(path));parsed=time.perf_counter()-begin
        lifecycle=None;lifecycle_seconds=0
        if args.lifecycle:
            from perfsage.fact_query_index import FactQueryIndex
            from perfsage.analysis.public_lifecycle import context
            raw['_fact_query_index']=FactQueryIndex();begin=time.perf_counter();lifecycle=context(raw)
            lifecycle_seconds=time.perf_counter()-begin
        candidates=sorted(((row['end_ns']-row['start_ns'],int(tid),row)
            for tid,rows in raw['functions'].items() for row in rows
            if row.get('parent_id') is None and row['end_ns']>row['start_ns']),key=lambda x:(-x[0],x[1],x[2]['start_ns']))[:args.samples]
        rows=[];old_time=0;new_time=0
        for _,tid,row in candidates:
            query=dict(thread_id=tid,start_time_us=row['start_ns']//1000,end_time_us=(row['end_ns']+999)//1000,
                analysis_depth='deep',include_frame_trace=True)
            facts=query_snapshot(raw,[query],'python')[0]
            finding=dict(thread_id=tid,start_ns=row['start_ns'],end_ns=row['end_ns'],result=facts)
            a,ta=measure(old,finding,args.repeats);b,tb=measure(new,finding,args.repeats)
            assert a=={key:value for key,value in b.items() if key<6},'existing public mechanism changed'
            rows.append(dict(existing_mechanisms=len(a),new_mechanisms=sum(key>=6 for key in b)))
            old_time+=ta;new_time+=tb
        if not rows:raise ValueError('Trace produced no probe scopes')
        record=dict(file=path.name,parse_seconds=parsed,scopes=len(rows),existing_output_equal=True,
            new_mechanisms=sum(row['new_mechanisms'] for row in rows),reference_native_seconds=old_time,
            candidate_native_seconds=new_time,repeats=args.repeats)
        if lifecycle is not None:
            calls=set();segments=set();blocks=set();asynchronous=set();reasons=set()
            observed_tids=set(raw['functions'])|{str(row['emitter_tid']) for row in raw.get('async_marker_endpoints') or []}
            for tid in sorted(observed_tids,key=int):
                selected=lifecycle.query(int(tid),raw['first_ns'],raw['last_ns'])
                calls.update(row['id'] for row in selected['records'])
                segments.update((row['identity'],row['execution_start_ns'],row['execution_end_ns']) for row in selected['task_lifecycles'])
                blocks.update((int(tid),row['source_function_index']) for row in selected.get('task_block_observations') or [])
                asynchronous.update((int(tid),row['source_observation_index'],row['kind']) for row in selected.get('async_observations') or [])
                reasons.update(row['reason'] for row in selected['audit'])
            record.update(lifecycle_registration_seconds=lifecycle_seconds,observed_ipc_waits=len(calls),
                observed_ffrt_segments=len(segments),observed_ffrt_block_sites=len(blocks),
                observed_raw_async_endpoints=sum(kind=='raw_endpoint' for _,_,kind in asynchronous),
                observed_materialized_async_spans=sum(kind=='materialized_span' for _,_,kind in asynchronous),
                lifecycle_diagnostics=sorted(reasons))
        results.append(record)
    result=dict(schema='codrax-public-native-regression/1',scope='bounded public kernel, not whole-task benchmark',traces=results)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open('x',encoding='utf8') as stream:json.dump(result,stream,indent=2)
    print(json.dumps(result))


if __name__=='__main__':main()
