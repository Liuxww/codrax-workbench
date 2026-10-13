"""Independent HEAD-vs-packed scheduler buffer/query measurement."""
import argparse
import ast
import gc
import json
from pathlib import Path
from statistics import median
import subprocess
import sys
from time import perf_counter
import tracemalloc
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from perfsage import interval_ops


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path);parser.add_argument('--rows',type=int,default=100000)
    args=parser.parse_args()
    if args.output.exists():parser.error('choose a new output')
    source=subprocess.check_output(['git','show','HEAD:src/perfsage/interval_ops.py']).decode('utf8')
    node=next(n for n in ast.parse(source).body if isinstance(n,ast.ClassDef) and n.name=='StateDurationOperator')
    namespace=dict(interval_ops.__dict__)
    exec(compile(ast.Module(body=[node],type_ignores=[]),'<HEAD-state-operator>','exec'),namespace)
    states=('running','runnable','sleep','d','io')
    rows=[(i*20,i*20+10,states[i%5]) for i in range(args.rows)]
    queries=[(i*100,i*100+10000) for i in range(1000)]
    measurements=[];values=[]
    for cls in (namespace['StateDurationOperator'],interval_ops.StateDurationOperator):
        samples=[];peaks=[]
        for _ in range(3):
            gc.collect();tracemalloc.start();started=perf_counter()
            operator=cls(rows,states)
            if cls is interval_ops.StateDurationOperator:value=operator.query_state(queries,'running','numpy')
            else:value=operator.query(queries,'numpy')[:,0]
            samples.append(perf_counter()-started);peaks.append(tracemalloc.get_traced_memory()[1]);tracemalloc.stop()
            del operator
        values.append(value.tolist());measurements.append(dict(packed=cls is interval_ops.StateDurationOperator,
            seconds=median(samples),peak_python_allocations_bytes=max(peaks)))
    assert values[0]==values[1]
    result=dict(rows=args.rows,queries=len(queries),equal=True,measurements=measurements,
        caveat='synthetic scheduler facts, input allocation excluded; tracemalloc enabled; not whole-task throughput')
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2),encoding='utf8');print(json.dumps(result,indent=2))


if __name__=='__main__':main()
