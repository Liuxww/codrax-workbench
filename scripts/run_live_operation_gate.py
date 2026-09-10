"""Run the in-memory operation adapter gate inside the deployment environment."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from perfsage.live_operation_acceptance import (
    LiveOperationAcceptanceError,
    run_live_operation_acceptance,
)
from perfsage.diagnostics import configure_debug_logging


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--module", required=True)
    parser.add_argument("--engineering-root", type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(args.engineering_root.resolve()))
    configure_debug_logging(debug=True)
    print(json.dumps({"stage": "live_operation_contract", "status": "START"}), flush=True)
    try:
        result = run_live_operation_acceptance(
            module_name=args.module, engineering_root=args.engineering_root
        )
    except LiveOperationAcceptanceError as exc:
        print(json.dumps({"stage": "live_operation_contract", "status": "FAIL", "code": str(exc)}), flush=True)
        return 1
    print(json.dumps(result, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
