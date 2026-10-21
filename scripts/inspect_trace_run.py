"""Account for a completed or active run without reading large analysis bodies."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from perfsage.workbench.run_storage import inspect_run


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run',help='data/e/<outer>/e/<inner> run directory')
    args=parser.parse_args()
    print(json.dumps(inspect_run(args.run),ensure_ascii=False,indent=2))


if __name__=='__main__':main()
