"""Render application/case/operation previews from a completed demo scenario."""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from perfsage.scoped_preview import generate_scope_previews

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scenario_dir',type=Path)
    args=parser.parse_args()
    print(json.dumps(generate_scope_previews(args.scenario_dir),ensure_ascii=False,indent=2))
