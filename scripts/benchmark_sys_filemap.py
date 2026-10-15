"""Compare real SYS selective extraction with the existing all-event reader.

OS caches are uncontrolled. Selected filemap facts are compared, not full
Trace Streamer output or end-to-end root-cause analysis performance.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def worker(args):
    began=time.perf_counter()
    if args.mode=='selective':
        from perfsage.sys_filemap import extract
        rows,meta=extract(args.source)
        comparable=[r[1:] for r in rows]
    else:
        from perfsage.sys_trace import iter_event_records
        comparable=[];count=0
        for _,event in iter_event_records(args.source,backend='cpp',max_events=20_000_000,max_segment_bytes=2*1024**3):
            count+=1
            _,tid,cpu,stamp,kind,body,_,_=event
            if kind!='mm_filemap_add_to_page_cache':continue
            fields=dict(x.split('=',1) for x in body.split() if '=' in x)
            dev=int(fields.get('s_dev',fields.get('dev','0')),0)
            ino=int(fields.get('i_ino',fields.get('ino','0')),0)
            comparable.append((stamp,tid,cpu,'%d:%d'%(dev>>20,dev&0xfffff),'0x%x'%ino,int(fields.get('order',-1))))
        meta=dict(scanned_events=count,selected_events=len(comparable))
    elapsed=time.perf_counter()-began
    comparable.sort()
    digest=hashlib.sha256(json.dumps(comparable,separators=(',',':')).encode()).hexdigest()
    print(json.dumps(dict(source=Path(args.source).name,mode=args.mode,seconds=elapsed,
                          facts_sha256=digest,**meta)),flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('sources',nargs='*');parser.add_argument('--native',type=Path)
    parser.add_argument('--output',type=Path);parser.add_argument('--worker',action='store_true')
    parser.add_argument('--source');parser.add_argument('--mode',choices=('selective','existing'))
    args=parser.parse_args()
    if args.worker:return worker(args)
    if not args.sources or not args.output or not args.native:parser.error('sources, --native and --output required')
    args.output.mkdir(parents=True,exist_ok=True)
    env=dict(os.environ,PERFSAGE_NATIVE_LIBRARY=str(args.native.resolve()))
    results=[]
    for i,source in enumerate(args.sources):
        for mode in ('selective','existing'):
            log=args.output/('%d-%s.log'%(i,mode))
            started=time.perf_counter()
            with log.open('w',encoding='utf-8') as stream:
                process=subprocess.run([sys.executable,str(Path(__file__).resolve()),'--worker','--source',source,'--mode',mode],
                                       env=env,stdout=stream,stderr=subprocess.STDOUT,timeout=600)
            if process.returncode:raise RuntimeError('benchmark failed: '+str(log))
            row=json.loads(log.read_text(encoding='utf-8').splitlines()[-1])
            row.update(source_bytes=Path(source).stat().st_size,process_wall_seconds=time.perf_counter()-started)
            results.append(row);print(json.dumps(row),flush=True)
            (args.output/'result.json').write_text(json.dumps(results,indent=2),encoding='utf-8')
        if results[-1]['facts_sha256']!=results[-2]['facts_sha256']:raise RuntimeError('filemap facts differ')


if __name__=='__main__':main()
