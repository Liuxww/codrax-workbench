"""Canonical entry for building the workbench vNext native acceleration library."""
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT/'src') not in sys.path:sys.path.insert(0,str(ROOT/'src'))
from perfsage.vnext.build_native import main


if __name__=='__main__':main()
