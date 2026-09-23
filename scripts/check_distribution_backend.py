"""Small, real-library acceptance/benchmark. Never queries a provider or Trace."""
import argparse
import json
from pathlib import Path
import sys
from time import perf_counter
import tracemalloc

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from perfsage.distribution_analysis import backend_identity, compare_distributions


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--frames',type=int,default=100000)
    args=parser.parse_args()
    if not 1000<=args.frames<=2000000:
        parser.error('--frames must be between 1000 and 2000000')
    identity=backend_identity()
    if identity['status']!='available':
        print(json.dumps(identity)); return 1
    n=args.frames; tail=max(2,n//500)
    cases=[('unchanged',[8.]*n,[8.]*(n//2)),('shift',[12.]*n,[8.]*n),
           ('rare_tail',[8.]*(n-tail)+[208.]*tail,[8.]*n)]
    output=[]
    for name,t,b in cases:
        tracemalloc.start(); started=perf_counter()
        result=compare_distributions(t,b)
        elapsed=perf_counter()-started; _,peak=tracemalloc.get_traced_memory(); tracemalloc.stop()
        assert result['status']=='available',result
        expected={'unchanged':0,'shift':4,'rare_tail':200*tail/n}[name]
        assert abs(result['wasserstein_distance']-expected)<1e-8
        output.append(dict(case=name,target_frames=len(t),baseline_frames=len(b),elapsed_seconds=elapsed,
            peak_traced_bytes=peak,distance=result['wasserstein_distance'],p99_9_delta=result['quantile_deltas']['p99_9']))
    print(json.dumps(dict(backend=identity,results=output,extra_trace_queries=0),indent=2))
    return 0


if __name__=='__main__': raise SystemExit(main())
