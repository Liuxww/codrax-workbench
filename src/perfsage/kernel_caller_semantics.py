from __future__ import annotations

import fnmatch
import json
from importlib import resources
from typing import Any, Dict


def resolve_kernel_caller(caller: str) -> Dict[str, Any]:
    normalized = str(caller or "").strip().lower()
    if not normalized:
        return {"resolution": "missing", "semantic_type": "unknown", "recommendation_tendency": []}
    with resources.open_text(
        "perfsage.knowledge", "kernel_caller_semantics.json", encoding="utf-8"
    ) as handle:
        patterns = json.load(handle).get("patterns", [])
    for pattern in patterns:
        if any(fnmatch.fnmatchcase(normalized, glob.lower()) for glob in pattern.get("globs", [])):
            return {
                "resolution": "knowledge_match",
                "pattern_id": pattern["id"],
                "semantic_type": pattern["semantic_type"],
                "recommendation_tendency": list(pattern.get("recommendation_tendency", [])),
            }
    return {"resolution": "source_lookup_required", "semantic_type": "unknown", "recommendation_tendency": []}
