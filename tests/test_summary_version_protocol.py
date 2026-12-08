"""Offline provider wire and real LangChain graph regression coverage."""
import asyncio
import hashlib
import json
from time import monotonic

import httpx
import pytest

from perfsage.vnext import summary_agent as agent
from perfsage.vnext.summary_evidence import SummaryEvidence
from test_summary_investigation import facts, answer


def summaries(selected):
    return [dict(operation_id='large',status='succeeded',synthesis=selected,
        operation={'name':'operation'},auxiliary_statistics={'text':'x'*4500},
        execution_coverage={'text':'y'*4500},
        frame_results=[{'answer_markdown':'z'*8000} for _ in range(4)],
        codrax_investigations=[{'investigation_id':'saved','status':'succeeded','answer':'c'*5000}]),
        dict(operation_id='small',status='succeeded',synthesis=selected,
             frame_results=[{'answer_markdown':'q'*10000}])]


def test_summary_pages_pack_losslessly_with_existing_byte_and_cancel_bounds():
    rows=summaries({})
    pages=agent._operation_summary_pages(rows[0],lambda:None)
    original=list(agent._fragments(dict(record_kind='operation_summary',**rows[0]),19488,lambda:None))
    assert [part for page in pages for part in page]==original
    assert len(pages)<len(original)
    for page in pages:
        assert len(agent._json(dict(summary=page,next_part=999,scope=agent._SUMMARY_PAGE_SCOPE)).encode('utf8'))<=20000
    def cancelled():raise RuntimeError('cancelled')
    with pytest.raises(RuntimeError,match='cancelled'):
        agent._operation_summary_pages(rows[0],cancelled)


def test_summary_pages_bound_escaped_unicode_single_leaf_tool_json():
    text='"\\中\n'*15000
    row=dict(operation_id='escaped',status='succeeded',frame_results=[dict(answer_markdown=text)])
    pages=agent._operation_summary_pages(row,lambda:None)
    fragments=[part for page in pages for part in page]
    assert all(isinstance(part,dict) for part in fragments)
    assert ''.join(part['value'] for part in fragments if part.get('path')==['frame_results',0,'answer_markdown'])==text
    for index,page in enumerate(pages):
        result=dict(summary=page,next_part=index+1 if index+1<len(pages) else None,scope=agent._SUMMARY_PAGE_SCOPE)
        assert len(agent._json(result).encode('utf8'))<=20000


def test_operation_comparison_skill_is_scoped_and_part_of_comparison_policy(tmp_path,monkeypatch):
    assert agent._has_operation_comparison(dict(analysis_task='operation_degradation_comparison',
                                                operation=dict(has_baseline=True)))
    assert not agent._has_operation_comparison(dict(analysis_task='operation_jank_summary'))
    assert not agent._has_operation_comparison(dict(analysis_task='version_investigation_summary',has_baseline=True))
    default = agent.policy_identity()
    comparison = agent.policy_identity(comparison=True)
    version = agent.policy_identity(version=True)
    guide = tmp_path/'operation-comparison.md'
    guide.write_text('different comparison policy','utf8')
    monkeypatch.setattr(agent,'OPERATION_COMPARISON_GUIDE',guide)
    assert agent.policy_identity() == default
    assert agent.policy_identity(version=True) == version
    assert agent.policy_identity(comparison=True) != comparison


@pytest.mark.parametrize('incomplete',[None,'control_text','length'])
@pytest.mark.parametrize('empty_synthesis',[False,True])
@pytest.mark.parametrize('two_step',[False,True])
def test_version_real_graph_wire_reads_all_then_isolates_json_finalization(tmp_path,monkeypatch,incomplete,empty_synthesis,two_step):
    rows,packet=facts(tmp_path)
    selected=answer(rows)
    packet.update(analysis_task='version_investigation_summary',summary_from_operations_only=True,
                  operation_summaries=summaries(selected),version_two_step=two_step)
    if empty_synthesis:
        for index,row in enumerate(rows):row['operation_id']='large' if index<2 else 'small'
        path=tmp_path/'facts.jsonl'
        path.write_text('\n'.join(json.dumps(row,ensure_ascii=False) for row in [dict(record_kind='header'),*rows])+'\n','utf8')
        packet.update(input_bytes=path.stat().st_size,input_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        for summary in packet['operation_summaries']:
            summary['synthesis']={}
            for index,result in enumerate(summary['frame_results']):
                frame=rows[index%2] if summary['operation_id']=='large' else rows[2]
                result.update(status='succeeded',target_frame={k:frame[k] for k in
                    ('observation_id','source_id','side','thread_id','start_ns','end_ns','operation_id')},baseline_frames=[])
    expected={'f0','f1','f2'} if empty_synthesis else {'f0','f1'}
    pending=[(row['operation_id'],part) for row in packet['operation_summaries']
             for part in range(len(agent._operation_summary_pages(row,lambda:None)))]
    assert len(pending)<=5  # two complete operations under the unchanged ten-call budget
    requests=[];sent_incomplete=False
    original=httpx.AsyncClient
    class Scan:
        def scan(self, frame, check, offset_ms, duration_ms):
            assert frame['observation_id']=='f0'
            return dict(frames=[],start_ns=frame['start_ns'],end_ns=frame['end_ns'],counts=dict(jank=1))
    evidence=SummaryEvidence(packet['evidence_path'],packet,lambda:None,scans=Scan() if two_step else None)
    def handler(request):
        nonlocal sent_incomplete
        payload=json.loads(request.content);requests.append(payload)
        if pending:
            assert payload.get('tools'), 'material must finish before finalization'
            tools={item['function']['name'] for item in payload['tools']}
            assert tools==({'list_operations','read_operation_summary','scan_operation_frames'} if two_step
                           else {'list_operations','read_operation_summary'})
            op,part=pending.pop(0)
            if op=='large':
                assert not evidence.known, 'partial summary pages cannot admit citations'
            message=dict(role='assistant',content=None,tool_calls=[dict(id='call'+str(len(requests)),type='function',
                function=dict(name='read_operation_summary',arguments=json.dumps(dict(operation_id=op,part=part))))])
            finish='tool_calls'
        elif two_step and not evidence.scan_used:
            assert {item['function']['name'] for item in payload['tools']}=={'scan_operation_frames'}
            message=dict(role='assistant',content=None,tool_calls=[dict(id='supplement',type='function',
                function=dict(name='scan_operation_frames',arguments=json.dumps(dict(observation_id='f0'))))])
            finish='tool_calls'
        elif incomplete and not sent_incomplete and (incomplete!='length' or payload.get('response_format')):
            sent_incomplete=True
            if incomplete=='length':
                message=dict(role='assistant',content='{"summary":"TRUNCATED_SENTINEL')
                finish='length'
            else:
                message=dict(role='assistant',content='\n\n<｜｜DSML｜｜ calls><｜｜DSML｜｜ invoke name="read_operation_summary">DO NOT EXECUTE</｜｜DSML｜｜ invoke></｜｜DSML｜｜ calls>')
                finish='stop'
        else:
            assert set(evidence.known)==expected
            if empty_synthesis:
                assert all(v['fact_view']=='saved_operation_result' for v in evidence.known.values())
                assert not evidence.read_parts  # Native full evidence was never delivered.
            message=dict(role='assistant',content=json.dumps(selected,ensure_ascii=False));finish='stop'
        return httpx.Response(200,json=dict(id='offline',object='chat.completion',created=0,model='deepseek-flash',
            choices=[dict(index=0,message=message,finish_reason=finish)],usage=dict(prompt_tokens=1,completion_tokens=1,total_tokens=2)))
    class OfflineClient(original):
        def __init__(self,**kwargs):super().__init__(transport=httpx.MockTransport(handler),**kwargs)
    monkeypatch.setattr(httpx,'AsyncClient',OfflineClient)
    settings=dict(endpoints=[dict(id='offline',url='https://offline.invalid/chat/completions',api_key='offline',model='deepseek-flash')])
    try:
        value,receipt=asyncio.run(agent.run_agent(settings,evidence,packet,lambda:None,monotonic()+60,tmp_path))
    finally:evidence.close()
    assert value==selected and receipt['final_evidence_review']
    assert len(requests)<=agent.MODEL_CALLS==10
    assert len(receipt['tools'])==sum(len(agent._operation_summary_pages(row,lambda:None)) for row in packet['operation_summaries'])+two_step
    assert [call['tool'] for call in receipt['tools'] if call['tool']!='read_operation_summary']==(
        ['scan_operation_frames'] if two_step else [])
    final=[p for p in requests if not p.get('tools')]
    assert final
    for payload in final:
        guide='从操作总结提炼主要变化' if two_step else '正文以 frame_results 中 Codrax 的 answer_markdown 为主要调查结论'
        assert guide in payload['messages'][0]['content']
        assert '# 双版本操作总结技能' not in payload['messages'][0]['content']
        assert payload['response_format']=={'type':'json_object'} and payload['tool_choice']=='none'
        assert [m['role'] for m in payload['messages']]==['system','user']
        assert not any('tool_calls' in m or 'tool_call_id' in m for m in payload['messages'])
        data=json.loads(payload['messages'][1]['content'])
        assert data['delivered_data'] and set(data['citable_evidence'])==expected
        if two_step:assert data['scan_observations'][0]['anchor']=='f0'
    if incomplete:
        rejected=json.loads((tmp_path/'rejected-answer.json').read_text('utf8'))
        assert receipt['correction_rounds']==1
        if incomplete=='length':
            assert rejected['finish_reason']=='length'
            assert any(agent.TRUNCATED_JSON_FEEDBACK in json.loads(payload['messages'][1]['content'])['validation_feedback']
                       for payload in final if json.loads(payload['messages'][1]['content']).get('validation_feedback'))
            assert all('TRUNCATED_SENTINEL' not in str(payload['messages']) for payload in final)
            assert any(call['status']=='truncated' for call in receipt['model_timings'])
        else:
            assert 'provider_control_markup' in rejected['error']


@pytest.mark.parametrize('field,value',[('side','baseline'),('source_id','wrong'),('thread_id',999),('start_ns',-1),
    ('end_ns',0),('operation_id','other'),('observation_id','unknown')])
def test_operation_result_receipt_excludes_only_mismatched_evidence(tmp_path,field,value):
    rows,packet=facts(tmp_path)
    frame={k:rows[0][k] for k in ('observation_id','source_id','side','thread_id','start_ns','end_ns')}
    frame['operation_id']='op'
    rows[0]['operation_id']='op'
    path=tmp_path/'facts.jsonl'
    path.write_text('\n'.join(json.dumps(row) for row in [dict(record_kind='header'),*rows])+'\n','utf8')
    packet.update(input_bytes=path.stat().st_size,input_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    bad=dict(frame,**{field:value})
    evidence=SummaryEvidence(path,packet,lambda:None)
    try:
        gaps=evidence.reuse_operation_result(dict(status='partial',operation_id='op',frame_results=[
            dict(status='partial',answer_markdown='saved Codrax answer',target_frame=frame,baseline_frames=[]),
            dict(status='succeeded',answer_markdown='saved Codrax answer',target_frame=bad,baseline_frames=[])]))
        assert set(evidence.known)=={'f0'}
        assert len(gaps)==1 and gaps[0]['reason'] in ('observation_unavailable','frame_scope_mismatch')
        evidence.read_core('f0');prior=dict(evidence.known['f0'])
        evidence.reuse_operation_result(dict(status='succeeded',operation_id='op',frame_results=[
            dict(status='succeeded',answer_markdown='saved Codrax answer',target_frame=frame,baseline_frames=[])]))
        assert evidence.known['f0']==prior
    finally:evidence.close()


@pytest.mark.parametrize('status,text',[('failed','saved answer'),('succeeded',''),('succeeded',None)])
def test_unfinished_or_empty_operation_frame_result_is_not_read_evidence(tmp_path,status,text):
    _,packet=facts(tmp_path)
    evidence=SummaryEvidence(packet['evidence_path'],packet,lambda:None)
    try:
        evidence.reuse_operation_result(dict(status='succeeded',operation_id='op',frame_results=[
            dict(status=status,answer_markdown=text,target_frame={'observation_id':'f0'})]))
        assert evidence.known=={}
    finally:evidence.close()
