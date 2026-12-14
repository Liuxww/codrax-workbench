"""Evidence membership, real LangChain tool loops and native context integration."""
import copy
import hashlib
import json
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext import summary_agent as agent
from perfsage.vnext.summary_evidence import SummaryEvidence
from perfsage.vnext.version_summary import _frame


def test_codrax_reference_selection_requires_bound_trace_thread_and_window(tmp_path):
    from perfsage.vnext.summary_investigation_json import read_frame_selections

    clips = [dict(side=side, source_id=side, path=str(tmp_path / (side + '.ftrace')),
                  export_start_ns=0, export_end_ns=1000,
                  export_receipt=dict(complete=True, start_ns=0, end_ns=1000))
             for side in ('target', 'baseline')]
    target = dict(observation_id='target-frame', source_id='target', thread_id=9,
                  vsync_id=13, start_ns=50, end_ns=200)
    baseline = dict(id='b', vsync=27, tid=11, start_ns=300, end_ns=400)
    payload = dict(status='reference_only', selected_id='b',
                   target=dict(vsync=13, tid=9, start_ns=100, end_ns=200),
                   candidates=[dict(frame=baseline)])
    comparison = {key:dict(path=clip['path'], view='window_stats', pid=frame['tid'],
                           time_start=frame['start_ns']/1e9, time_end=frame['end_ns']/1e9)
                  for key,clip,frame in (('current', clips[0], payload['target']),
                                         ('baseline', clips[1], baseline))}
    payload['investigation'] = dict(comparison=comparison)
    blob = tmp_path / '.codrax' / 'blob' / 'run' / 'trace-frame-selection-result.json'
    blob.parent.mkdir(parents=True)
    blob.write_text(json.dumps(payload), encoding='utf8')
    selection = read_frame_selections(tmp_path, clips, [target])['target-frame']
    assert selection['status'] == 'reference_only'
    assert selection['baseline'] == dict(source_id='baseline', vsync_id=27, thread_id=11,
                                         start_ns=300, end_ns=400)
    for change in (dict(source_id='other'), dict(thread_id=10), dict(end_ns=201), dict(start_ns=101)):
        assert read_frame_selections(tmp_path, clips, [dict(target, **change)]) == {}
    comparison['baseline']['path'] = clips[0]['path']
    blob.write_text(json.dumps(payload), encoding='utf8')
    assert read_frame_selections(tmp_path, clips, [target]) == {}


def test_operation_json_request_hard_deadline_cancels_inflight_response(monkeypatch):
    import asyncio
    import langchain_openai

    cancelled=[]
    class Model:
        def bind(self,**kwargs):return self
        async def ainvoke(self,messages):
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.append(True)

    monkeypatch.setattr(langchain_openai,'ChatOpenAI',lambda **kwargs:Model())
    settings=dict(endpoints=[dict(url='https://invalid.test/v1/chat/completions',api_key='fake',model='fake')])
    with pytest.raises(TimeoutError,match='deadline exceeded'):
        asyncio.run(agent.request_operation_json(settings,'test',{},lambda:None,max_tokens=8,request_seconds=.02))
    assert cancelled==[True]


def test_six_summary_requests_can_reach_the_same_model(tmp_path,monkeypatch):
    import asyncio
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from types import SimpleNamespace
    import langchain_openai

    entered=Barrier(6,timeout=15)
    class Model:
        def bind(self,**kwargs):return self
        async def ainvoke(self,messages):
            entered.wait()
            return SimpleNamespace(content='{}')

    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path))
    monkeypatch.setattr(langchain_openai,'ChatOpenAI',lambda **kwargs:Model())
    settings=dict(endpoints=[dict(url='https://invalid.test/v1/chat/completions',api_key='fake',model='fake')])
    def request(_):
        return asyncio.run(agent.request_report_json(settings,'test',{},lambda:None,max_tokens=8))
    with ThreadPoolExecutor(max_workers=6) as pool:
        assert list(pool.map(request,range(6)))==[{}]*6


def facts(tmp_path, *, large=False):
    rows=[]
    for i, name in enumerate(('布局高负载', '布局高负载', 'GC执行')):
        row=dict(observation_id='f'+str(i), source_id='s',side='target',thread_id=10,
            start_ns=i*1000000000,end_ns=i*1000000000+50000000,metric_kind='jank',count=1,
            scope=dict(application='App',test_case_name='Case',operation_name='点击' if i==0 else '滚动'),
            frame_card=dict(target=dict(vsync_id=100+i,analysis_results=[dict(root_cause=name,
                root_cause_id='function_load',function='Layout' if i<2 else 'GC',impact_duration_ns=30000000)],
                summary_context=dict(input_coverage='unknown',events=[dict(name='ACTION_UP',relation='before')] if i==0 else []))))
        rows.append(_frame(row))
    if large:
        rows[0]['conclusions'][0]['evidence']='长证据'*30000
    path=tmp_path/'facts.jsonl'
    path.write_text('\n'.join(json.dumps(row,ensure_ascii=False) for row in [dict(record_kind='header'),*rows])+'\n','utf-8')
    packet=dict(evidence_path=str(path),input_bytes=path.stat().st_size,input_record_count=4,
        input_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),analysis_task='operation_jank_summary',
        operation=dict(has_baseline=False,target_count=3))
    return rows,packet


def answer(rows):
    return dict(summary='布局负载既出现在点击后的帧，也出现在未观测到交互的窗口；GC为另一种机制。',
        summary_evidence_refs=['f0','f1'],highlights=[dict(text='相同根因呈现不同情境',evidence_refs=['f0','f1'])],
        issues=[dict(priority='P1',title='模型标题',detail='两类情境需要分别验证。',recommendation='核对布局触发路径。',
            root_cause_refs=[rows[0]['conclusions'][0]['root_cause_ref']],evidence_refs=['f0','f1'],patterns=[
                dict(name='点击后的样本',finding='存在先于帧的点击事件，不证明因果。',evidence_refs=['f0'],
                    counterevidence_refs=['f1'],uncertainty='另一样本未见交互，不能统一解释为点击触发。'),
                dict(name='未观测交互的样本',finding='保存窗口未观测到交互标记。',evidence_refs=['f1'],
                    counterevidence_refs=['f0'],uncertainty='输入覆盖未知，不能判定无操作。')])],
        other_issues='GC需另查证。',limitations='已读样本范围。')


def test_summary_agent_pages_historical_codrax_receipt_without_dispatch(tmp_path, monkeypatch):
    import langchain_openai
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage
    from perfsage.vnext.summary_codrax import CodraxSummaryInvestigations

    rows, packet = facts(tmp_path)
    packet['summary_architecture'] = 'langchain-codrax-cooperation/1'
    report = tmp_path / 'historical.md'
    report.write_text('历史首段\n' * 5000 + '历史末段', encoding='utf8')
    receipt = dict(status='succeeded', investigation_id='archived', operation_ids=['op'],
                   report=dict(markdown_path=str(report)), source_errors=[])
    packet['operation']['operation_id'] = 'op'
    packet['codrax_preflight'] = receipt
    investigations = CodraxSummaryInvestigations(
        tmp_path, dict(config={}), packet['evidence_path'], [packet['operation']], [], lambda: False)
    investigations.cooperative = True

    def unexpected_dispatch(*args, **kwargs):
        pytest.fail('summary attempted to dispatch a saved investigation')

    monkeypatch.setattr(investigations, 'investigate', unexpected_dispatch)
    observed = set()

    class Model(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            observed.update(tool.name for tool in tools)
            return self

    first_page = investigations.page(receipt)
    assert first_page['next_part'] == 1
    tool_calls = [dict(name='read_codrax_analysis', args=dict(investigation_id='archived', part=1), id='receipt')]
    tool_calls.extend(dict(name='read_evidence', args=dict(observation_id=ref), id=ref) for ref in ('f0', 'f1'))
    responses = [
        AIMessage(content='', tool_calls=tool_calls),
        AIMessage(content=json.dumps(answer(rows), ensure_ascii=False)),
        AIMessage(content='{"amendments":[]}'),
    ]
    monkeypatch.setattr(langchain_openai, 'ChatOpenAI', lambda **kwargs: Model(responses=responses))
    settings = dict(endpoints=[dict(id='fake', url='https://example.invalid/v1/chat/completions',
                                    api_key='test', model='fake')])
    result = agent.invoke_summary(settings, tmp_path, packet, 60, lambda: False,
                                  task_name='saved receipt', investigations=investigations)

    assert 'read_codrax_analysis' in observed
    assert not {'investigate_operation', 'screen_operation'}.intersection(observed)
    assert result['codrax_investigations'] == [receipt]
    assert result['synthesis_status'] == 'complete'
    saved = json.loads((tmp_path / 'response.json').read_text('utf8'))
    pages = [entry['result'] for entry in saved['tools'] if entry['tool'] == 'read_codrax_analysis']
    assert pages == [first_page, investigations.page(receipt, 1)]


@pytest.mark.parametrize('complete',[True,False])
def test_unpaired_inventory_exposes_full_group_counts_and_baseline_coverage(tmp_path,complete):
    from perfsage.vnext.summary_statistics import cause_ref
    rows,packet=facts(tmp_path)
    rows[1]['side']='baseline'
    if complete:
        cause=rows[1]['conclusions'][0]
        cause['thread_name']='baseline-thread'  # Same native group, different variant.
        cause['root_cause_ref']=cause_ref(cause)
    else:rows[1]['conclusions']=[]
    path=Path(packet['evidence_path'])
    path.write_text('\n'.join(json.dumps(row,ensure_ascii=False) for row in [dict(record_kind='header'),*rows])+'\n','utf-8')
    packet.update(input_bytes=path.stat().st_size,input_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        operation=dict(has_baseline=True,baseline_count=1,target_count=2))
    evidence=SummaryEvidence(path,packet,lambda:False)
    try:
        groups=evidence.groups()['groups']
        layout=next(g for g in groups if g['root_cause_refs']==[rows[0]['conclusions'][0]['root_cause_ref']])
        assert layout['statistics']['baseline_frames']==0
        assert layout['group_statistics']['baseline_frames']==(1 if complete else 0)
        gc=next(g for g in groups if g['functions']==['GC'])
        assert (gc['group_statistics']['target_frames'],gc['group_statistics']['baseline_frames'])==(1,0)
        assert evidence.statistics.baseline_coverage()['complete'] is complete
        assert evidence.statistics.matching()['matched_frames']==0
    finally:evidence.close()


@pytest.mark.parametrize('baseline_status',['jank','normal','unknown'])
def test_paired_summary_preserves_baseline_status_and_both_evidence_paths(baseline_status):
    cause=dict(root_cause='目标函数负载',root_cause_id='function_load',function='work',impact_duration_ns=30000000)
    page=dict(target=dict(analysis_results=[cause]),baseline_match=dict(matched=True),
        baseline=dict(frame_status=baseline_status,analysis_results=[dict(cause,root_cause='基线函数负载')]),
        difference_results=[dict(root_cause='额外执行',impact_duration_ns=10000000)])
    row=_frame(dict(observation_id='target',side='target',source_id='s',thread_id=1,
        start_ns=0,end_ns=50000000,metric_kind='jank',frame_card=page))
    assert row['comparison']['matched'] is True
    assert row['baseline']['frame_status']==baseline_status
    assert row['baseline']['analysis_results'][0]['root_cause']=='基线函数负载'
    assert row['difference_results'][0]['root_cause']=='额外执行'


def test_same_root_contexts_and_counterexamples_survive_projection(tmp_path):
    rows,packet=facts(tmp_path)
    with_evidence=SummaryEvidence(packet['evidence_path'],packet,lambda:False)
    try:
        with_evidence.read('f0');with_evidence.read('f1')
        value=answer(rows)
        agent.validate_answer(value,with_evidence)
        display=agent.project_answer(value,with_evidence,packet)
        assert display['summary']==value['summary']  # Never replace synthesis with a cause list.
        assert display['issues'][0]['title']=='布局高负载'
        assert len(display['issues'][0]['patterns'])==2
        assert display['issues'][0]['statistics']['target_frames']==2
        assert 'Vsync ID 101' in display['issues'][0]['patterns'][0]['counterevidence_labels'][0]
        from perfsage.vnext.summary_llm import render_saved_summary
        report=render_saved_summary(tmp_path,display,with_evidence.known)
        html=Path(report['html_path']).read_text('utf-8')
        assert '点击后的样本' in html and '未观测交互的样本' in html and '不能判定无操作' in html
    finally:
        with_evidence.close()


def test_discovered_but_unread_or_incompletely_read_evidence_is_rejected(tmp_path):
    rows,packet=facts(tmp_path,large=True)
    evidence=SummaryEvidence(packet['evidence_path'],packet,lambda:False)
    try:
        assert len(evidence.query()['facts'])==3
        evidence.read('f1')
        first=evidence.read('f0')
        assert first['next_part'] is not None and not first['fully_read']
        assert [row['observation_id'] for row in evidence.read_memberships()]==['f1']
        with pytest.raises(ValueError,match='not fully read'):
            agent.validate_answer(answer(rows),evidence)
        for part in range(1,first['total_parts']):evidence.read('f0',part)
        agent.validate_answer(answer(rows),evidence)
        assert len(evidence.read_parts['f0'])==first['total_parts']
        assert {row['observation_id'] for row in evidence.read_memberships()}=={'f0','f1'}
    finally:evidence.close()
    assert not list(tmp_path.glob('summary-index-*'))


def test_wrong_root_and_pattern_memberships_rejected(tmp_path):
    rows,packet=facts(tmp_path)
    evidence=SummaryEvidence(packet['evidence_path'],packet,lambda:False)
    try:
        for i in range(3):evidence.read('f'+str(i))
        wrong=answer(rows);wrong['issues'][0]['root_cause_refs']=[rows[2]['conclusions'][0]['root_cause_ref']]
        with pytest.raises(ValueError,match='belong'):
            agent.validate_answer(wrong,evidence,version=True)
        wrong=answer(rows);wrong['issues'][0]['patterns'][0]['evidence_refs']=['f2']
        with pytest.raises(ValueError,match='belong'):
            agent.validate_answer(wrong,evidence)
    finally:evidence.close()


@pytest.mark.parametrize('version',[False,True])
def test_extra_issue_fields_are_removed_without_relaxing_required_types(tmp_path,version):
    rows,packet=facts(tmp_path)
    evidence=SummaryEvidence(packet['evidence_path'],packet,lambda:False)
    try:
        evidence.read('f0');evidence.read('f1')
        value=answer(rows)
        value['issues'][0]['limitations']='仅已读样本。'
        cleaned=agent.validate_answer(value,evidence,version=version)
        assert 'limitations' not in cleaned['issues'][0]
        assert cleaned['limitations']==value['limitations']
        assert cleaned['issues'][0]['root_cause_refs']==value['issues'][0]['root_cause_refs']
        for key,extra in [('limitations',{}),('statistics',{'target_frames':999}),('unknown','text')]:
            wrong=copy.deepcopy(value);wrong['issues'][0][key]=extra
            assert key not in agent.validate_answer(wrong,evidence,version=version)['issues'][0]
        wrong=copy.deepcopy(value);wrong['issues'][0]['evidence_refs']='f0'
        with pytest.raises(ValueError,match='summary structure'):
            agent.validate_answer(wrong,evidence,version=version)
    finally:evidence.close()


def test_version_roots_can_be_supported_by_fully_read_pattern_frames(tmp_path):
    rows,packet=facts(tmp_path)
    evidence=SummaryEvidence(packet['evidence_path'],packet,lambda:False)
    try:
        for ref in ('f0','f1','f2'):evidence.read(ref)
        value=answer(rows)
        value['issues'][0]['root_cause_refs'].append(rows[2]['conclusions'][0]['root_cause_ref'])
        value['issues'][0]['patterns'].append(dict(name='另一机制',finding='GC执行。',
            evidence_refs=['f2'],counterevidence_refs=[],uncertainty='仅已读样本。'))
        agent.validate_answer(value,evidence,version=True)
        wrong=copy.deepcopy(value)
        wrong['issues'][0]['patterns'].pop()
        with pytest.raises(ValueError,match='belong') as error:
            agent.validate_answer(wrong,evidence,version=True)
        assert rows[2]['conclusions'][0]['root_cause_ref'] in str(error.value)
        assert 'f2' in str(error.value)
        # A counterexample alone must never supply a missing root's support.
        wrong['issues'][0]['patterns'][0]['counterevidence_refs']=['f2']
        with pytest.raises(ValueError,match='belong'):
            agent.validate_answer(wrong,evidence,version=True)
        evidence.known.pop('f2')
        with pytest.raises(ValueError,match='not fully read'):
            agent.validate_answer(value,evidence,version=True)
    finally:evidence.close()


def test_mixed_operation_issue_feedback_identifies_separate_saved_groups(tmp_path):
    rows,packet=facts(tmp_path)
    evidence=SummaryEvidence(packet['evidence_path'],packet,lambda:False)
    try:
        for i in range(3):evidence.read('f'+str(i))
        wrong=answer(rows)
        roots=[rows[i]['conclusions'][0]['root_cause_ref'] for i in (0,2)]
        wrong['issues'][0].update(root_cause_refs=roots,evidence_refs=['f0','f1','f2'])
        with pytest.raises(ValueError,match='split these issues by saved group') as error:
            agent.validate_answer(wrong,evidence)
        assert all(ref in str(error.value) for ref in roots)
        assert all(evidence.statistics.roots[ref]['group_ref'] in str(error.value) for ref in roots)
    finally:evidence.close()


def test_other_problem_context_can_support_comparison_without_changing_root_statistics(tmp_path):
    rows,packet=facts(tmp_path)
    evidence=SummaryEvidence(packet['evidence_path'],packet,lambda:False)
    try:
        for ref in ('f0','f1','f2'):evidence.read(ref)
        value=answer(rows)
        value['issues'][0]['patterns'][0]['evidence_refs']=['f0','f2']
        agent.validate_answer(value,evidence)
        display=agent.project_answer(value,evidence,packet)
        pattern=display['issues'][0]['patterns'][0]
        assert len(pattern['evidence_labels'])==1 and 'Vsync ID 100' in pattern['evidence_labels'][0]
        assert len(pattern['context_evidence_labels'])==1 and 'Vsync ID 102' in pattern['context_evidence_labels'][0]
        assert display['issues'][0]['statistics']['target_frames']==2
    finally:evidence.close()


def test_schema_reports_shape_limits_after_discarding_model_owned_statistics(tmp_path):
    rows,packet=facts(tmp_path)
    evidence=SummaryEvidence(packet['evidence_path'],packet,lambda:False)
    try:
        evidence.read('f0');evidence.read('f1')
        value=answer(rows);value['summary']='过长'*300
        value['issues']=[copy.deepcopy(value['issues'][0]) for _ in range(6)]
        value['issues'][0]['statistics']={'target_frames':999}
        with pytest.raises(ValueError) as error:agent.validate_answer(value,evidence,version=True)
        assert all(key in str(error.value) for key in ('summary','issues'))
        assert 'statistics' not in str(error.value)
    finally:evidence.close()


def test_input_integrity_cancellation_and_cleanup(tmp_path):
    rows,packet=facts(tmp_path)
    with pytest.raises(ValueError,match='integrity'):
        SummaryEvidence(packet['evidence_path'],dict(packet,input_bytes=1),lambda:False)
    assert not list(tmp_path.glob('summary-index-*'))
    def cancelled():raise native_unit.NativeUnitCancelled('cancelled')
    with pytest.raises(native_unit.NativeUnitCancelled):
        SummaryEvidence(packet['evidence_path'],packet,cancelled)
    assert not list(tmp_path.glob('summary-index-*'))


def test_large_coverage_header_is_losslessly_paged_and_does_not_admit_frame_citations(tmp_path):
    rows,packet=facts(tmp_path)
    path=Path(packet['evidence_path'])
    data=[json.loads(line) for line in path.read_text('utf-8').splitlines()]
    notes='覆盖未知，必须核对。'*4000
    data[0]['coverage']=dict(notes=notes)
    path.write_text('\n'.join(json.dumps(row,ensure_ascii=False) for row in data)+'\n','utf-8')
    packet.update(input_bytes=path.stat().st_size,input_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    evidence=SummaryEvidence(path,packet,lambda:False)
    try:
        part=0;pieces=[]
        while part is not None:
            result=evidence.metadata(part)
            fragment=result['metadata']
            if fragment.get('path')==['header','coverage','notes']:
                pieces.append(fragment['value'])
            assert len(json.dumps(result,ensure_ascii=False).encode('utf-8'))<21000
            part=result['next_part']
        assert ''.join(pieces)==notes and evidence.known=={}
    finally:evidence.close()


@pytest.mark.parametrize('invalid', ['citation','length','limitations'])
@pytest.mark.parametrize('comparison', [False,True])
def test_actual_langchain_loop_reads_evidence_and_repairs_bad_citation(tmp_path,monkeypatch,invalid,comparison):
    from langchain_core.language_models.chat_models import BaseChatModel
    from langchain_core.messages import AIMessage
    from langchain_core.outputs import ChatGeneration,ChatResult
    import langchain_openai
    rows,packet=facts(tmp_path)
    if comparison:
        packet['analysis_task']='operation_degradation_comparison'
        packet['operation'].update(has_baseline=True,baseline_count=0)
    valid=answer(rows)
    wrong=copy.deepcopy(valid)
    if invalid=='citation':wrong['summary_evidence_refs']=['invented']
    elif invalid=='length':wrong['summary']='过长摘要'*200
    else:wrong['issues'][0]['limitations']='仅已读样本。'
    candidate=copy.deepcopy(valid);candidate['summary']='所有窗口均由点击触发。'
    messages=[AIMessage(content='',tool_calls=[dict(name='query_facts',args={},id='q')]),
        AIMessage(content='',tool_calls=[dict(name='read_evidence',args={'observation_id':ref},id=ref) for ref in ('f0','f1')]),
        AIMessage(content=json.dumps(wrong)),AIMessage(content=json.dumps(candidate)),AIMessage(content=json.dumps(valid))]
    if invalid=='limitations':messages.pop(3)  # Valid prose needs review, no correction call.
    requests=[]; system_prompts=[]
    class Model(BaseChatModel):
        @property
        def _llm_type(self):return 'summary-test'
        def bind_tools(self,tools,**kwargs):return self
        def _generate(self,*args,**kwargs):
            requests.append(args[0][-1].content)
            system_prompts.append(args[0][0].content)
            return ChatResult(generations=[ChatGeneration(message=messages.pop(0))])
    monkeypatch.setattr(langchain_openai,'ChatOpenAI',lambda **kwargs:Model())
    settings=dict(endpoints=[dict(id='fixture',url='https://model.invalid/v1/chat/completions',model='fixture',api_key='private')])
    result=agent.invoke_summary(settings,tmp_path,packet,30,lambda:False,task_name='loop-test')
    assert ('# 双版本操作总结技能' in system_prompts[0]) == comparison
    if comparison:
        assert '同一用例和相同执行 ID' in system_prompts[0]
        assert '保留每个已确认的可比阶段' in system_prompts[0]
    assert result['answer']==valid and result['display_answer']['summary']==valid['summary']
    receipt=json.loads((tmp_path/'response.json').read_text('utf-8'))
    count=4 if invalid=='limitations' else 5
    assert receipt['model_calls']==count and receipt['final_evidence_review'] is True
    timings=json.loads((tmp_path/'model-calls.json').read_text('utf-8'))['calls']
    assert receipt['model_timings']==timings
    assert [row['call'] for row in timings]==list(range(1,count+1))
    assert all(row['status']=='succeeded' and row['elapsed_seconds']>=0 for row in timings)
    assert timings[-1]['phase']=='review'
    assert '最后进行一次事实复核' in requests[-1]
    assert 'operation_identity' in requests[-1] and '布局高负载' in requests[-1]
    review=json.loads((tmp_path/'review-candidate.json').read_text('utf-8'))
    assert review['answer']==(valid if invalid=='limitations' else candidate)
    if invalid=='limitations':assert not (tmp_path/'rejected-answer.json').exists()
    assert {row['observation_id'] for row in review['read_memberships']}=={'f0','f1'}
    assert [call['tool'] for call in receipt['tools']]==['query_facts','read_evidence','read_evidence']
    assert 'private' not in (tmp_path/'request.json').read_text('utf-8')


@pytest.mark.parametrize('error_type',[RuntimeError,TimeoutError,native_unit.NativeUnitCancelled])
@pytest.mark.parametrize('timing_write_failure',[False,True])
def test_model_call_failure_records_duration_and_preserves_exception(tmp_path,monkeypatch,error_type,timing_write_failure):
    from langchain_core.language_models.chat_models import BaseChatModel
    import langchain_openai
    rows,packet=facts(tmp_path)
    class Model(BaseChatModel):
        @property
        def _llm_type(self):return 'failing-summary-test'
        def bind_tools(self,tools,**kwargs):return self
        def _generate(self,*args,**kwargs):raise error_type('injected model failure')
    monkeypatch.setattr(langchain_openai,'ChatOpenAI',lambda **kwargs:Model())
    if timing_write_failure:
        write=agent.atomic_json
        def fail_timing(path,*args,**kwargs):
            if Path(path).name=='model-calls.json':raise OSError('timing receipt unavailable')
            return write(path,*args,**kwargs)
        monkeypatch.setattr(agent,'atomic_json',fail_timing)
    settings=dict(endpoints=[dict(id='fixture',url='https://model.invalid/v1/chat/completions',model='fixture',api_key='private')])
    with pytest.raises(error_type,match='injected model failure'):
        agent.invoke_summary(settings,tmp_path,packet,30,lambda:False,task_name='model-failure')
    if timing_write_failure:
        assert not (tmp_path/'response.json').exists()
        return
    call=json.loads((tmp_path/'model-calls.json').read_text('utf-8'))['calls'][0]
    assert call['call']==1 and call['elapsed_seconds']>=0
    assert call['error_type']==error_type.__name__
    assert call['status']==('cancelled' if error_type is native_unit.NativeUnitCancelled else 'failed')
    assert not (tmp_path/'response.json').exists()
    assert 'private' not in (tmp_path/'model-calls.json').read_text('utf-8')


@pytest.mark.parametrize('stop', ['cancel', 'deadline'])
def test_investigation_slow_operation_cleans_up_on_stop(tmp_path,monkeypatch,stop):
    import asyncio
    rows,packet=facts(tmp_path)
    state=dict(waiting=False,closed=False)
    async def waiting(*args):
        state['waiting']=True
        try:await asyncio.Event().wait()
        finally:state['closed']=True
    monkeypatch.setattr(agent,'run_agent',waiting)
    if stop=='deadline':monkeypatch.setattr(agent,'monotonic',lambda:2 if state['waiting'] else 0)
    settings=dict(endpoints=[dict(id='fixture',url='https://model.invalid/v1/chat/completions',model='fixture')])
    error=native_unit.NativeUnitCancelled if stop=='cancel' else TimeoutError
    with pytest.raises(error):
        agent.invoke_summary(settings,tmp_path,packet,1 if stop=='deadline' else 30,
            lambda:stop=='cancel' and state['waiting'],task_name='stop-test')
    assert state['closed'] and not (tmp_path/'response.json').exists()
    assert not list(tmp_path.glob('summary-index-*'))


@pytest.mark.parametrize('mode', ['basic','boundary','event_limit','scan_limit'])
def test_native_context_reaches_completed_frame_record(tmp_path,mode):
    from test_native_frame_report_parity import joint_trace
    from test_native_parallel_1_sources_scopes import _source, _config
    from perfsage.vnext.native_execution import _request
    from perfsage.vnext.frame_card_records import prepare
    trace=joint_trace(tmp_path/'context.ftrace')
    lines=trace.read_text('utf-8').splitlines()
    lines += ['com.example.app-100 (100) [000] .... 0.995000000: print: B|100|ACTION_UP',
              'com.example.app-100 (100) [000] .... 0.996000000: print: E']
    def span(start,name,tid=100):
        lines.extend([f'com.example.app-{tid} (100) [000] .... {start:.9f}: print: B|100|{name}',
                      f'com.example.app-{tid} (100) [000] .... {start+.000001:.9f}: print: E'])
    if mode=='boundary':
        span(.5,'ACTION_DOWN');span(1.6,'ACTION_MOVE');span(.6,'ACTION_CANCEL',101)
    if mode in ('event_limit','scan_limit'):
        for i in range(70 if mode=='event_limit' else 4097):
            span(.7+i*.00001,'ACTION_MOVE' if mode=='event_limit' else 'unrelated_work')
    lines.sort(key=lambda line:float(line.split('.... ')[1].split(':')[0]))
    trace.write_text('\n'.join(lines)+'\n','utf-8')
    source=_source('context',trace,platform='all',sha256=hashlib.sha256(trace.read_bytes()).hexdigest())
    config=_config();config['frame_platform']='guest'
    manifest=dict(run_id='summary-context',config=config,sources=[source],metrics=[],local_scopes=[])
    request=_request(manifest,'summary-context','summary-context',native_unit.implementation_identity(),output_profile='report')
    request.update(final_frame_results=True,frame_cards_only=True,
        input_assets=[dict(source,cache_directory=str(tmp_path/'facts'))])
    # Use production ABI and final frame producer, not a Python parser oracle.
    raw=prepare(native_unit.execute(request),manifest)['analysis']
    contexts=[row['frame_card']['target'].get('summary_context') for row in raw['findings'] if row.get('frame_card')]
    assert contexts and all(context and context['schema']=='saved-summary-context/1' for context in contexts)
    if mode in ('basic','boundary'):
        assert any(event['name']=='ACTION_UP' and event['relation']=='before' for context in contexts for event in context['events'])
    if mode=='event_limit':assert any(context['events_truncated'] and len(context['events'])==64 for context in contexts)
    if mode=='scan_limit':assert any(not context['scan_complete'] for context in contexts)
    if mode=='boundary':
        assert any(event['name']=='ACTION_DOWN' and event['start_ns']==500000000 for context in contexts for event in context['events'])
        assert all(event['start_ns']!=1600000000 and event['thread_id']==100 for context in contexts for event in context['events'])
    for context in contexts:
        assert context['input_coverage']=='unknown'
        assert context['start_ns']<context['end_ns']
        assert all(context['start_ns']<=event['start_ns']<context['end_ns'] for event in context['events'])


def test_version_can_relate_different_problem_types_without_recounting(tmp_path):
    rows,packet=facts(tmp_path)
    evidence=SummaryEvidence(packet['evidence_path'],packet,lambda:False)
    try:
        evidence.read('f0');evidence.read('f2')
        value=answer(rows)
        value['summary_evidence_refs']=['f0','f2']
        value['highlights']=[]
        issue=value['issues'][0]
        issue['root_cause_refs']=[rows[i]['conclusions'][0]['root_cause_ref'] for i in (0,2)]
        issue['evidence_refs']=['f0','f2']
        issue['patterns']=[dict(name='不同机制分别查证',finding='布局与GC保留各自证据，不视为同一根因。',
            evidence_refs=['f0','f2'],counterevidence_refs=[],uncertainty='仅两个样本，不能证明共同触发。')]
        agent.validate_answer(value,evidence,version=True)
        display=agent.project_answer(value,evidence,packet,version=True)
        assert display['issues'][0]['root_names']==['布局高负载','GC执行']
        assert 'statistics' not in display['issues'][0]
        roots=display['issues'][0]['root_statistics']
        assert [(row['statistics']['target_frames'],row['statistics']['target_ns']) for row in roots]==[
            (2,60000000),(1,30000000)]
    finally:evidence.close()


def test_compact_summary_shows_conclusions_impact_and_all_details_inline(tmp_path):
    from html.parser import HTMLParser
    from perfsage.vnext.summary_llm import render_saved_summary
    rows,packet=facts(tmp_path)
    packet.update(has_baseline=True,version_overview=dict(version_comparison=dict(
        target_frame_count=3,baseline_frame_count=2,frame_count_delta=1)))
    evidence=SummaryEvidence(packet['evidence_path'],packet,lambda:False)
    try:
        evidence.read('f0');evidence.read('f1')
        display=agent.project_answer(answer(rows),evidence,packet,version=True)
        report=render_saved_summary(tmp_path,display,evidence.known)
        class Visible(HTMLParser):
            def __init__(self):super().__init__();self.depth=0;self.ignore=0;self.text=[]
            def handle_starttag(self,tag,attrs):
                assert tag!='details'
                if tag in ('style','script','title'):self.ignore+=1
            def handle_endtag(self,tag):
                if tag=='details':self.depth-=1
                if tag in ('style','script','title'):self.ignore-=1
            def handle_data(self,data):
                if not self.depth and not self.ignore:self.text.append(data)
        parser=Visible();parser.feed(Path(report['html_path']).read_text('utf-8'))
        visible=' '.join(parser.text)
        assert '影响帧数' in visible and '影响时长' in visible
        assert '2 帧' in visible and '60 ms' in visible
        assert display['totals']==dict(target_frames=3,baseline_frames=2,frame_delta=1)
        assert '目标丢帧' in visible and '基线丢帧' in visible and '+1' in visible
        assert display['summary'] in visible
        assert display['issues'][0]['detail'] in visible
        assert display['issues'][0]['recommendation'] in visible
        assert display['issues'][0]['patterns'][0]['finding'] in visible
        assert display['issues'][0]['patterns'][0]['uncertainty'] in visible
        assert '证据来源与时间窗' in visible
        assert '场景' in visible and '分析详情' in visible
        assert '<th>归纳</th>' not in Path(report['html_path']).read_text('utf-8')
        assert '<th>情境</th>' not in Path(report['html_path']).read_text('utf-8')
        assert '-webkit-line-clamp' not in Path(report['html_path']).read_text('utf-8')
        assert display['issues'][0]['detail'] in Path(report['markdown_path']).read_text('utf-8')
    finally:evidence.close()
