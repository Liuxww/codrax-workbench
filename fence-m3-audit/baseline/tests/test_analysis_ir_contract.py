from copy import deepcopy
import pytest
from jsonschema import Draft202012Validator,ValidationError
from perfsage.evolution.ir import validate,schema


def request():
    return dict(schema='codrax-analysis-ir/1',kind='investigation_request',invocation_id='inv:1',round=0,
        identity=dict(task_id='task:1',observation_id='obs:1',source_id='trace:1',side='target',platform='guest',frame_id='doFrame 45'),
        frozen=dict(core_version='core-test',extension_namespace='vendor.image',extension_digest='a'*64,knowledge_digest='b'*64,policy_digest='c'*64,facts_contract='codrax-facts/1'),
        scopes=[dict(id='scope:1',source_id='trace:1',side='target',thread_ids=[10],start_ns=10,end_ns=110)],
        facts=[dict(ref='fact:wait',scope_id='scope:1',family='ipc',content_digest='d'*64)],
        questions=[dict(id='question:1',scope_id='scope:1',phenomenon='Binder等待',evidence_refs=['fact:wait'])],
        budget=dict(remaining_queries=2,remaining_rounds=2,max_rows=100),allowed_fact_families=['scheduler','ipc'],code_evidence_refs=['code:1'])


def reply(req):
    result={key:deepcopy(req[key]) for key in ('schema','invocation_id','round','identity','frozen','scopes')}
    result.update(kind='investigation_reply',status='completed',fact_requests=[],explanations=[
        dict(id='explain:1',mechanism_id='vendor.image.private_cache',scope_id='scope:1',relation='deepens',target_question_id='question:1',
            claim_kind='mechanism',state='supported',title='私有缓存等待',evidence_refs=['fact:wait'],
            contributions=[dict(start_ns=20,end_ns=40,basis='measured_wall')],code_evidence_refs=['code:1'])])
    return result


def test_schema_and_unseen_private_mechanism_with_known_relation():
    Draft202012Validator.check_schema(schema())
    req=request();assert validate(req)==req
    result=reply(req);assert validate(result,req)==result


@pytest.mark.parametrize('key,value',[('invocation_id','other'),('round',1),('identity',{}),('frozen',{})])
def test_host_owned_identity_is_immutable(key,value):
    req=request();result=reply(req);result[key]=value
    with pytest.raises((ValueError,ValidationError)):validate(result,req)


@pytest.mark.parametrize('field,value',[
    ('evidence_refs',['invented']),('mechanism_id','core.unknown'),('target_question_id','other'),
    ('contributions',[dict(start_ns=0,end_ns=50,basis='measured_wall')]),
    ('code_evidence_refs',['code:invented']),('evidence_refs',[])])
def test_invalid_explanation_does_not_cross_gate(field,value):
    req=request();result=reply(req);result['explanations'][0][field]=value
    with pytest.raises(ValueError):validate(result,req)


def test_fact_rounds_and_capabilities_cannot_be_self_granted():
    req=request();result=reply(req);result.update(status='needs_facts',explanations=[],
        fact_requests=[dict(id='query:1',scope_id='scope:1',family='scheduler',max_rows=100)])
    validate(result,req)
    req['budget']['remaining_rounds']=0
    with pytest.raises(ValueError):validate(result,req)
    req['budget']['remaining_rounds']=1;result['fact_requests'][0]['family']='arbitrary_sql'
    with pytest.raises(ValueError):validate(result,req)


def test_difference_can_use_only_explicitly_authorized_baseline_scope():
    req=request();req['identity']['side']='comparison'
    req['scopes'].append(dict(id='scope:base',source_id='trace:base',side='baseline',thread_ids=[20],start_ns=200,end_ns=300))
    req['facts'].append(dict(ref='fact:base',scope_id='scope:base',family='ipc',content_digest='e'*64))
    result=reply(req);row=result['explanations'][0];row.update(relation='explains_difference',claim_kind='difference',evidence_refs=['fact:wait','fact:base'])
    with pytest.raises(ValueError):validate(result,req)
    req['questions'][0]['evidence_scope_ids']=['scope:1','scope:base']
    assert validate(result,req)==result


def test_empty_intervals_and_failed_explanations_are_rejected():
    req=request();req['scopes'][0]['end_ns']=10
    with pytest.raises(ValueError):validate(req)
    req=request();result=reply(req);result['status']='failed'
    with pytest.raises(ValueError):validate(result,req)


def test_manifest_declares_only_supported_hooks_without_loading_code():
    from perfsage.evolution.ir import validate_manifest
    value=dict(schema='codrax-extension-manifest/1',package_id='vendor-image',namespace='vendor.image',
        version='1',access_domain='internal',sdk_abi=1,analysis_ir='codrax-analysis-ir/1',
        binary_digest='a'*64,knowledge_digest='b'*64,approved_core_digests=['c'*64],
        hooks=['investigate_batch'],required_fact_families=['ipc'],literal_marker_triggers=['private_cache'])
    assert validate_manifest(value)==value
    value['hooks']=['execute_arbitrary_code']
    with pytest.raises(ValidationError):validate_manifest(value)


def test_foundation_plan_is_auditable_and_candidates_are_not_runtime_rules():
    import json
    from importlib import resources
    with resources.open_text('perfsage.knowledge','public_foundation_plan.json',encoding='utf8') as stream:plan=json.load(stream)
    assert len(plan['topics'])==len({row['id'] for row in plan['topics']})==14
    assert all(row['gaps'] and row['state']!='complete' for row in plan['topics'])
    with resources.open_text('perfsage.knowledge','public_ipc_ffrt_candidates.json',encoding='utf8') as stream:pack=json.load(stream)
    assert pack['schema']=='codrax-mechanism-candidates/1'
    assert len(pack['proposals'])==3
    assert sum(len(row['source_evidence']) for row in pack['proposals'])==6
    for row in pack['proposals']:
        assert row['counterexamples'] and row['required_tests'] and row['decision_conditions']
        assert not row.get('release_approved')
