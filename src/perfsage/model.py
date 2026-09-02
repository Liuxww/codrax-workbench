from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from typing import Any, Dict, List

from .config import Settings


class ModelError(RuntimeError):
    pass


class ModelClient(ABC):
    @abstractmethod
    def generate_json(self, messages: List[Dict[str, str]]) -> Dict[str, Any]:
        raise NotImplementedError


class OpenAICompatibleClient(ModelClient):
    def __init__(self, settings: Settings):
        if not settings.model_endpoint:
            raise ValueError("PERFSAGE_MODEL_ENDPOINT is required")
        self.settings = settings
        self.last_response_metadata: Dict[str, Any] = {}

    def generate_json(self, messages: List[Dict[str, str]]) -> Dict[str, Any]:
        started = time.perf_counter()
        payload = {
            "model": self.settings.model_name,
            "messages": messages,
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
            "max_tokens": self.settings.model_max_tokens,
        }
        headers = {"Content-Type": "application/json"}
        if self.settings.model_api_key:
            headers["Authorization"] = "Bearer " + self.settings.model_api_key
        request = urllib.request.Request(
            self.settings.model_endpoint,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.settings.model_timeout_seconds) as response:
                result = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            self.last_response_metadata = {
                "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
                "error_type": type(exc).__name__,
            }
            raise ModelError("Model request failed: %s" % exc) from exc

        try:
            content = result["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            self.last_response_metadata = {
                "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
                "error_type": "unexpected_response_shape",
            }
            raise ModelError("Unexpected model response shape") from exc
        choice = result["choices"][0]
        self.last_response_metadata = {
            "model": result.get("model", self.settings.model_name),
            "finish_reason": choice.get("finish_reason"),
            "usage": result.get("usage", {}),
            "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
        }
        if isinstance(content, dict):
            return content
        if not str(content).strip():
            raise ModelError("Model returned empty content")
        return _parse_json_content(str(content))


class MockModelClient(ModelClient):
    """Offline smoke-test client; it verifies orchestration, not model quality."""

    def generate_json(self, messages: List[Dict[str, str]]) -> Dict[str, Any]:
        user_payload = json.loads(messages[-1]["content"])
        if "candidate_causes" in user_payload:
            return self._generate_solution_portfolio(user_payload)
        issue = user_payload["issue_card"]
        metric = issue["metrics"][0] if issue.get("metrics") else {"name": "unknown"}
        anchor = (issue.get("code_anchors") or [{"symbol": "unknown"}])[0].get("symbol", "unknown")
        evidence = issue.get("evidence_refs", [])[:2]
        return {
            "status": "READY_FOR_REVIEW",
            "issue_id": issue.get("issue_id", ""),
            "problem": {
                "symptom": metric.get("name", "unknown"),
                "root_cause": "关键路径上的重复同步工作需要进一步通过局部代码确认",
                "evidence": evidence,
                "confidence": 0.72,
            },
            "causal_chain": [
                {"stage": "symptom", "statement": metric.get("name", "unknown"), "evidence": evidence},
                {"stage": "direct_source", "statement": "关键路径等待或重复工作", "evidence": evidence},
                {"stage": "system_mechanism", "statement": "同步调用将等待计入关键路径", "evidence": evidence},
                {"stage": "code_behavior", "statement": anchor, "evidence": evidence},
                {"stage": "change_point", "statement": "合并重复请求并移出关键路径", "evidence": evidence},
            ],
            "solutions": [
                {
                    "title": "关键路径请求合并",
                    "type": "local_code_change",
                    "mechanism": ["在协调层合并同一阶段的重复请求", "保留原有异常和失效语义"],
                    "change_scope": {"symbols": [anchor], "modules": []},
                    "evidence": evidence,
                    "expected_benefit": {"metric": metric.get("name"), "basis": "ESTIMATED", "description": "减少重复等待"},
                    "feasibility": 0.75,
                    "benefit": 0.7,
                    "risk": 0.35,
                    "validation_difficulty": 0.3,
                    "risks": ["状态时序或一致性语义变化"],
                    "business_questions": ["同一场景内结果是否允许复用"],
                    "validation": ["固定场景重复运行50次", "比较关键路径和目标指标", "验证进程重启与用户切换"],
                }
            ],
        }

    def _generate_solution_portfolio(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        candidates = payload.get("candidate_causes", [])
        if not candidates:
            return {
                "schema_version": 1,
                "status": "NEED_MORE_EVIDENCE",
                "summary": "没有正式候选根因",
                "solutions": [],
                "deferred_aggregate_ids": [],
            }
        candidate = candidates[0]
        category = candidate.get("category", "unmapped")
        category = next(
            (
                item.get("canonical_category", category)
                for item in payload.get("category_resolution", [])
                if item.get("source_category") == category
            ),
            category,
        )
        pattern = next(
            (
                item
                for item in payload.get("solution_patterns", [])
                if category in item.get("categories", [])
            ),
            None,
        )
        if pattern is None:
            pattern = next(
                (
                    item
                    for item in payload.get("solution_patterns", [])
                    if "*" in item.get("categories", [])
                ),
                None,
            )
        pattern = pattern or {
            "candidate_actions": ["检索根因对应关键路径并缩减同步工作"],
            "required_checks": ["功能正确性与整机回归"],
            "recovery_ratio": {"low": 0.1, "high": 0.3},
        }
        actions = [
            {
                "step": index,
                "change": action,
                "implementation_hint": "结合代表帧证据定位内部模块和调用链",
            }
            for index, action in enumerate(pattern["candidate_actions"][:3], start=1)
        ]
        code_entry = (
            payload.get("code_context", {})
            .get("by_aggregate_id", {})
            .get(candidate["aggregate_id"], {})
        )
        source_refs = [
            item.get("source_id")
            for item in code_entry.get("sources", [])[:2]
            if item.get("source_id")
        ]
        return {
            "schema_version": 1,
            "status": "READY_FOR_REVIEW",
            "summary": "优先处理覆盖帧数最多且具备归因耗时的根因。",
            "solutions": [
                {
                    "solution_id": "solution-1",
                    "title": candidate.get("cause_name", "性能根因") + "治理",
                    "aggregate_ids": [candidate["aggregate_id"]],
                    "mechanism": "缩减该根因在帧关键路径中的同步占时",
                    "target": {
                        "layer": "Android system",
                        "component_hint": candidate.get("cause_name", ""),
                    },
                    "actions": actions,
                    "recovery_ratio": {
                        "low": pattern["recovery_ratio"]["low"],
                        "high": pattern["recovery_ratio"]["high"],
                        "basis": "ESTIMATED",
                        "rationale": "首版按对应方案模式卡的保守区间估算",
                    },
                    "risk_level": "medium",
                    "risks": pattern["required_checks"],
                    "validation": [
                        "固定目标与基线版本、设备状态和测试步骤重复回放",
                        "比较丢帧数、帧耗时与对应根因归因耗时分布",
                        "覆盖进程重启、多用户切换、前后台与温升场景",
                    ],
                    "missing_code_context": ["根因对应线程的关键调用栈与所属模块"],
                    "source_refs": source_refs,
                    "case_refs": [
                        item["case_id"]
                        for item in payload.get("historical_cases", [])[:1]
                        if item.get("case_id")
                    ],
                    "conditional_alternatives": [],
                }
            ],
            "deferred_aggregate_ids": [
                item["aggregate_id"] for item in candidates[1:]
            ],
        }


def _parse_json_content(content: str) -> Dict[str, Any]:
    content = content.strip()
    if content.startswith("```"):
        content = re.sub(r"^```(?:json)?\s*", "", content)
        content = re.sub(r"\s*```$", "", content)
    try:
        value = json.loads(content)
    except json.JSONDecodeError as exc:
        raise ModelError("Model did not return valid JSON") from exc
    if not isinstance(value, dict):
        raise ModelError("Model JSON must be an object")
    return value
