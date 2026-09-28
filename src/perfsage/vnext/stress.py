"""Separate synthetic batch-pressure runner; never part of the fast smoke path."""
from pathlib import Path
from time import perf_counter,process_time
import json
import platform
import sys
import tracemalloc
import uuid

from perfsage.synthetic_trace import SCENARIOS,write_trace
from .engine import create_run,analyze_run,write_json


def run_stress(workspace,trace_count=100,cycles=20,workers=8,backend='numpy',warm_repeats=0):
    if isinstance(trace_count,bool) or trace_count<1:raise ValueError('trace_count must be positive')
    if isinstance(cycles,bool) or cycles<1:raise ValueError('cycles must be positive')
    if isinstance(workers,bool) or workers<1 or workers>64:raise ValueError('workers must be between 1 and 64')
    if isinstance(warm_repeats,bool) or warm_repeats<0:raise ValueError('warm_repeats must be nonnegative')
    if backend not in ('python','numpy','cpp'):raise ValueError('unsupported backend')
    root=Path(workspace).resolve();root.mkdir(parents=True,exist_ok=True)
    corpus=root/'stress-inputs'/uuid.uuid4().hex[:12];corpus.mkdir(parents=True)
    paths=[];generation_started=perf_counter()
    usable=[name for name in SCENARIOS if name not in ('malformed','no_drawing')]
    for index in range(trace_count):
        path=corpus/('trace-%06d.trace' % index)
        write_trace(path,cycles,usable[index%len(usable)],'target')
        # Make every source a distinct content identity; pressure tests must not
        # obtain artificial throughput by deduplicating one repeated hash.
        with path.open('a',encoding='utf-8',newline='\n') as stream:
            stream.write('# perfsage-stress-source=%d\n' % index)
        paths.append(path)
    generation_ms=round((perf_counter()-generation_started)*1000,3)
    tracemalloc.start();wall=perf_counter();cpu=process_time()
    run=create_run(paths,root,workers=workers,backend=backend)
    analysis=analyze_run(run,workers=workers,backend=backend)
    cold=dict(wall_ms=round((perf_counter()-wall)*1000,3),cpu_ms=round((process_time()-cpu)*1000,3))
    samples=[]
    for index in range(warm_repeats):
        wall=perf_counter();cpu=process_time();warm=analyze_run(run,workers=workers,backend=backend)
        samples.append(dict(index=index+1,wall_ms=round((perf_counter()-wall)*1000,3),
                            cpu_ms=round((process_time()-cpu)*1000,3),status=warm['status']))
    current,peak=tracemalloc.get_traced_memory();tracemalloc.stop()
    manifest=json.loads((run/'import.json').read_text(encoding='utf-8'))
    hashes=[row.get('sha256') for row in manifest['sources'] if row.get('status')=='observed']
    payload=dict(schema='perfsage-vnext-stress/1',mode='synthetic_distinct_trace_batch',
        environment=dict(platform=platform.platform(),python=sys.version.split()[0],backend=backend,workers=workers),
        input=dict(trace_count=trace_count,unique_content_hashes=len(set(hashes)),cycles_per_trace=cycles,
                   bytes=sum(path.stat().st_size for path in paths),generation_ms=generation_ms),
        run_id=analysis['run_id'],run_dir=str(run),status=analysis['status'],cold=cold,
        warm_samples=samples,python_peak_bytes=peak,coverage=analysis.get('coverage'),
        caveats=['synthetic workload; real-format and business-accuracy acceptance remains separate',
                 'input generation excluded from cold wall/cpu time',
                 'tracemalloc excludes native and child-process peak RSS'])
    write_json(run/'stress.json',payload)
    return payload
