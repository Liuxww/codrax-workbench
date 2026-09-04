from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping


VALID_FEEDBACK = {"accepted", "rejected", "needs_detail", "implemented_effective", "implemented_ineffective"}


class FeedbackStore:
    """Append-only local feedback ledger keyed by solution_fingerprint."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def record(self, feedback: Mapping[str, Any]) -> None:
        item = dict(feedback)
        if not str(item.get("solution_fingerprint") or ""):
            raise ValueError("feedback requires solution_fingerprint")
        if item.get("status") not in VALID_FEEDBACK:
            raise ValueError("unsupported feedback status")
        item.pop("trace", None)
        item.pop("source_code", None)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n")

    def read(self) -> List[Dict[str, Any]]:
        try:
            with self.path.open(encoding="utf-8") as handle:
                return [json.loads(line) for line in handle if line.strip()]
        except OSError:
            return []

    def summary(self) -> Dict[str, int]:
        result = {status: 0 for status in sorted(VALID_FEEDBACK)}
        for item in self.read():
            if item.get("status") in result:
                result[item["status"]] += 1
        return result


def knowledge_patch_candidates(records: Iterable[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Create non-production review candidates only; never auto-promote knowledge."""
    result = []
    for record in records:
        if record.get("status") not in {"rejected", "implemented_ineffective", "needs_detail"}:
            continue
        result.append({
            "review_status": "pending",
            "solution_fingerprint": record.get("solution_fingerprint"),
            "reason": record.get("reason", ""),
            "proposed_action": "人工审核后修订或新增知识卡",
        })
    return result
