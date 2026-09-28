"""Independent PerfSage vNext entry; legacy commands are unchanged."""
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))

from perfsage.vnext.cli import main


if __name__=='__main__':
    raise SystemExit(main())
