from __future__ import annotations

import json
import re
import time
import threading
from queue import Queue
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from typing import Any, Dict, List

from .config import Settings, validate_runtime_settings


class ModelError(RuntimeError):
    pass


class ModelClient(ABC):
    @property
    def parallelism(self) -> int:
        return 1

    @abstractmethod
    def generate_json(self, messages: List[Dict[str, str]]) -> Dict[str, Any]:
        raise NotImplementedError


class OpenAICompatibleClient(ModelClient):
    def __init__(self, settings: Settings):
        if not settings.model_endpoint and not settings.model_apis:
            raise ValueError("PERFSAGE_MODEL_ENDPOINT is required")
        validate_runtime_settings(settings)
        self.settings = settings
        self._response_state = threading.local()
        self._api_slots: Queue = Queue()
        profiles = list(settings.model_apis) or [{
            "endpoint": settings.model_endpoint,
            "name": settings.model_name,
            "api_key": settings.model_api_key,
            "timeout_seconds": settings.model_timeout_seconds,
            "max_tokens": settings.model_max_tokens,
            "thinking": settings.model_thinking,
        }]
        for slot_number, profile in enumerate(profiles, 1):
            self._api_slots.put((slot_number, dict(profile)))
        self._parallelism = len(profiles)

    @property
    def parallelism(self) -> int:
        return self._parallelism

    @property
    def last_response_metadata(self) -> Dict[str, Any]:
        return dict(getattr(self._response_state, "metadata", {}) or {})

    @last_response_metadata.setter
    def last_response_metadata(self, value: Dict[str, Any]) -> None:
        self._response_state.metadata = dict(value or {})

    def generate_json(self, messages: List[Dict[str, str]]) -> Dict[str, Any]:
        slot_number, profile = self._api_slots.get()
        try:
            return self._generate_json_with_profile(messages, slot_number, profile)
        finally:
            self._api_slots.put((slot_number, profile))

    def _generate_json_with_profile(
        self, messages: List[Dict[str, str]], slot_number: int,
        profile: Dict[str, Any],
    ) -> Dict[str, Any]:
        started = time.perf_counter()
        payload = {
            "model": profile["name"],
            "messages": messages,
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
            "max_tokens": profile["max_tokens"],
        }
        if profile.get("thinking"):
            payload["thinking"] = {"type": profile["thinking"]}
        headers = {"Content-Type": "application/json"}
        if profile.get("api_key"):
            headers["Authorization"] = "Bearer " + profile["api_key"]
        request = urllib.request.Request(
            profile["endpoint"],
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=profile["timeout_seconds"]) as response:
                result = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            self.last_response_metadata = {
                "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
                "error_type": type(exc).__name__,
                "api_slot": slot_number,
            }
            raise ModelError("Model request failed: %s" % exc) from exc

        try:
            content = result["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            self.last_response_metadata = {
                "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
                "error_type": "unexpected_response_shape",
                "api_slot": slot_number,
            }
            raise ModelError("Unexpected model response shape") from exc
        choice = result["choices"][0]
        self.last_response_metadata = {
            "model": result.get("model", profile["name"]),
            "finish_reason": choice.get("finish_reason"),
            "usage": result.get("usage", {}),
            "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
            "api_slot": slot_number,
        }
        if isinstance(content, dict):
            return content
        if not str(content).strip():
            raise ModelError("Model returned empty content")
        try:
            return _parse_json_content(str(content))
        except ModelError as exc:
            metadata = dict(self.last_response_metadata)
            metadata.update({
                "parse_error": str(exc),
                "content_chars": len(str(content)),
            })
            self.last_response_metadata = metadata
            raise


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
                "deferred_root_causes": [],
            }
        solutions = []
        code_entries = payload.get("code_context", {}).get("by_cause_ref", [])
        for solution_index, candidate in enumerate(candidates, 1):
            category = candidate.get("category", "unmapped")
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
                "main_recommendation": "当前类别没有专用干预模式，只输出具体核查对象和命中后的分流改法。",
                "candidate_actions": ["需核查：围绕当前根因已经指向的真实线程、函数或资源，区分同步IO、锁等待、同步Binder和重复计算；命中后分别采用带失效条件的预取或缓存、缩小锁范围、异步结果交付或裁剪重复工作"],
                "required_checks": ["功能正确性与整机回归"],
                "recovery_ratio": {"low": 0.1, "high": 0.3},
            }
            expert = candidate.get("expert_decision") or {}
            intervention = expert.get("mechanism_intervention") or {}
            # The offline client deliberately follows the same deterministic
            # selector as the production prompt.  It is a pipeline smoke test,
            # not a substitute for judging a real model's engineering quality.
            candidate_actions = (
                intervention.get("actions")
                if intervention.get("mode") == "modify" and intervention.get("actions")
                else expert.get("actions") or pattern["candidate_actions"]
            )
            required_checks = expert.get("risks") or pattern["required_checks"]
            code_entry = next(
                (
                    item
                    for item in code_entries
                    if item.get("frame_key") == candidate.get("frame_key")
                    and item.get("root_cause_id") == candidate.get("root_cause_id")
                ),
                {},
            )
            code_sources = code_entry.get("sources", [])[:2]
            solutions.append(
                {
                    "solution_id": "frame-solution-%d" % solution_index,
                    "title": candidate.get("cause_name", "性能根因") + "优化建议",
                    "root_cause_refs": [
                        {
                            "frame_key": candidate.get("frame_key", ""),
                            "root_cause_id": candidate.get("root_cause_id", ""),
                        }
                    ],
                    "target": {
                        "layer": "Android system",
                        "component_hint": candidate.get("cause_name", ""),
                    },
                    "actions": [
                        {
                            "step": index,
                            "change": action,
                            "implementation_hint": "按命中的具体分支实施对应改动，并处理一致性、生命周期和失败回退。",
                        }
                        for index, action in enumerate(
                            candidate_actions[:3], start=1
                        )
                    ],
                    "recovery_ratio": {
                        "low": pattern["recovery_ratio"]["low"],
                        "high": pattern["recovery_ratio"]["high"],
                        "basis": "ESTIMATED",
                        "rationale": "按当前帧归因耗时和对应模式卡保守估算",
                    },
                    "risk_level": "medium",
                    "risks": required_checks,
                    "validation": [],
                    "missing_code_context": (
                        [] if code_sources else ["根因对应线程的关键调用栈与所属模块"]
                    ),
                    "source_refs": [
                        item.get("source_id")
                        for item in code_sources
                        if item.get("source_id")
                    ],
                    "code_changes": [
                        _mock_code_change(source)
                        for source in code_sources
                        if source.get("source_id") and source.get("anchor")
                    ],
                    "case_refs": [
                        item["case_id"]
                        for item in payload.get("historical_cases", [])[:1]
                        if item.get("case_id")
                    ],
                    "conditional_alternatives": [],
                }
            )
        return {
            "schema_version": 1,
            "status": "READY_FOR_REVIEW",
            "summary": "已为每个输入帧生成一条优化建议。",
            "solutions": solutions,
            "deferred_root_causes": [],
        }


def _mock_code_change(source: Dict[str, Any]) -> Dict[str, Any]:
    signal_types = {
        item.get("type") for item in source.get("performance_signals", [])
        if isinstance(item, dict)
    }
    if "blocking_io" in signal_types or "sync_persistence" in signal_types:
        return {
            "source_id": source.get("source_id"),
            "change_type": "cache",
            "target_symbol": source.get("anchor"),
            "change_summary": "当前入口在帧关键路径同步读取或写入文件；改为复用内存快照并在非关键路径更新持久化结果，以消除同步IO等待。",
            "implementation_sketch": "读取侧先检查带版本号的内存快照，未命中时由后台加载并原子发布；写入侧更新快照后排队落盘，进程退出前执行受控提交。",
            "preconditions": ["能够定义数据版本与缓存失效时机", "调用方允许后台更新或使用上一份有效快照"],
            "confidence": "medium",
        }
    if "lock_scope" in signal_types:
        return {
            "source_id": source.get("source_id"),
            "change_type": "lock_scope",
            "target_symbol": source.get("anchor"),
            "change_summary": "当前符号在临界区执行可拆分工作；将数据准备移到锁外，仅在锁内提交共享状态，缩短主线程锁等待。",
            "implementation_sketch": "先在局部变量构造不可变结果，再进入现有锁校验版本并交换引用；冲突时重算或重试，禁止在持锁期间执行IO和跨进程调用。",
            "preconditions": ["共享状态支持版本校验或原子替换", "锁外计算不依赖可变中间状态"],
            "confidence": "medium",
        }
    return {
        "source_id": source.get("source_id"),
        "change_type": "move_off_critical_path",
        "target_symbol": source.get("anchor"),
        "change_summary": "将当前帧关键路径上的同步准备工作与必须提交的操作拆分，减少入口函数同步执行时间。",
        "implementation_sketch": "在该符号入口拆分数据准备与提交；准备阶段复用带版本校验的有效结果，提交阶段仅执行必须同步的最小操作。",
        "preconditions": ["数据准备与提交可以分离且生命周期内结果仍然有效"],
        "confidence": "medium",
    }


def _parse_json_content(content: str) -> Dict[str, Any]:
    content = content.strip()
    if content.startswith("```"):
        content = re.sub(r"^```(?:json)?\s*", "", content)
        content = re.sub(r"\s*```$", "", content)
    try:
        value = json.loads(content)
    except json.JSONDecodeError as first_error:
        # Some OpenAI-compatible endpoints prepend a short explanation even
        # when json_object is requested.  Accept one complete JSON object, but
        # never attempt to invent missing braces or repair truncated content.
        object_start = content.find("{")
        if object_start < 0:
            raise ModelError(
                "Model did not return valid JSON: no object; response_chars=%d"
                % len(content)
            ) from first_error
        try:
            value, end = json.JSONDecoder().raw_decode(content[object_start:])
        except json.JSONDecodeError as exc:
            raise ModelError(
                "Model did not return valid JSON: line=%d column=%d char=%d response_chars=%d"
                % (exc.lineno, exc.colno, exc.pos, len(content))
            ) from exc
        suffix = content[object_start + end:].strip()
        if suffix and suffix != "```":
            raise ModelError(
                "Model returned trailing non-JSON content; response_chars=%d"
                % len(content)
            ) from first_error
    if not isinstance(value, dict):
        raise ModelError("Model JSON must be an object")
    return value
