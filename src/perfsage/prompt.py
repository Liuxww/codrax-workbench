from __future__ import annotations

import json
from typing import Any, Dict, List

from .schemas import IssueCard


SYSTEM_PROMPT = """你是 PerfSage，手机系统性能方案专家。你的任务不是复述数据，而是用证据建立性能因果链并给出可审查的候选优化方案。

硬性要求：
1. 只使用输入中的事实、代码和模式卡；重要判断必须引用 evidence_refs 或代码 source_id。
2. 因果链必须覆盖 symptom、direct_source、system_mechanism、code_behavior、change_point。
3. 证据不足时返回 NEED_MORE_EVIDENCE，并给出可执行的查询，不得猜测。
4. 最多输出三个方案。每个方案必须包含 mechanism、change_scope、evidence、expected_benefit、risks、business_questions、validation。
5. expected_benefit.basis 只能是 MEASURED、CALCULATED、ESTIMATED、UNKNOWN。
6. 未经实验不得给出精确优先级、线程数、缓存容量或TTL；应提出候选范围和实验方法。
7. 检查主线程、Binder、进程死亡、多用户、生命周期、一致性、内存、功耗和上下游容量风险。
8. 只返回JSON对象，不要返回Markdown。
"""


def build_messages(
    issue: IssueCard,
    code_context: Dict[str, Any],
    patterns: List[Dict[str, Any]],
    feedback: List[str] = None,
) -> List[Dict[str, str]]:
    payload = {
        "issue_card": issue.to_dict(),
        "code_context": code_context,
        "matched_patterns": patterns,
        "output_contract": {
            "status": "READY_FOR_REVIEW | NEED_MORE_EVIDENCE | NOT_ACTIONABLE | LOW_VALUE",
            "issue_id": issue.issue_id,
            "problem": {"symptom": "string", "root_cause": "string", "evidence": ["evidence-id"], "confidence": 0.0},
            "causal_chain": [{"stage": "string", "statement": "string", "evidence": ["evidence-id"]}],
            "solutions": [],
            "missing_evidence": [],
            "required_queries": [],
        },
    }
    if feedback:
        payload["validation_feedback"] = feedback
        payload["instruction"] = "修正校验问题；不要扩大问题范围。"
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]

