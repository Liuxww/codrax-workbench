"""Inspect field sizes without loading a whole checkpoint into a Python tree."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from perfsage.vnext.checkpoint_profile import profile_checkpoint


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('checkpoints',type=Path,nargs='+')
    parser.add_argument('--depth',type=int,default=4)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.output.resolve() in {path.resolve() for path in args.checkpoints}:
        parser.error('profile output must not replace an input checkpoint')
    result=dict(schema='native-checkpoint-profiles/1',profiles=[
        profile_checkpoint(path,depth=args.depth) for path in args.checkpoints])
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')


if __name__=='__main__':main()
