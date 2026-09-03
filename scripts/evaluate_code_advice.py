from __future__ import annotations

import argparse
import json
from pathlib import Path


GENERIC_TEXT = {"优化代码", "增加缓存", "异步化", "提高优先级", "减少耗时"}


def evaluate(payload):
    failures = []
    solutions = payload.get("solutions") or []
    if payload.get("status") != "READY_FOR_REVIEW":
        failures.append("status不是READY_FOR_REVIEW")
    if not solutions:
        failures.append("没有优化建议")
    code_changes = [change for solution in solutions for change in solution.get("code_changes", [])]
    if not code_changes:
        failures.append("没有源码支撑的code_changes")
    for index, change in enumerate(code_changes, 1):
        location = change.get("location") or {}
        prefix = "code_changes[%d]" % index
        if change.get("location_basis") != "RETRIEVED_SOURCE":
            failures.append(prefix + "没有真实源码定位依据")
        if not location.get("relative_path") or not isinstance(location.get("line"), int):
            failures.append(prefix + "缺少文件或行号")
        if not change.get("target_symbol"):
            failures.append(prefix + "缺少目标符号")
        summary = str(change.get("change_summary") or "").strip()
        sketch = str(change.get("implementation_sketch") or "").strip()
        if len(summary) < 12 or summary in GENERIC_TEXT:
            failures.append(prefix + "修改说明过于笼统")
        if len(sketch) < 20:
            failures.append(prefix + "实现草图过于笼统")
        if not change.get("preconditions"):
            failures.append(prefix + "缺少改法成立条件")
        if change.get("confidence") not in {"high", "medium", "low"}:
            failures.append(prefix + "缺少合法置信度")
    metadata = payload.get("metadata") or {}
    if int(metadata.get("code_level_frame_count", 0) or 0) < 1:
        failures.append("没有帧达到代码级建议")
    return {
        "passed": not failures,
        "solution_count": len(solutions),
        "code_change_count": len(code_changes),
        "code_level_frame_count": metadata.get("code_level_frame_count", 0),
        "failures": failures,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("result", type=Path)
    args = parser.parse_args()
    payload = json.loads(args.result.read_text(encoding="utf-8"))
    result = evaluate(payload)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result["passed"] else 1)


if __name__ == "__main__":
    main()
