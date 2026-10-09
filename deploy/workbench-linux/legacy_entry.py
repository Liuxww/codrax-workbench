"""Retired deployment entrypoints delegate to the single console lifecycle."""
from pathlib import Path
import sys
from source_runtime import source_root
from console_runtime import unified_main


def redirect(action):
    print('旧部署入口已停用；统一使用 python3 console.py '+action+'。',file=sys.stderr,flush=True)
    return unified_main(source_root(Path(__file__).resolve().parent),[action,*sys.argv[1:]])
