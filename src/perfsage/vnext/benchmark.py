"""Reproducible warm-cache benchmark for one imported vNext run."""
import platform
import statistics
import sys
import tracemalloc
from pathlib import Path
from time import perf_counter,process_time

from .engine import analyze_run,read_json


def _percentile(values,q):
    if not values:return 0.0
    ordered=sorted(values);position=(len(ordered)-1)*q
    low=int(position);high=min(len(ordered)-1,low+1);weight=position-low
    return ordered[low]*(1-weight)+ordered[high]*weight


def benchmark_run(run_dir,repeat=5):
    if repeat<1:raise ValueError('repeat must be positive')
    run=Path(run_dir).resolve();manifest=read_json(run/'import.json')
    input_bytes=sum(Path(source['path']).stat().st_size for source in manifest['sources']
                    if source.get('status')=='observed' and Path(source['path']).is_file())
    samples=[];native_mode=False
    for index in range(repeat):
        tracemalloc.start();wall=perf_counter();cpu=process_time()
        result=analyze_run(run)
        native_mode=result.get('analysis_execution_contract')=='native-complete-unit/1'
        current,peak=tracemalloc.get_traced_memory();tracemalloc.stop()
        metrics=result.get('stage_metrics',[])
        samples.append(dict(index=index+1,wall_ms=round((perf_counter()-wall)*1000,3),
            cpu_ms=round((process_time()-cpu)*1000,3),python_peak_bytes=peak,
            cache_hits=sum(bool(row.get('cache_hit')) for row in metrics),
            cache_misses=sum(not bool(row.get('cache_hit')) for row in metrics),status=result['status']))
    walls=[row['wall_ms'] for row in samples];cpus=[row['cpu_ms'] for row in samples]
    return dict(schema='perfsage-vnext-benchmark/1',mode='fresh_analysis_warm_filesystem' if native_mode else 'application_cache_warm',repeat=repeat,
        run_id=manifest['run_id'],input_sources=len(manifest['sources']),input_bytes=input_bytes,
        environment=dict(platform=platform.platform(),python=sys.version.split()[0],backend=manifest['config'].get('backend')),
        wall_ms=dict(median=round(statistics.median(walls),3),p95=round(_percentile(walls,.95),3),raw=walls),
        cpu_ms=dict(median=round(statistics.median(cpus),3),p95=round(_percentile(cpus,.95),3),raw=cpus),
        python_peak_bytes=max(row['python_peak_bytes'] for row in samples),samples=samples,
        caveats=[('fresh native analysis; completed working facts reclaimed; OS filesystem cache not cleared'
                  if native_mode else 'warm application cache; OS filesystem cache not cleared'),
                 'tracemalloc excludes native and child-process peak RSS'])
