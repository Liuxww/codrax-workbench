"""Compare full native facts and measure fresh-process time and process-tree RSS.

No decoding or analysis runs in Python. References are preserved, not regenerated.
OS caches are not evicted; timings do not establish a cold-cache speedup.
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

ROOT=Path(__file__).resolve().parents[1]


def digest(path):
    result=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(4*1024*1024),b''):
            result.update(block)
    return result.hexdigest()


def save(path,value):
    path.write_text(json.dumps(value,indent=2,ensure_ascii=False),encoding='utf8')


def child(request_path):
    request=json.loads(request_path.read_text(encoding='utf8'))
    os.environ['PERFSAGE_NATIVE_LIBRARY']=request['library']
    os.environ['PERFSAGE_INTERVAL_LIBRARY']=request['library']
    sys.path.insert(0,str(ROOT/'src'))
    from perfsage.native_facts import NativeFacts
    started=time.perf_counter()
    with NativeFacts.build(request['source'],max_bytes=request['max_bytes'],
                           max_events=request['max_events'],max_line_bytes=65536) as facts:
        built=time.perf_counter()
        facts.save(request['facts'])
        saved=time.perf_counter()
        diagnostics=(facts.decode_statistics() if hasattr(facts.library,'perfsage_facts_decode_statistics')
                     else dict(status='not_available_in_reference_library'))
    save(Path(request['result']),dict(build_seconds=built-started,save_seconds=saved-built,
        build_and_save_seconds=saved-started,event_decoding=diagnostics))


def measure(source,library,folder,max_bytes,max_events):
    import psutil
    folder.mkdir(parents=True,exist_ok=False)
    request=dict(source=str(source),library=str(library),facts=str(folder/'complete.psfacts'),
        result=str(folder/'execution.json'),max_bytes=max_bytes,max_events=max_events)
    save(folder/'request.json',request)
    command=[sys.executable,str(Path(__file__).resolve()),'--child',str(folder/'request.json')]
    peak=0
    with (folder/'console.log').open('wb') as log:
        process=subprocess.Popen(command,cwd=str(ROOT),stdout=log,stderr=subprocess.STDOUT)
        monitor=psutil.Process(process.pid)
        while process.poll() is None:
            try:
                rss=0
                for descendant in [monitor,*monitor.children(recursive=True)]:
                    try:rss+=descendant.memory_info().rss
                    except psutil.Error:pass
                peak=max(peak,rss)
            except psutil.Error:pass
            time.sleep(.02)
    record=dict(exit_code=process.returncode,command=command,peak_process_tree_rss_bytes=peak,
                library_sha256=digest(library))
    if process.returncode==0:
        record.update(json.loads((folder/'execution.json').read_text(encoding='utf8')),
            fact_sha256=digest(Path(request['facts'])),fact_bytes=Path(request['facts']).stat().st_size)
    save(folder/'audit.json',record)
    if process.returncode:
        raise RuntimeError('native fact build failed; inspect '+str(folder/'console.log'))
    return record


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('inputs',nargs='*')
    parser.add_argument('--library')
    reference=parser.add_mutually_exclusive_group()
    reference.add_argument('--reference-library')
    reference.add_argument('--reference-facts',nargs='+',help='One preserved fact file per input, in the same order')
    parser.add_argument('--output')
    parser.add_argument('--max-bytes',type=int,default=1073741824)
    parser.add_argument('--max-events',type=int,default=20000000)
    parser.add_argument('--child',type=Path,help=argparse.SUPPRESS)
    args=parser.parse_args()
    if args.child:
        child(args.child);return 0
    if not args.inputs or not args.library or not args.output:
        parser.error('inputs, --library and --output are required')
    if not args.reference_library and not args.reference_facts:
        parser.error('provide --reference-library or preserved --reference-facts')
    if args.reference_facts and len(args.reference_facts)!=len(args.inputs):
        parser.error('one preserved reference fact file is required per input')
    output=Path(args.output).resolve()
    output.mkdir(parents=True,exist_ok=False)
    rows=[]
    for index,source in enumerate(map(lambda p:Path(p).resolve(),args.inputs)):
        before=(measure(source,Path(args.reference_library).resolve(),output/str(index)/'before',
                        args.max_bytes,args.max_events) if args.reference_library else
                dict(fact_sha256=digest(Path(args.reference_facts[index]).resolve()),
                     reference_facts=str(Path(args.reference_facts[index]).resolve())))
        after=measure(source,Path(args.library).resolve(),output/str(index)/'after',args.max_bytes,args.max_events)
        rows.append(dict(source=str(source),before=before,after=after,
                         byte_identical=before['fact_sha256']==after['fact_sha256']))
        save(output/'audit.json',dict(platform=platform.platform(),runs=rows,
            byte_identical=all(row['byte_identical'] for row in rows),
            cache_protocol='Fresh processes; OS caches not evicted; sequential references then candidate per source'))
    print(json.dumps(dict(artifact=str(output/'audit.json'),byte_identical=all(row['byte_identical'] for row in rows))))
    return 0 if all(row['byte_identical'] for row in rows) else 1


if __name__=='__main__':raise SystemExit(main())
