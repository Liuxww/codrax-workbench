"""Back up and restart the project-local Linux console after replacing source."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / 'deploy/workbench-linux'))
from console_runtime import main, active_jobs

if __name__ == '__main__':
    raise SystemExit(main('update', Path(__file__).resolve().parent))
