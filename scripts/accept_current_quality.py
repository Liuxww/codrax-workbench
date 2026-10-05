"""Reproducible synthetic end-to-end scaling; application caches, not OS caches.

Windows process peaks use GetProcessMemoryInfo (including native allocations).
Tree peak is sampled concurrently, rather than summing unrelated process peaks.
"""
import argparse
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))


class Counters(ctypes.Structure):
    _fields_=[('cb',wintypes.DWORD),('PageFaultCount',wintypes.DWORD)]+[(name,ctypes.c_size_t) for name in (
        'PeakWorkingSetSize','WorkingSetSize','QuotaPeakPagedPoolUsage','QuotaPagedPoolUsage',
        'QuotaPeakNonPagedPoolUsage','QuotaNonPagedPoolUsage','PagefileUsage','PeakPagefileUsage')]


class Process(ctypes.Structure):
    _fields_=[('dwSize',wintypes.DWORD),('cntUsage',wintypes.DWORD),('th32ProcessID',wintypes.DWORD),
        ('th32DefaultHeapID',ctypes.c_size_t),('th32ModuleID',wintypes.DWORD),('cntThreads',wintypes.DWORD),
        ('th32ParentProcessID',wintypes.DWORD),('pcPriClassBase',ctypes.c_long),('dwFlags',wintypes.DWORD),
        ('szExeFile',ctypes.c_char*260)]


def process_memory(root):
    kernel=ctypes.WinDLL('kernel32',use_last_error=True);psapi=ctypes.WinDLL('psapi',use_last_error=True)
    kernel.CreateToolhelp32Snapshot.restype=wintypes.HANDLE
    kernel.OpenProcess.restype=wintypes.HANDLE
    kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    psapi.GetProcessMemoryInfo.argtypes=[wintypes.HANDLE,ctypes.POINTER(Counters),wintypes.DWORD]
    snap=kernel.CreateToolhelp32Snapshot(2,0);entry=Process();entry.dwSize=ctypes.sizeof(entry);parents={}
    kernel.Process32First.argtypes=[wintypes.HANDLE,ctypes.POINTER(Process)]
    kernel.Process32Next.argtypes=[wintypes.HANDLE,ctypes.POINTER(Process)]
    ok=kernel.Process32First(snap,ctypes.byref(entry))
    while ok:
        parents[entry.th32ProcessID]=entry.th32ParentProcessID
        ok=kernel.Process32Next(snap,ctypes.byref(entry))
    kernel.CloseHandle(snap)
    selected={root}
    while True:
        more={pid for pid,parent in parents.items() if parent in selected}-selected
        if not more:break
        selected.update(more)
    rows={}
    for pid in selected:
        handle=kernel.OpenProcess(0x410,False,pid)
        if not handle:continue
        counters=Counters();counters.cb=ctypes.sizeof(counters)
        if psapi.GetProcessMemoryInfo(handle,ctypes.byref(counters),counters.cb):
            rows[pid]=dict(rss=counters.WorkingSetSize,peak=counters.PeakWorkingSetSize)
        kernel.CloseHandle(handle)
    return rows


def child(spec,workspace):
    from perfsage.vnext.engine import create_run,analyze_run
    run=create_run(spec['inputs'],workspace,metrics=spec['metrics'],workers=2,backend='numpy')
    result=analyze_run(run,workers=2)
    print(json.dumps(dict(run=str(run),status=result['status'],cache=result.get('cache'),
                         findings=len(result['findings'])),ensure_ascii=False))


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',default='outputs/current-quality/scale')
    parser.add_argument('--source-root',default=str(ROOT))
    parser.add_argument('--child');parser.add_argument('--workspace');args=parser.parse_args()
    source=Path(args.source_root).resolve()
    sys.path.insert(0,str(source/'src'))
    if args.child:
        child(json.loads(Path(args.child).read_text(encoding='utf8')),args.workspace);return
    from perfsage.synthetic_trace import write_trace
    output=Path(args.output).resolve();output.mkdir(parents=True,exist_ok=True)
    summary=dict(environment=dict(python=sys.version,executable=sys.executable,platform=platform.platform(),
                 cpu_count=os.cpu_count()),sampling_seconds=.1,cold_definition='empty application cache; OS cache retained',runs=[])
    summary['source_root']=str(source)
    summary['source_hashes']={str(path.relative_to(source)):hashlib.sha256(path.read_bytes()).hexdigest()
                             for path in (source/'src').rglob('*.py')}
    for label,cycles,count in [('small',50,2),('medium',5000,2),('large',50000,2),('directory',2,128)]:
        inputs=output/label/'inputs';inputs.mkdir(parents=True,exist_ok=True);paths=[];records=[];sources=[]
        for index in range(count):
            path=inputs/('synthetic-%03d.trace'%index)
            workload=write_trace(path,cycles+index,'nested' if index%2 else 'running')
            paths.append(str(path));sources.append(dict(path=str(path),bytes=path.stat().st_size,
                sha256=hashlib.sha256(path.read_bytes()).hexdigest(),lines=workload['line_count']))
            records.append(dict(record_id='metric-%d'%index,side='target',metric_kind='jank',
                metric_definition_id='synthetic-quality',definition_revision='1',count=1,
                scope={'application':'synthetic','platform':'aosp','operation_id':str(index)},
                locations=[dict(trace_id=path.name,thread_id=10,unit='us',start=1000001,end=1000095)]))
        metrics=inputs/'metrics.json';metrics.write_text(json.dumps({'records':records}),encoding='utf8')
        spec=output/label/'spec.json';spec.write_text(json.dumps(dict(inputs=paths,metrics=str(metrics))),encoding='utf8')
        for temperature in ('cold','warm'):
            started=time.perf_counter();peaks={};tree_peak=0;samples=0
            log=output/label/(temperature+'.log')
            with log.open('w',encoding='utf8') as stream:
                process=subprocess.Popen([sys.executable,str(Path(__file__).resolve()),'--child',str(spec),
                    '--source-root',str(source),'--workspace',str(output/label/'workspace')],
                    stdout=stream,stderr=subprocess.STDOUT,cwd=str(source))
                while process.poll() is None:
                    memory=process_memory(process.pid);samples+=1
                    tree_peak=max(tree_peak,sum(row['rss'] for row in memory.values()))
                    for pid,row in memory.items():peaks[str(pid)]=max(peaks.get(str(pid),0),row['peak'])
                    time.sleep(.1)
            elapsed=time.perf_counter()-started;size=sum(s['bytes'] for s in sources)
            summary['runs'].append(dict(case=label,temperature=temperature,returncode=process.returncode,
                seconds=elapsed,input_bytes=size,input_lines=sum(s['lines'] for s in sources),sources=sources,
                mib_per_second=size/1024**2/elapsed,process_peak_bytes=peaks,
                sampled_tree_peak_bytes=tree_peak,samples=samples,log=str(log)))
            (output/'summary.json').write_text(json.dumps(summary,indent=2),encoding='utf8')
    print(str(output/'summary.json'))


if __name__=='__main__':main()
