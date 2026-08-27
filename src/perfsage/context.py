from __future__ import annotations

import json
from typing import Any, Dict, List

from .config import Settings
from .schemas import IssueCard
from .tools import ToolProvider


class ContextBuilder:
    def __init__(self, settings: Settings, tools: ToolProvider):
        self.settings = settings
        self.tools = tools

    def build(self, issue: IssueCard) -> Dict[str, Any]:
        anchors = issue.code_anchors[: self.settings.max_code_anchors]
        sources: List[Dict[str, Any]] = []
        relationships: List[Dict[str, Any]] = []
        configs: List[Dict[str, Any]] = []

        for anchor in anchors[: self.settings.max_source_queries]:
            symbol = str(anchor.get("symbol", ""))
            if not symbol:
                continue
            source = self.tools.get_source(symbol, self.settings.max_source_lines)
            if source:
                sources.append(source)

        for anchor in anchors[: self.settings.max_call_graph_queries]:
            symbol = str(anchor.get("symbol", ""))
            if not symbol:
                continue
            relationships.append(
                {
                    "symbol": symbol,
                    "callers": self.tools.find_callers(symbol, depth=1),
                    "callees": self.tools.find_callees(symbol, depth=1),
                }
            )

        for anchor in anchors[: self.settings.max_config_queries]:
            symbol = str(anchor.get("symbol", ""))
            if symbol:
                configs.extend(self.tools.get_related_config(symbol))

        result = {
            "sources": sources,
            "call_relationships": relationships,
            "configs": configs,
            "similar_cases": self.tools.search_similar_cases(
                {"scenario": issue.scenario, "findings": issue.codrax_findings}, top_k=3
            ),
            "limits": {
                "anchors_used": len(anchors),
                "source_queries": len(sources),
                "call_graph_queries": len(relationships),
                "config_items": len(configs),
            },
        }
        return self._fit_budget(result)

    def _fit_budget(self, context: Dict[str, Any]) -> Dict[str, Any]:
        while len(json.dumps(context, ensure_ascii=False)) > self.settings.context_char_budget:
            if context["similar_cases"]:
                context["similar_cases"].pop()
            elif context["sources"]:
                context["sources"].pop()
            elif context["call_relationships"]:
                context["call_relationships"].pop()
            elif context["configs"]:
                context["configs"].pop()
            else:
                break
        return context

