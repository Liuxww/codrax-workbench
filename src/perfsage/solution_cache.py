from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Mapping, Optional


class SolutionCache:
    """Small local JSON cache for validated portfolios; no sensitive logging."""

    def __init__(self, path: Path):
        self.path = Path(path)

    @staticmethod
    def fingerprint(payload: Mapping[str, Any]) -> str:
        canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def get(self, key: str) -> Optional[Dict[str, Any]]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            value = raw.get(key)
            return dict(value) if isinstance(value, Mapping) else None
        except (OSError, json.JSONDecodeError):
            return None

    def put(self, key: str, portfolio: Mapping[str, Any]) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raw = {}
        except (OSError, json.JSONDecodeError):
            raw = {}
        raw[key] = dict(portfolio)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(raw, ensure_ascii=False, sort_keys=True), encoding="utf-8")
