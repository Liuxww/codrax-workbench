from __future__ import annotations

from abc import ABC
from typing import Any, Dict, List, Optional


class ToolProvider(ABC):
    """Boundary to internal code search, call graph, config and case services."""

    def get_source(self, symbol: str, max_lines: int) -> Optional[Dict[str, Any]]:
        return None

    def find_callers(self, symbol: str, depth: int = 1) -> List[Dict[str, Any]]:
        return []

    def find_callees(self, symbol: str, depth: int = 1) -> List[Dict[str, Any]]:
        return []

    def get_related_config(self, symbol: str) -> List[Dict[str, Any]]:
        return []

    def search_similar_cases(self, features: Dict[str, Any], top_k: int = 3) -> List[Dict[str, Any]]:
        return []


class EmbeddedToolProvider(ToolProvider):
    """Reads non-production fixture context embedded in IssueCard metadata."""

    def __init__(self, metadata: Dict[str, Any]):
        self.context = dict(metadata.get("tool_context", {}))

    def get_source(self, symbol: str, max_lines: int) -> Optional[Dict[str, Any]]:
        item = self.context.get("sources", {}).get(symbol)
        if not item:
            return None
        result = dict(item)
        lines = str(result.get("content", "")).splitlines()
        result["content"] = "\n".join(lines[:max_lines])
        result.setdefault("source_id", "source:%s" % symbol)
        return result

    def find_callers(self, symbol: str, depth: int = 1) -> List[Dict[str, Any]]:
        return list(self.context.get("callers", {}).get(symbol, []))

    def find_callees(self, symbol: str, depth: int = 1) -> List[Dict[str, Any]]:
        return list(self.context.get("callees", {}).get(symbol, []))

    def get_related_config(self, symbol: str) -> List[Dict[str, Any]]:
        return list(self.context.get("configs", {}).get(symbol, []))

    def search_similar_cases(self, features: Dict[str, Any], top_k: int = 3) -> List[Dict[str, Any]]:
        return list(self.context.get("similar_cases", []))[:top_k]

