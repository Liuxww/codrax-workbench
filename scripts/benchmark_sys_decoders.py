"""Cold application-cache SYS comparison, isolated processes and auditable output.

No OS cache flushing or real Trace copying. Official SQLite schema is not
asserted equivalent to PerfSage facts; native/reference hashes are compared.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import sqlite3
import re

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))


def digest_json(value):
    digest=hashlib.sha256()
    for part in json.JSONEncoder(ensure_ascii=False,sort_keys=True,allow_nan=False).iterencode(value):
        digest.update(part.encode('utf-8'))
    return digest.hexdigest()


def worker(args):
    from perfsage.sys_trace import iter_event_records
    began=time.perf_counter()
    if args.mode=='events':
        digest=hashlib.sha256();count=0;first=None;last=None;identity={}
        for line,event in iter_event_records(args.input,max_events=20000000,
                max_segment_bytes=2*1024**3,backend=args.backend,identity_context=identity):
            digest.update(json.dumps([line,event],ensure_ascii=False,separators=(',',':')).encode('utf-8'))
            digest.update(b'\n');count+=1
            if first is None:first=event[3]
            last=event[3]
        elapsed=time.perf_counter()-began
        identity.pop('sys_decoder_backend',None)
        return dict(seconds=elapsed,events=count,event_sha256=digest.hexdigest(),
                    identity_sha256=digest_json(identity),first_ns=first,last_ns=last)
    from perfsage.trace_pipeline_vnext import snapshot
    # Hashing is measured separately, not silently included in one backend only.
    from perfsage.vnext.importer import digest
    source=digest(args.input);hashed=time.perf_counter()
    facts=snapshot(args.input,source,dict(lexer_backend=args.backend,max_events=20000000,max_bytes=2*1024**3))
    parsed=time.perf_counter()
    print('stage=facts status=built seconds=%.3f; verifying complete output'%(parsed-hashed),flush=True)
    for key in ('extractor_backend','scheduler_backend','marker_backend'):facts.pop(key,None)
    verified=digest_json(facts)
    return dict(seconds=parsed-hashed,hash_seconds=hashed-began,verification_seconds=time.perf_counter()-parsed,
                events=facts['event_count'],facts_sha256=verified)


def measured(command,log,env,cwd=ROOT):
    import psutil
    start=time.perf_counter();peak=0
    with log.open('w',encoding='utf-8') as stream:
        process=subprocess.Popen(command,stdout=stream,stderr=subprocess.STDOUT,env=env,cwd=str(cwd))
        monitor=psutil.Process(process.pid)
        while process.poll() is None:
            try:peak=max(peak,sum(p.memory_info().rss for p in [monitor]+monitor.children(recursive=True)))
            except (psutil.NoSuchProcess,psutil.AccessDenied):pass
            time.sleep(.05)
        status=process.wait()
    return dict(wall_seconds=time.perf_counter()-start,peak_rss_bytes=peak,exit_code=status,log=str(log))


def inspect_official(output):
    """A fast successful exit is not proof that the Trace was decoded."""
    if not output.is_file() or not output.stat().st_size:
        return dict(database_valid=False)
    try:
        with sqlite3.connect(output.resolve().as_uri()+'?mode=ro',uri=True) as connection:
            tables=[row[0] for row in connection.execute("select name from sqlite_master where type='table'")]
            counts={}
            for name in ('thread','process','sched_slice','thread_state','callstack','raw','stat','trace_range'):
                if name in tables:
                    counts[name]=connection.execute('select count(*) from "'+name+'"').fetchone()[0]
            return dict(database_valid=True,decoded_records=any(counts.get(name,0)>0
                        for name in ('sched_slice','thread_state','callstack','raw')),
                        tables=tables,table_rows=counts)
    except sqlite3.Error as exc:
        return dict(database_valid=False,database_error=str(exc))


def equivalence(samples):
    checks=[]
    for source in dict.fromkeys(row['source'] for row in samples):
        for mode,keys in (('events',('events','event_sha256','identity_sha256')),
                          ('facts',('events','facts_sha256'))):
            candidates={row['backend']:row for row in samples
                        if row['source']==source and row['mode']==mode and row['exit_code']==0}
            if 'python' not in candidates or 'cpp' not in candidates:
                checks.append(dict(source=source,mode=mode,status='not_verified'))
            else:
                matches=all(candidates['python'][key]==candidates['cpp'][key] for key in keys)
                checks.append(dict(source=source,mode=mode,status='matched' if matches else 'mismatch'))
    return checks


def audit_existing(path):
    """Publish verified rows while retaining failed trials for diagnosis."""
    result=json.loads(path.read_text(encoding='utf-8'))
    failed=[row for row in result['samples'] if row['exit_code']]
    result['samples']=[row for row in result['samples'] if not row['exit_code']]
    result['failed_trials']=failed
    for row in result['samples']:
        if row['backend']!='official':continue
        log=path.parent/Path(row['log'].replace('\\','/')).name
        index=log.name.split('-')[0]
        row.update(inspect_official(path.parent/(index+'-official.db')))
        for label,key in (('ParserDuration','parser_seconds'),('ExportDuration','export_seconds')):
            match=re.search(label+r':\s*(\d+)\s*ms',log.read_text(encoding='utf-8',errors='replace'))
            if match:row[key]=int(match.group(1))/1000
    result['equivalence']=equivalence(result['samples'])
    output=path.with_name('validated-comparison.json')
    output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(output)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('inputs',nargs='*');parser.add_argument('--output',type=Path,default=ROOT/'outputs/sys-native-comparison')
    parser.add_argument('--native',type=Path);parser.add_argument('--official',type=Path)
    parser.add_argument('--facts',action='store_true');parser.add_argument('--worker',action='store_true')
    parser.add_argument('--input');parser.add_argument('--backend',choices=('python','cpp'))
    parser.add_argument('--mode',choices=('events','facts'),default='events')
    parser.add_argument('--backends',nargs='+',choices=('python','cpp'),default=['python','cpp'])
    parser.add_argument('--audit-existing',type=Path)
    args=parser.parse_args()
    if args.audit_existing:
        audit_existing(args.audit_existing);return
    if args.worker:
        print(json.dumps(worker(args),ensure_ascii=False));return
    if not args.inputs:parser.error('provide at least one SYS path')
    args.output.mkdir(parents=True,exist_ok=True)
    env=dict(os.environ)
    if args.native:env['PERFSAGE_NATIVE_LIBRARY']=str(args.native.resolve())
    result=dict(mode='first application processing, OS cache uncontrolled',samples=[],
                official_scope='parse and export SQLite; not PerfSage analysis or identical fact schema')
    for index,path in enumerate(args.inputs):
        for mode in (['events','facts'] if args.facts else ['events']):
            for backend in args.backends:
                name='%d-%s-%s'%(index,mode,backend);log=args.output/(name+'.log')
                print('running '+name,flush=True)
                row=measured([sys.executable,str(Path(__file__).resolve()),'--worker','--input',str(Path(path).resolve()),
                              '--mode',mode,'--backend',backend],log,env)
                row.update(source=Path(path).name,mode=mode,backend=backend)
                if row['exit_code']==0:row.update(json.loads(log.read_text(encoding='utf-8').splitlines()[-1]))
                result['samples'].append(row)
                (args.output/'comparison.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
                print(json.dumps(row,ensure_ascii=False),flush=True)
        if args.official:
            output=args.output/('%d-official.db'%index)
            if output.exists():raise ValueError('official output already exists; use a new output directory')
            print('running %d-official'%index,flush=True)
            row=measured([str(args.official.resolve()),str(Path(path).resolve()),'-e',str(output.resolve())],
                         args.output/('%d-official.log'%index),env,cwd=args.output.resolve())
            row.update(source=Path(path).name,mode='official_sqlite_export',backend='official',
                       output_bytes=output.stat().st_size if output.exists() else 0)
            row.update(inspect_official(output))
            result['samples'].append(row)
            (args.output/'comparison.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
            print(json.dumps(row,ensure_ascii=False),flush=True)
    result['equivalence']=equivalence(result['samples'])
    (args.output/'comparison.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    if any(row['exit_code'] or (row['backend']=='official' and not row.get('decoded_records'))
            for row in result['samples']) or any(
            check['status']=='mismatch' for check in result['equivalence']):
        raise SystemExit(1)


if __name__=='__main__':main()
