"""Isolate cache serialization memory; not an end-to-end Trace benchmark."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
import tracemalloc


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--case',choices=('legacy','stream'))
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    if args.case:
        # Intentional shared strings isolate serialization from input allocation.
        value=['x'*2048]*21000
        from perfsage.stage_cache_vnext import StageCache
        cache=StageCache(args.output/'cache.sqlite')
        started=time.perf_counter();tracemalloc.start()
        if args.case=='legacy':
            payload=json.dumps(value,ensure_ascii=False,sort_keys=True,allow_nan=False).encode('utf-8')
            checksum=hashlib.sha256(payload).hexdigest()
            with gzip.open(str(args.output/'legacy.json.gz'),'wb',compresslevel=1) as stream:stream.write(payload)
            size=len(payload)
        else:
            metadata=cache._prepare_store('synthetic-serialization',value)
            size=metadata['uncompressed_bytes'];checksum=metadata['checksum']
        _,peak=tracemalloc.get_traced_memory();tracemalloc.stop()
        print(json.dumps(dict(case=args.case,bytes=size,checksum=checksum,
                             serialization_peak_bytes=peak,elapsed_seconds=time.perf_counter()-started)))
        return
    import psutil
    rows=[]
    for case in ('legacy','stream'):
        process=subprocess.Popen([sys.executable,str(Path(__file__).resolve()),'--case',case,
                                  '--output',str(args.output/case)],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        peak=0;sampled=psutil.Process(process.pid)
        while process.poll() is None:
            try:
                rss=0
                for member in [sampled]+sampled.children(recursive=True):
                    try:rss+=member.memory_info().rss
                    except psutil.NoSuchProcess:pass
                peak=max(peak,rss)
            except psutil.NoSuchProcess:pass
            time.sleep(.01)
        out,error=process.communicate()
        if process.returncode:raise RuntimeError(error.decode('utf-8',errors='replace'))
        result=json.loads(out);result['sampled_tree_peak_rss_bytes']=peak;rows.append(result)
    assert rows[0]['checksum']==rows[1]['checksum'] and rows[0]['bytes']==rows[1]['bytes']
    report=dict(scope='synthetic cache serialization only; repeated string references',
                python=sys.version,implementation='installed package',results=rows)
    (args.output/'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,indent=2))


if __name__=='__main__':main()
