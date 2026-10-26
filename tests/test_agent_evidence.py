import copy
import json

import pytest

from perfsage.workbench.agent_evidence import EvidenceGate
from perfsage.workbench.report_references import ReportReferences
from perfsage.workbench.contracts import WorkbenchError


@pytest.fixture
def bound():
    references=ReportReferences()
    references.register(dict(status='ready',job_id='job-a',excerpts=[dict(excerpt_id='cause-ref',text='布局',anchor='')]),'布局')
    frame=dict(source_id='source-a',observation_id='obs-a',thread_id=7,start_ns=100,end_ns=1000,
        cause_scope=dict(cause_key='mechanism:harmony_dirty_layout',label='脏节点刷新及布局',excerpt_id='cause-ref',
            event_roots=[dict(start_ns='100',end_ns='1000',thread_id=7,name='布局')]))
    payload=dict(hitrace_evidence=dict(schema='cause-event-evidence/1',scope=dict(source_id='source-a',observation_id='obs-a',
        thread_id=7,start_ns='100',end_ns='1000',cause_key='mechanism:harmony_dirty_layout'),
        bindings=[dict(index=0,event_id='e1',start_ns='100',end_ns='1000')],unbound=[],coverage='full',status='ready',events=[
            dict(event_id='e1',parent_id='e0',name='布局',start_ns='100',end_ns='1000',wall_overlap_ns='900'),
            dict(event_id='e2',parent_id='e1',name='组件构建',start_ns='200',end_ns='700',wall_overlap_ns='500')]))
    return EvidenceGate(frame,references),payload


def test_answer_uses_only_tool_event_and_server_fields(bound):
    gate,payload=bound;gate.accept(payload)
    text=gate.render(json.dumps(dict(status='refined',event_ids=['e2'],notes=[])))
    assert '脏节点刷新及布局 [1]' in text and '组件构建' in text and '0.001 ms' in text
    assert 'CPU执行时间' in text and '事件 e2' in text


@pytest.mark.parametrize('answer',[
    dict(status='refined',event_ids=['e999'],notes=[]),
    dict(status='refined',event_ids=['e2'],notes=[],root_cause='IO'),
    dict(status='refined',event_ids=['e2'],notes=[],duration_ms=999),
    dict(status='refined',event_ids=['e2'],notes=[],explanation='根因变成锁竞争'),
    dict(status='conflict',event_ids=[],notes=[]),
    dict(status='insufficient',event_ids=['e2'],notes=[]),
])
def test_model_cannot_invent_evidence_numbers_or_new_direction(bound,answer):
    gate,payload=bound;gate.accept(payload)
    with pytest.raises(WorkbenchError) as error:gate.render(json.dumps(answer))
    assert error.value.code=='invalid_agent_answer'


@pytest.mark.parametrize('change',['source','root_time','orphan','cycle','wall_time','outside_parent'])
def test_tool_evidence_must_match_original_scope_and_ancestry(bound,change):
    gate,payload=bound;v=copy.deepcopy(payload);e=v['hitrace_evidence']
    if change=='source':e['scope']['source_id']='other'
    if change=='root_time':e['bindings'][0]['start_ns']='101'
    if change=='orphan':e['events'][1]['parent_id']='e999'
    if change=='cycle':e['events'][1]['parent_id']='e2'
    if change=='wall_time':e['events'][1]['wall_overlap_ns']='999'
    if change=='outside_parent':e['events'][1].update(start_ns='0',wall_overlap_ns='600')
    with pytest.raises(WorkbenchError) as error:gate.accept(v)
    assert error.value.code=='invalid_agent_evidence'


def test_insufficient_and_partial_are_explicit(bound):
    gate,payload=bound
    assert '本次证据不足' in gate.render('{"status":"insufficient","event_ids":[],"notes":[]}')
    payload['hitrace_evidence']['coverage']='partial';gate.accept(payload)
    assert '部分覆盖' in gate.render('{"status":"refined","event_ids":["e2"],"notes":[]}')


def test_saved_typed_reference_never_falls_back_after_identity_failure():
    from perfsage.workbench.report_cause_index import saved_causes
    reference=dict(schema='native-work-function-ref/1',field='native_frame_work_facts.functions',source_id='A',thread_id=7,id=8)
    marker=dict(thread_id=7,start_ns=100,end_ns=1000,name='布局',source_function_ref=reference)
    finding=dict(source_id='A',native_frame_explanations=[dict(root_cause='布局',root_cause_id='harmony_dirty_layout',trace_markers=[marker])],
        native_frame_work_facts=dict(functions=[dict(id=8,thread_id=7,start_ns=100,end_ns=1000)]))
    assert list(saved_causes(finding))[-1]['event_roots']
    reference['id']=999
    result=list(saved_causes(finding))[-1]
    assert not result['event_roots'] and result['roots_incomplete']
