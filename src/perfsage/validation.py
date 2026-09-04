from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import List

from .schemas import OptimizationProposal, VALID_STATUSES


@dataclass
class ValidationResult:
    valid: bool
    errors: List[str]
    warnings: List[str]


class ProposalValidator:
    REQUIRED_STAGES = {"symptom", "direct_source", "system_mechanism", "code_behavior", "change_point"}

    def validate(self, proposal: OptimizationProposal) -> ValidationResult:
        errors: List[str] = []
        warnings: List[str] = []
        if proposal.status not in VALID_STATUSES:
            errors.append("status非法")
        if proposal.status == "READY_FOR_REVIEW":
            stages = {str(item.get("stage", "")) for item in proposal.causal_chain}
            missing_stages = self.REQUIRED_STAGES - stages
            if missing_stages:
                errors.append("因果链缺少阶段: " + ", ".join(sorted(missing_stages)))
            if not proposal.solutions:
                errors.append("READY_FOR_REVIEW必须包含方案")
            if len(proposal.solutions) > 1:
                errors.append("每个问题只能输出一个主建议")
            for index, solution in enumerate(proposal.solutions, 1):
                self._validate_solution(solution, index, errors, warnings)
        elif proposal.status == "NEED_MORE_EVIDENCE":
            if not proposal.missing_evidence and not proposal.required_queries:
                errors.append("NEED_MORE_EVIDENCE必须说明缺失证据或查询")
        return ValidationResult(not errors, errors, warnings)

    def _validate_solution(self, solution, index, errors, warnings):
        required = ["title", "mechanism", "change_scope", "evidence", "expected_benefit", "risks", "validation"]
        for key in required:
            if not solution.get(key):
                errors.append("方案%d缺少%s" % (index, key))
        basis = solution.get("expected_benefit", {}).get("basis")
        if basis not in {"MEASURED", "CALCULATED", "ESTIMATED", "UNKNOWN"}:
            errors.append("方案%d的收益依据非法" % index)
        text = json.dumps(solution, ensure_ascii=False)
        if re.search(r"(?:优先级|线程数|TTL|容量).{0,12}(?:设为|调整为)\s*\d+", text, re.I):
            warnings.append("方案%d包含精确参数，请确认存在实验依据" % index)
        generic = {"增加缓存", "提高优先级", "增加线程", "优化代码"}
        mechanisms = solution.get("mechanism", [])
        if isinstance(mechanisms, str):
            mechanisms = [mechanisms]
        if mechanisms and all(str(item).strip() in generic for item in mechanisms):
            errors.append("方案%d过于泛化" % index)
