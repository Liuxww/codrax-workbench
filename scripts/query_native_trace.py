"""Query a local text Trace without an internal extraction service."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))

from perfsage.native_trace import TextTraceSession


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('trace',type=Path)
    parser.add_argument('--thread-id',type=int,required=True)
    parser.add_argument('--start-us',type=int,required=True)
    parser.add_argument('--end-us',type=int,required=True)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--wakeup-chain',action='store_true')
    args=parser.parse_args()
    session=TextTraceSession(args.trace)
    result=session.query_thread(args.thread_id,args.start_us,args.end_us)
    if args.wakeup_chain:
        result['wakeup_source_graph']=session.query_wakeup_chain(args.thread_id,args.start_us,args.end_us)
    payload=json.dumps(result,ensure_ascii=False,indent=2)
    if args.output:
        args.output.write_text(payload,encoding='utf-8')
    else:
        print(payload)


if __name__=='__main__':
    main()
