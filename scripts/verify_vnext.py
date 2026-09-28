"""Generate a deterministic sample and verify the complete vNext entry."""
import argparse
import json
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))

from perfsage.vnext.verification import verify


def main(argv=None):
    parser=argparse.ArgumentParser()
    parser.add_argument('--workspace',default='outputs/vnext-verification')
    parser.add_argument('--workers',type=int,default=2)
    args=parser.parse_args(argv)
    output=verify(args.workspace,args.workers)
    print(json.dumps(output,ensure_ascii=False,indent=2))
    return 0 if output['ok'] else 1


if __name__=='__main__':raise SystemExit(main())
