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
        manifest=dict(run_id='summary-test',config=config,sources=[dict(source_id='s',side='target',status='observed')]))
    result=dict(frame_card_schema='frame-card-checkpoint/1',analysis_mode='comparison',
        analysis_fingerprint='native-fingerprint',status='succeeded',coverage={},
        overview=dict(version_comparison=dict(target_frame_count=count//2,baseline_frame_count=count//2)),findings=Records(count))
    return context,result


def test_low_version_summary_streams_all_saved_frames_once_and_reuses_report(tmp_path,monkeypatch):
    context,result=sample(tmp_path,count=4000);calls=[]
    context.manifest['config']['codrax']['executables'][0]['args']+=['--mode=data','--log-text','old preview']
    result['sources']=[dict(source_id='s',side='target',status='observed'),
        dict(source_id='missing',side='baseline',status='failed',analysis_skipped=True,error='fixture missing source')]
    result['status']='partial'
    # Real overviews can contain thousands of issue/operation rows. They stay
    # in the file, while the request must still carry usable header statistics.
    result['overview']['issue_list']=[dict(detail='FILE_ONLY_FACT'*1000)]*100
    def invoke(endpoint,directory,packet,timeout,cancelled,**kwargs):
        calls.append(packet)
        args=kwargs['argument_builder'](endpoint,packet,directory/'report.html',directory/'report.md',directory/'request.json')
        assert not any(arg in ('--log-text','--htrace','--atrace') for arg in args)
        assert args.count('--log')==1 and args[args.index('--log')+1]==packet['evidence_path']
        assert packet['input_delivery']=='attached_log_catalog'
        assert args.count('--mode')==1 and args[args.index('--mode')+1]=='code'
        assert '--mode=data' not in args and 'old preview' not in args
        assert str(directory/'report.html') in args[args.index('--request')+1]
        assert str(directory/'report.md') in args[args.index('--request')+1]
        assert packet['evidence_path'] in args[args.index('--request')+1]
        prompt=args[args.index('--request')+1]
        bootstrap=json.loads(prompt.rsplit('\n',1)[1])
        assert bootstrap['analysis_kind']=='version' and bootstrap['analysis_status']=='partial'
        assert bootstrap['version_comparison']==dict(target_frame_count=2000,baseline_frame_count=2000)
        assert 'FILE_ONLY_FACT' not in prompt and len(prompt)<6000
        assert '只打印字节数' in prompt and '必须继续读取' in prompt
        assert 'log_query' in prompt and 'raw_call' in prompt
        assert '不是复述统计表' in prompt and '建议改动的位置和具体措施' in prompt
        assert '禁止仅凭header统计就结束回答' in prompt
        assert '时间戳相同不证明逐帧配对' in prompt
        assert packet['input_record_count']==4001 and packet['input_bytes']==Path(packet['evidence_path']).stat().st_size
        with Path(packet['evidence_path']).open(encoding='utf-8') as stream:records=[json.loads(line) for line in stream]
        assert len(records)==4001 and records[-1]['observation_id']=='frame-3999'
        assert records[0]['sources'][1]['status']=='failed' and records[0]['analysis_status']=='partial'
        assert records[0]['overview']['issue_list']==result['overview']['issue_list']
        assert {row['side'] for row in records[1:]}=={'target','baseline'}
        html=directory/'report.html';markdown=directory/'report.md'
        html.write_text('<h1>总结</h1>',encoding='utf-8');markdown.write_text('总结',encoding='utf-8')
        from perfsage.vnext.importer import digest
        return dict(html_path=str(html),markdown_path=str(markdown),html_sha256=digest(html),markdown_sha256=digest(markdown),endpoint_id='fixture')
    monkeypatch.setattr('perfsage.vnext.version_summary.invoke_report',invoke)
    first=add_summary(context,result)
    assert first['overview']['agent_version_summary']['status']=='succeeded'
    assert first['findings'] is result['findings']
    assert context.manifest['config']['codrax']['enabled'] is False
    assert 'agent_version_summary' not in result['overview']
    assert add_summary(context,result)['overview']==first['overview'] and len(calls)==1
    Path(calls[0]['evidence_path']).with_name('report.html').write_text('changed',encoding='utf-8')
    with pytest.raises(ValueError,match='changed'):add_summary(context,result)
    assert len(calls)==1


def test_summary_failure_is_visible_without_discarding_analysis_or_retrying(tmp_path,monkeypatch):
    context,result=sample(tmp_path);calls=[]
    def fail(*args,**kwargs):calls.append(1);raise TimeoutError('fixture summary timeout')
    monkeypatch.setattr('perfsage.vnext.version_summary.invoke_report',fail)
    output=add_summary(context,result)
    assert output['status']=='succeeded' and output['findings'] is result['findings']
    assert output['overview']['agent_version_summary']['status']=='failed'
    assert 'timeout' in output['overview']['agent_version_summary']['error']
    add_summary(context,result)
    assert len(calls)==1


def test_summary_cancellation_propagates_and_single_trace_does_not_call_agent(tmp_path,monkeypatch):
    context,result=sample(tmp_path)
    with pytest.raises(native_unit.NativeUnitCancelled):add_summary(context,result,cancelled=lambda:True)
    result['analysis_mode']='single_dataset'
    context.manifest['config'].pop('report_summary_scope')
    monkeypatch.setattr('perfsage.vnext.version_summary.invoke_report',lambda *a,**k:pytest.fail('not a version task'))
    assert add_summary(context,result) is result


@pytest.mark.parametrize('mode',['single_dataset','comparison'])
def test_unversioned_trace_never_generates_summary(tmp_path,monkeypatch,mode):
    context,result=sample(tmp_path)
    context.manifest['config'].pop('report_summary_scope')
    result['analysis_mode']=mode
    monkeypatch.setattr('perfsage.vnext.version_summary.invoke_report',lambda *a,**k:pytest.fail('ordinary trace summary'))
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
        prompt=kwargs['argument_builder'](endpoint,packet,directory/'report.html',directory/'report.md',directory/'request.json')
        bootstrap=json.loads(prompt[prompt.index('--request')+1].rsplit('\n',1)[1])
        assert bootstrap['analysis_kind']=='fence-gap'
        assert bootstrap['version_comparison']['target_frame_count']==records[0]['overview']['version_comparison']['target_frame_count']
        assert records[1]['record_kind']=='window'
        html=directory/'report.html';md=directory/'report.md'
        html.write_text('<h1>FENCE_SUMMARY_RESULT</h1>',encoding='utf-8');md.write_text('fence summary',encoding='utf-8')
        return dict(html_path=str(html),markdown_path=str(md),html_sha256=digest(html),markdown_sha256=digest(md))
    monkeypatch.setattr('perfsage.vnext.version_summary.invoke_report',invoke)
    config=explicit_configuration();config['analysis_intensity']='low'
    config['codrax']=dict(enabled=False,semantic_version='fence-summary-fixture',executables=[dict(id='fixture',path=sys.executable,args=['--root-causes-out','{output_json}'])])
    trace=joint_trace(tmp_path/'window.ftrace');workspace=tmp_path/'engine'
    task=tasks.submit_window_task(workspace,'fence-summary',[dict(row=2,trace=str(trace),
        start_ms=1000,end_ms=1100,application_name='com.example.app',platform='guest')],kind='fence-gap',configuration=config)
    completed=tasks.execute_task(workspace,task['run_id'])
    assert completed['status']=='completed',completed
    html=Path(completed['artifacts']['report.html']).read_text('utf-8')
    assert 'FENCE_SUMMARY_RESULT' in html and '窗口 Fence 丢帧总结' in html
    tasks.execute_task(workspace,task['run_id'],resume=True)
    assert len(calls)==1


def test_summary_online_and_download_projection_is_self_contained_and_escaped():
    from perfsage.reporting import ReportRenderer
    from perfsage.vnext.legacy_report_adapter import _assemble_report
    from perfsage.vnext.report_models import ReportTotals,GroupCases,FrameCauseSummary,ReportAccounting
    data=_assemble_report(result={},profile=dict(pages=['overview'],has_baseline=True),comparison_summary={},
        totals=ReportTotals(1,1,1,0),frames=[],group_cases=GroupCases([],{}),roots=FrameCauseSummary([],[]),accounting=ReportAccounting([]))
    data['overview']['agent_version_summary']=dict(status='succeeded',html='<h1>SUMMARY</h1><script>untrusted()</script>')
    html=ReportRenderer().render(data)
    assert '版本丢帧总结 · codrax agent' in html
    assert 'sandbox="allow-scripts"' in html and '&lt;h1&gt;SUMMARY&lt;/h1&gt;' in html

    private_error=r'version summary agent report missing: /srv/private/report.html C:\private\report.html'
    for kind in ('version','fence_window'):
        data['report_layout']['report_kind']=kind
        data['overview']['agent_version_summary']=dict(status='failed',error=private_error,
            error_type='RuntimeError',html=private_error)
        failed_html=ReportRenderer().render(data)
        assert '<p role="status">总结未生成</p>' in failed_html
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
    monkeypatch.setattr('perfsage.vnext.version_summary.invoke_report',lambda *a,**k:pytest.fail('case child generated a summary'))
    workspace=tmp_path/'engine'
    task=tasks.submit_trace_task(workspace,'child',[str(target)],baseline=[str(baseline)],configuration=config)
    result=tasks.execute_task(workspace,task['run_id'],capture_case_receipt=True)
    assert 'agent_version_summary' not in read_result(result['artifacts']['analysis.json'])['overview']
    assert list(workspace.rglob('case-receipts.json'))
