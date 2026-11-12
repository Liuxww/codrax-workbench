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
