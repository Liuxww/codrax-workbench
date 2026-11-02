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


class Records:
    def __init__(self,count):self.count=count
    def summary_records(self):
        for i in range(self.count):
            yield dict(observation_id='frame-%d'%i,source_id='s',side='target' if i%2==0 else 'baseline',
                thread_id=10,start_ns=i*1000,end_ns=i*1000+500,count=1,
                frame_card=dict(target=dict(analysis_results=[dict(root_cause='原因未明确',status='insufficient',evidence='saved evidence')])))


def sample(tmp_path,count=4,level='low'):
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


def test_version_composition_never_reads_frame_facts_or_requests_model(tmp_path,monkeypatch):
    context,result=sample(tmp_path,count=4000);context.summary_model=None
    def forbidden(*args,**kwargs):pytest.fail('local version composition read facts or called a model')
    result['findings'].summary_records=forbidden
    monkeypatch.setattr('perfsage.vnext.version_summary.invoke_summary',forbidden)
    output=add_summary(context,result)
    summary=output['overview']['agent_version_summary']
    assert summary['status']=='succeeded' and summary['transport']=='operation_results'
    assert '暂无可拼接的操作总结' in summary['html']
    assert output['findings'] is result['findings'] and 'agent_version_summary' not in result['overview']
    assert not (tmp_path/'version-summary').exists()


def test_version_composition_orders_operations_and_issues_and_preserves_boundaries(tmp_path,monkeypatch):
    context,result=sample(tmp_path)
    def issue(priority,index):return dict(priority=priority,title='问题'+str(index),detail='<script>unsafe()</script>',
        recommendation='已有建议'+str(index),evidence_refs=['frame-'+str(index)])
    def operation(name,delta,analysis):return dict(app_name='App',test_scene_name='Case',atom_scene_operation=name,
        target_count=delta+1,baseline_count=1,frame_count_delta=delta,agent_analysis=analysis)
    result['overview']['operation_comparison']=dict(count_comparison_available=False,rows=[
        operation('低增量操作',1,dict(status='succeeded',issues=[issue('P1',99)])),
        operation('高增量操作',9,dict(status='succeeded',issues=[issue('P3',i) for i in range(9)]+[issue('P1',9)])),
        operation('失败操作',5,dict(status='failed',error='/srv/private/failed.log'))])
    monkeypatch.setattr('perfsage.vnext.version_summary.invoke_summary',lambda *a,**k:pytest.fail('version model call'))
    output=add_summary(context,result);html=output['overview']['agent_version_summary']['html']
    assert html.index('高增量操作')<html.index('失败操作')<html.index('低增量操作')
    assert html.index('问题9')<html.index('问题0')
    assert html.count('<h3>')==4 and '已有建议9' in html and 'frame-99' not in html
    assert '操作总结未生成' in html and '不代表完整版本对比' in html
    assert '/srv/private' not in html and '<script>' not in html and '&lt;script&gt;' in html
    assert 'agent_version_summary' not in result['overview']


def test_summary_cancellation_propagates_and_single_trace_does_not_call_agent(tmp_path,monkeypatch):
    context,result=sample(tmp_path)
    with pytest.raises(native_unit.NativeUnitCancelled):add_summary(context,result,cancelled=lambda:True)
    result['analysis_mode']='single_dataset'
    context.manifest['config'].pop('report_summary_scope')
    monkeypatch.setattr('perfsage.vnext.version_summary.invoke_summary',lambda *a,**k:pytest.fail('not a version task'))
    assert add_summary(context,result) is result


@pytest.mark.parametrize('mode',['single_dataset','comparison'])
def test_unversioned_trace_never_generates_summary(tmp_path,monkeypatch,mode):
    context,result=sample(tmp_path)
    context.manifest['config'].pop('report_summary_scope')
    result['analysis_mode']=mode
    monkeypatch.setattr('perfsage.vnext.version_summary.invoke_summary',lambda *a,**k:pytest.fail('ordinary trace summary'))
    assert add_summary(context,result) is result
    assert not (tmp_path/'version-summary').exists()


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
    config=explicit_configuration();config['analysis_intensity']='low'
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
    assert '版本丢帧总结 · codrax agent' in html
    assert 'sandbox="allow-scripts"' in html and '&lt;h1&gt;SUMMARY&lt;/h1&gt;' in html

    private_error=r'version summary agent report missing: /srv/private/report.html C:\private\report.html'
    for kind in ('version','fence_window'):
        data['report_layout']['report_kind']=kind
        data['overview']['agent_version_summary']=dict(status='failed',transport=transport,error=private_error,
            error_type='RuntimeError',html=private_error)
        failed_html=ReportRenderer().render(data)
        assert '<p role="status">总结未生成</p>' in failed_html
        assert '丢帧总结 · codrax agent' in failed_html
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
