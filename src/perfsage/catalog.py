from __future__ import annotations

import json
from importlib import resources
from typing import Any, Dict, List

from .schemas import IssueCard


class PatternCatalog:
    def __init__(self, patterns: List[Dict[str, Any]]):
        self.patterns = patterns

    @classmethod
    def bundled(cls) -> "PatternCatalog":
        with resources.open_text("perfsage.knowledge", "patterns.json", encoding="utf-8") as handle:
            return cls(json.load(handle))

    def match(self, issue: IssueCard, top_k: int = 5) -> List[Dict[str, Any]]:
        haystack = json.dumps(
            {
                "scenario": issue.scenario,
                "findings": issue.codrax_findings,
                "facts": issue.performance_facts,
                "critical_path": issue.critical_path,
            },
            ensure_ascii=False,
        ).lower()
        scored = []
        for pattern in self.patterns:
            score = sum(1 for term in pattern.get("keywords", []) if str(term).lower() in haystack)
            if score:
                scored.append((score, pattern))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [pattern for _, pattern in scored[:top_k]]

