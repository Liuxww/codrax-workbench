from __future__ import annotations

import fnmatch
import json
from copy import deepcopy
from importlib import resources
from typing import Any, Dict, Mapping, Sequence


class FileSemanticCatalog:
    def __init__(self, patterns: Sequence[Mapping[str, Any]]):
        self.patterns = [deepcopy(dict(item)) for item in patterns]

    @classmethod
    def bundled(cls) -> "FileSemanticCatalog":
        with resources.open_text(
            "perfsage.knowledge", "file_semantics.json", encoding="utf-8"
        ) as handle:
            raw = json.load(handle)
        return cls(raw.get("patterns", []))

    def resolve(self, path: str) -> Dict[str, Any]:
        normalized = str(path or "").strip().replace("\\", "/").lower()
        basename = normalized.rsplit("/", 1)[-1]
        for pattern in self.patterns:
            for glob in pattern.get("globs", []):
                target = normalized if "/" in str(glob) else basename
                if fnmatch.fnmatchcase(target, str(glob).lower()):
                    return {
                        "resolution": "knowledge_match",
                        "pattern_id": pattern.get("id"),
                        "semantic_type": pattern.get("semantic_type"),
                        "confidence": pattern.get("confidence"),
                        "recommendation_tendency": deepcopy(
                            pattern.get("recommendation_tendency", [])
                        ),
                        "source_refs": deepcopy(pattern.get("source_refs", [])),
                    }
        return {
            "resolution": "llm_required",
            "semantic_type": "unknown",
            "confidence": 0.0,
            "recommendation_tendency": [],
            "source_refs": [],
        }
