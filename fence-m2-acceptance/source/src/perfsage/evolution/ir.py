"""Shared wire-contract admission, not an implementation of root-cause rules."""
import json
from importlib import resources
from functools import lru_cache
from jsonschema import Draft202012Validator


@lru_cache(maxsize=1)
def schema():
    with resources.open_text('perfsage.evolution.contracts','analysis-ir.schema.json',encoding='utf8') as stream:return json.load(stream)


def validate_manifest(value):
    """Check declarations only; this never registers or loads native code."""
    with resources.open_text('perfsage.evolution.contracts','extension-manifest.schema.json',encoding='utf8') as stream:
        contract=json.load(stream)
    Draft202012Validator(contract).validate(value)
    return value


def validate(value,request=None):
    Draft202012Validator(schema()).validate(value)
    scopes={row['id']:row for row in value['scopes']}
    if len(scopes)!=len(value['scopes']) or any(row['end_ns']<=row['start_ns'] for row in scopes.values()):
        raise ValueError('scope identity or half-open interval invalid')
    if value['kind']=='investigation_request':
        if len({row['ref'] for row in value['facts']})!=len(value['facts']):raise ValueError('duplicate fact identity')
        facts={row['ref'] for row in value['facts']}
        if len({row['id'] for row in value['questions']})!=len(value['questions']):raise ValueError('duplicate question identity')
        for row in value['facts']+value['questions']:
            if row['scope_id'] not in scopes:raise ValueError('unknown scope')
        for row in value['questions']:
            if not set(row['evidence_refs'])<=facts:raise ValueError('unresolved question evidence')
            if not set(row.get('evidence_scope_ids',[]))<=scopes.keys():raise ValueError('unknown question evidence scope')
        return value
    if request is None:raise ValueError('reply requires the original host request')
    validate(request)
    for key in ('invocation_id','round','identity','frozen','scopes'):
        if value[key]!=request[key]:raise ValueError('reply changed host-owned '+key)
    facts={row['ref']:row for row in request['facts']}
    questions={row['id']:row for row in request['questions']}
    if len({row['id'] for row in value['explanations']})!=len(value['explanations']):raise ValueError('duplicate explanation identity')
    for row in value['explanations']:
        if not row['mechanism_id'].startswith(request['frozen']['extension_namespace']+'.'):raise ValueError('mechanism namespace not owned by extension')
        if row['scope_id'] not in scopes:raise ValueError('unknown explanation scope')
        if not set(row['evidence_refs'])<=facts.keys():raise ValueError('invented evidence reference')
        target=row.get('target_question_id')
        if row['relation']!='independent' and (target not in questions or questions[target]['scope_id']!=row['scope_id']):
            raise ValueError('explanation has no matching investigation question')
        allowed={row['scope_id']}
        if row['relation']=='explains_difference':
            if request['identity']['side']!='comparison' or row['claim_kind']!='difference':raise ValueError('difference requires a host comparison investigation')
            allowed.update(questions[target].get('evidence_scope_ids',[]))
        if any(facts[ref]['scope_id'] not in allowed for ref in row['evidence_refs']):raise ValueError('cross-scope evidence not authorized')
        if not set(row.get('code_evidence_refs',[]))<=set(request.get('code_evidence_refs',[])):raise ValueError('unregistered code evidence')
        if row['state']=='supported' and not row['evidence_refs']:raise ValueError('supported claim lacks evidence')
        if row['relation']=='contradiction_candidate' and row['state']!='candidate':raise ValueError('contradiction cannot overwrite host conclusions')
        scope=scopes[row['scope_id']]
        for span in row['contributions']:
            if not scope['start_ns']<=span['start_ns']<span['end_ns']<=scope['end_ns']:raise ValueError('contribution outside approved scope')
    queries=value['fact_requests'];budget=request['budget']
    if value['status'] in ('declined','failed') and value['explanations']:raise ValueError('failed or declined response cannot publish explanations')
    if len({row['id'] for row in queries})!=len(queries):raise ValueError('duplicate fact request')
    if len(queries)>budget['remaining_queries']:raise ValueError('query budget exceeded')
    if bool(queries)!=(value['status']=='needs_facts'):raise ValueError('fact requests and reply status disagree')
    if queries and not budget['remaining_rounds']:raise ValueError('investigation rounds exhausted')
    for row in queries:
        if row['family'] not in request['allowed_fact_families']:raise ValueError('fact capability not granted')
        if row['scope_id'] not in scopes or row['max_rows']>budget['max_rows']:raise ValueError('fact query exceeds host scope or row budget')
    return value
