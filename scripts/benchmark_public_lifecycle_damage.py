"""Compare actual native registration on intentionally incomplete Binder input."""
import argparse
import ctypes
import gc
import json
from pathlib import Path
import sys
import time
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference',type=Path,required=True);parser.add_argument('--candidate',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True);parser.add_argument('--events',type=int,default=30000)
    args=parser.parse_args()
    if not 1<=args.events<=100000 or args.output.exists():parser.error('invalid bounds or existing output')
    from perfsage.analysis.public_lifecycle import Source
    raw=dict(binder_events=[dict(timestamp_ns=i+1,event='binder_transaction',emitter_tid=10,transaction=i+1,
        reply=0,flags=0,dest_thread=20,dest_proc=20,source_line=i+1) for i in range(args.events)],
        states={},functions={},thread_process_ids={'10':10,'20':20},
        thread_lifecycles={str(t):[dict(start_ns=0,end_ns=None,incarnation=1)] for t in (10,20)})
    result=dict(schema='codrax-public-lifecycle-damage-benchmark/1',synthetic=True,events=args.events)
    for key,path in (('reference',args.reference),('candidate',args.candidate)):
        library=ctypes.CDLL(str(path.resolve()))
        with patch('perfsage.interval_ops.native_library',return_value=library):
            begin=time.perf_counter();source=Source(raw);elapsed=time.perf_counter()-begin
            facts=source.query(10,0,args.events+2)
            assert facts['records']==[],'Incomplete requests acquired a false wait owner'
            result[key]=dict(registration_seconds=elapsed,wait_records=0)
            del source;gc.collect()
    result['registration_speedup']=result['reference']['registration_seconds']/result['candidate']['registration_seconds']
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open('x',encoding='utf8') as stream:json.dump(result,stream,indent=2)
    print(json.dumps(result))


if __name__=='__main__':main()
