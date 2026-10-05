"""Bounded decision loop over registered capabilities and immutable plan revisions."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Callable
from .contracts import stable_id


class DecisionBudgetExhausted(RuntimeError):
    """A bounded provider exhausted its permitted service calls."""


@dataclass(frozen=True)
class InvestigationTool:
    identity: str
    description: str
    parameters: dict
    validate: Callable
    execute: Callable
    restore: Callable | None = None


def validate_proposal(value,context,tools):
    if not isinstance(value,dict) or value.get('schema_version')!='investigation-decision/1':
        raise ValueError('invalid decision schema')
    if value.get('context_revision')!=context['context_revision']:raise ValueError('stale decision context')
    refs=value.get('evidence_refs')
    if not isinstance(refs,list) or not refs or any(ref not in context['evidence_ids'] for ref in refs):
        raise ValueError('invalid evidence reference')
    action=value.get('action')
    if action in ('stop','request_input'):return None
    if action!='query' or value.get('tool_id') not in tools:raise ValueError('unregistered action')
    tool=tools[value['tool_id']];arguments=value.get('arguments')
    if not isinstance(arguments,dict):raise ValueError('invalid arguments')
    tool.validate(arguments,context)
    return tool


def investigate(key,catalog,context,tools,provider=None,*,max_actions=1,max_total_actions=None,cancelled=lambda:False,evaluate=None):
    """A successful service call never changes conclusions; only an evaluator can.

    Late results are saved separately and cannot publish over a newer plan.
    Cancelled and exhausted lanes retain actions/frontier for an explicit retry.
    """
    if isinstance(max_actions,bool) or not isinstance(max_actions,int) or max_actions<0:
        raise ValueError('max_actions must be nonnegative')
    if max_total_actions is not None and (isinstance(max_total_actions,bool) or not isinstance(max_total_actions,int) or max_total_actions<0):
        raise ValueError('max_total_actions must be nonnegative')
    revision,previous=catalog.investigation_plan(key)
    context=dict(context)
    context['tools']=[dict(tool_id=t.identity,description=t.description,parameters=t.parameters) for t in tools.values()]
    input_identity=stable_id('decision-input',[key,context])
    context['context_revision']=stable_id('decision-context',[key,revision,context])
    query_scope=[key,context.get('evidence_snapshot'),context.get('query_identity'),context.get('rule_identity'),context.get('constraints')]
    consumed=int(previous.get('actions_consumed',sum(a.get('status') in ('completed','failed','cancelled','late')
        for a in previous.get('actions') or [])) or 0)
    state=dict(execution_status='completed',judgment='insufficient',waiting_reason='needs_decision',
               context_revision=context['context_revision'],actions=list(previous.get('actions') or []),facts=list(previous.get('facts') or []),
               invalidated=list(previous.get('invalidated') or []),actions_consumed=consumed,
               evidence_deltas=list(previous.get('evidence_deltas') or [])[-16:])
    context['evidence_deltas']=state['evidence_deltas']
    context['remaining_total_actions']=None if max_total_actions is None else max(0,max_total_actions-consumed)
    outputs=[];replayed=set()
    for index in range(max_actions):
        if cancelled():state.update(execution_status='cancelled',waiting_reason='cancelled');break
        if provider is None or not tools:break
        try:
            proposal=provider(context)
            tool=validate_proposal(proposal,context,tools)
        except DecisionBudgetExhausted:
            state['waiting_reason']='budget_exhausted';break
        except Exception as exc:
            state['waiting_reason']='provider_or_validation_failed'
            state['error_type']=type(exc).__name__;break
        if tool is None:
            state['waiting_reason']='needs_input' if proposal['action']=='request_input' else 'needs_decision';break
        # The same semantic query cannot evade deduplication by citing new facts.
        action_id=stable_id('investigation-action',[query_scope,tool.identity,proposal['arguments']])
        legacy_id=stable_id('investigation-action',[key,input_identity,context.get('evidence_snapshot'),tool.identity,proposal['arguments']])
        if any(a.get('action_id')==legacy_id for a in state['actions']):action_id=legacy_id
        prior=next((a for a in state['actions'] if a.get('action_id')==action_id),None)
        saved=catalog.investigation_result(action_id) if tool.restore else None
        if action_id in replayed:
            state['waiting_reason']='no_new_evidence_or_capability';break
        if prior and prior.get('status')=='completed' and saved is None:
            state['waiting_reason']='no_new_evidence_or_capability';break
        if saved is None and max_total_actions is not None and state['actions_consumed']>=max_total_actions:
            state['waiting_reason']='budget_exhausted';break
        action=dict(action_id=action_id,proposal=proposal,status='running')
        if prior:state['actions'][state['actions'].index(prior)]=action
        else:state['actions'].append(action)
        if saved is None:state['actions_consumed']+=1
        request_id=stable_id('plan-request',[context['context_revision'],index,'queued'])
        revision,accepted=catalog.publish_investigation(key,revision,request_id,state)
        if not accepted:state['waiting_reason']='stale_plan';break
        if cancelled():action['status']='cancelled';state.update(execution_status='cancelled',waiting_reason='cancelled');break
        try:
            result=tool.restore(saved) if saved is not None else tool.execute(proposal['arguments'])
            if not isinstance(result,dict):raise ValueError('tool result must be an object')
            refs=result.get('evidence_refs') or []
            if not isinstance(refs,list) or any(not isinstance(ref,str) or not ref for ref in refs):
                raise ValueError('invalid tool evidence references')
            if not isinstance(result.get('record') or {},dict):raise ValueError('invalid tool record')
        except Exception as exc:
            action['status']='failed';state['waiting_reason']='tool_failed';state['error_type']=type(exc).__name__;break
        catalog.record_investigation_result(key,revision,action_id,result.get('record') or {})
        current,_=catalog.investigation_plan(key)
        if current!=revision:
            action['status']='late';state['waiting_reason']='stale_plan';return dict(state,outputs=[])
        if cancelled():action['status']='cancelled';state.update(execution_status='cancelled',waiting_reason='cancelled');break
        action['status']='completed';outputs.append(result);replayed.add(action_id)
        state['facts']=list(dict.fromkeys(state['facts']+(result.get('evidence_refs') or [])))
        try:
            assessment=evaluate(result) if evaluate else {}
            if not isinstance(assessment,dict):raise ValueError('assessment must be an object')
            if assessment.get('judgment','insufficient') not in ('supported','insufficient','refuted','not_applicable'):
                raise ValueError('invalid assessment judgment')
        except Exception as exc:
            assessment=dict(judgment='insufficient',waiting_reason='assessment_failed')
            state['error_type']=type(exc).__name__
        delta=dict(schema='perfsage-evidence-delta/1',action_id=action_id,
                   added_refs=list(dict.fromkeys(result.get('evidence_refs') or []))[:128],
                   facts=[dict(id=str(item.get('id','')),text=str(item.get('text',''))[:1500])
                          for item in (result.get('evidence') or [])[:32] if isinstance(item,dict)],
                   assessment=assessment)
        state['evidence_deltas']=(state['evidence_deltas']+[delta])[-16:]
        context=dict(context,evidence_deltas=state['evidence_deltas'],
                     candidate_assessment=assessment,
                     remaining_total_actions=None if max_total_actions is None else max(0,max_total_actions-state['actions_consumed']))
        state['invalidated'].extend(assessment.get('invalidated') or [])
        state['judgment']=assessment.get('judgment','insufficient')
        state['waiting_reason']=assessment.get('waiting_reason','budget_exhausted')
        if assessment.get('invalidated'):
            for old in state['actions']:
                if old['status'] in ('queued','running'):old['status']='cancelled'
        if state['judgment']=='supported':state['waiting_reason']=None;break
        context['evidence_snapshot']=result.get('snapshot') or context.get('evidence_snapshot')
        context['evidence_ids']=list(dict.fromkeys(context['evidence_ids']+result.get('evidence_refs',[])))
        context['evidence']=list(context.get('evidence') or [])+list(result.get('evidence') or [])
        context['evidence']=context['evidence'][-64:]
        context['remaining_actions']=max_actions-index-1
        context['context_revision']=stable_id('decision-context',[key,revision,context['evidence_snapshot']])
    if max_actions==0:state['waiting_reason']='budget_exhausted'
    request_id=stable_id('plan-request',[key,revision,state])
    _,accepted=catalog.publish_investigation(key,revision,request_id,state)
    if not accepted:state['waiting_reason']='stale_plan';outputs=[]
    return dict(state,outputs=outputs)
