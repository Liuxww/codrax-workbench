"""Run immutable operation-mining unit tests and one real-context smoke check."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--real-context", type=Path, required=True, help="internal JSON export; never commit it")
    parser.add_argument("--result", type=Path, required=True, help="operation mining result JSON written for existing report integration")
    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parents[1]
    test = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", "test_operation_pattern_mining.py", "-q"], cwd=str(root))
    if test.returncode:
        return test.returncode
    sys.path.insert(0, str(root / "src"))
    from perfsage.operation_pattern_mining import OperationPatternMiner
    context = json.loads(args.real_context.read_text(encoding="utf-8"))
    result = OperationPatternMiner().analyze(context)
    args.result.parent.mkdir(parents=True, exist_ok=True)
    args.result.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    formal_target = sum(item["target"]["jank_count"] for item in result["operation_pair_summaries"])
    formal_base = sum(item["baseline"]["jank_count"] for item in result["operation_pair_summaries"])
    print(json.dumps({
        "status": "PASS", "target_formal_jank_count": formal_target,
        "baseline_formal_jank_count": formal_base,
        "insight_count": len(result["canonical_insights"]),
        "solution_count": len(result["canonical_solutions"]),
        "operation_result": str(args.result),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
