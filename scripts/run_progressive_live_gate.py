"""Run the progressive sidecar against real provider factories."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]
for path in (PROJECT_ROOT, PROJECT_ROOT / "src"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from perfsage.diagnostics import configure_debug_logging  # noqa: E402
from perfsage.progressive_acceptance import run_progressive_live_acceptance  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--module", required=True)
    parser.add_argument("--engineering-root", required=True)
    args = parser.parse_args()
    configure_debug_logging()
    result = run_progressive_live_acceptance(
        module_name=args.module, engineering_root=Path(args.engineering_root)
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
