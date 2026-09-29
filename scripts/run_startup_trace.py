"""Analyze Android startup directly from text Trace, without a provider."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from perfsage.startup_auto import run_startup_traces


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('traces',nargs='+',help='target text ftrace paths')
    parser.add_argument('--baseline',action='append',default=[],help='baseline text ftrace; repeatable')
    parser.add_argument('--app',help='optional application package token observed in QueuedBuffer')
    parser.add_argument('--output',default='outputs/startup-trace')
    parser.add_argument('--workers',type=int,default=4)
    args=parser.parse_args()
    print(json.dumps(run_startup_traces(args.traces,args.output,baselines=args.baseline,
        application=args.app,workers=args.workers),ensure_ascii=False,indent=2))


if __name__=='__main__':main()
