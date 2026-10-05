"""Selected historical issues become bounded evidence work, not silence=fix.

Queries and root decisions are supplied by the existing pipeline. This module
never opens Trace files, changes a first cause, or compares products by name.
"""
from .contracts import stable_id
from .problem_identity import comparable,signature

VERSION='selected-history-review/1'


def applicable(row,previous):
    scope=row.get('scope') or {};metric=previous.get('metric_definition')
    return (scope.get('application') and scope.get('platform') and
        scope.get('application')==previous.get('application') and scope.get('platform')==previous.get('platform') and
        isinstance(metric,dict) and metric==dict(id=row.get('metric_definition_id'),revision=row.get('definition_revision')))


def review_selected(catalog,dataset_id,selected,observations,*,query,context,max_queries=8,cancelled=lambda:False):
    if isinstance(max_queries,bool) or not isinstance(max_queries,int) or max_queries<0:
        raise ValueError('history query budget must be a nonnegative integer')
    if not selected:return dict(version=VERSION,status='not_requested',reviews=[],queries=0)
    history=catalog.selected_problem_revisions(selected)
    receipts=[];facts={};used=0
    for previous in history:
        frozen=dict(context,metric_definition=previous['signature'].get('metric_definition'),
            scope={key:previous['signature'].get(key) for key in ('platform','application')},
            rule_version=previous['signature'].get('rule_version'),query_version=VERSION,
            budgets=dict(max_queries=max_queries))
        identity=stable_id('selected-history-review',[dataset_id,previous['revision_id'],frozen])
        receipt=catalog.problem_review_receipt(identity)
        if receipt:
            receipts.append(dict(problem_id=previous['problem_id'],revision_id=previous['revision_id'],
                source_run_id=previous['run_id'],**receipt));continue
        matches=[row for row in observations if row.get('side')=='target' and applicable(row,previous['signature'])]
        status='insufficient';reason='applicable_observation_missing';checked=[];refs=[]
        if matches:reason='mechanism_not_confirmed'
        for row in matches:
            if cancelled():reason='cancelled';break
            key=row['observation_id']
            if key not in facts:
                if used>=max_queries:reason='history_query_budget';break
                used+=1
                try:facts[key]=query(row)
                except Exception as exc:facts[key]=dict(status='failed',error_type=type(exc).__name__)
            result=facts[key];checked.append(key)
            if result.get('status')=='failed':reason='history_query_failed';continue
            # A different supported mechanism does not negate this issue.
            exact=[group for group in result.get('groups') or []
                   if group.get('status')=='supported' and comparable(signature(group),previous['signature'])=='exact']
            if exact and result.get('evidence_refs'):
                status='supported';reason='exact_mechanism_reobserved';refs.extend(result['evidence_refs'])
            elif any(comparable(signature(group),previous['signature'])=='compatible'
                     for group in result.get('groups') or []):reason='rule_semantics_require_revalidation'
        if status=='supported':reason='exact_mechanism_reobserved'
        payload=dict(reason=reason,checked_observations=checked,evidence_refs=list(dict.fromkeys(refs)),
            mechanism_check=dict(status=status,mechanism=previous['signature'].get('mechanism'),
                complete=False,evidence_refs=list(dict.fromkeys(refs))),
            absence_is_not_resolution=True)
        # Cancelled/budget-limited work remains retryable under the same frozen
        # input; successful queries themselves use the shared fact cache.
        receipt=(dict(status='insufficient',payload=payload,replayed=False)
            if reason in ('cancelled','history_query_budget','history_query_failed') and status!='supported'
            else catalog.review_problem(identity,previous['revision_id'],dataset_id,frozen,status,payload))
        receipts.append(dict(problem_id=previous['problem_id'],revision_id=previous['revision_id'],
            source_run_id=previous['run_id'],**receipt))
    return dict(version=VERSION,status='cancelled' if cancelled() else 'checked',
        selected_runs=list(selected),reviews=receipts,queries=used,max_queries=max_queries)
