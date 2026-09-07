"""Run inside the intranet only. Does not contact any model."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from perfsage.live_contract_acceptance import run_live_acceptance


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--module", required=True)
    parser.add_argument("--engineering-root", type=Path, required=True)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--approved-sha256", required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(args.engineering_root.resolve()))
    print(json.dumps({"stage": "live_frame_contract", "status": "START"}), flush=True)
    try:
        result = run_live_acceptance(module_name=args.module,
            engineering_root=args.engineering_root, snapshot_path=args.snapshot,
            approved_sha256=args.approved_sha256)
    except Exception as exc:
        from perfsage.live_contract_acceptance import LiveAcceptanceError
        code = str(exc) if isinstance(exc, LiveAcceptanceError) else "GATE_FAILED"
        print(json.dumps({"status": "FAIL", "code": code}), flush=True)
        return 1
    print(json.dumps(result), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
