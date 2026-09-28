"""Cold PerfSage parser benchmark without application parse-cache reuse."""
import platform
import statistics
import sys
from pathlib import Path
from time import perf_counter,process_time

from perfsage.trace_pipeline_vnext import snapshot
from .importer import scan


def benchmark_traces(inputs,repeat=1,backend='numpy',max_trace_bytes=1024*1024*1024,
                     max_events=20_000_000):
    if repeat<1:raise ValueError('repeat must be positive')
    if backend not in ('python','numpy','cpp'):raise ValueError('backend must be python, numpy or cpp')
    sources=scan(inputs,max_bytes=max_trace_bytes)
    unsupported=[row.to_dict() for row in sources if row.status!='observed']
    observed=[row for row in sources if row.status=='observed']
    if not observed:raise ValueError('no directly readable text Trace input found')
    samples=[]
    lexer_backend='cpp' if backend=='cpp' else 'python'
    limits=dict(max_bytes=int(max_trace_bytes),max_events=int(max_events),lexer_backend=lexer_backend)
    for iteration in range(1,repeat+1):
        wall=perf_counter();cpu=process_time();events=0;size=0;rows=[]
        for source in observed:
            started=perf_counter()
            facts=snapshot(source.path,source.sha256,limits)
            elapsed=perf_counter()-started
            events+=int(facts.get('event_count',0));size+=int(source.size_bytes)
            rows.append(dict(source_id=source.source_id,name=Path(source.path).name,
                size_bytes=source.size_bytes,event_count=facts.get('event_count',0),
                elapsed_ms=round(elapsed*1000,3),extractor_backend=facts.get('extractor_backend'),
                scheduler_backend=facts.get('scheduler_backend'),marker_backend=facts.get('marker_backend')))
        elapsed=perf_counter()-wall
        samples.append(dict(iteration=iteration,elapsed_ms=round(elapsed*1000,3),
            cpu_ms=round((process_time()-cpu)*1000,3),input_bytes=size,event_count=events,
            throughput_mib_s=round(size/1048576/elapsed,3) if elapsed else None,
            events_per_second=round(events/elapsed,3) if elapsed else None,sources=rows))
    speeds=[row['throughput_mib_s'] for row in samples]
    event_speeds=[row['events_per_second'] for row in samples]
    return dict(schema='perfsage-trace-cold-benchmark/1',mode='no_perfsage_parse_cache',
        backend=backend,parser_backend=lexer_backend,repeat=repeat,source_count=len(observed),unsupported=unsupported,
        input_bytes=sum(row.size_bytes for row in observed),
        throughput_mib_s=dict(median=round(statistics.median(speeds),3),raw=speeds),
        events_per_second=dict(median=round(statistics.median(event_speeds),3),raw=event_speeds),
        environment=dict(platform=platform.platform(),python=sys.version.split()[0]),samples=samples,
        caveats=['PerfSage parse/result caches are not read or written',
                 'NumPy accelerates later interval operators; text ingestion uses Python unless backend is cpp',
                 'operating-system filesystem cache is not cleared between repeats'])
