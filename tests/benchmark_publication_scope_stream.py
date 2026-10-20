"""Fresh-process, real psutil scope IO measurement; no production data/native."""
import argparse
import ctypes
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sys
import time

import psutil
from perfsage.vnext.result_store import ResultReader,read_result,SCHEMA,STORAGE
from perfsage.workbench.artifacts import _scope_index
from perfsage.workbench.storage import encode
from perfsage.workbench.processes import ProcessTree

MIB=1024**2
PATHS={'trace-a','trace-b'}


def child(args):
    read_bytes=[0];target=Path(args.fixture).resolve();original=Path.open
    class CountedRaw(io.RawIOBase):
        def __init__(self,stream):self.stream=stream
        def readable(self):return True
        def seekable(self):return True
        def fileno(self):return self.stream.fileno()
        def tell(self):return self.stream.tell()
        def seek(self,*args):return self.stream.seek(*args)
        def read(self,*args):
            before=self.stream.tell()
            try:return self.stream.read(*args)
            finally:read_bytes[0]+=self.stream.tell()-before
        def readall(self):
            before=self.stream.tell()
            try:return self.stream.readall()
            finally:read_bytes[0]+=self.stream.tell()-before
        def readinto(self,buffer):
            value=self.stream.readinto(buffer);read_bytes[0]+=value or 0;return value
        def close(self):
            self.stream.close();super().close()
    def opened(path,mode='r',*positional,**kwargs):
        if Path(path).resolve()==target and mode=='rb':
            return io.BufferedReader(CountedRaw(original(path,'rb',buffering=0)))
        return original(path,mode,*positional,**kwargs)
    Path.open=opened
    Path(args.ready).write_text('imports-complete')
    json.loads(sys.stdin.readline())
    started=time.monotonic();data=None
    try:
        if args.method=='old':
            data=read_result(target);scopes=_scope_index(data,PATHS)
        else:scopes=_scope_index(ResultReader(target).iter_scope_descriptors(),PATHS,descriptors=True)
        result=dict(status='success',scope_count=sum(map(len,scopes.values())),
                    scope_sha256=hashlib.sha256(encode(scopes).encode()).hexdigest())
    except MemoryError:
        data=None;result=dict(status='memory_limit',error='MemoryError')
    except Exception as error:
        result=dict(status='failed',error=type(error).__name__,message=str(error))
    result.update(wall_s=time.monotonic()-started,physical_read_bytes=read_bytes[0])
    Path(args.result).write_text(json.dumps(result),encoding='utf8')
    # Keep the old materialized result alive briefly so the external real-resource
    # sampler can observe its retained private/RSS footprint, not only a spike.
    time.sleep(.3)
    return 0 if result['status']=='success' else 3


def job_commit_limit(tree,maximum):
    """Tighten only this owned child Job, never the host/service configuration."""
    if os.name!='nt':return False
    from ctypes import wintypes as w
    class Basic(ctypes.Structure):
        _fields_=[('process_time',ctypes.c_int64),('job_time',ctypes.c_int64),('flags',w.DWORD),
                  ('min_working',ctypes.c_size_t),('max_working',ctypes.c_size_t),('active',w.DWORD),
                  ('affinity',ctypes.c_size_t),('priority',w.DWORD),('scheduling',w.DWORD)]
    class IO(ctypes.Structure):
        _fields_=[(key,ctypes.c_uint64) for key in ('read_ops','write_ops','other_ops','read','write','other')]
    class Extended(ctypes.Structure):
        _fields_=[('basic',Basic),('io',IO),('process_memory',ctypes.c_size_t),('job_memory',ctypes.c_size_t),
                  ('peak_process',ctypes.c_size_t),('peak_job',ctypes.c_size_t)]
    value=Extended();kernel=tree.job.kernel
    query=kernel.QueryInformationJobObject
    query.argtypes=[w.HANDLE,ctypes.c_int,w.LPVOID,w.DWORD,ctypes.POINTER(w.DWORD)]
    if not query(tree.job.handle,9,ctypes.byref(value),ctypes.sizeof(value),None):raise ctypes.WinError(ctypes.get_last_error())
    value.basic.flags|=0x200;value.job_memory=maximum # JOB_OBJECT_LIMIT_JOB_MEMORY
    if not kernel.SetInformationJobObject(tree.job.handle,9,ctypes.byref(value),ctypes.sizeof(value)):
        raise ctypes.WinError(ctypes.get_last_error())
    return True


def build(path,size_mib,shape):
    """Write constant-size scope population plus streamed unrelated rows."""
    rows=size_mib*1024;block=b'{"blob":"'+b'x'*1024+b'"}'
    scopes=[dict(evidence_refs=['trace-a' if i<2 else 'trace-b'],start_ns=10+i*10,end_ns=15+i*10,thread_id=10,source_id='s') for i in range(3)]
    compact=lambda value:json.dumps(value,separators=(',',':')).encode()
    fields={};records=[]
    with path.open('wb') as output:
        output.write(b'{"_codrax_storage":'+compact(dict(schema=SCHEMA,paths=[])))
        def field(key,value):
            output.write(b','+compact(key)+b':');start=output.tell();output.write(compact(value));fields[key]=[start,output.tell()-start]
        field('saved',dict(functions=[[1,0],[1,1],[1,0]]))
        field('no_frame',[scopes[2]])
        output.write(b',"unrelated":');start=output.tell();output.write(b'[')
        if shape=='body':
            for i in range(rows):output.write((b',' if i else b'')+block)
        output.write(b']');fields['unrelated']=[start,output.tell()-start]
        output.write(b',"_codrax_pool":[');pool_start=output.tell()
        for i,value in enumerate(scopes[:2]):
            if i:output.write(b',')
            start=output.tell();output.write(compact(value));records.append([start,output.tell()-start])
        if shape=='unused_pool':
            output.write(b',');start=output.tell();output.write(b'{"unrelated":[')
            for i in range(rows):output.write((b',' if i else b'')+block)
            output.write(b']}');records.append([start,output.tell()-start])
        output.write(b'],"_codrax_index":');index_start=output.tell()
        output.write(compact(dict(schema=SCHEMA,pool_start=pool_start,records=records,fields=fields,
                                  findings=[],paths=[['saved','functions']])))
        output.write((',"_codrax_index_start":"%020d"}\n'%index_start).encode())
    return path.stat().st_size


def bytes_in(root):
    total=0
    for directory,folders,files in os.walk(str(root),followlinks=False):
        folders[:]=[key for key in folders if not (Path(directory)/key).is_symlink()]
        for key in files:
            path=Path(directory)/key
            if not path.is_symlink():total+=path.stat().st_size
    return total


def run_child(output,fixture,method,label):
    ready=output/(label+'.ready');result=output/(label+'.json');log=output/(label+'.log')
    command=[sys.executable,str(Path(__file__).resolve()),'--child','--fixture',str(fixture),'--method',method,
             '--ready',str(ready),'--result',str(result)]
    started=time.monotonic();tree=ProcessTree(command,log_path=log);samples=[];safety=None
    try:
        capped=job_commit_limit(tree,768*MIB)
        deadline=time.monotonic()+20
        while not ready.exists() and tree.process.poll() is None and time.monotonic()<deadline:time.sleep(.02)
        if not ready.exists():raise RuntimeError('child did not initialize: '+log.read_text(encoding='utf8',errors='replace'))
        setup=time.monotonic()-started;tree.release('scope-measurement');started=time.monotonic()
        while tree.process.poll() is None:
            sample=tree.sample();sample['wall_s']=time.monotonic()-started
            private=0
            try:processes=[psutil.Process(tree.pid)]+psutil.Process(tree.pid).children(recursive=True)
            except psutil.NoSuchProcess:processes=[]
            for process in processes:
                try:private+=getattr(process.memory_info(),'private',0)
                except psutil.NoSuchProcess:pass
            sample['private_commit_bytes']=private;samples.append(sample)
            host=psutil.virtual_memory()
            if host.available/host.total<.1:safety='host_available_below_10_percent'
            elif sample['rss_bytes']+psutil.Process().memory_info().rss>1024*MIB:safety='owned_tree_rss_above_1GiB'
            elif time.monotonic()-started>90:safety='algorithm_deadline_90s'
            if safety:tree.terminate();break
            time.sleep(.03)
        tree.process.wait(timeout=5)
        stopped_deadline=time.monotonic()+3
        while not tree.stopped() and time.monotonic()<stopped_deadline:time.sleep(.02)
        forced=not tree.stopped()
        if forced:tree.terminate()
        if not tree.stopped():raise RuntimeError('owned job did not finish cleanup')
        value=json.loads(result.read_text(encoding='utf8')) if result.exists() else dict(status='stopped',error=safety or 'child_exit')
        value.update(method=method,label=label,setup_s=setup,exit_code=tree.process.returncode,
                     peak_rss_bytes=max((row['rss_bytes'] for row in samples),default=0),
                     peak_uss_bytes=max((row['uss_bytes'] for row in samples),default=0),
                     peak_private_commit_bytes=max((row['private_commit_bytes'] for row in samples),default=0),
                     job_commit_limit_bytes=768*MIB if capped else None,safety=safety,cleanup=True,cleanup_forced=forced)
        (output/(label+'-resources.json')).write_text(json.dumps(samples,indent=2),encoding='utf8')
        return value
    finally:
        if tree.process.poll() is None:tree.terminate()
        tree.close()


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--child',action='store_true')
    parser.add_argument('--fixture');parser.add_argument('--method');parser.add_argument('--ready');parser.add_argument('--result')
    parser.add_argument('--output',type=Path);parser.add_argument('--include-512',action='store_true')
    args=parser.parse_args()
    if args.child:return child(args)
    output=args.output.resolve();output.mkdir(parents=True,exist_ok=False)
    owned=Path(__file__).resolve().parents[2];fixed=bytes_in(owned);results=[]
    sizes=[32,128]+([512] if args.include_512 else [])
    for size in sizes:
        if size==512 and (os.name!='nt' or any(row['status']!='success' for row in results)):
            results.append(dict(size_mib=512,status='skipped',reason='prior_case_or_platform_safety'));break
        for shape in ('body','unused_pool'):
            host=psutil.virtual_memory()
            if host.available/host.total<.1 or shutil.disk_usage(output).free<5*1024**3:
                raise RuntimeError('host memory/disk safety precondition not satisfied')
            if fixed+(size*1.1)*MIB>1024*MIB:raise RuntimeError('owned disk limit would be exceeded')
            fixture=output/'owned-fixture.json';file_bytes=build(fixture,size,shape)
            try:
                before=tuple(fixture.stat()[key] for key in (1,6,8))
                pair=[]
                for method in ('old','new'):
                    row=run_child(output,fixture,method,'%s-%s-%s'%(size,shape,method))
                    row.update(size_mib=size,shape=shape,file_bytes=file_bytes);pair.append(row);results.append(row)
                    print(json.dumps(row),flush=True)
                    (output/'results.json').write_text(json.dumps(dict(schema='publication-scope-measurement/1',rows=results),indent=2),encoding='utf8')
                assert all(row['status']!='success' or row['scope_count']==3 for row in pair)
                if all(row['status']=='success' for row in pair):assert pair[0]['scope_sha256']==pair[1]['scope_sha256']
                assert tuple(fixture.stat()[key] for key in (1,6,8))==before
            finally:fixture.unlink()
    return 0 if all(row['status']=='success' or row['status']=='skipped' or
                    row.get('size_mib')==512 and row.get('method')=='old' and row['status']=='memory_limit'
                    for row in results) else 1


if __name__=='__main__':sys.exit(main())
