from __future__ import annotations

from dataclasses import dataclass
from typing import List

from .schemas import IssueCard, OptimizationProposal


@dataclass
class EvidenceResult:
    sufficient: bool
    missing: List[str]
    required_queries: List[str]


class EvidenceChecker:
    def check(self, issue: IssueCard) -> EvidenceResult:
        missing: List[str] = []
        queries: List[str] = []
        if not issue.issue_id:
            missing.append("issue_id")
        if not issue.scenario:
            missing.append("scenario")
        if not issue.build_id:
            missing.append("build_id")
        if not issue.metrics:
            missing.append("至少一个目标性能指标")
        if not issue.critical_path:
            missing.append("关键路径")
            queries.append("提取问题时间窗口内的关键路径及各节点耗时占比")
        if not issue.code_anchors:
            missing.append("代码锚点")
            queries.append("将关键路径中的方法、Binder或native符号映射到源码")
        if not issue.evidence_refs:
            missing.append("可追溯证据引用")
            queries.append("为关键统计结果分配稳定的证据ID")
        return EvidenceResult(not missing, missing, queries)

    def missing_proposal(self, issue: IssueCard, result: EvidenceResult) -> OptimizationProposal:
        return OptimizationProposal(
            status="NEED_MORE_EVIDENCE",
            issue_id=issue.issue_id,
            problem={"symptom": [metric.name for metric in issue.metrics]},
            missing_evidence=result.missing,
            required_queries=result.required_queries,
            warnings=["模型未被调用：基础证据不足"],
        )

