"""Isolated parser + explicit-window parity audit; not full analysis acceptance.

The request freezes SYS paths and one explicit tid/start_ns/end_ns per source.
Optional primary comparison includes dependency investigation for this explicit window.
No automatic frame finding, case pairing, report or LLM is measured here.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time


def worker(request,mode):
    started=time.perf_counter()
    source=request['source'];window=request['window']
    if mode=='native':
        from perfsage.native_analysis import execute
        document=execute([dict(path=source,identity=Path(source).name,
            max_bytes=2*1024**3,max_events=20_000_000)],[dict(source=0,**window)])
        result=document['results'][0]
        events=document['source_metrics'][0]['event_count']
        detail=dict(source_metrics=document['source_metrics'],production_ready=document['production_ready'])
    else:
        from perfsage.trace_pipeline_vnext import snapshot,query_snapshot
        raw=snapshot(Path(source),request['expected_sha256'],dict(lexer_backend='cpp',max_bytes=2*1024**3,max_events=20_000_000))
        result=query_snapshot(raw,[dict(thread_id=window['tid'],start_time_us=window['start_ns']//1000,
            end_time_us=window['end_ns']//1000,analysis_depth='deep')],'cpp')[0]
        events=raw['event_count'];detail={}
        if request.get('compare_primary'):
            from perfsage.analysis.pipeline import analyze_observation
            observation=dict(observation_id='real-window-oracle',thread_id=window['tid'],
                             start_ns=window['start_ns'],end_ns=window['end_ns'],evidence_refs=[])
            hypotheses,_,_=analyze_observation(observation,dict(result=result))
            result=dict(result,primary_conclusion=hypotheses[0] if hypotheses else {})
    if request.get('compare_primary'):
        primary=result.get('primary_conclusion') or {}
        detail['primary_conclusion']={key:primary.get(key) for key in
            ('state','mechanism','status','candidate_impact_ns','function')}

    print(json.dumps(dict(seconds=time.perf_counter()-started,event_count=events,
        states_ns=result['states_ns'],unknown_ns=result['unknown_ns'],**detail)),flush=True)


def measure(request,mode,library,output,index):
    import psutil
    env=dict(os.environ,PERFSAGE_NATIVE_LIBRARY=str(library.resolve()),PERFSAGE_INTERVAL_LIBRARY=str(library.resolve()),
             PYTHONIOENCODING='utf-8')
    command=[sys.executable,str(Path(__file__).resolve()),'--worker',mode,'--request',str(request)]
    log=output/('%d-%s.log'%(index,mode));peak=0;started=time.perf_counter()
    with log.open('w',encoding='utf-8') as stream:
        child=subprocess.Popen(command,stdout=stream,stderr=subprocess.STDOUT,env=env)
        process=psutil.Process(child.pid)
        while child.poll() is None:
            total=0
            try:
                for member in [process]+process.children(recursive=True):
                    try:total+=member.memory_info().rss
                    except psutil.Error:pass
            except psutil.Error:pass
            peak=max(peak,total);time.sleep(.1)
    lines=log.read_text(encoding='utf-8').splitlines()
    result=next((json.loads(line) for line in reversed(lines) if line.startswith('{')),None)
    if child.returncode or result is None:
        return dict(status='failed',exit_code=child.returncode,log=str(log),peak_tree_rss_bytes=peak)
    return dict(status='passed',mode=mode,wall_seconds=time.perf_counter()-started,peak_tree_rss_bytes=peak,
                command=command,measurement=result,log=str(log))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--request',type=Path,required=True)
    parser.add_argument('--library',type=Path)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--worker',choices=('native','oracle'))
    parser.add_argument('--primary',action='store_true',help='Compare declared first-root fields for the frozen window')
    args=parser.parse_args();request=json.loads(args.request.read_text(encoding='utf-8'))
    if args.worker:return worker(request,args.worker)
    if not args.library or not args.output:parser.error('--library and --output required')
    args.output.mkdir(parents=True,exist_ok=False)
    results=[]
    for index,row in enumerate(request):
        window=row['window']
        if window['start_ns']%1000 or window['end_ns']%1000:
            parser.error('freeze whole-microsecond windows to keep both query interfaces identical')
        # Freeze identity before measurement. The old snapshot contract requires
        # the actual content digest; a filename cannot stand in for that proof.
        if not row.get('expected_sha256'):
            digest=hashlib.sha256()
            with Path(row['source']).open('rb') as stream:
                for block in iter(lambda:stream.read(1024*1024),b''):digest.update(block)
            row=dict(row,expected_sha256=digest.hexdigest())
        row=dict(row,compare_primary=args.primary)
        frozen=args.output/('%d-request.json'%index);frozen.write_text(json.dumps(row),encoding='utf-8')
        observed=[]
        for mode in ('native','oracle'):
            result=measure(frozen,mode,args.library,args.output,index);observed.append(result)
            print(json.dumps(dict(index=index,mode=mode,**{k:v for k,v in result.items() if k in ('status','wall_seconds','peak_tree_rss_bytes')})),flush=True)
        parity=all(r['status']=='passed' for r in observed)
        if parity:
            parity=all(observed[0]['measurement'][key]==observed[1]['measurement'][key]
                       for key in ('event_count','states_ns','unknown_ns'))
        primary_parity=None
        if args.primary:
            primary_parity=all(r['status']=='passed' for r in observed) and (
                observed[0]['measurement'].get('primary_conclusion')==observed[1]['measurement'].get('primary_conclusion'))
        results.append(dict(source=row['source'],window=window,runs=observed,query_parity=parity,primary_field_parity=primary_parity))
    report=dict(environment=dict(platform=platform.platform(),python=sys.version,cache='uncontrolled'),
        workload='complete SYS parsing + one explicit window; not complete case/report analysis',
        peak_measurement='process-tree RSS sampled every 100 ms',conclusion_equivalence_verified=False,results=results)
    report['identity_freeze']='One streamed SHA256 pass before timing; required only to supply the legacy oracle contract'
    (args.output/'result.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    return 0 if all(r['query_parity'] and (r['primary_field_parity'] is not False) for r in results) else 1


if __name__=='__main__':sys.exit(main())
