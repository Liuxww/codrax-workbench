from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
import json
import sys

import pytest

from perfsage import native_unit
from perfsage.vnext.version_summary import add_summary


def test_version_facts_keep_operation_timing_and_existing_optimization_evidence():
    from copy import deepcopy
    from perfsage.vnext.version_summary import _frame
    guidance=dict(change_target='CatalogLoader.load',action='Move saved index read off UI thread')
    proposal=dict(title='异步读取',change_target='CatalogLoader.load',verification_plan=['同操作验证阻塞消失'])
    row=dict(observation_id='frame-actionable',source_id='target-source',side='target',thread_id=10,
        start_ns=100,end_ns=200,scope=dict(application='App',test_case_name='List',operation_name='Scroll'),
        frame_card=dict(target=dict(frame_duration_ms=52,function_name='CatalogLoader.load',
            scheduler_states=[dict(name='Sleep',duration_ms=30)],optimization_proposals=[proposal],
            analysis_results=[dict(root_cause='IO阻塞',rank=1,status='supported',impact_duration_ns=30_000_000,
                evidence='saved synchronous read',code_guidance=guidance)]),trace_evidence={'large_series':[1]*1000}))
    before=deepcopy(row);fact=_frame(row)
    assert row==before
    assert (fact['application'],fact['test_case'],fact['operation'])==('App','List','Scroll')
    assert fact['frame_metrics']['frame_duration_ms']==52
    assert fact['frame_metrics']['scheduler_states']==row['frame_card']['target']['scheduler_states']
    assert fact['conclusions'][0]['root_cause']=='IO阻塞' and fact['conclusions'][0]['rank']==1
    assert fact['conclusions'][0]['code_guidance']==guidance and fact['optimization_proposals']==[proposal]
    assert 'large_series' not in json.dumps(fact)


def test_summary_facts_preserve_native_thread_and_measurement_scope():
    from perfsage.vnext.version_summary import _frame
    root=dict(root_cause='CPU调度延迟',root_cause_id='cpu_scheduling_delay',thread_id=22,
        thread_role='render',root_cause_thread_id=22,root_cause_scope='frame_thread',
        measurement_basis='runnable_intervals',impact_is_additive=False,
        original_root_cause_id='cpu_scheduling_delay',state_hypothesis=dict(
            thread_id=22,start_ns=110,end_ns=210,state='runnable',unknown_ns=0,private_large_tree=['omit']))
    row=dict(observation_id='f',thread_id=11,start_ns=100,end_ns=200,
        scope=dict(operation_type='idle',operation_start_us=1,operation_end_us=2,frame_type='background_frame'),
        frame_card=dict(target=dict(analysis_results=[root],scheduler_accounting='joint_thread_time',
            scheduler_threads=[dict(thread_id=11,role='main'),dict(thread_id=22,role='render')])) )
    fact=_frame(row);saved=fact['conclusions'][0]
    assert fact['thread_id']==11 and saved['thread_id']==22 and saved['thread_role']=='render'
    assert saved['measurement_scope']==dict(thread_id=22,start_ns=110,end_ns=210,state='runnable',unknown_ns=0)
    assert saved['root_cause_scope']=='frame_thread' and saved['measurement_basis']=='runnable_intervals'
    assert saved['impact_is_additive'] is False
    assert fact['frame_metrics']['scheduler_accounting']=='joint_thread_time'
    assert fact['scope']['operation_type']=='idle' and fact['scope']['frame_type']=='background_frame'
    assert 'private_large_tree' not in json.dumps(fact)


class Records:
    def __init__(self,count):self.count=count
    def summary_records(self):
        for i in range(self.count):
            yield dict(observation_id='frame-%d'%i,source_id='s',side='target' if i%2==0 else 'baseline',
                thread_id=10,start_ns=i*1000,end_ns=i*1000+500,count=1,
                frame_card=dict(target=dict(analysis_results=[dict(root_cause='原因未明确',status='insufficient',evidence='saved evidence')])))


def sample(tmp_path,count=4,level='medium'):
    config=dict(analysis_intensity=level,report_summary_scope='version',codrax=dict(enabled=False,semantic_version='summary-fixture',
        executables=[dict(id='fixture',path=sys.executable,args=['--request','{request_prompt}','--htrace','{trace_path}',
            '--root-causes-out','{output_json}'])],timeout_seconds=1))
    context=SimpleNamespace(run=tmp_path,publication_guard=nullcontext,
        summary_model=dict(enabled=True,endpoints=[dict(id='fixture',url='https://model.invalid/chat/completions',model='fixture',api_key='private')]),
        manifest=dict(run_id='summary-test',config=config,sources=[dict(source_id='s',side='target',status='observed')]))
    result=dict(frame_card_schema='frame-card-checkpoint/1',analysis_mode='comparison',
        analysis_fingerprint='native-fingerprint',status='succeeded',coverage={},
        overview=dict(version_comparison=dict(target_frame_count=count//2,baseline_frame_count=count//2)),findings=Records(count))
    return context,result


def test_missing_model_is_explicit_and_does_not_fall_back_to_local_composition(tmp_path,monkeypatch):
    context,result=sample(tmp_path,count=4000);context.summary_model=None
    def forbidden(*args,**kwargs):pytest.fail('local version composition read facts or called a model')
    result['findings'].summary_records=forbidden
    monkeypatch.setattr('perfsage.vnext.version_summary.invoke_summary',forbidden)
    output=add_summary(context,result)
    summary=output['overview']['agent_version_summary']
    assert summary['status']=='failed' and summary['error']=='summary_model_unavailable'
    assert output['findings'] is result['findings'] and 'agent_version_summary' not in result['overview']
    assert not (tmp_path/'version-summary').exists()


def test_version_investigates_all_facts_even_without_selected_operations(tmp_path,monkeypatch):
    context,result=sample(tmp_path)
    from test_operation_agent_summary import transport
    calls,_=transport(monkeypatch)
    output=add_summary(context,result)
    assert len(calls)==1 and calls[0][0]=='version_investigation_summary'
    summary=output['overview']['agent_version_summary']
    assert summary['status']=='succeeded' and summary['input_coverage']=='all_saved_frame_records'
    path=next((tmp_path/'operation-summaries').rglob('input.jsonl'))
    rows=[json.loads(line) for line in path.read_text('utf-8').splitlines()]
    assert len(rows)==5 and {row['observation_id'] for row in rows[1:]}=={'frame-'+str(i) for i in range(4)}
    assert 'agent_version_summary' not in result['overview']


def test_failed_version_receipt_can_be_explicitly_retried(tmp_path,monkeypatch):
    from perfsage.vnext import summary_agent
    from test_operation_agent_summary import transport
    context,result=sample(tmp_path)
    calls,_=transport(monkeypatch)
    invoke=summary_agent.invoke_summary
    def failed(*args,**kwargs):raise ValueError('rejected final answer')
    monkeypatch.setattr(summary_agent,'invoke_summary',failed)
    first=add_summary(context,result)
    assert first['overview']['agent_version_summary']['status']=='failed'
    monkeypatch.setattr(summary_agent,'invoke_summary',invoke)
    second=add_summary(context,result)
    assert second['overview']['agent_version_summary']['status']=='succeeded'
    assert len(calls)==1


def test_summary_cancellation_propagates_and_single_trace_does_not_call_agent(tmp_path,monkeypatch):
    context,result=sample(tmp_path)
    with pytest.raises(native_unit.NativeUnitCancelled):add_summary(context,result,cancelled=lambda:True)
    result['analysis_mode']='single_dataset'
    context.manifest['config'].pop('report_summary_scope')
    monkeypatch.setattr('perfsage.vnext.version_summary.invoke_summary',lambda *a,**k:pytest.fail('not a version task'))
    assert add_summary(context,result) is result


@pytest.mark.parametrize('mode',['single_dataset','comparison'])
@pytest.mark.parametrize('architecture',[None,'langchain-framewise-codrax/1'])
def test_unversioned_trace_never_generates_summary(tmp_path,monkeypatch,mode,architecture):
    context,result=sample(tmp_path)
    context.manifest['config'].pop('report_summary_scope')
    if architecture:context.manifest['config']['summary_architecture']=architecture
    result['analysis_mode']=mode
    result['overview']['operation_comparison']=dict(status='available',rows=[])
    monkeypatch.setattr('perfsage.vnext.version_summary.invoke_summary',lambda *a,**k:pytest.fail('ordinary trace summary'))
    assert add_summary(context,result) is result
    assert not (tmp_path/'version-summary').exists()
    assert not (tmp_path/'operation-summaries').exists()


def test_fence_summary_runs_once_on_actual_native_window_path(tmp_path,monkeypatch):
    from perfsage.vnext import tasks
    from test_native_frame_report_parity import joint_trace
    from test_workbench_execution import explicit_configuration
    from perfsage.vnext.importer import digest
    calls=[]
    def invoke(endpoint,directory,packet,*args,**kwargs):
        calls.append(packet)
        records=[json.loads(line) for line in Path(packet['evidence_path']).read_text('utf-8').splitlines()]
        assert records[0]['analysis_kind']=='fence-gap'
        assert records[1]['record_kind']=='window'
        html=directory/'report.html';md=directory/'report.md'
        html.write_text('<h1>FENCE_SUMMARY_RESULT</h1>',encoding='utf-8');md.write_text('fence summary',encoding='utf-8')
        return dict(html_path=str(html),markdown_path=str(md),html_sha256=digest(html),markdown_sha256=digest(md),endpoint_id='fixture')
    monkeypatch.setattr('perfsage.vnext.version_summary.invoke_summary',invoke)
    config=explicit_configuration();config['analysis_intensity']='medium'
    config['codrax']=dict(enabled=False,semantic_version='fence-summary-fixture',executables=[dict(id='fixture',path=sys.executable,args=['--root-causes-out','{output_json}'])])
    trace=joint_trace(tmp_path/'window.ftrace');workspace=tmp_path/'engine'
    task=tasks.submit_window_task(workspace,'fence-summary',[dict(row=2,trace=str(trace),
        start_ms=1000,end_ms=1100,application_name='com.example.app',platform='guest')],kind='fence-gap',configuration=config)
    completed=tasks.execute_task(workspace,task['run_id'],summary_model=dict(enabled=True,endpoints=[dict(id='fixture',url='https://model.invalid/chat/completions',model='fixture')]))
    assert completed['status']=='completed',completed
    html=Path(completed['artifacts']['report.html']).read_text('utf-8')
    assert 'FENCE_SUMMARY_RESULT' in html and '窗口 Fence 丢帧总结' in html
    tasks.execute_task(workspace,task['run_id'],resume=True,summary_model=dict(enabled=True,endpoints=[dict(id='fixture',url='https://model.invalid/chat/completions',model='fixture')]))
    assert len(calls)==1


@pytest.mark.parametrize('transport',['direct_llm',''])
def test_summary_online_and_download_projection_is_self_contained_and_escaped(transport):
    from perfsage.reporting import ReportRenderer
    from perfsage.vnext.legacy_report_adapter import _assemble_report
    from perfsage.vnext.report_models import ReportTotals,GroupCases,FrameCauseSummary,ReportAccounting
    data=_assemble_report(result={},profile=dict(pages=['overview'],has_baseline=True),comparison_summary={},
        totals=ReportTotals(1,1,1,0),frames=[],group_cases=GroupCases([],{}),roots=FrameCauseSummary([],[]),accounting=ReportAccounting([]))
    data['overview']['agent_version_summary']=dict(status='succeeded',transport=transport,html='<h1>SUMMARY</h1><script>untrusted()</script>')
    html=ReportRenderer().render(data)
    assert '版本丢帧总结' in html and 'codrax agent' in html
    assert 'sandbox="allow-scripts"' in html and '&lt;h1&gt;SUMMARY&lt;/h1&gt;' in html

    private_error=r'version summary agent report missing: /srv/private/report.html C:\private\report.html'
    for kind in ('version','fence_window'):
        data['report_layout']['report_kind']=kind
        data['overview']['agent_version_summary']=dict(status='failed',transport=transport,error=private_error,
            error_type='RuntimeError',html=private_error)
        failed_html=ReportRenderer().render(data)
        assert '<p role="status">总结未生成</p>' in failed_html
        assert '丢帧总结' in failed_html and 'codrax agent' in failed_html
        assert 'version summary agent report missing' not in failed_html
        assert '/srv/private' not in failed_html and 'private' not in failed_html
        assert data['overview']['agent_version_summary']['error']==private_error


def test_case_receipt_child_does_not_generate_parent_version_summary(tmp_path,monkeypatch):
    from perfsage.vnext import tasks
    from perfsage.vnext.result_store import read_result
    from test_high_frame_agent import frames
    from test_workbench_execution import explicit_configuration
    target=tmp_path/'target.ftrace';target.write_text(frames(2),encoding='utf-8')
    baseline=tmp_path/'baseline.ftrace';baseline.write_bytes(target.read_bytes())
    config=explicit_configuration();config['analysis_intensity']='low'
    monkeypatch.setattr('perfsage.vnext.version_summary.invoke_summary',lambda *a,**k:pytest.fail('case child generated a summary'))
    workspace=tmp_path/'engine'
    task=tasks.submit_trace_task(workspace,'child',[str(target)],baseline=[str(baseline)],configuration=config)
    result=tasks.execute_task(workspace,task['run_id'],capture_case_receipt=True)
    assert 'agent_version_summary' not in read_result(result['artifacts']['analysis.json'])['overview']
    assert list(workspace.rglob('case-receipts.json'))


def test_langchain_rollup_reads_saved_codrax_results_without_trace_or_deep_tools(tmp_path,monkeypatch):
    import langchain_openai
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage
    from test_summary_investigation import facts,answer
    from perfsage.vnext import summary_agent
    rows,packet=facts(tmp_path)
    packet.update(analysis_task='version_investigation_summary',has_baseline=False,summary_from_operations_only=True,
        operation_summaries=[dict(operation_id='op',status='succeeded',auxiliary_statistics=[dict(native_count=3)],
            frame_results=[dict(answer_markdown='CODRAX_SAVED_ROOT_FINDING',status='succeeded')])])
    observed=[]
    class Model(FakeMessagesListChatModel):
        def bind_tools(self,tools,**kwargs):
            observed.extend(tool.name for tool in tools);return self
    responses=[AIMessage(content='',tool_calls=[dict(name='read_operation_summary',args=dict(operation_id='op'),id='saved')])]
    responses += [AIMessage(content='',tool_calls=[dict(name='read_evidence',args=dict(observation_id='f'+str(i)),id=str(i))]) for i in range(3)]
    responses += [AIMessage(content=json.dumps(answer(rows),ensure_ascii=False)) for _ in range(2)]
    monkeypatch.setattr(langchain_openai,'ChatOpenAI',lambda **kw:Model(responses=responses))
    settings=dict(endpoints=[dict(id='fake',url='https://model.invalid/v1/chat/completions',model='fake',api_key='test')])
    report=summary_agent.invoke_summary(settings,tmp_path,packet,None,lambda:False,task_name='saved version rollup')
    assert report['synthesis_status']=='complete'
    assert 'read_operation_summary' in observed
    assert not set(observed)&{'scan_operation_frames','investigate_operation','read_codrax_analysis','list_frame_matches'}
    receipt=json.loads((tmp_path/'response.json').read_text('utf8'))
    saved=next(tool for tool in receipt['tools'] if tool['tool']=='read_operation_summary')
    assert 'CODRAX_SAVED_ROOT_FINDING' in json.dumps(saved,ensure_ascii=False)
    assert report['display_answer']['hide_priorities'] is True
