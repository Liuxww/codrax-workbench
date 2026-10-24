"""Production-entry differential and process RSS audit (no baseline regeneration).

Only the native path can execute. An optional recorded oracle audit supplies
historical results without restoring the retired Python analysis controller.
Independent processes use the SAME input files and configuration. OS caches are
not evicted, so these are fresh-process/warm-read runs, not OS cold-cache claims.
Failed native execution is recorded as failed; its elapsed time is never called
a speedup. Reports remain closed. Real inputs/results belong under outputs only.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time
import traceback

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))


def write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')


def child(args):
    from perfsage.vnext import engine
    from perfsage import native_unit
    from perfsage.vnext.configuration import load_configuration
    output=Path(args.output).resolve();output.mkdir(parents=True,exist_ok=True)
    config=load_configuration(args.config)
    calls=[]
    def forbidden(*unused,**options):
        raise AssertionError('production native path entered Python intermediate computation')
    for name in ('_prepare_run_execution','_prepare_run_facts','_extract_run_evidence',
                 '_investigate_run_evidence','_validate_run_findings','_prepare_case_execution',
                 '_analyze_case_batches','_analyze_run_oracle_context'):
        if hasattr(engine,name):setattr(engine,name,forbidden)
    for name in ('execute','reduce'):
        original=getattr(native_unit,name)
        def wrapped(request,_name=name,_original=original,**kwargs):
            calls.append(dict(operation=_name,unit_identity=request.get('unit_identity')))
            result=_original(request,**kwargs)
            write(output/('native-%s-%d.json'%(_name,len(calls))),result)
            return result
        setattr(native_unit,name,wrapped)
    started=time.perf_counter()
    try:
        run=engine.create_run(args.inputs,output/'workspace',run_id='audit',baseline=args.baseline,
                             analysis_config=config,workers=args.workers)
        result=engine.analyze_run(run,workers=args.workers)
        # Completion returns lazy saved findings; reuse the published artifact.
        shutil.copyfile(run/'analysis.json',output/'complete-result.json')
        summary=dict(success=True,status=result['status'],calls=calls,
                     result=str(output/'complete-result.json'),run=str(run))
    except Exception as exc:
        traceback.print_exc()
        summary=dict(success=False,error_type=type(exc).__name__,error=str(exc),calls=calls)
    summary['elapsed_seconds']=time.perf_counter()-started
    write(output/'execution.json',summary)
    return 0 if summary['success'] else 1


def iter_differences(left,right,path=''):
    """Only established run telemetry is ignored; every business field is compared."""
    ignored={'/elapsed_ms','/stage_metrics'}
    if path in ignored:return
    if type(left) is not type(right):
        yield dict(path=path,kind='type',oracle=type(left).__name__,native=type(right).__name__)
        return
    if isinstance(left,dict):
        for key in sorted(set(left)|set(right)):
            p=path+'/'+key.replace('~','~0').replace('/','~1')
            if p in ignored:continue
            if key not in left or key not in right:yield dict(path=p,kind='missing',oracle=key in left,native=key in right)
            else:yield from iter_differences(left[key],right[key],p)
    elif isinstance(left,list):
        if len(left)!=len(right):yield dict(path=path,kind='length',oracle=len(left),native=len(right))
        for index,(a,b) in enumerate(zip(left,right)):
            yield from iter_differences(a,b,path+'/'+str(index))
    elif isinstance(left,float) and (not math.isfinite(left) or not math.isfinite(right)):
        yield dict(path=path,kind='invalid_number',oracle=repr(left),native=repr(right))
    elif (left!=right or isinstance(left,float) and left==0 and
          math.copysign(1,left)!=math.copysign(1,right)):
        yield dict(path=path,kind='value',oracle=left,native=right)


def differences(left,right,path='',limit=100):
    from itertools import islice
    return list(islice(iter_differences(left,right,path),max(0,limit)))


def difference_summary(left,right,limit=100):
    """Count every difference while keeping artifact samples bounded."""
    total=0; roots={}; examples=[]
    for row in iter_differences(left,right):
        total+=1
        root=row['path'].split('/')[1] if '/' in row['path'] else ''
        roots[root]=roots.get(root,0)+1
        if len(examples)<limit:examples.append(row)
    return dict(difference_count=total,differences_by_field=roots,differences=examples,
                differences_truncated=total>len(examples),equivalent=total==0)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('inputs',nargs='+')
    parser.add_argument('--baseline',nargs='*',default=[])
    parser.add_argument('--library',required=True)
    parser.add_argument('--config')
    parser.add_argument('--workers',type=int,default=1)
    parser.add_argument('--output',required=True)
    parser.add_argument('--child',choices=['native'])
    parser.add_argument('--oracle-audit',help='Reuse the recorded oracle run; never execute it again')
    args=parser.parse_args()
    os.environ['PERFSAGE_NATIVE_LIBRARY']=str(Path(args.library).resolve())
    os.environ['PERFSAGE_INTERVAL_LIBRARY']=os.environ['PERFSAGE_NATIVE_LIBRARY']
    if args.child:return child(args)
    import psutil
    output=Path(args.output).resolve();output.mkdir(parents=True,exist_ok=True)
    records=[]
    if args.oracle_audit:
        prior=json.loads(Path(args.oracle_audit).read_text(encoding='utf-8'))
        saved=next(row for row in prior['runs'] if row['mode']=='oracle')
        command=saved['command']
        previous_inputs=command[2:command.index('--child')]
        previous_baseline=command[command.index('--baseline')+1:command.index('--config')] if '--baseline' in command else []
        previous_config=Path(command[command.index('--config')+1]) if '--config' in command else None
        if (list(map(lambda p:str(Path(p).resolve()),previous_inputs))!=list(map(lambda p:str(Path(p).resolve()),args.inputs)) or
                list(map(lambda p:str(Path(p).resolve()),previous_baseline))!=list(map(lambda p:str(Path(p).resolve()),args.baseline)) or
                int(command[command.index('--workers')+1])!=args.workers or
                previous_config is None or not args.config or
                json.loads(previous_config.read_text(encoding='utf-8'))!=json.loads(Path(args.config).read_text(encoding='utf-8'))):
            parser.error('recorded oracle input/configuration/workers differ from this request')
        if not saved['success'] or saved['status']!='succeeded' or not Path(saved['result']).is_file():
            parser.error('recorded oracle must have a complete successful result')
        records.append(dict(saved,reused_from=str(Path(args.oracle_audit).resolve())))
    for mode in ('native',):
        destination=output/mode
        destination.mkdir(parents=True,exist_ok=True)
        command=[sys.executable,str(Path(__file__).resolve()),*args.inputs,'--child',mode,
                 '--library',args.library,'--workers',str(args.workers),'--output',str(destination)]
        if args.baseline:command.extend(['--baseline',*args.baseline])
        if args.config:command.extend(['--config',args.config])
        peak=0
        with (destination/'console.log').open('w',encoding='utf-8') as log:
            process=subprocess.Popen(command,stdout=log,stderr=subprocess.STDOUT,env=dict(os.environ))
            monitor=psutil.Process(process.pid)
            while process.poll() is None:
                try:
                    values=[monitor,*monitor.children(recursive=True)]
                    rss=0
                    for item in values:
                        try:rss+=item.memory_info().rss
                        except psutil.Error:pass
                    peak=max(peak,rss)
                except psutil.Error:pass
                time.sleep(.02)
        result=json.loads((destination/'execution.json').read_text(encoding='utf-8'))
        result.update(mode=mode,exit_code=process.returncode,peak_process_tree_rss_bytes=peak,command=command)
        records.append(result)
    audit=dict(environment=dict(platform=platform.platform(),python=sys.version,workers=args.workers),
               library=dict(path=os.environ['PERFSAGE_NATIVE_LIBRARY'],sha256=hashlib.sha256(Path(args.library).read_bytes()).hexdigest()),
               cache_protocol=('recorded oracle reused; fresh native process; no OS cache eviction' if args.oracle_audit else
                               'fresh native process; no OS cache eviction; no historical comparison requested'),runs=records)
    successful=all(row['success'] and row['status']=='succeeded' for row in records)
    if successful and len(records)==2:
        a,b=[json.loads(Path(row['result']).read_text(encoding='utf-8')) for row in records]
        audit.update(difference_summary(a,b))
        audit.update(
            elapsed_ratio=records[1]['elapsed_seconds']/records[0]['elapsed_seconds'],
            rss_ratio=records[1]['peak_process_tree_rss_bytes']/records[0]['peak_process_tree_rss_bytes'])
    elif successful:audit.update(equivalent=None,performance_comparison='not_requested: supply --oracle-audit for saved comparison')
    else:audit.update(equivalent=False,performance_comparison='unavailable: an entrypoint failed')
    write(output/'audit.json',audit)
    print(json.dumps(dict(artifact=str(output/'audit.json'),equivalent=audit['equivalent']),ensure_ascii=False))
    return 0 if successful and audit['equivalent'] is not False else 1


if __name__=='__main__':raise SystemExit(main())
