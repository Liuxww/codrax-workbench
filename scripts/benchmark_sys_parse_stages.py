"""Isolated SYS parse-stage audit; OS caches are uncontrolled, outputs stay local.

The decode mode intentionally does not build facts. The official mode includes
SQLite export but not PerfSage validation, filemap supplementation or queries.
These are stage costs, not claims of equivalent complete analysis outputs.
"""
import argparse
import ctypes
import hashlib
import json
import mmap
import os
from pathlib import Path
import platform
import subprocess
import sys
import time


def worker(args):
    from perfsage import native_sys
    stages={};calls={}
    library=native_sys.decoder_library(required=True)
    def instrument(obj,name):
        original=getattr(obj,name)
        def measured(*values,**options):
            begin=time.perf_counter()
            try:return original(*values,**options)
            finally:
                stages[name]=stages.get(name,0)+time.perf_counter()-begin
                calls[name]=calls.get(name,0)+1
        setattr(obj,name,measured)
    for name in ('perfsage_sys_open','perfsage_sys_batch','perfsage_sys_format','perfsage_sys_close'):
        instrument(library,name)
    instrument(native_sys,'_metadata')
    native_sys.decoder_library=lambda required=False:library
    count=None;details={};begin=time.perf_counter()
    if args.mode=='decode':
        count=0
        with Path(args.source).open('rb') as stream:
            formats,_,_,segments=native_sys._metadata(stream,2*1024**3)
            with mmap.mmap(stream.fileno(),0,access=mmap.ACCESS_COPY) as mapped:
                buffer=(ctypes.c_ubyte*len(mapped)).from_buffer(mapped)
                descriptors=(native_sys.Segment*len(segments))(*(native_sys.Segment(*row) for row in segments))
                handle=library.perfsage_sys_open(buffer,len(mapped),descriptors,len(segments),20_000_000)
                try:
                    if not handle:raise RuntimeError('allocation failed')
                    error=library.perfsage_sys_error(handle)
                    if error:raise RuntimeError(error.decode())
                    native_sys.register_formats(library,handle,formats)
                    while True:
                        rows=ctypes.POINTER(native_sys.Row)();text=ctypes.c_void_p();size=ctypes.c_uint64()
                        status=library.perfsage_sys_batch(handle,4096,ctypes.byref(rows),ctypes.byref(text),ctypes.byref(size))
                        if status:raise RuntimeError(library.perfsage_sys_error(handle).decode())
                        count+=size.value
                        if not size.value:break
                finally:
                    library.perfsage_sys_close(handle);del buffer
    elif args.mode=='bridge':
        count=0
        from perfsage.sys_trace import iter_event_records
        for _ in iter_event_records(args.source,backend='cpp',max_events=20_000_000,max_segment_bytes=2*1024**3):count+=1
    elif args.mode in ('native','snapshot'):
        from perfsage.trace_pipeline_vnext import snapshot,file_digest
        digest=file_digest(args.source)
        limits=dict(lexer_backend='cpp',max_bytes=2*1024**3,max_events=20_000_000,max_line_bytes=65536)
        if args.mode=='native':
            from perfsage.native_facts import snapshot
            raw=snapshot(args.source,digest,Path(args.db).with_suffix('.facts'),limits)
        else:raw=snapshot(args.source,digest,limits)
        seconds=time.perf_counter()-begin
        import hashlib
        details['fact_hashes']={key:hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=True,separators=(',',':')).encode()).hexdigest()
            for key,value in raw.items() if not key.startswith('_') and key not in ('extractor_backend','scheduler_backend','marker_backend')}
        details['measurement_seconds_before_audit_hashing']=seconds
        count=raw['event_count']
    elif args.mode=='facts':
        from perfsage.native_trace import TextTraceSession
        session=TextTraceSession(args.source,lexer_backend='cpp',max_bytes=2*1024**3,max_events=20_000_000)
        count=session.event_count
        details=dict(lexer_backend=session.lexer_backend,states_threads=len(session.states))
    else:
        from perfsage.trace_streamer import executable
        tool=executable();output=Path(args.db).resolve()
        if tool is None:raise RuntimeError('official tool unavailable')
        command=[str(tool),Path(args.source).resolve().as_posix(),'-e',output.as_posix()]
        if sys.platform=='win32':command+=['-tn','1']
        command+=['-l','E']
        with output.with_suffix('.official.log').open('wb') as log:
            subprocess.run(command,cwd=str(tool.parent),stdout=log,stderr=subprocess.STDOUT,check=True)
        details=dict(database_bytes=output.stat().st_size,parser_threads=1)
    seconds=details.pop('measurement_seconds_before_audit_hashing',time.perf_counter()-begin)
    result=dict(source=Path(args.source).name,source_bytes=Path(args.source).stat().st_size,
        mode=args.mode,seconds=seconds,events=count,stages_seconds=stages,stage_calls=calls,
        residual_seconds=seconds-sum(stages.values()),**details)
    print(json.dumps(result),flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('sources',nargs='*');p.add_argument('--native',type=Path);p.add_argument('--output',type=Path)
    p.add_argument('--modes',nargs='+',choices=('official','decode','bridge','facts','native','snapshot'),
                   default=['official','decode','bridge','facts'])
    p.add_argument('--worker',action='store_true');p.add_argument('--mode');p.add_argument('--source');p.add_argument('--db')
    args=p.parse_args()
    if args.worker:return worker(args)
    if not args.sources or not args.output or not args.native:p.error('sources, --native and --output required')
    args.output.mkdir(parents=True,exist_ok=False)
    env=dict(os.environ,PERFSAGE_NATIVE_LIBRARY=str(args.native.resolve()),PERFSAGE_INTERVAL_LIBRARY=str(args.native.resolve()))
    import psutil
    from perfsage.trace_streamer import executable
    official=executable()
    def artifact(path):
        if path is None:return None
        path=Path(path).resolve();digest=hashlib.sha256()
        with path.open('rb') as stream:
            for block in iter(lambda:stream.read(1024*1024),b''):digest.update(block)
        return dict(path=str(path),sha256=digest.hexdigest(),bytes=path.stat().st_size)
    binaries=dict(native=artifact(args.native),official=artifact(official))
    results=[]
    for index,source in enumerate(args.sources):
        for mode in args.modes:
            stem=args.output/('%d-%s'%(index,mode));started=time.perf_counter()
            print(json.dumps(dict(status='running',source=Path(source).name,mode=mode)),flush=True)
            with stem.with_suffix('.log').open('w',encoding='utf-8') as log:
                process=subprocess.Popen([sys.executable,str(Path(__file__).resolve()),'--worker','--mode',mode,
                    '--source',str(Path(source).resolve()),'--db',str(stem.with_suffix('.db'))],env=env,stdout=log,stderr=subprocess.STDOUT)
                peak=0;root=None
                try:
                    while process.poll() is None:
                        try:
                            root=psutil.Process(process.pid)
                            memory=0
                            for child in [root]+root.children(recursive=True):
                                try:memory+=child.memory_info().rss
                                except psutil.Error:pass
                            peak=max(peak,memory)
                        except psutil.Error:pass
                        if time.perf_counter()-started>600:
                            if root is not None:
                                for child in root.children(recursive=True):
                                    try:child.kill()
                                    except psutil.Error:pass
                            process.kill();raise TimeoutError('stage exceeded 600 seconds')
                        time.sleep(.1)
                finally:process.wait()
            if process.returncode:raise RuntimeError('benchmark stage failed: '+str(stem.with_suffix('.log')))
            row=json.loads(stem.with_suffix('.log').read_text(encoding='utf-8').splitlines()[-1])
            row.update(process_wall_seconds=time.perf_counter()-started,sampled_peak_tree_rss_bytes=peak)
            results.append(row)
            report=dict(environment=dict(platform=platform.platform(),python=sys.version,native=str(args.native.resolve()),
                cpu_count=os.cpu_count(),binaries=binaries,os_cache='uncontrolled',
                official_cache='fresh export for every invocation'),results=results)
            (args.output/'result.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
            print(json.dumps(row),flush=True)


if __name__=='__main__':main()
