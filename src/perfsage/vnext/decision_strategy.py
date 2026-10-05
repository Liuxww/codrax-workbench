"""Deterministic bounded strategy; no root rules or arbitrary tool execution."""


def deterministic_proposal(context):
    refs=list(context.get('evidence_ids') or [])[:1]
    proposal=dict(schema_version='investigation-decision/1',context_revision=context['context_revision'],
                  action='stop',evidence_refs=refs)
    # The current lane exposes one bounded deep-fact query. Missing dependency
    # and historical ports remain gaps, not invented heuristic capabilities.
    for tool in context.get('tools') or []:
        if tool['tool_id']!='query_thread':continue
        # The loop owns semantic dedup and lifetime budgets. Propose the same
        # authorized query so a resumed caller can rehydrate cached facts even
        # with zero remaining execution budget; never execute it twice here.
        proposal.update(action='query',tool_id=tool['tool_id'],arguments=dict(tool['parameters']))
        return proposal
    return proposal
