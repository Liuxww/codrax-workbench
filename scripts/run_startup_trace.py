"""Analyze Android text Trace or Harmony .sys startup, without a provider."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from perfsage.startup_auto import run_startup_traces
from perfsage.startup_association import load_association_config


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('traces',nargs='+',help='text ftrace or Harmony .sys paths')
    parser.add_argument('--baseline',action='append',default=[],help='baseline Trace; repeatable')
    parser.add_argument('--app',help='optional application package/thread-name filter')
    parser.add_argument('--output',default='outputs/startup-trace')
    parser.add_argument('--workers',type=int,default=4)
    parser.add_argument('--trace-cache',help='reuse parsed facts; analysis always runs again')
    parser.add_argument('--config',help='optional startup association JSON; defaults to config/startup-association.json')
    args=parser.parse_args()
    print(json.dumps(run_startup_traces(args.traces,args.output,baselines=args.baseline,
        application=args.app,workers=args.workers,trace_cache=args.trace_cache,
        association_config=load_association_config(args.config)),ensure_ascii=False,indent=2))


if __name__=='__main__':main()
