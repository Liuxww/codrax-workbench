from __future__ import annotations

import json
import re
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

    def generate_json(self, messages: List[Dict[str, str]]) -> Dict[str, Any]:
        payload = {
            "model": self.settings.model_name,
            "messages": messages,
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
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
            raise ModelError("Qwen request failed: %s" % exc) from exc

        try:
            content = result["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ModelError("Unexpected Qwen response shape") from exc
        if isinstance(content, dict):
            return content
        return _parse_json_content(str(content))


class MockModelClient(ModelClient):
    """Offline smoke-test client; it verifies orchestration, not model quality."""

    def generate_json(self, messages: List[Dict[str, str]]) -> Dict[str, Any]:
        user_payload = json.loads(messages[-1]["content"])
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
