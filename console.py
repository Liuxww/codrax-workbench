"""Single project-local console entry: setup/start/stop/status/update/doctor."""
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent/'deploy/workbench-linux'))
from console_runtime import unified_main

if __name__=='__main__':
    raise SystemExit(unified_main(Path(__file__).resolve().parent))
