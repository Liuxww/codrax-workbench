"""Isolated baseline/current scope comparison; never copies real Trace inputs.

Baseline Source is read from an explicit Git commit, without changing checkout.
Both sides use the same selected native library; this isolates added lock
investigation from concurrent parser changes. Not a whole-report benchmark.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import types

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--trace',action='append',required=True,type=Path)
    parser.add_argument('--library',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--revision')
    parser.add_argument('--child',choices=('reference','candidate'))
    args=parser.parse_args()
    if not args.child:
        if args.output.exists():raise ValueError('Output already exists; preserve prior evidence')
        revision=args.revision or subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
        sides={}
        for side in ('reference','candidate'):
            command=[sys.executable,str(Path(__file__).resolve()),'--child',side,'--revision',revision,
                '--library',str(args.library.resolve()),'--output',str(args.output)]
            for path in args.trace:command.extend(('--trace',str(path.resolve())))
            sides[side]=json.loads(subprocess.check_output(command,cwd=ROOT,text=True))
        for a,b in zip(sides['reference'],sides['candidate']):
            if a['primary']!=b['primary']:raise AssertionError('Original primary roots changed')
        result=dict(scope='bounded scopes, not full reports or 4000-Trace throughput',reference_revision=revision,
            library=str(args.library),primary_roots_equal=True,**sides)
        args.output.parent.mkdir(parents=True,exist_ok=True)
        with args.output.open('x',encoding='utf8') as stream:json.dump(result,stream,ensure_ascii=False,indent=2)
        print(json.dumps(dict(primary_roots_equal=True,output=str(args.output),
            reference=[{k:v for k,v in row.items() if k in ('trace','scopes','analysis_seconds','lock_records')} for row in sides['reference']],
            candidate=[{k:v for k,v in row.items() if k in ('trace','scopes','analysis_seconds','lock_records')} for row in sides['candidate']]),ensure_ascii=False));return
    os.environ['PERFSAGE_NATIVE_LIBRARY']=str(args.library.resolve())
    import perfsage.analysis.public_lifecycle as lifecycle
    if args.child=='reference':
        text=subprocess.check_output(['git','show',args.revision+':src/perfsage/analysis/public_lifecycle.py'],cwd=ROOT,text=True,encoding='utf8')
        module=types.ModuleType('perfsage.analysis._reference_lifecycle');module.__package__='perfsage.analysis'
        exec(compile(text,'<pinned-reference-lifecycle>','exec'),module.__dict__)
        lifecycle.Source=module.Source
    from perfsage.trace_pipeline_vnext import snapshot,file_digest,query_snapshot
    from perfsage.analysis.pipeline import analyze_observation
    from perfsage.analysis.explanations import investigate
    from perfsage.fact_query_index import FactQueryIndex
    results=[]
    for path in args.trace:
        begin=time.perf_counter();raw=snapshot(path,file_digest(path));parse=time.perf_counter()-begin
        raw['_fact_query_index']=FactQueryIndex()
        candidates=sorted(((f['end_ns']-f['start_ns'],int(tid),f) for tid,rows in raw['functions'].items() for f in rows
            if ('doframe' in f['name'].casefold() or 'receivevsync' in f['name'].casefold()) and f['end_ns']>f['start_ns']),
            key=lambda row:(-row[0],row[1],row[2]['start_ns']))[:12]
        if not candidates:raise ValueError('Trace has no frame scopes')
        primary=[];supplementary=[];lock_records=0;begin=time.perf_counter()
        for _,tid,f in candidates:
            query=dict(thread_id=tid,start_time_us=f['start_ns']//1000,end_time_us=(f['end_ns']+999)//1000,include_frame_trace=True)
            measured=query_snapshot(raw,[query],'cpp')[0]
            finding=dict(observation_id='probe',thread_id=tid,start_ns=query['start_time_us']*1000,
                end_ns=query['end_time_us']*1000,metric_kind='jank',scope=dict(platform='aosp'),result=measured)
            roots=analyze_observation(finding,measured)[0]
            primary.append(roots[:1]);extra=investigate(finding)
            supplementary.append([c['root_cause_id'] for c in extra['causes']])
            lock_records+=sum(r['family']=='lock' for r in (measured.get('scenario_evidence') or {}).get('records',[]))
        results.append(dict(trace=path.name,parse_seconds=parse,analysis_seconds=time.perf_counter()-begin,
            scopes=len(candidates),primary=primary,supplementary_ids=supplementary,lock_records=lock_records))
    print(json.dumps(results,ensure_ascii=False))


if __name__=='__main__':main()
