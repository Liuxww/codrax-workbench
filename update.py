"""Update the sole systemd deployment, with optional workspace backup."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / 'deploy/workbench-linux'))
import runpy

if __name__ == '__main__':
    runpy.run_path(str(Path(__file__).resolve().parent/'deploy/workbench-linux/update.py'),run_name='__main__')
