"""Build and inspect PerfSage's compact text-Trace semantic index."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))

from perfsage.native_trace import build_compact_trace_index


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('trace',type=Path)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--max-line-bytes',type=int,default=65536)
    args=parser.parse_args(argv)
    with build_compact_trace_index(args.trace,args.output,args.max_line_bytes) as index:
        print(json.dumps(dict(index_path=str(index.path),**index.metadata),ensure_ascii=False,indent=2))
    return 0


if __name__=='__main__':raise SystemExit(main())
