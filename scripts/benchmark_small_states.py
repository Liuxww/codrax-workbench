"""Compare tiny scheduler batches with identical parser/numeric facts."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
from time import perf_counter
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    parser.add_argument('--reference-library',type=Path)
    parser.add_argument('--native-library',type=Path)
    parser.add_argument('--child',action='store_true')
    args=parser.parse_args()
    if args.output.exists():parser.error('choose a fresh measurement')
    if args.child:
        from perfsage.interval_ops import StateDurationOperator
        states=('running','runnable','sleep','d','io')
        rows=[(i*100,i*100+70,states[i%5]) for i in range(10000)]
        operator=StateDurationOperator(rows,states)
        windows=[(i*100,i*100+170) for i in range(100)]
        expected=[operator.query([window],'python')[0] for window in windows]
        assert [operator.query([window],'numpy')[0].tolist() for window in windows]==expected
        def work():
            total=0
            for i in range(3000):total+=int(operator.query([windows[i%100]],'numpy')[0,0])
            return total
        measurements=[]
        for workers in (1,2):
            times=[]
            with ThreadPoolExecutor(max_workers=workers) as pool:
                for _ in range(3):
                    stamp=perf_counter();values=list(pool.map(lambda _:work(),range(workers)))
                    times.append(perf_counter()-stamp)
            measurements.append(dict(workers=workers,queries=3000*workers,seconds=median(times),totals=values))
        args.output.write_text(json.dumps(dict(equal=True,measurements=measurements),indent=2),encoding='utf8')
        return
    args.output.mkdir(parents=True)
    for name,library in (('reference',args.reference_library),('candidate',args.native_library)):
        environment=dict(os.environ,PERFSAGE_NATIVE_LIBRARY=str(library.resolve()),PERFSAGE_DISABLE_NATIVE='0')
        subprocess.run([sys.executable,__file__,str(args.output/(name+'.json')),'--child'],env=environment,check=True)
    print(json.dumps({name:json.loads((args.output/(name+'.json')).read_text(encoding='utf8'))
                      for name in ('reference','candidate')},indent=2))


if __name__=='__main__':main()
