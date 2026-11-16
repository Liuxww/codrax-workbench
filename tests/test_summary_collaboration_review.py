import json
from pathlib import Path

import pytest

from perfsage.vnext.summary_collaboration_facts import Measurements, render_measurements
from perfsage.vnext.summary_collaboration_review import CONTRACT, validate_contract
from perfsage.vnext.summary_collaboration import Evidence, Budget, Limits, sha256, validate_result


def packet(tmp_path, kind='comparison'):
    fact = tmp_path/'facts.json'
    fact.write_text(json.dumps({'original': 'raw saved facts', 'count': 2}), encoding='utf8')
    clip = tmp_path/'clip.ftrace'
    clip.write_text('original line\n'*400, encoding='utf8')
    return dict(task_kind=kind, question='为什么这个操作多出丢帧？', matching_review_required=kind == 'comparison',
                comparison=dict(target=dict(observation_id='a'), candidates=[] if kind == 'single_version' else [dict(observation_id='b')],
                    sources=[dict(source_id='s', path=str(clip), sha256=sha256(clip),
                                  start_ns=10, end_ns=20, physically_scoped=True)]),
                assets=[dict(id='facts', path=str(fact), sha256=sha256(fact))])


def registry(tmp_path):
    source = dict(source_id='a', path=str(tmp_path/'a.ftrace'), start_ns=0, end_ns=10**12)
    registry = Measurements([source])
    asset = dict(id='native', sha256='a'*64)
    def add(pointer, value, quantity='wall', caliber='saved_frame', metric='duration', source=source):
        registry.add(asset,pointer,pointer,value,1000000,source,100,10,20,
                     quantity,caliber,metric,'partition' if caliber=='scheduler_partition' else '')
        return next(reversed(registry.facts))
    return registry, add


def test_existing_native_projector_checks_real_failure_difference(tmp_path):
    facts,add = registry(tmp_path)
    a,b = add('/a',224),add('/b',112)
    result = facts.calculate('subtract',[a,b])
    assert result['value_ns'] == 112000000
    assert render_measurements('{{'+result['id']+'}}',facts.facts,{result['id']:result}) == '112 ms'
    with pytest.raises(ValueError, match='placeholders'):
        render_measurements('差值119.5ms', facts.facts, {})


@pytest.mark.parametrize('value,expected', [(0,'0 ms'),(100,'100 ms'),(59.526,'59.526 ms')])
def test_measurement_rendering_keeps_zero_and_trailing_integer_zero(tmp_path,value,expected):
    facts,add = registry(tmp_path); identity=add('/value',value)
    assert render_measurements('{{'+identity+'}}',facts.facts,{}) == expected


@pytest.mark.parametrize('text',['62ms子窗','119.5ms差值','0ns等待','12μs片段'])
def test_raw_measurements_next_to_chinese_cannot_escape_validation(text):
    with pytest.raises(ValueError,match='placeholders'):
        render_measurements(text,{}, {})


def test_native_checks_reject_cpu_minus_wall_and_independent_clocks(tmp_path):
    facts,add = registry(tmp_path)
    a,b = add('/cpu',191.13,'cpu'),add('/wall',77.201)
    with pytest.raises(ValueError,match='caliber mismatch'):
        facts.calculate('subtract',[a,b])
    x=add('/x',10,'timestamp','source_clock')
    y=add('/y',2,'timestamp','source_clock',source=dict(source_id='b'))
    with pytest.raises(ValueError,match='independent source clocks'):
        facts.calculate('subtract',[x,y])
    with pytest.raises(ValueError,match='distinct states'):
        facts.calculate('partition_sum',[a,b])


def test_native_interval_difference_compares_local_distances_not_independent_clock_origins(tmp_path):
    facts,add=registry(tmp_path)
    other=dict(source_id='b')
    endpoints=[add('/ae',151997.639,'timestamp','source_clock'),add('/as',151851.230,'timestamp','source_clock'),
               add('/be',586499.035,'timestamp','source_clock',source=other),
               add('/bs',586439.509,'timestamp','source_clock',source=other)]
    assert facts.calculate('interval_difference',endpoints)['value_ns']==86883000
    with pytest.raises(ValueError,match='source-local'):
        facts.calculate('interval_difference',[endpoints[0],endpoints[2],endpoints[1],endpoints[3]])


def test_partition_sum_uses_one_native_partition_and_does_not_alias_sleep_to_binder(tmp_path):
    facts,add=registry(tmp_path)
    ids=[add('/'+name,value,'cpu' if name=='running' else 'state:'+name,
             'scheduler_partition','tail.'+name) for name,value in
             [('running',31.014),('runnable',.613),('sleep',18.403)]]
    assert facts.calculate('partition_sum',ids)['value_ns']==50030000
    assert facts.facts[ids[-1]]['metric']=='tail.sleep'
    repeated=add('/sleep-copy',18.403,'state:sleep','scheduler_partition','tail.sleep')
    with pytest.raises(ValueError,match='distinct states'):
        facts.calculate('partition_sum',ids+[repeated])
    binder=add('/binder',13.797,'verified_wait_subset','native_binder_wait_inventory','tail.binder_confirmed')
    qualifier=dict(scope='verified_closed_waits',scan_status='complete',output_status='complete',causal_attribution_status='not_assessed')
    facts.facts[binder]['producer_scope']=qualifier
    from types import SimpleNamespace
    from perfsage.vnext.summary_collaboration_review import model_measurements
    projected=model_measurements(SimpleNamespace(measurements=facts))
    assert next(row for row in projected if row['id']==binder)['producer_scope']==qualifier
    from perfsage.vnext.summary_collaboration_review import model_measurement_table
    table=model_measurement_table(SimpleNamespace(measurements=facts))
    restored=[dict(zip(table['columns'],row)) for row in table['rows']]
    assert all(all(restored[index][key]==value for key,value in row.items())
               for index,row in enumerate(projected))
    assert next(row for row in restored if row['id']==binder)['producer_scope']==qualifier
    assert len(json.dumps(table))<len(json.dumps(projected))


def test_projection_reads_saved_json_only_and_keeps_provenance(tmp_path):
    source=dict(source_id='a',path=str(tmp_path/'a.ftrace'),start_ns=0,end_ns=10**12)
    path=tmp_path/'native.json'
    path.write_text(json.dumps(dict(source_trace=source['path'],thread_id=100,
        spans=[dict(name='Choreographer#doFrame 1',start_s=1,end_s=1.077591,duration_ms=77.591)])),encoding='utf8')
    facts=Measurements([source]);facts.import_asset(dict(id='native',path=str(path),sha256=sha256(path)),{})
    assert len(facts.facts)==3
    assert any(f['pointer']=='/spans/0/start_s' for f in facts.facts.values())
    assert all(f['source_id']=='a' and f['thread_id']==100 for f in facts.facts.values())
    path.write_text('{}',encoding='utf8')
    with pytest.raises(ValueError,match='changed'):
        Measurements([source]).import_asset(dict(id='native',path=str(path),sha256='b'*64),{})


def test_frozen_saved_metrics_keep_origin_and_source_changes_are_fatal(tmp_path):
    from perfsage.vnext.summary_collaboration_facts import MeasurementSourceChanged
    source=dict(source_id='a',path=str(tmp_path/'a.ftrace'),start_ns=0,end_ns=10**12)
    path=tmp_path/'saved.jsonl'
    path.write_text(json.dumps(dict(observation_id='frame',start_ns=10**9,end_ns=2*10**9,thread_id=100,
        frame_metrics=dict(vsync_id=1,frame_duration_ms=1000,scheduler_accounting='main_thread_time',
                           scheduler_states=[dict(name='running',duration_ms=500)]),
        conclusions=[dict(root_cause='视图树遍历高负载',rank=1,primary_function='traversal',
            impact_duration_ns=19698000,impact_admission='frame_work_threshold')])),encoding='utf8')
    registry=Measurements([source]);registry.import_asset(dict(id='saved',path=str(path),sha256=sha256(path)),
        dict(target=dict(observation_id='frame',source_id='a'),candidates=[]))
    assert all(f['producer']=='frozen_analysis_result' for f in registry.facts.values())
    assert any(f['caliber']=='saved_scheduler:main_thread_time' for f in registry.facts.values())
    impact=next(f for f in registry.facts.values() if f['quantity']=='admitted_impact')
    running=next(f for f in registry.facts.values() if f['quantity']=='cpu')
    assert impact['value_ns']==19698000 and impact['caliber']=='saved_root_impact:frame_work_threshold'
    assert registry.saved_conclusions[0]['rank']==1
    with pytest.raises(ValueError):
        registry.calculate('subtract',[impact['id'],running['id']])
    registry.verify_refs(list(registry.facts),{})
    path.write_text('changed',encoding='utf8')
    with pytest.raises(MeasurementSourceChanged):
        registry.verify_refs(list(registry.facts),{})


def test_clipped_marker_is_not_published_as_full_do_frame(tmp_path):
    source=dict(source_id='a',path=str(tmp_path/'a.ftrace'),start_ns=0,end_ns=10**12)
    path=tmp_path/'query.json'
    span=dict(name='Choreographer#doFrame 1',thread=dict(pid=100),start_ts=1,end_ts=1.05,
              actual_start_ts=.9,actual_end_ts=1.1,duration_ms=50)
    path.write_text(json.dumps(dict(source_path=source['path'],view='window_stats',window_stats=dict(trace_spans=[span]))),encoding='utf8')
    registry=Measurements([source]);registry.import_asset(dict(id='query',path=str(path),sha256=sha256(path)),{})
    assert [f['label'] for f in registry.facts.values()]==['doFrame.clipped.wall']
    assert next(iter(registry.facts.values()))['caliber']=='marker_inclusive_clipped'


def test_task_cards_must_narrow_question_and_not_invent_operation_scope(tmp_path):
    value=packet(tmp_path);value['review_contract']=CONTRACT
    evidence=Evidence(value,Budget(Limits()));evidence.read('facts')
    result=dict(answer_markdown='仅有局部帧，缺重要机制',evidence_refs=['facts'],unknowns=['机制'],
        needs_deep=True,question='框架保留的兼容摘要',stop_reason='important_unknown',operation_context='scope_limited',
        task_cards=[dict(question='同工作量更慢还是工作更多？',known_evidence=['facts'],
            competing_explanations=['工作更多','单位工作更慢'],requested_evidence='同范围原生状态及调用',stop_condition='区分二者或明确不可区分')])
    validate_result(result,'triage',evidence)
    result['task_cards'][0]['question']=value['question']
    with pytest.raises(ValueError,match='narrow'):
        validate_result(result,'triage',evidence)
    result['task_cards'][0]['question']='明确剩余问题';result['operation_context']='provided'
    with pytest.raises(ValueError,match='operation-level'):
        validate_result(result,'triage',evidence)


@pytest.mark.parametrize('operation_asset',[False,True])
def test_triage_context_availability_is_host_owned(tmp_path,monkeypatch,operation_asset):
    import asyncio
    import langchain_openai
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage
    from perfsage.vnext.summary_collaboration import langchain_phase
    value=packet(tmp_path);value['review_contract']=CONTRACT
    if operation_asset:value['assets'][0]['role']='operation'
    evidence=Evidence(value,Budget(Limits()));evidence.read('facts')
    args=dict(answer_markdown='需要补证',evidence_refs=['facts'],unknowns=['关键机制未知'],needs_deep=True,
        question='哪个依赖导致工作延后',stop_reason='important_unknown',operation_context='provided',
        task_cards=[dict(question='工作增加还是依赖等待',known_evidence=['facts'],
            competing_explanations=['工作增加','依赖等待'],requested_evidence='有界状态和依赖事实',stop_condition='证据足够区分或明确缺失')])
    schemas=[]
    class Model(FakeMessagesListChatModel):
        def bind_tools(self,tools,**kwargs):
            schemas.extend(tool.args_schema for tool in tools if tool.name=='submit_result');return self
    model=Model(responses=[AIMessage(content='',tool_calls=[dict(id='end',name='submit_result',args=args)])])
    monkeypatch.setattr(langchain_openai,'ChatOpenAI',lambda **kwargs:model)
    settings=dict(enabled=True,endpoints=[dict(url='https://offline.invalid/v1/chat/completions',model='offline',api_key='test')])
    result=asyncio.run(langchain_phase('triage',settings,evidence,{},tmp_path))
    assert result['operation_context']==('provided' if operation_asset else 'scope_limited')
    assert all('operation_context' not in schema['properties'] for schema in schemas)


def test_final_review_cannot_skip_draft_body_or_supply_unverified_numbers(tmp_path):
    value=packet(tmp_path);value['review_contract']=CONTRACT
    evidence=Evidence(value,Budget(Limits()));evidence.read('facts')
    evidence.review_claims=[dict(id='deep:1'),dict(id='deep:body')]
    result=dict(answer_markdown='机制仍未知',evidence_refs=['facts'],unknowns=['未闭合'],selected_claim_ids=['deep:1'],
        claim_reviews=[dict(claim_id='deep:1',verdict='unsupported',explanation='只有并存',conclusion='未证明因果',measurement_refs=[],evidence_refs=['facts'])])
    with pytest.raises(ValueError,match='every supplied claim'):
        validate_result(result,'synthesis',evidence)
    result['claim_reviews'].append(dict(claim_id='deep:body',verdict='corrected',explanation='撤回因果',conclusion='重要机制仍未知',measurement_refs=[],evidence_refs=['facts']))
    from perfsage.vnext.summary_collaboration_review import assemble
    result['answer_markdown']=assemble(result['selected_claim_ids'],result['unknowns'],result['claim_reviews'],evidence)
    validate_result(result,'synthesis',evidence)
    result['answer_markdown']='耗时119.5ms'
    with pytest.raises(ValueError,match='canonical measurement'):
        validate_result(result,'synthesis',evidence)


@pytest.mark.parametrize('repair',[False,'format','missing'])
def test_real_agent_tool_graph_reviews_before_assembling_with_same_two_calls(tmp_path,monkeypatch,repair):
    import asyncio
    import langchain_openai
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage
    from perfsage.vnext.summary_collaboration import langchain_phase
    value=packet(tmp_path);value['review_contract']=CONTRACT
    evidence=Evidence(value,Budget(Limits()));source=value['comparison']['sources'][0]
    asset=evidence.assets['facts']
    evidence.measurements.add(asset,'/cpu','running',191.13,1000000,source,1,10,20,'cpu','scheduler_partition','running','p')
    cpu=next(reversed(evidence.measurements.facts))
    evidence.measurements.add(asset,'/wall','wall',77.201,1000000,source,1,10,20,'wall','marker_inclusive','wall')
    wall=next(reversed(evidence.measurements.facts));evidence.seen.update([cpu,wall])
    evidence.review_claims=[dict(id='deep:body')]
    result=dict(answer_markdown='CPU与墙钟不能互减；主要机制仍未知。',evidence_refs=[cpu,wall],unknowns=['机制未证明'],
        claim_reviews=[dict(claim_id='deep:body',verdict='unsupported',explanation='混合CPU与墙钟',conclusion='CPU与墙钟不能互减',measurement_refs=[cpu,wall],evidence_refs=[cpu,wall])])
    seen=[]
    class Model(FakeMessagesListChatModel):
        def bind_tools(self,tools,**kwargs):
            seen.append([tool.name for tool in tools])
            return self
    responses=[AIMessage(content='',tool_calls=[dict(id='review',name='submit_claim_reviews',
        args=dict(claim_reviews=result['claim_reviews'],unknowns=['机制未证明']))]),
        AIMessage(content='',tool_calls=[dict(id='end',name='submit_result',args=dict(
            selected_claim_ids=['deep:body'],review_amendments=[]))])]
    if repair:
        evidence.review_claims.append(dict(id='deep:1'))
        retained=dict(result['claim_reviews'][0],claim_id='deep:1')
        repair_rows=[retained] if repair=='missing' else [dict(result['claim_reviews'][0])]
        responses[0].tool_calls[0]['args']['claim_reviews']=repair_rows
        initial_rows=[dict(result['claim_reviews'][0])] if repair=='missing' else [dict(result['claim_reviews'][0],unexpected='must remove'),retained]
        responses.insert(0,AIMessage(content='',tool_calls=[dict(id='invalid',name='submit_claim_reviews',
            args=dict(claim_reviews=initial_rows,unknowns=['机制未证明']))]))
        result['claim_reviews'].append(retained)
        responses[-1].tool_calls[0]['args']['selected_claim_ids']=['deep:1']
    model=Model(responses=responses)
    monkeypatch.setattr(langchain_openai,'ChatOpenAI',lambda **kwargs:model)
    settings=dict(enabled=True,endpoints=[dict(url='https://example.invalid/v1/chat/completions',model='fake',api_key='test')])
    actual=asyncio.run(langchain_phase('synthesis',settings,evidence,{},tmp_path))
    assert actual['claim_reviews']==result['claim_reviews']
    assert actual['answer_markdown'].endswith('未证实：CPU与墙钟不能互减\n\n仍未知：机制未证明')
    assert 'scheduler_partition' in actual['answer_markdown']
    assert seen==[['submit_claim_reviews']]*(2 if repair else 1)+[['submit_result']]


def test_real_sdk_wire_uses_separate_bounded_review_and_selection(tmp_path,monkeypatch):
    import asyncio
    import httpx
    import langchain_openai
    from perfsage.vnext.summary_collaboration import langchain_phase
    original=langchain_openai.ChatOpenAI
    requests=[]
    reviews=[dict(claim_id='deep:body',verdict='unsupported',explanation='CPU与墙钟不能互减',
                  conclusion='原稿未证明主要机制',measurement_refs=[],evidence_refs=['facts'])]
    def handler(request):
        body=json.loads(request.content);requests.append(body)
        name='submit_claim_reviews' if len(requests)==1 else 'submit_result'
        args=dict(claim_reviews=reviews,unknowns=['主要机制未知']) if len(requests)==1 else dict(
            selected_claim_ids=['deep:body'],review_amendments=[])
        return httpx.Response(200,json=dict(id='offline',object='chat.completion',created=1,model='deepseek-flash',
            choices=[dict(index=0,finish_reason='tool_calls',message=dict(role='assistant',content=None,
                tool_calls=[dict(id=name,type='function',function=dict(name=name,arguments=json.dumps(args)))]))],
            usage=dict(prompt_tokens=10,completion_tokens=20,total_tokens=30)))
    async def call():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            def factory(**kwargs):
                kwargs['http_async_client']=client
                return original(**kwargs)
            monkeypatch.setattr(langchain_openai,'ChatOpenAI',factory)
            value=packet(tmp_path);value['review_contract']=CONTRACT
            evidence=Evidence(value,Budget(Limits()));evidence.read('facts')
            evidence.review_claims=[dict(id='deep:body')]
            settings=dict(enabled=True,endpoints=[dict(url='https://example.invalid/v1/chat/completions',model='deepseek-flash',api_key='test')])
            return await langchain_phase('synthesis',settings,evidence,{},tmp_path)
    assert asyncio.run(call())['claim_reviews']==reviews
    assert len(requests)==2
    assert requests[0]['thinking']['type']=='disabled'
    assert requests[0]['reasoning_effort']=='none'
    assert requests[0]['tool_choice']['function']['name']=='submit_claim_reviews'
    first_input=json.loads(next(message['content'] for message in requests[0]['messages'] if message['role']=='user'))
    assert set(first_input['result_schema']['properties'])=={'claim_reviews','unknowns'}
    assert requests[0]['max_tokens']==Limits().review_output_tokens
    assert requests[1]['thinking']['type']=='disabled'
    assert requests[1]['max_tokens']==Limits().selection_output_tokens
    assert requests[1]['tool_choice']['function']['name']=='submit_result'
    assert set(requests[1]['tools'][0]['function']['parameters']['properties'])=={'selected_claim_ids','review_amendments','unknown_amendments'}
    assert 'unknowns' in requests[0]['tools'][0]['function']['parameters']['required']
    assert all('max_completion_tokens' not in request for request in requests)


def test_final_audit_can_withdraw_overreach_but_cannot_upgrade_support(tmp_path):
    from perfsage.vnext.summary_collaboration_review import amend_reviews
    evidence=Evidence(packet(tmp_path),Budget(Limits()));evidence.read('facts')
    evidence.review_claims=[dict(id='deep:body')]
    original=dict(claim_id='deep:body',verdict='supported',explanation='小的状态桶',
                  conclusion='已经排除其他机制',measurement_refs=[],evidence_refs=['facts'])
    corrected=dict(original,verdict='scope_limited',explanation='计量不证明排除',
                   conclusion='该查询只提供局部计量，其他机制仍未知')
    assert amend_reviews([original],[corrected],evidence)==[corrected]
    assert original['conclusion']=='已经排除其他机制'
    assert amend_reviews([corrected],[dict(corrected,verdict='supported')],evidence)[0]['verdict']=='scope_limited'
    with pytest.raises(ValueError,match='distinct existing'):
        amend_reviews([original],[corrected,corrected],evidence)


def test_native_span_cannot_be_rendered_as_thread_identity(tmp_path):
    facts,add=registry(tmp_path)
    span=add('/span',78.230)
    for prefix in ('TGID ','thread_group_id=', 'TID:'):
        with pytest.raises(ValueError,match='thread identity'):
            render_measurements(prefix+'{{'+span+'}}',facts.facts,{})
    assert render_measurements('跨度{{'+span+'}}，TGID 9567',facts.facts,{})=='跨度78.23 ms，TGID 9567'


def test_structured_measurement_scope_survives_final_rewrite(tmp_path):
    from perfsage.vnext.summary_collaboration_review import assemble,amend_reviews,qualitative
    value=packet(tmp_path);value['review_contract']=CONTRACT
    evidence=Evidence(value,Budget(Limits()));source=value['comparison']['sources'][0]
    evidence.read('facts');asset=evidence.assets['facts']
    for pointer,amount in (('/target',224),('/reference',112)):
        evidence.measurements.add(asset,pointer,'observation.duration',amount,1000000,source,
            11469,10,20,'wall','saved_frame','duration',thread_group_id=11469)
    a,b=list(evidence.measurements.facts)
    calc=dict(evidence.measurements.calculate('subtract',[a,b]),label='observation.duration:reference_difference')
    evidence.calculations[calc['id']]=calc;evidence.seen.update([a,b,calc['id']])
    evidence.review_claims=[dict(id='deep:body')]
    original=dict(claim_id='deep:body',verdict='supported',explanation='分解并非原因',
        conclusion='区间差异已经观测，成因仍需证据',measurement_refs=[a],evidence_refs=['facts'])
    changed=dict(original,verdict='scope_limited',conclusion='前置工作与该帧的因果归属未知')
    changed.pop('measurement_refs')
    reviews=amend_reviews([original],[changed],evidence)
    answer=assemble(['deep:body'],[],reviews,evidence)
    assert reviews[0]['measurement_refs']==[a]
    assert '112 ms' in answer and '224 ms' in answer
    assert 'TID 11469/TGID 11469/[10,20)ns' in answer
    assert '|observation.duration:reference_difference|' in answer
    evidence.measurements.calculate=lambda *args: (_ for _ in ()).throw(AssertionError('synthetic reads must reuse computed facts'))
    assert evidence.read('measurement-checks')['calculations']==[calc]
    assert set(evidence.read('measurements')['fact_ids'])=={a,b}
    assert evidence.read(a)['measurement']['value_ns']==224000000
    assert evidence.read(calc['id'])['measurement']==calc
    evidence.refs(['measurement-checks','measurements'])
    from perfsage.vnext.summary_collaboration_review import admit_task_cards,handoff_pages
    declared=[dict(known_evidence=[a+'/'+b+' annotation says 999 ms',calc['id']+' calculation'])]
    admitted=admit_task_cards(declared,evidence)
    assert admitted[0]['known_evidence']==[a,b,calc['id']]
    assert '999 ms' not in json.dumps(handoff_pages(evidence,dict(task_cards=admitted)))
    with pytest.raises(ValueError,match='fully read'):
        admit_task_cards([dict(known_evidence=['fact:deadbeef annotation'])],evidence)
    with pytest.raises(ValueError,match='invalid evidence page'):
        evidence.read('measurement-checks',False)
    with pytest.raises(ValueError,match='not paginated'):
        evidence.read('measurement-checks',1)
    for invalid in ('TGID {{'+a+'}}','runnable 0.803ms','前段146毫秒'):
        with pytest.raises(ValueError,match='qualitative'):
            qualitative(invalid)
    for invalid in ('running与traversal之差只是算术差额','运行时间超出traversal的部分未知','运行时长中超出遍历跨度的部分未知'):
        with pytest.raises(ValueError,match='native calculations'):
            qualitative(invalid)
    qualitative('CPU与墙钟不可相减，窗前运行的业务归属未知')


def test_source_only_confidence_is_explicitly_admitted_without_inventing_facts(tmp_path):
    from perfsage.vnext.summary_collaboration_review import admit_reviews,assemble,validate_reviews
    evidence=Evidence(packet(tmp_path),Budget(Limits()));evidence.seen.add('deep-result')
    evidence.review_claims=[dict(id='deep:1'),dict(id='deep:body')]
    raw=dict(claim_id='deep:1',verdict='supported',explanation='仅为转述',
        conclusion='深查提到重同步，实际影响未知',measurement_refs=[],evidence_refs=['deep-result'])
    reviewed=admit_reviews([raw,dict(raw,claim_id='deep:body')])
    validate_reviews(reviewed,evidence)
    assert raw['verdict']=='supported' and reviewed[0]['verdict']=='scope_limited'
    assert '仅为深查转述，未独立核验' in assemble(['deep:1'],[],reviewed,evidence)
    with pytest.raises(ValueError,match='draft-body audits'):
        assemble(['deep:body'],[],reviewed,evidence)


def test_unknown_premises_can_be_narrowed_but_not_added_or_retyped():
    from perfsage.vnext.summary_collaboration_review import amend_unknowns,qualitative_unknown,final_repairable
    raw=['同进程GC是否影响主线程仍未知']
    with pytest.raises(ValueError,match='process identity'):qualitative_unknown(raw[0])
    fixed=amend_unknowns(raw,[dict(index=0,text='GC与主线程的进程归属及实际影响未知')])
    qualitative_unknown('保存事实未提供TGID，不能断言同进程或不同进程，也不能推断性能影响')
    qualitative_unknown('同源原生TGID差异不能证明是否同进程')
    assert raw==['同进程GC是否影响主线程仍未知'] and fixed!=raw
    with pytest.raises(ValueError,match='existing questions'):
        amend_unknowns(raw,[dict(index=1,text='新问题')])
    assert final_repairable([dict(field='unknowns/0',error='invalid premise')])
    assert not final_repairable([dict(field='claim_reviews',missing_claim_ids=['deep:body'])])


def test_parallel_audit_and_final_call_requires_an_independent_final_request(tmp_path,monkeypatch):
    import asyncio
    import langchain_openai
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage
    from perfsage.vnext.summary_collaboration import langchain_phase
    value=packet(tmp_path);value['review_contract']=CONTRACT
    evidence=Evidence(value,Budget(Limits()));evidence.read('facts');evidence.review_claims=[dict(id='deep:body')]
    row=dict(claim_id='deep:body',verdict='scope_limited',explanation='只验证流程',conclusion='关键机制未知',measurement_refs=[],evidence_refs=['facts'])
    final=dict(selected_claim_ids=['deep:body'],review_amendments=[])
    responses=[AIMessage(content='',tool_calls=[
        dict(id='audit',name='submit_claim_reviews',args=dict(claim_reviews=[row],unknowns=['缺依赖证据'])),
        dict(id='premature',name='submit_result',args=final)]),
        AIMessage(content='',tool_calls=[dict(id='independent',name='submit_result',args=final)])]
    class Model(FakeMessagesListChatModel):
        def bind_tools(self,tools,**kwargs):return self
    model=Model(responses=responses)
    monkeypatch.setattr(langchain_openai,'ChatOpenAI',lambda **kwargs:model)
    settings=dict(enabled=True,endpoints=[dict(url='https://offline.invalid/v1/chat/completions',model='offline',api_key='test')])
    result=asyncio.run(langchain_phase('synthesis',settings,evidence,{},tmp_path))
    assert result['claim_reviews']==[row] and evidence.budget.models==2
    messages=json.loads((tmp_path/'synthesis-messages.json').read_text('utf8'))
    assert any('parallel final call' in str(message['content']) for message in messages)


def test_zero_query_go_nil_registry_is_admitted_without_losing_findings(tmp_path):
    from perfsage.vnext.summary_collaboration_codrax import load_progress,runtime_usage
    manifest=dict(task_id='zero-native',sources=[],collaboration=dict(limits=dict(max_query_window_ns=250000000)))
    progress=dict(schema='codrax-collaboration-progress/1',task_id='zero-native',
        usage=dict(native_queries=0),registered_artifacts=None)
    path=tmp_path/'progress.json';path.write_text(json.dumps(progress),encoding='utf8')
    saved,artifacts=load_progress(path,manifest,tmp_path)
    assert artifacts==[] and saved['usage']['native_queries']==0
    saved['usage']['evidence']=[dict(tool='trace_query',success=False,start_ns=151819999000,end_ns=152075230000)]
    activity=runtime_usage(saved,manifest)
    assert activity['native_queries']==0 and activity['trace_query_attempts']==1
    assert activity['unsuccessful_trace_query_attempts']==1 and activity['native_query_window_limit_ns']==250000000
    assert activity['failed_trace_queries'][0]['start_ns']==151819999000
    progress['usage']['native_queries']=1
    path.write_text(json.dumps(progress),encoding='utf8')
    with pytest.raises(ValueError,match='null query registry'):
        load_progress(path,manifest,tmp_path)


@pytest.mark.parametrize('kind',['text','reference'])
def test_last_review_repairs_remaining_text_but_cannot_bypass_reference_gate(tmp_path,monkeypatch,kind):
    import asyncio
    import langchain_openai
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage
    from perfsage.vnext.summary_collaboration import langchain_phase
    value=packet(tmp_path);value['review_contract']=CONTRACT
    evidence=Evidence(value,Budget(Limits()));evidence.read('facts')
    evidence.review_claims=[dict(id='deep:body')]
    row=dict(claim_id='deep:body',verdict='corrected',explanation='原稿口径混用',conclusion='耗时224ms',
        measurement_refs=[],evidence_refs=['facts'])
    if kind=='reference':row=dict(row,conclusion='机制未知',evidence_refs=['not-read'])
    fixed=dict(row,conclusion='原稿口径混用，机制仍未知');fixed.pop('measurement_refs')
    review_args=dict(claim_reviews=[row],unknowns=['业务原因未知'])
    responses=[AIMessage(content='',tool_calls=[dict(id=str(i),name='submit_claim_reviews',args=review_args)]) for i in range(2)]
    responses.append(AIMessage(content='',tool_calls=[dict(id='final',name='submit_result',
        args=dict(selected_claim_ids=['deep:body'],review_amendments=[fixed]))]))
    class Model(FakeMessagesListChatModel):
        def bind_tools(self,tools,**kwargs):return self
    model=Model(responses=responses)
    monkeypatch.setattr(langchain_openai,'ChatOpenAI',lambda **kwargs:model)
    settings=dict(enabled=True,endpoints=[dict(url='https://example.invalid/v1/chat/completions',model='fake',api_key='test')])
    if kind=='reference':
        with pytest.raises(ValueError,match='review was not submitted'):
            asyncio.run(langchain_phase('synthesis',settings,evidence,{},tmp_path))
        assert evidence.budget.models==2 and not evidence.review_results
    else:
        answer=asyncio.run(langchain_phase('synthesis',settings,evidence,{},tmp_path))
        assert evidence.budget.models==3 and '224' not in answer['answer_markdown']
        assert (tmp_path/'claim-review-pending.json').exists()
