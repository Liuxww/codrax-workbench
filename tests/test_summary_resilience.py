"""Repair summaries inside the existing evidence and call budgets."""
import copy
import json

import pytest

from perfsage.vnext import summary_agent as agent
from perfsage.vnext.summary_evidence import SummaryEvidence
from test_summary_investigation import facts, answer


def test_schema_whitelist_removes_metadata_but_keeps_required_field_checks(tmp_path):
    rows,packet=facts(tmp_path)
    evidence=SummaryEvidence(packet['evidence_path'],packet,lambda:False)
    try:
        evidence.read('f0');evidence.read('f1')
        value=answer(rows)
        value['issue_id']='extra'
        value['issues'][0].update(issue_id='extra',statistics={'target_frames':999},limitations={})
        value['issues'][0]['patterns'][0]['issue_id']='extra'
        cleaned=agent.validate_answer(value,evidence)
        assert cleaned==answer(rows)
        assert value['issues'][0]['statistics']['target_frames']==999
        value['issues'][0].pop('detail')
        with pytest.raises(ValueError,match='required'):
            agent.validate_answer(value,evidence)
    finally:evidence.close()


def test_mixed_roots_split_only_when_patterns_have_unambiguous_groups(tmp_path):
    rows,packet=facts(tmp_path)
    evidence=SummaryEvidence(packet['evidence_path'],packet,lambda:False)
    try:
        for ref in ('f0','f1','f2'):evidence.read(ref)
        value=answer(rows)
        issue=value['issues'][0]
        issue['root_cause_refs'].append(rows[2]['conclusions'][0]['root_cause_ref'])
        issue['evidence_refs'].append('f2')
        issue['patterns'].append(dict(name='GC样本',finding='保存帧具有GC执行根因。',
            evidence_refs=['f2'],counterevidence_refs=[],uncertainty='仅已读样本。'))
        cleaned=agent.validate_answer(value,evidence)
        assert len(cleaned['issues'])==2
        assert cleaned['issues'][1]['root_cause_refs']==[rows[2]['conclusions'][0]['root_cause_ref']]
        assert cleaned['issues'][1]['evidence_refs']==['f2']
        assert cleaned['issues'][1]['detail']=='保存帧具有GC执行根因。'
        assert len(agent.validate_answer(value,evidence,version=True)['issues'])==1
        ambiguous=copy.deepcopy(value)
        ambiguous['issues'][0]['patterns'][0]['evidence_refs'].append('f2')
        with pytest.raises(ValueError,match='split these issues'):
            agent.validate_answer(ambiguous,evidence)
    finally:evidence.close()


@pytest.mark.parametrize('mode',['unread','repeated','exhausted','review','call_budget','tool_budget'])
def test_actual_loop_repairs_or_returns_explicit_partial_summary(tmp_path,monkeypatch,mode):
    from langchain_core.language_models.chat_models import BaseChatModel
    from langchain_core.messages import AIMessage
    from langchain_core.outputs import ChatGeneration, ChatResult
    import langchain_openai
    rows,packet=facts(tmp_path)
    valid=answer(rows)
    wrong=copy.deepcopy(valid);wrong['issues'][0]['patterns'][0]['evidence_refs']=['f2']
    def final(value):return AIMessage(content=json.dumps(value))
    read=AIMessage(content='',tool_calls=[dict(name='read_evidence',args={'observation_id':ref},id=ref)
        for ref in ('f0','f1','f2')])
    query=AIMessage(content='',tool_calls=[dict(name='query_facts',args={},id='query')])
    if mode=='unread':messages=[query,final(valid),read,final(valid),final(valid)]
    elif mode=='repeated':messages=[read,final(wrong),final(wrong),final(valid),final(valid)]
    elif mode=='review':messages=[read,final(valid),final(wrong),final(wrong),final(wrong),final(wrong)]
    elif mode=='call_budget':messages=[*[copy.deepcopy(query) for _ in range(6)],*[final(valid) for _ in range(4)]]
    elif mode=='tool_budget':
        queries=AIMessage(content='',tool_calls=[dict(name='query_facts',args={},id='q'+str(i))
            for i in range(agent.TOOL_CALLS)])
        messages=[queries,final(valid),read,*[final(valid) for _ in range(3)]]
    else:messages=[read,*[final(wrong) for _ in range(4)]]
    tool_sets=[]
    class Model(BaseChatModel):
        @property
        def _llm_type(self):return 'resilience-test'
        def bind_tools(self,tools,**kwargs):
            tool_sets.append([tool.name if hasattr(tool,'name') else tool['name'] for tool in tools])
            return self
        def _generate(self,*args,**kwargs):
            return ChatResult(generations=[ChatGeneration(message=messages.pop(0))])
    monkeypatch.setattr(langchain_openai,'ChatOpenAI',lambda **kwargs:Model())
    settings=dict(endpoints=[dict(id='fixture',url='https://model.invalid/v1/chat/completions',model='fixture',api_key='private')])
    result=agent.invoke_summary(settings,tmp_path,packet,60,lambda:False,task_name='resilience')
    receipt=json.loads((tmp_path/'response.json').read_text('utf-8'))
    assert receipt['model_calls']<=agent.MODEL_CALLS
    if mode=='unread':
        assert result['answer']==valid
        assert 'read_evidence' in tool_sets[2] and 'scan_operation_frames' not in tool_sets[2]
    elif mode=='repeated':assert result['answer']==valid and receipt['correction_rounds']==2
    elif mode=='review':
        assert result['answer']['issues']==valid['issues']
        assert result['synthesis_status']=='partial'
    else:
        assert result['answer']['issues']==[]
        assert result['synthesis_status']=='unavailable'
        assert '未形成' in result['answer']['summary']
        if mode=='call_budget':assert receipt['model_calls']==agent.MODEL_CALLS
        if mode=='tool_budget':
            assert len(receipt['tools'])==agent.TOOL_CALLS
            assert all(call['tool']=='query_facts' for call in receipt['tools'])
    assert not messages


def test_no_read_boundary_has_no_unverified_claims(tmp_path):
    _,packet=facts(tmp_path)
    evidence=SummaryEvidence(packet['evidence_path'],packet,lambda:False)
    try:
        value,status=agent.partial_answer(None,None,evidence)
        assert status=='unavailable' and value['issues']==[] and value['summary_evidence_refs']==[]
        agent.validate_answer(value,evidence)
    finally:evidence.close()


def test_duplicate_saved_group_merges_patterns_without_accepting_foreign_support(tmp_path):
    rows,packet=facts(tmp_path)
    with_evidence=SummaryEvidence(packet['evidence_path'],packet,lambda:False)
    try:
        for ref in ('f0','f1','f2'):with_evidence.read(ref)
        value=answer(rows);issue=value['issues'][0]
        duplicate=copy.deepcopy(issue);duplicate['patterns']=duplicate['patterns'][1:]
        issue['patterns']=issue['patterns'][:1];value['issues'].append(duplicate)
        cleaned=agent.validate_answer(value,with_evidence)
        assert len(cleaned['issues'])==1 and len(cleaned['issues'][0]['patterns'])==2
        duplicate['patterns'][0]['evidence_refs']=['f2']
        with pytest.raises(ValueError,match='pattern support'):
            agent.validate_answer(value,with_evidence)
        duplicate['patterns'][0]['evidence_refs']=['unread']
        with pytest.raises(ValueError,match='not fully read'):
            agent.validate_answer(value,with_evidence)
    finally:with_evidence.close()


def test_note_metadata_does_not_change_evidence_membership(tmp_path):
    rows,packet=facts(tmp_path);evidence=SummaryEvidence(packet['evidence_path'],packet,lambda:False)
    try:
        evidence.read('f0');evidence.read('f1')
        value=answer(rows);value['issues'][0]['note']='model annotation'
        assert agent.validate_answer(value,evidence)==answer(rows)
        value['issues'][0]['patterns'][0]['evidence_refs']=['f2']
        with pytest.raises(ValueError,match='not fully read'):agent.validate_answer(value,evidence)
    finally:evidence.close()


def test_operation_inventory_is_bounded_and_full_executions_remain_readable(tmp_path):
    from pathlib import Path
    import hashlib
    from perfsage.vnext.summary_evidence import FACT_BYTES
    rows,packet=facts(tmp_path)
    executions=[dict(source_id='execution-'+str(i),reason='saved witness '*100) for i in range(120)]
    operations=[dict(operation_id='op-'+str(i),app_name='App',test_scene_name='Case',
        atom_scene_operation='Launch',target_count=3,baseline_count=1,frame_count_delta=2,
        startup_state_comparison=dict(status='same',counts={'target':120},executions=executions)) for i in range(33)]
    path=Path(packet['evidence_path']);path.write_text('\n'.join(json.dumps(row) for row in
        [dict(record_kind='header',operations=operations),*rows])+'\n',encoding='utf8')
    packet.update(input_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),input_bytes=path.stat().st_size)
    evidence=SummaryEvidence(path,packet,lambda:False)
    try:
        cursor=0;seen=[]
        while cursor is not None:
            page=evidence.operations(cursor)
            assert len(agent._json(page).encode('utf8'))<=FACT_BYTES
            seen.extend(row['operation_id'] for row in page['operations']);cursor=page['next_after']
        assert seen==[row['operation_id'] for row in operations]
        cursor=0;parts=[]
        while cursor is not None:
            page=evidence.operation('op-0',cursor);parts.append(page['operation']);cursor=page['next_part']
        assert 'execution-119' in json.dumps(parts) and len(parts)>1
        assert evidence.header['operations']==operations and not evidence.known
        with pytest.raises(ValueError,match='unavailable'):evidence.operation('invented')
    finally:evidence.close()


def test_review_memberships_keep_exact_saved_groups_and_only_full_reads(tmp_path):
    rows,packet=facts(tmp_path)
    evidence=SummaryEvidence(packet['evidence_path'],packet,lambda:False)
    try:
        assert evidence.read_memberships()==[]
        evidence.read('f1')
        memberships=evidence.read_memberships()
        assert [row['observation_id'] for row in memberships]==['f1']
        for root in memberships[0]['roots']:
            assert root['group_ref']==evidence.statistics.roots[root['ref']]['group_ref']
        assert set(evidence.known)=={'f1'}
    finally:evidence.close()


def test_cancel_during_pending_model_call_closes_evidence_and_releases_capacity(tmp_path,monkeypatch):
    import asyncio
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from langchain_core.language_models.chat_models import BaseChatModel
    import langchain_openai
    from perfsage import native_unit
    from perfsage.codrax_capacity import endpoint_slot
    _,packet=facts(tmp_path)
    started=Event();stopped=Event();model_cancelled=Event()
    class Model(BaseChatModel):
        @property
        def _llm_type(self):return 'pending-cancellation-test'
        def bind_tools(self,*args,**kwargs):return self
        def _generate(self,*args,**kwargs):raise AssertionError('async model required')
        async def _agenerate(self,*args,**kwargs):
            started.set()
            try:await asyncio.sleep(60)
            except asyncio.CancelledError:
                model_cancelled.set();raise
    monkeypatch.setattr(langchain_openai,'ChatOpenAI',lambda **kwargs:Model())
    endpoint=dict(id='fixture',url='https://cancel.invalid/v1/chat/completions',model='fixture',api_key='private')
    with ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(agent.invoke_summary,dict(endpoints=[endpoint]),tmp_path,packet,10,stopped.is_set,task_name='cancel')
        assert started.wait(5)
        stopped.set()
        with pytest.raises(native_unit.NativeUnitCancelled):future.result(timeout=2)
    assert model_cancelled.is_set()
    assert not list(tmp_path.glob('summary-index-*')) and not (tmp_path/'response.json').exists()
    receipt=json.loads((tmp_path/'model-calls.json').read_text('utf8'))
    assert receipt['calls'][0]['status']=='cancelled'
    with endpoint_slot(dict(capacity_key='llm:'+endpoint['url']+'|'+endpoint['model']),2,lambda:False):
        with endpoint_slot(dict(capacity_key='llm:'+endpoint['url']+'|'+endpoint['model']),2,lambda:False):pass


def test_partial_output_keeps_valid_issues_and_reports_incomplete_coverage(tmp_path):
    rows,packet=facts(tmp_path)
    evidence=SummaryEvidence(packet['evidence_path'],packet,lambda:False)
    try:
        for ref in ('f0','f1','f2'):evidence.read(ref)
        value=answer(rows)
        invalid=copy.deepcopy(value['issues'][0]);invalid['root_cause_refs']=['invented']
        value['issues'].append(invalid)
        result,status=agent.partial_answer(value,None,evidence)
        assert status=='partial' and result['issues']==answer(rows)['issues']
        assert '未通过' in result['summary']
        agent.validate_answer(result,evidence)
    finally:evidence.close()


@pytest.mark.parametrize('mode',['repair','exhausted','review','filtered','partial_tool'])
def test_incomplete_responses_follow_bounded_recovery_without_running_partial_tools(tmp_path,monkeypatch,mode):
    from langchain_core.language_models.chat_models import BaseChatModel
    from langchain_core.messages import AIMessage
    from langchain_core.outputs import ChatGeneration, ChatResult
    import langchain_openai
    rows,packet=facts(tmp_path)
    valid=answer(rows)
    read=AIMessage(content='',tool_calls=[dict(name='read_evidence',args={'observation_id':ref},id=ref)
        for ref in ('f0','f1')])
    complete=lambda:AIMessage(content=json.dumps(valid))
    truncated=lambda:AIMessage(content='{"summary":"cut',response_metadata={'finish_reason':'length'})
    if mode=='repair':messages=[read,truncated(),complete(),complete()]
    elif mode=='exhausted':messages=[read,*[truncated() for _ in range(4)]]
    elif mode=='review':messages=[read,complete(),*[truncated() for _ in range(4)]]
    elif mode=='filtered':messages=[read,AIMessage(content='filtered private text',response_metadata={'finish_reason':'content_filter'})]
    else:
        partial=AIMessage(content='',response_metadata={'finish_reason':'length'},
            tool_calls=[dict(name='read_evidence',args={'observation_id':'f2'},id='partial')])
        messages=[read,*[copy.deepcopy(partial) for _ in range(4)]]
    requests=[]
    class Model(BaseChatModel):
        @property
        def _llm_type(self):return 'incomplete-test'
        def bind_tools(self,*args,**kwargs):return self
        def _generate(self,*args,**kwargs):
            requests.append(str(args[0][-1].content))
            return ChatResult(generations=[ChatGeneration(message=messages.pop(0))])
    monkeypatch.setattr(langchain_openai,'ChatOpenAI',lambda **kwargs:Model())
    settings=dict(endpoints=[dict(id='fixture',url='https://model.invalid/v1/chat/completions',model='fixture',api_key='private')])
    result=agent.invoke_summary(settings,tmp_path,packet,60,lambda:False,task_name='incomplete')
    receipt=json.loads((tmp_path/'response.json').read_text('utf-8'))
    rejected=json.loads((tmp_path/'rejected-answer.json').read_text('utf-8'))
    assert rejected['finish_reason']==('content_filter' if mode=='filtered' else 'length')
    assert receipt['model_calls']<=agent.MODEL_CALLS and not messages
    assert [call['arguments']['observation_id'] for call in receipt['tools']]==['f0','f1']
    if mode=='repair':
        assert result['answer']==valid and receipt['correction_rounds']==1
        assert any('精简' in request for request in requests)
    elif mode=='review':
        assert result['answer']['issues']==valid['issues'] and result['synthesis_status']=='partial'
    else:assert result['answer']['issues']==[] and result['synthesis_status']=='unavailable'
    if mode=='filtered':
        assert receipt['model_calls']==2 and receipt['correction_rounds']==0
        assert 'filtered private text' not in (tmp_path/'rejected-answer.json').read_text('utf-8')
