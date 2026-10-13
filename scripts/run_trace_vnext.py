"""Supported standalone entry for the shared vNext analysis engine."""
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))

if __name__=='__main__' and any(value in ('run','import','analyze','resume','run-windows') for value in sys.argv[1:]):
    print('stage=bootstrap status=running 正在加载分析引擎',file=sys.stderr,flush=True)

from perfsage.vnext.cli import main


if __name__=='__main__':
    raise SystemExit(main())
