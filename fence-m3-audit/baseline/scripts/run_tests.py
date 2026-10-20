"""Run the supported console, native and architecture regression suite."""
from pathlib import Path
import subprocess
import sys

def main():
    root = Path(__file__).resolve().parents[1]
    return subprocess.call([sys.executable, '-m', 'pytest', *sys.argv[1:]], cwd=str(root))

if __name__ == '__main__':
    raise SystemExit(main())
