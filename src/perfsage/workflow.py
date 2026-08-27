from __future__ import annotations

from typing import Optional

from .config import Settings
from .context import ContextBuilder
from .evidence import EvidenceChecker
from .catalog import PatternCatalog
from .model import ModelClient
from .prompt import build_messages
from .schemas import IssueCard, OptimizationProposal
from .scoring import DeterministicScorer
from .tools import EmbeddedToolProvider, ToolProvider
from .validation import ProposalValidator


class OptimizationWorkflow:
    def __init__(
        self,
        model: ModelClient,
        settings: Optional[Settings] = None,
        tools: Optional[ToolProvider] = None,
        catalog: Optional[PatternCatalog] = None,
    ):
        self.model = model
        self.settings = settings or Settings.from_env()
        self.tools = tools
        self.catalog = catalog or PatternCatalog.bundled()
        self.evidence_checker = EvidenceChecker()
        self.validator = ProposalValidator()
        self.scorer = DeterministicScorer()

    def run(self, issue: IssueCard) -> OptimizationProposal:
        evidence = self.evidence_checker.check(issue)
        if not evidence.sufficient:
            return self.evidence_checker.missing_proposal(issue, evidence)

        tools = self.tools or EmbeddedToolProvider(issue.metadata)
        code_context = ContextBuilder(self.settings, tools).build(issue)
        patterns = self.catalog.match(issue)
        feedback = None
        attempts = self.settings.max_model_retries + 1
        proposal = None

        for _ in range(attempts):
            raw = self.model.generate_json(build_messages(issue, code_context, patterns, feedback))
            proposal = OptimizationProposal.from_dict(raw, issue.issue_id)
            validation = self.validator.validate(proposal)
            proposal.warnings.extend(validation.warnings)
            if validation.valid:
                proposal.metadata.update(
                    {
                        "matched_pattern_ids": [item.get("id") for item in patterns],
                        "context_limits": code_context.get("limits", {}),
                    }
                )
                return self.scorer.score(proposal)
            feedback = validation.errors

        assert proposal is not None
        proposal.status = "NEED_MORE_EVIDENCE"
        proposal.solutions = []
        proposal.missing_evidence.extend(feedback or [])
        proposal.warnings.append("模型输出在一次重试后仍未通过确定性校验")
        return proposal
