"""Start the project-local Linux console (also supports root)."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / 'deploy/workbench-linux'))
from console_runtime import main

if __name__ == '__main__':
    raise SystemExit(main('start', Path(__file__).resolve().parent))
