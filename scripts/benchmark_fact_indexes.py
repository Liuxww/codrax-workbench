"""Measure native fact indexes and ancestry on parsed real Trace records."""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import median
import sys
from time import perf_counter
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from perfsage.trace_pipeline_vnext import snapshot,file_digest
from perfsage.fact_query_index import FactQueryIndex
from perfsage import fact_span_kernel,fact_point_kernel
from perfsage.analysis import function_tree_kernel


def timed(function):
    times=[]
    for _ in range(3):
        started=perf_counter();value=function();times.append(perf_counter()-started)
    return median(times),value


def paths_reference(rows):
    by_id={r.get('id'):r for r in rows};digest=hashlib.sha256()
    for row in rows:
        current=row;seen=set();names=[]
        while current is not None and current.get('id') not in seen:
            seen.add(current.get('id'));names.append(str(current.get('name') or ''))
            current=by_id.get(current.get('parent_id'))
        digest.update(json.dumps(list(reversed(names)),ensure_ascii=False).encode('utf8'))
    return digest.hexdigest()


def paths_native(rows):
    paths=function_tree_kernel.build(rows)
    if paths is None:return paths_reference(rows)
    digest=hashlib.sha256()
    for i in range(len(rows)):digest.update(json.dumps(paths.names(i,rows),ensure_ascii=False).encode('utf8'))
    return digest.hexdigest()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('trace',type=Path);parser.add_argument('output',type=Path)
    parser.add_argument('--profile',action='store_true')
    args=parser.parse_args()
    if args.output.exists():parser.error('choose a fresh measurement')
    print('stage=parse',flush=True)
    raw=snapshot(args.trace,file_digest(args.trace),dict(max_bytes=1024**3,max_events=20000000))
    tid,rows=max(raw['functions'].items(),key=lambda item:len(item[1]))
    spans=sorted((r['start_ns'],r['end_ns']) for r in rows if r['end_ns']>r['start_ns'])
    windows=spans[::max(1,len(spans)//100)][:100]
    measurements=[];saved=fact_span_kernel.build
    def queries():
        index=FactQueryIndex()
        return [index.span_rows('functions',rows,tid,a,b,threads=lambda r:(tid,),
            bounds=lambda r:(r['start_ns'],r['end_ns']),return_positions=True) for a,b in windows]
    try:
        values=[]
        for native in (False,True):
            fact_span_kernel.build=saved if native else lambda rows:None
            elapsed,value=timed(queries);values.append(value)
            measurements.append(dict(kernel='span_index',native=native,seconds=elapsed,rows=len(rows),queries=len(windows)))
            if args.profile:
                import cProfile,pstats
                profile=cProfile.Profile();profile.runcall(queries)
                pstats.Stats(profile).sort_stats('tottime').print_stats(15)
        assert values[0]==values[1]
    finally:fact_span_kernel.build=saved
    values=[]
    for native,function in ((False,paths_reference),(True,paths_native)):
        elapsed,value=timed(lambda:function(rows));values.append(value)
        measurements.append(dict(kernel='function_ancestry',native=native,seconds=elapsed,rows=len(rows),digest=value))
    assert values[0]==values[1]
    point_rows=max(raw.get('priorities',{}).values(),key=len)
    boundaries=[point_rows[i][0] for i in range(0,len(point_rows),max(1,len(point_rows)//100))]
    saved=fact_point_kernel.build
    def points():
        index=FactQueryIndex()
        return [index.last_point('priority',point_rows,bound,timestamp=lambda row:row[0]) for bound in boundaries]
    try:
        values=[]
        for native in (False,True):
            fact_point_kernel.build=saved if native else lambda *args:None
            elapsed,value=timed(points);values.append(value)
            measurements.append(dict(kernel='last_input_point',native=native,seconds=elapsed,rows=len(point_rows),queries=len(boundaries)))
        assert values[0]==values[1]
    finally:fact_point_kernel.build=saved
    result=dict(trace=str(args.trace),equal=True,measurements=measurements,
        caveat='cold numeric index and 100 local queries on real facts; excludes parsing; not whole-task throughput')
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2),encoding='utf8');print(json.dumps(result,indent=2))


if __name__=='__main__':main()
