"""Gracefully stop only this project's console."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / 'deploy/workbench-linux'))
from console_runtime import main

if __name__ == '__main__':
    raise SystemExit(main('stop', Path(__file__).resolve().parent))
