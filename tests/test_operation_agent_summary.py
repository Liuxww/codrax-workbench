from contextlib import nullcontext
from html import unescape
from pathlib import Path
from threading import Barrier,Lock
import copy
import json
import time
import pytest
from perfsage import native_unit
from perfsage.vnext import version_summary
from perfsage.vnext import operation_agent_summary as ops
from perfsage.vnext import summary_agent
from perfsage.vnext.operation_count_projection import operation_comparison
from test_version_agent_summary import sample


class Records:
    def __init__(self,deltas):
        self.rows=[]
        for i,delta in enumerate(deltas):
            for side,count in [('target',max(delta,0)+1),('baseline',max(-delta,0)+1)]:
                self.rows.append(dict(observation_id=side+'-'+str(i),source_id='source-'+side,side=side,
                    metric_kind='jank',count=count,start_ns=i*1000,end_ns=i*1000+500,thread_id=1,
                    scope=dict(application='App',test_case_name='Case',operation_name='Op'+str(i)),
                    frame_card=dict(target=dict(analysis_results=[dict(root_cause='原因未明确',status='insufficient',evidence='saved fact')]))))
    def summary_records(self):yield from self.rows


def setup(tmp_path,deltas,executables=3):
    context,result=sample(tmp_path);records=Records(deltas);result['findings']=records
    target=sum(row['count'] for row in records.rows if row['side']=='target')
    baseline=sum(row['count'] for row in records.rows if row['side']=='baseline')
    result['overview']['version_comparison'].update(target_frame_count=target,baseline_frame_count=baseline,
        frame_count_delta=target-baseline)
    result['overview']['operation_comparison']=operation_comparison(records.rows,target,baseline)
    entries=[]
    for i in range(executables):
        path=tmp_path/('agent'+str(i));path.write_text('fake configured executable '+str(i))
        entries.append(dict(id='agent'+str(i),path=str(path)))
    context.manifest['config']['codrax']['executables']=entries
    return context,result


def transport(monkeypatch,*,failure=None,barrier=None):
    calls=[];guard=Lock();state=dict(active=0,peak=0)
    def invoke(endpoint,directory,packet,*args,**kwargs):
        kind=packet['analysis_task'];operation=packet.get('operation',{}).get('atom_scene_operation')
        with guard:
            calls.append((kind,operation,(endpoint or dict(endpoints=[dict(id='codrax')]))['endpoints'][0]['id']));state['active']+=1;state['peak']=max(state['peak'],state['active'])
        try:
            if barrier and operation:barrier.wait(5)
            time.sleep(.01)
            if failure and operation==failure:raise RuntimeError('/srv/private/failed.log')
            if operation:
                records=[json.loads(line) for line in open(packet['evidence_path'],encoding='utf-8')]
                assert records[0]['operation']['atom_scene_operation']==operation
                assert all(row['operation']==operation for row in records[1:])
            html=directory/'report.html';markdown=directory/'report.md'
            html.write_text('<h1>回答</h1><p>'+(operation or 'Overall')+' saved-evidence comparison.</p>','utf-8')
            markdown.write_text('Saved evidence comparison.','utf-8')
            from perfsage.vnext.importer import digest
            issues=[dict(priority=priority,title=operation+'-'+priority,detail='saved issue',recommendation='saved guidance',
                evidence_refs=['target-0']) for priority in ('P2','P1')] if operation else []
            return dict(html_path=str(html),markdown_path=str(markdown),html_sha256=digest(html),markdown_sha256=digest(markdown),
                endpoint_id='fixture',transport=summary_agent.SCHEMA,answer=dict(summary='综合归纳',issues=issues))
        finally:
            with guard:state['active']-=1
    monkeypatch.setattr(ops,'invoke_summary',invoke);monkeypatch.setattr(version_summary,'invoke_summary',invoke)
    monkeypatch.setattr(summary_agent,'invoke_summary',invoke)
    return calls,state


def test_high_selects_every_positive_operation_medium_retains_existing_selection(tmp_path):
    _,result=setup(tmp_path,[1]*10+[-20,0])
    overview=result['overview']
    medium=ops.select(overview,intensity='medium')
    high=ops.select(overview,intensity='high')
    assert len(medium)==5 and len(high)==10
    assert all(row['frame_count_delta']>0 for row in high)
    single=ops.select(overview,has_baseline=False,intensity='high')
    assert len(single)==12 and all(row['target_count']>0 for row in single)


@pytest.mark.parametrize('deep_pending',[False,True])
def test_published_comparison_resumes_with_saved_flow_and_frame_review(tmp_path,monkeypatch,deep_pending):
    from perfsage.vnext import run_publication
    context,result=setup(tmp_path,[3])
    context.manifest['config']['summary_architecture']='langchain-framewise-codrax/1'
    context.config=context.manifest['config']
    if deep_pending:result['overview']['operation_summary_deep_pending']=True
    row=result['overview']['operation_comparison']['rows'][0]
    flow=dict(windows={'source-target':[0,500],'source-baseline':[0,500]})
    review=dict(rows=[],reviews={},control_rows={})
    frame=dict(target_observation_id='target-0',status='succeeded')
    row['operation_evidence']=dict(execution_flow=flow,frame_review_snapshot=review)
    row['agent_analysis']=dict(frame_comparisons=[frame])
    def forbidden(*args,**kwargs):pytest.fail('resume repeated operation preanalysis')
    def finish_preanalysis(*args,**kwargs):
        return dict(result,overview={key:value for key,value in result['overview'].items()
                                    if key!='operation_summary_deep_pending'})
    monkeypatch.setattr(ops,'_attach_statistics',finish_preanalysis if deep_pending else forbidden)
    monkeypatch.setattr(ops,'model_settings',lambda context:None)
    monkeypatch.setattr(version_summary,'add_investigation',lambda context,result,*args,**kwargs:result)
    calls=[]
    def investigate(context,operation,*args,saved_investigation,**kwargs):
        assert operation['execution_flow']==flow and operation['frame_review_snapshot']==review
        assert saved_investigation['frame_comparisons']==[frame]
        calls.append(operation['operation_id'])
        return saved_investigation
    monkeypatch.setattr(ops,'_run',investigate)
    monkeypatch.setattr(run_publication,'persist_analysis',lambda context,validated,**kwargs:validated.result)
    output=run_publication.resume_frame_investigation(context,result,[],cancelled=lambda:False)
    assert len(calls)==1
    assert output['overview']['operation_comparison']['rows'][0]['agent_analysis']['frame_comparisons']==[frame]


def test_low_outputs_only_deterministic_statistics_without_any_model_call(tmp_path,monkeypatch):
    context,result=setup(tmp_path,[3,0,-1,-2])
    result['findings'].rows=[row for row in result['findings'].rows if row['observation_id']!='target-3']
    next(row for row in result['findings'].rows if row['observation_id']=='baseline-3')['source_id']='baseline-only'
    context.manifest['sources']=[
        dict(source_id='source-target',side='target',test_case_name='Case',test_case_execution_id='both'),
        dict(source_id='source-baseline',side='baseline',test_case_name='Case',test_case_execution_id='both'),
        dict(source_id='baseline-only',side='baseline',test_case_name='Case',test_case_execution_id='baseline-only')]
    result['overview']['operation_comparison']=operation_comparison(result['findings'].rows,6,7)
    context.manifest['config']['analysis_intensity']='low'
    def forbidden(*a,**kw):pytest.fail('low intensity called an Agent')
    monkeypatch.setattr(ops,'model_settings',forbidden)
    monkeypatch.setattr(ops,'invoke_summary',forbidden)
    monkeypatch.setattr(summary_agent,'invoke_summary',forbidden)
    output=ops.add_summaries(context,result)
    assert 'agent_version_summary' not in output['overview']
    rows=output['overview']['operation_comparison']['rows']
    assert [row['frame_count_delta'] for row in rows]==[3,0,-1,-3]
    for row in rows:
        assert 'agent_analysis' not in row
        statistics=row['operation_statistics']
        assert statistics['retained_statistics']
        assert '辅助统计与快速分析' in statistics['html'] and 'Codrax 逐帧对比结论' not in statistics['html']
    assert '目标 0 帧' in rows[-1]['operation_statistics']['html']
    coverage=rows[-1]['operation_statistics']['comparison_coverage']
    assert coverage['baseline_only_frames']==3 and 'comparable_frame_count_delta' not in coverage


@pytest.mark.parametrize('level,expected',[('medium',5),('high',6)])
def test_framewise_statistics_are_available_during_and_after_failed_investigation(tmp_path,monkeypatch,level,expected):
    from threading import Barrier
    from perfsage.vnext import run_publication
    from perfsage.vnext.frame_card_records import SCHEMA

    context,result=setup(tmp_path,[8,7,6,5,4,1,0,-5])
    context.manifest['config'].update(summary_architecture='langchain-framewise-codrax/1',analysis_intensity=level)
    result['frame_card_schema']=SCHEMA
    monkeypatch.setattr(result['findings'],'close',lambda:None,raising=False)
    publications=[];investigated=[]
    five_operations=Barrier(5,timeout=10)
    def persist(context,validated,*,terminal=True,**kwargs):
        publications.append((validated.result,terminal))
        return validated.result
    monkeypatch.setattr(run_publication,'persist_analysis',persist)

    attach_statistics=ops._attach_statistics
    def statistics(*args,**kwargs):
        prepared=attach_statistics(*args,**kwargs)
        for row in prepared['overview']['operation_comparison']['rows']:
            # Test publication after the operation has passed the compare gate.
            # The synthetic frame rows have no operation catalogue themselves.
            evidence=row['operation_evidence']
            evidence['execution_flow']['windows']={'source-target':[(0,1000)],'source-baseline':[(0,1000)]}
            evidence['comparison_ledger']={'raw':{'target':row['target_count'],'baseline':row['baseline_count']}}
        return prepared
    monkeypatch.setattr(ops,'_attach_statistics',statistics)

    def run(context,operation,*args,**kwargs):
        first,terminal=publications[0]
        assert not terminal and all(row.get('operation_statistics') for row in first['overview']['operation_comparison']['rows'])
        if operation['frame_count_delta']>=4:
            five_operations.wait()
        investigated.append(operation['frame_count_delta'])
        if operation['frame_count_delta']==8:
            return dict(status='succeeded',operation_evidence_revision=dict(
                summary_html='<p>候选复核后重算了同一操作的比较证据。</p>',summary_revision=2))
        return dict(status='failed')
    monkeypatch.setattr(ops,'_run',run)
    def version(context,combined,*args,**kwargs):
        rows=combined['overview']['operation_comparison']['rows']
        assert sum('agent_analysis' in row for row in rows)==expected
        return combined
    monkeypatch.setattr(version_summary,'add_investigation',version)
    output=run_publication.publish_trace(context,result,[])
    assert publications[0][0]['overview']['operation_summary_deep_pending'] is True
    assert 'operation_summary_deep_pending' not in output['overview']
    for snapshot in (publications[0][0],output):
        rows=snapshot['overview']['operation_comparison']['rows']
        assert len(rows)==8 and all(row['operation_statistics']['retained_statistics'] for row in rows)
    assert [terminal for _,terminal in publications]==[False]*(expected+3)+[True]
    first=next(row for row in publications[0][0]['overview']['operation_comparison']['rows'] if row['frame_count_delta']==8)
    measured=next(row for row in publications[1][0]['overview']['operation_comparison']['rows'] if row['frame_count_delta']==8)
    revised=next(row for row in publications[-2][0]['overview']['operation_comparison']['rows'] if row['frame_count_delta']==8)
    assert first['operation_evidence'].get('summary_revision') is None
    assert 'comparison_ledger' not in first['operation_evidence']
    assert revised['operation_evidence']['summary_revision']==2
    assert revised['operation_evidence']['comparison_ledger']==measured['operation_evidence']['comparison_ledger']
    assert revised['operation_evidence']['summary_html']=='<p>候选复核后重算了同一操作的比较证据。</p>'
    pending=[row for row in publications[1][0]['overview']['operation_comparison']['rows'] if 'agent_analysis' in row]
    assert len(pending)==expected and all(row['agent_analysis']['status']=='pending' for row in pending)
    assert sorted(investigated,reverse=True)==[8,7,6,5,4,1][:expected]


def test_saved_facts_publication_resumes_deterministic_evidence(tmp_path,monkeypatch):
    from perfsage.vnext.run_publication import resume_frame_investigation
    from perfsage.vnext import run_publication

    context,result=setup(tmp_path,[2])
    context.manifest['config']['summary_architecture']='langchain-framewise-codrax/1'
    context.config=context.manifest['config']
    result['overview']['operation_summary_deep_pending']=True
    calls=[]
    def complete(context,snapshot,**kwargs):
        calls.append(kwargs)
        return dict(snapshot,overview=ops._clean(snapshot['overview']))
    monkeypatch.setattr(ops,'_add_summaries',complete)
    monkeypatch.setattr(run_publication,'persist_analysis',lambda context,validated,**kwargs:validated.result)
    completed=resume_frame_investigation(context,result,[],cancelled=lambda:False)
    assert calls[0]['source_inputs'].shared_store is False  # The cache scope has exited.
    assert calls[0]['resume_investigation'] is True
    assert 'operation_summary_deep_pending' not in completed['overview']


@pytest.mark.parametrize('raises', [False, True])
def test_agent_starts_even_when_first_operation_report_refresh_fails(tmp_path,monkeypatch,raises):
    from perfsage.vnext.frame_card_records import SCHEMA
    from perfsage.vnext import operation_execution_flow, summary_editor

    context,result=setup(tmp_path,[8])
    context.manifest['config']['summary_architecture']='langchain-framewise-codrax/1'
    result['frame_card_schema']=SCHEMA
    publications=[]
    calls=[]
    flow=dict(executions=[],windows={'trace':(0,1)})
    monkeypatch.setattr(operation_execution_flow,'review_execution_flow',lambda *args,**kwargs:flow)
    monkeypatch.setattr(operation_execution_flow,'limit_to_comparable_flow',lambda plan,flow:plan)
    def run(*args,**kwargs):
        assert publications
        overview=publications[0]['overview']
        first=overview['operation_comparison']['rows'][0]
        assert first['operation_evidence']['editor_receipt']['status']=='langchain_verified'
        assert overview['agent_version_summary']['editor_receipt']['status']=='langchain_verified'
        calls.append(True)
        return dict(status='succeeded')
    def edit(row, settings, check):
        check()
        return dict(row,operation_evidence=dict(row['operation_evidence'],
            editor_receipt=dict(status='langchain_verified')))
    monkeypatch.setattr(ops,'edit_operation_summary',edit)
    monkeypatch.setattr(summary_editor,'edit',lambda settings,html,check,**kwargs:
                        (html,dict(status='langchain_verified')))
    monkeypatch.setattr(ops,'_run',run)
    monkeypatch.setattr(version_summary,'add_investigation',lambda context,result,*args,**kwargs:result)
    def reject(snapshot,**kwargs):
        publications.append(snapshot)
        if raises:
            raise OSError('refresh unavailable')
        return False
    output=ops.add_summaries(context,result,on_progress=reject)
    assert len(publications)>=2 and calls==[True]
    assert output['overview']['operation_comparison']['rows'][0]['operation_evidence']['ledger']
    assert output['overview']['operation_comparison']['rows'][0]['agent_analysis']['status']=='succeeded'


def test_medium_operation_work_and_model_review_follow_deep_investigation_scope(tmp_path,monkeypatch):
    from perfsage.vnext import operation_behavior_report, operation_execution_flow, operation_ledger, operation_resources

    context,result=setup(tmp_path,[9,8,7,6,5,4,3,2,-25])
    context.manifest['config']['summary_architecture']='langchain-framewise-codrax/1'
    compared=set();reviewed=set();investigated=set()

    def flow(plan,*args,**kwargs):
        windows={} if plan.operation['atom_scene_operation']=='Op0' else {'trace': (0,1)}
        return dict(executions=[],windows=windows,stages=[{'index': 0}] if windows else [])

    def collect(inputs,plan,*args):
        compared.add(plan.operation['atom_scene_operation'])

    async def review(operation,*args):
        reviewed.add(operation['atom_scene_operation'])

    def investigate(context,operation,*args,**kwargs):
        investigated.add(operation['atom_scene_operation'])
        return dict(status='failed')

    monkeypatch.setattr(operation_execution_flow,'review_execution_flow',flow)
    monkeypatch.setattr(operation_execution_flow,'limit_to_comparable_flow',lambda plan,flow:plan)
    monkeypatch.setattr(operation_resources,'collect',collect)
    monkeypatch.setattr(operation_ledger,'build',lambda *args:None)
    monkeypatch.setattr(operation_behavior_report,'application_mismatch_evidence',lambda row:[{}])
    monkeypatch.setattr(operation_behavior_report,'review_application_name',review)
    monkeypatch.setattr(ops,'_run',investigate)
    monkeypatch.setattr(ops,'edit_operation_summary',lambda row,*args:row)
    monkeypatch.setattr(version_summary,'add_investigation',lambda context,result,*args,**kwargs:result)

    output=ops.add_summaries(context,result)
    rows=output['overview']['operation_comparison']['rows']
    assert len(rows)==9 and all(row.get('operation_statistics') for row in rows)
    assert compared==reviewed==investigated=={'Op1','Op2','Op3','Op4','Op5'}


@pytest.mark.parametrize('deltas,expected',[
    ([9,8,7,6,5,4,0,-1],6),([5,5,5,5,5,5,2,-1],7),
    ([3,2,1,0,-1],3),([0,-1],0)])
def test_each_summary_is_an_independent_call_with_replay(tmp_path,monkeypatch,deltas,expected):
    context,result=setup(tmp_path,deltas);original=copy.deepcopy(result['overview'])
    calls,state=transport(monkeypatch)
    output=ops.add_summaries(context,result)
    assert len(calls)==expected+1
    assert not any(call[0]=='version_jank_summary' for call in calls)
    assert len([call for call in calls if call[0]=='operation_degradation_comparison'])==expected
    rows=output['overview']['operation_comparison']['rows']
    assert len([r for r in rows if r.get('agent_analysis',{}).get('status')=='succeeded'])==expected
    assert all('agent_analysis' not in r for r in rows if r['frame_count_delta']<=0)
    assert result['overview']==original
    summary=output['overview']['agent_version_summary']
    assert summary['transport']==summary_agent.SCHEMA
    assert summary['operation_count']==len(result['overview']['operation_comparison']['rows'])
    assert 'Overall' in summary['html']
    replay=ops.add_summaries(context,output)['overview']
    assert replay['operation_comparison']==output['overview']['operation_comparison']
    assert replay['agent_version_summary']['html']==summary['html']
    assert len(calls)==expected+1


@pytest.mark.parametrize('configured_timeout',[1200,1800])
def test_summary_deadlines_are_not_inherited_from_cli_configuration(tmp_path,monkeypatch,configured_timeout):
    context,result=setup(tmp_path,[3,2]);context.manifest['config']['codrax']['timeout_seconds']=configured_timeout
    calls,_=transport(monkeypatch);invoke=ops.invoke_summary;timeouts=[]
    def capture(endpoint,directory,packet,timeout,*args,**kwargs):
        timeouts.append(timeout)
        return invoke(endpoint,directory,packet,timeout,*args,**kwargs)
    monkeypatch.setattr(ops,'invoke_summary',capture);monkeypatch.setattr(version_summary,'invoke_summary',capture)
    monkeypatch.setattr(summary_agent,'invoke_summary',capture)
    ops.add_summaries(context,result)
    assert len(calls)==3 and timeouts==[None,None,None]


def test_partial_observed_deltas_still_trigger_scoped_operation_analysis(tmp_path,monkeypatch):
    context,result=setup(tmp_path,[3,2,0,-1])
    result['status']='partial'
    result['overview']['operation_comparison']['count_comparison_available']=False
    calls,_=transport(monkeypatch)
    output=ops.add_summaries(context,result)
    assert len(calls)==3  # Two operation investigations plus one version synthesis.
    comparison=output['overview']['operation_comparison']
    assert comparison['count_comparison_available'] is False
    assert [row['agent_analysis']['status'] for row in comparison['rows'][:2]]==['succeeded']*2
    inputs=list((context.run/'operation-summaries').rglob('input.jsonl'))
    assert len(inputs)==3
    for path in inputs:
        with path.open(encoding='utf-8') as stream:header=json.loads(next(stream))
        if 'operation' in header:assert header['operation']['comparison_scope']=='observed_records_only'


def test_operation_top_five_order_matches_table_baseline_tie_break():
    comparison=dict(status='available',count_comparison_available=True,rows=[dict(
        app_name='App',test_scene_name='Case',atom_scene_operation='Op'+str(i),
        target_count=12-i,baseline_count=9-i,frame_count_delta=3) for i in range(6)])
    selected=ops.select(dict(operation_comparison=comparison))
    assert [row['atom_scene_operation'] for row in selected]==['Op5','Op4','Op3','Op2','Op1']


@pytest.mark.parametrize('version_delta,expected',[
    (24,5), (25,6), (29,6), (30,7), (31,7), (32,7), (40,7),
    (0,5), (-1,5), (None,5)])
def test_operation_selection_extends_until_strictly_above_version_delta(version_delta,expected):
    deltas=[5,5,5,5,5,5,2,0,-1]
    overview=dict(version_comparison=dict(frame_count_delta=version_delta),
        operation_comparison=dict(status='available',count_comparison_available=True,rows=[dict(
            app_name='App',test_scene_name='Case',atom_scene_operation='Op'+str(i),
            target_count=max(delta,0)+1,baseline_count=max(-delta,0)+1,frame_count_delta=delta)
            for i,delta in enumerate(deltas)]))
    original=copy.deepcopy(overview)
    selected=ops.select(overview)
    assert [row['atom_scene_operation'] for row in selected]==['Op'+str(i) for i in range(expected)]
    assert [row['rank'] for row in selected]==list(range(1,expected+1))
    assert len(ops.select(overview,has_baseline=False))==5
    assert overview==original


@pytest.mark.parametrize('partial',[False,True])
@pytest.mark.parametrize('intensity,expected',[('medium',5),('high',7)])
def test_single_version_caps_summaries_and_keeps_all_statistics(tmp_path,monkeypatch,partial,intensity,expected):
    context,result=setup(tmp_path,[1,6,3,5,4,2,0])
    context.manifest['config']['analysis_intensity']=intensity
    context.summary_model=None
    result['report_layout']=dict(has_baseline=False)
    result['findings'].rows=[row for row in result['findings'].rows if row['side']=='target']
    target=sum(row['count'] for row in result['findings'].rows)
    result['overview']['version_comparison']=dict(target_frame_count=target)
    result['overview']['operation_comparison']=operation_comparison(result['findings'].rows,target,0,complete=not partial)
    def forbidden(*args,**kwargs):pytest.fail('single-version summary started the comparison workflow')
    monkeypatch.setattr(ops,'_add_summaries',forbidden)
    output=ops.add_summaries(context,result)
    summary=output['overview']['agent_version_summary']
    assert summary['generation_mode']=='deterministic'
    assert '分布在 7 项操作' in summary['html']
    assert '增量' not in summary['html'] and '基线影响' not in summary['html']
    assert ('未完整对账' in summary['html']) is partial
    rows=output['overview']['operation_comparison']['rows']
    assert [row['atom_scene_operation'] for row in rows if 'operation_evidence' in row]==[
        'Op1','Op3','Op4','Op2','Op5','Op0','Op6'][:expected]
    for row in rows:
        if evidence:=row.get('operation_evidence'):
            html=evidence['summary_html']
            assert html.startswith('<section><h2>操作总结</h2>')
            assert f'共 {row["target_count"]} 帧丢帧' in html
        statistics=row['operation_statistics']['html']
        assert '测试任务执行覆盖' in statistics and '预分析根因统计' in statistics
        assert '基线丢帧' not in statistics and '基线影响' not in statistics


@pytest.mark.parametrize('resume',[False,True])
def test_comparison_investigation_preserves_published_quick_analysis(tmp_path,monkeypatch,resume):
    context,result=setup(tmp_path,[3,1])
    context.config=context.manifest['config']
    context.config['summary_architecture']='langchain-framewise-codrax/1'
    context.config.pop('report_summary_scope')
    context.manifest['sources']=[]
    for side in ('target','baseline'):
        source=tmp_path/f'{side}.ftrace'
        source.write_text('# tracer: nop\n'
            'worker-1 [000] .... 0.300000: tracing_mark_write: B|1|draw\n'
            'worker-1 [000] .... 0.349999: tracing_mark_write: E\n',encoding='utf8')
        context.manifest['sources'].append(dict(source_id=f'source-{side}',side=side,path=str(source),
            status='observed',format='text_ftrace',test_case_name='Case',test_case_execution_id='execution',
            trace_start_ns=0,trace_end_ns=1_000_000_000))
    for row in result['findings'].rows[:2]:
        row.update(start_ns=300_000_000,end_ns=350_000_000)
    events=[]

    def fast_analysis(base):
        overview=base['overview']
        rows=overview['operation_comparison']['rows']
        for index,row in enumerate(rows):
            spans={source['source_id']:[250_000_000,400_000_000] for source in context.manifest['sources']} if index==0 else {}
            stages=[dict(execution_id='execution',index=0,windows=spans)] if spans else []
            flow=dict(windows={key:[span] for key,span in spans.items()},stages=stages,executions=[])
            row['operation_evidence']=dict(summary_html='<p>首版操作总结</p>',execution_flow=flow)
            row['operation_statistics']=dict(html='<p>辅助统计与快速分析</p>')
        return base

    def attach(context,base,operations,paths,check,**kwargs):
        assert not resume and kwargs['investigate']
        events.append('quick')
        snapshot=fast_analysis(base)
        kwargs['publish_first'](snapshot)
        return snapshot

    def invoke(endpoint,directory,packet,*args,**kwargs):
        assert packet['operation']['atom_scene_operation']=='Op0'
        assert packet['analysis_task']=='trace_difference_analysis'
        events.append('investigate')
        operands={}
        for clip in packet['clips']:
            assert 'B|1|draw' in Path(clip['path']).read_text(encoding='utf8')
            key='baseline' if clip['side']=='baseline' else 'current'
            duration=20 if key=='baseline' else 80
            operands[key]=dict(measurement_id=key,source_ref=clip['path'],source_generation='fixture',
                status='available',query_ref='query',metric='layout',start_ns=300_000_000,end_ns=300_000_000+duration,
                value=duration,thread_id=1,caliber='closed_sync_span',coverage='complete')
        fact=dict(status='available',metric='layout',quantity_kind='measured_duration',
            operation='current_minus_baseline',unit='ns',delta=60,**operands)
        (directory/'root-causes.json').write_text(json.dumps(dict(artifact_schema_version=1,status='unavailable',
            comparison_report=dict(schema_version=1,status='available',comparisons=[fact]))),encoding='utf8')
        report=directory/'report.md'
        report.write_text('# 回答\n\n原始区间调查',encoding='utf8')
        return dict(markdown_path=str(report))

    monkeypatch.setattr(ops,'_attach_statistics',attach)
    monkeypatch.setattr('perfsage.vnext.agent_report.invoke_report',invoke)
    monkeypatch.setattr(ops,'model_settings',lambda *_:None)
    if resume:
        fast_analysis(result)['overview']['operation_comparison']['rows'][0]['agent_analysis']=dict(status='pending')
    output=ops.add_summaries(context,result,resume_investigation=resume,
        on_progress=lambda snapshot,**progress:events.append('publish'))
    if not resume:
        assert events[:2]==['quick','publish']
    assert events.count('investigate')==1 and events[-1]=='publish'
    first,second=output['overview']['operation_comparison']['rows']
    assert first['operation_statistics']['html']=='<p>辅助统计与快速分析</p>'
    assert first['operation_evidence']['summary_html']=='<p>首版操作总结</p>'
    assert 'layout' in first['operation_evidence']['investigation_html']
    assert first['agent_analysis']['frame_comparisons'][0]['answer_markdown'].splitlines()==['# 回答','','原始区间调查']
    assert 'agent_analysis' not in second


def test_single_version_impact_deduplicates_frames_and_separates_estimates(tmp_path):
    context,result=setup(tmp_path,[0,0])
    context.summary_model=None
    result['report_layout']=dict(has_baseline=False)
    records=result['findings']
    records.rows=[row for row in records.rows if row['side']=='target']
    for row in records.rows:
        row['frame_card']['target']['analysis_results']=[
            dict(root_cause='布局负载',root_cause_id='function_load',primary_function='layout',
                 scheduler_state='running',status='supported',impact_duration_ns=9_000_000),
            dict(root_cause='CPU 供给不足',root_cause_id='cpu_supply',scheduler_state='running',
                 status='supported',impact_duration_ns=10_000_000),
            dict(root_cause='只有唤醒',root_cause_id='sleep_dependency',scheduler_state='sleep',
                 status='candidate',impact_duration_ns=11_000_000),
        ]
    duplicate=copy.deepcopy(records.rows[0]);duplicate['observation_id']='same-frame'
    records.rows.append(duplicate)
    result['overview']['version_comparison']=dict(target_frame_count=2)
    result['overview']['operation_comparison']=operation_comparison(records.rows[:2],2,0)
    output=ops.add_summaries(context,result)
    html=output['overview']['agent_version_summary']['html']
    assert 'layout 执行负载</strong><p>涉及 2 帧，函数独占 Running累计 18 ms' in html
    assert 'CPU 供给不足（估算）</strong><p>涉及 2 帧，CPU 供给损失估算累计 20 ms' in html
    assert html.index('layout 执行负载') < html.index('CPU 供给不足（估算）')
    assert '只有唤醒' not in html


def test_single_version_resources_are_visible_in_their_finding(monkeypatch):
    from perfsage.vnext import single_version_summary as single

    sample = dict(kind='io_blocking', impact_ns=1_000_000, start_ns=0, end_ns=10_000_000,
                  scope=dict(operation_start_us=0, operation_end_us=10_000), point_intervals=[],
                  previous_stage=None, stage=None,
                  trace_observations=dict(layout_to_draw=dict(start_ns=1_000_000, end_ns=2_000_000,
                                                              start_point='layout', end_point='draw-VRI[Test]')),
                  resource_observations=dict(id='resource', status='observed',
                      layer='host_or_guest_unresolved', covered_ns=8_000_000, running_ns=3_000_000,
                      runnable_episode={'all_busy_ns': 2_000_000}, presentation=False,
                      totals={'interrupts': [dict(relation='same_cpu_running_overlap',
                                                  object='IRQ', duration_ns=50_000)],
                              'storage_io': [dict(relation='thread_io_wait', object='I/O wait', duration_ns=1_000_000)]}))
    item = dict(title='主线程 I/O', frames=1, impact_ns=1_000_000, measured_frames=1,
                caliber='阻塞时长', sample=sample)
    monkeypatch.setattr(single, '_sample_text', lambda sample: '代表帧 Vsync ID 7')
    html = single._render(dict(total_frames=1, complete=True, unexplained_frames=0,
                               findings=[item, dict(item, title='另一问题')]),focus=[])
    assert '<details' not in html and html.count('同帧资源证据') == 1
    assert '发生阶段（代表帧）' in html and '操作开始后 0 ms 至 10 ms' in html
    assert '具体阶段待定位' in html and '布局完成' not in html
    assert html.index('主线程 I/O') < html.index('同帧资源证据') < html.index('另一问题')
    assert '可运行核均忙 2 ms' in html and '中断与同核关键线程 Running 重叠 IRQ 0.05 ms' in html
    assert '宿主与客体的资源归属未核实' in html and '帧线程调度仅覆盖 8 ms' in html
    assert 'I/O wait' not in html and '丢帧归因待核实' in html


def test_single_version_phase_uses_the_bound_work_or_wait_interval():
    from perfsage.vnext.single_version_summary import _operation_stage

    sample = dict(kind='function_load', state='running', cause_tid=7, thread_id=7, function='measure',
                  start_ns=2_000_000, end_ns=8_000_000,
                  scope=dict(operation_start_us=1_000, operation_end_us=9_000),
                  stage=None, previous_stage='activityResume', point_intervals=[(3_000_000,4_000_000)],
                  trace_observations=dict(layout_to_draw=dict(start_ns=5_000_000, end_ns=7_000_000,
                                                              start_point='layout', end_point='draw-VRI[Test]')))
    assert _operation_stage(sample).startswith('界面测量（measure）')
    assert '操作开始后 1 ms 至 7 ms' in _operation_stage(sample)
    assert 'activityResume' in _operation_stage(sample)
    wait = dict(sample, kind='io_blocking', point_intervals=[])
    wait['trace_observations'] = dict(sample['trace_observations'],
        io_caller=dict(evidence=[dict(start_ns=5_500_000, end_ns=6_000_000)]))
    assert _operation_stage(wait).startswith('布局完成（layout）到开始绘制（draw-VRI[Test]）')
    wait['trace_observations']['io_caller']['evidence'].append(dict(start_ns=3_000_000, end_ns=3_500_000))
    wait['work_stages']={'measure': [(2_000_000, 4_000_000)]}
    assert '1/2 段发生在界面测量（measure），其余等待阶段待定位' in _operation_stage(wait)


def test_single_version_trace_conclusion_does_not_require_saved_io_root():
    from perfsage.vnext.single_version_summary import _observed_io, _render_observed_io

    sample = dict(kind='function_load', frame_id=7, start_ns=0, end_ns=10_000_000,
                  scope=dict(operation_start_us=0, operation_end_us=10_000),
                  previous_stage=None, stage=None,
                  resource_observations=dict(id='physical-frame', status='observed', io_wait_ns=3_000_000,
                      io_caller=dict(caller='page_load', module='[kernel]', duration_ns=2_000_000,
                                     evidence=[dict(start_ns=1_000_000, end_ns=3_000_000)])))
    packet = dict(operation=['App', 'Case', 'Op'], findings=[{'sample': sample}, {'sample': sample}])
    observed = _observed_io(packet)
    assert observed['count']==1 and observed['bound_stage'] is None
    html = _render_observed_io(observed, version=False)
    assert '1 个已查代表帧中，有 1 个' in html
    assert 'Vsync 7' in html and '3 ms I/O 等待，其中 2 ms 可定位到 page_load[kernel]' in html


@pytest.mark.parametrize('rewrite',[False,True])
def test_single_version_model_groups_references_without_rewriting_evidence(tmp_path,monkeypatch,rewrite):
    context,result=setup(tmp_path,[0])
    result['report_layout']=dict(has_baseline=False)
    row=result['findings'].rows[0]
    result['findings'].rows=[row]
    result['overview']['operation_comparison']=operation_comparison([row],1,0)
    row['frame_card']['target']['analysis_results']=[
        dict(root_cause='布局负载',root_cause_id='function_load',primary_function='layout',
             scheduler_state='running',status='supported',impact_duration_ns=9_000_000)]
    attempts=[]
    previews=[]
    def publish(result, *, finished):
        assert attempts.count('frames')==attempts.count('version')==(3 if rewrite else 1)
        assert finished==0
        mode='deterministic' if rewrite else 'langchain'
        assert result['overview']['agent_version_summary']['generation_mode']==mode
        previews.append(result)
    async def compose(settings,prompt,evidence,check,**kwargs):
        section, = evidence['sections']
        attempts.append(section['section'])
        assert '流程从第 2 步开始' in prompt
        assert kwargs['request_seconds']==1200
        item, = section['facts']
        assert item['frames']==1 and 'layout' in item['points']
        topic, = section['topics']
        focus=dict(topic=topic['topic'],title='',text=topic['draft'])
        if rewrite:
            focus['text']+='影响 9 帧'
        return dict(sections=[dict(section=section['section'],paragraphs=[focus])])
    monkeypatch.setattr(summary_agent,'request_operation_json',compose)
    summary=ops.add_summaries(context,result,on_progress=publish)['overview']['agent_version_summary']
    assert len(previews)==1
    assert '涉及 1 帧，函数独占 Running累计 9 ms' in summary['html']
    assert '影响 9 帧' not in summary['html']
    assert '<ol class="summary-problems">' in summary['html']
    assert '</strong><p>' in summary['html']
    assert '<strong>关键证据</strong>' not in summary['html'] and '<strong>查证断点</strong>' not in summary['html']
    assert summary['generation_mode']==('deterministic' if rewrite else 'langchain')
    assert attempts.count('frames')==attempts.count('version')==(3 if rewrite else 1)


def test_shared_editor_retries_timeout_and_bad_json_and_recovers(monkeypatch):
    from perfsage.vnext import summary_editor as model

    html = model.section_html('version',[model.fact_html('<li>证据。</li>','single-problem-0')])
    plan = dict(sections=[dict(section='version',paragraphs=[dict(topic='f1',title='',text='{{f1}}')])])
    outcomes=iter([TimeoutError(),json.JSONDecodeError('bad response','',0),plan])
    calls=[]
    async def request(settings,prompt,evidence,check,**options):
        calls.append(options['request_seconds'])
        value=next(outcomes)
        if isinstance(value,Exception):
            raise value
        return value
    monkeypatch.setattr(summary_agent,'request_operation_json',request)
    assert model.edit({'enabled':True},html,lambda:None)[1]==dict(status='langchain_verified',plan=plan)
    assert calls==[1200,1200,1200]


def test_shared_editor_does_not_retry_authentication_failure(monkeypatch):
    import httpx
    from openai import AuthenticationError
    from perfsage.vnext import summary_editor as model

    html = model.section_html('version',[model.fact_html('<li>证据。</li>','single-problem-0')])
    calls=[]
    async def request(*args,**kwargs):
        calls.append(True)
        raise AuthenticationError('denied',response=httpx.Response(401,request=httpx.Request('POST','https://invalid.test')),
                                  body=None)
    monkeypatch.setattr(summary_agent,'request_operation_json',request)
    assert model.edit({'enabled':True},html,lambda:None)[1]==dict(
        status='deterministic_fallback',reason='AuthenticationError')
    assert calls==[True]


def test_single_version_themes_keep_resource_context_on_its_own_frame():
    from perfsage.vnext.single_version_themes import validate_themes

    evidence=dict(A1=dict(kind='aggregate',topic='io',frame_ref='frame-a'),
                  A2=dict(kind='aggregate',topic='scheduling',frame_ref='frame-b'),
                  T1=dict(kind='trace_wait',topic='io',frame_ref='frame-b',point='page_load'),
                  R1=dict(kind='same_frame_observation',frame_ref='frame-b',fully_occupied_runnable_ns=20),
                  R2=dict(kind='same_frame_observation',frame_ref='frame-c',fully_occupied_runnable_ns=20),
                  R3=dict(kind='same_frame_observation',frame_ref='frame-b',fully_occupied_runnable_ns=None))
    io=dict(topic='io',relation='single_topic',evidence=['A1','T1'],context=[])
    scheduling=dict(topic='scheduling',relation='single_topic',evidence=['A2'],context=['R1'])
    assert validate_themes(dict(themes=[io,scheduling]),evidence,version=False)==[io,scheduling]
    with pytest.raises(ValueError,match='across frame boundaries'):
        validate_themes(dict(themes=[io,dict(scheduling,context=['R2'])]),evidence,version=False)
    with pytest.raises(ValueError,match='does not change'):
        validate_themes(dict(themes=[io,dict(scheduling,context=['R3'])]),evidence,version=False)
    with pytest.raises(ValueError,match='does not change'):
        validate_themes(dict(themes=[dict(io,context=['R1'])]),evidence,version=False)
    with pytest.raises(ValueError,match='omitted verified'):
        validate_themes(dict(themes=[dict(io,evidence=['A1'])]),evidence,version=False)


def test_single_version_parallel_theme_requires_the_same_physical_frame():
    from perfsage.vnext.single_version_themes import _physical_frame, validate_themes

    sample=dict(source_id='capture',thread_id=4,start_ns=100,end_ns=200)
    frame=_physical_frame(sample)
    work=dict(kind='aggregate',topic='application_work',frame_ref=frame,estimated=False,
              representative=dict(wait_context=True,known_ns=10))
    lock=dict(kind='aggregate',topic='locks',frame_ref=frame,estimated=False,
              representative=dict(known_ns=8))
    theme=dict(topic='parallel',relation='parallel_frame',evidence=['A1','A2'],context=[])
    response=dict(themes=[theme])
    assert validate_themes(response,dict(A1=work,A2=lock),version=False)==[theme]
    for alternative in (dict(sample,source_id='another'),dict(sample,thread_id=5),dict(sample,end_ns=199)):
        with pytest.raises(ValueError,match='same frame'):
            validate_themes(response,dict(A1=work,A2=dict(lock,frame_ref=_physical_frame(alternative))),version=False)
    split=dict(themes=[dict(topic='application_work',relation='single_topic',evidence=['A1'],context=[]),
                       dict(topic='locks',relation='single_topic',evidence=['A2'],context=[])])
    with pytest.raises(ValueError,match='split verified'):
        validate_themes(split,dict(A1=work,A2=lock),version=False)


def test_single_version_cross_operation_blocking_points_require_shared_identity():
    from perfsage.vnext.single_version_themes import validate_themes

    wait=dict(kind='trace_wait',topic='io',point='page_load',operation='restart A',frame_ref=None)
    theme=dict(topic='io',relation='same_blocking_point',evidence=['T1','T2'],context=[])
    response=dict(themes=[theme])
    assert validate_themes(response,dict(T1=wait,T2=dict(wait,operation='restart B')),version=True)==[theme]
    with pytest.raises(ValueError,match='different blocking points'):
        validate_themes(response,dict(T1=wait,T2=dict(wait,point='another',operation='restart B')),version=True)
    with pytest.raises(ValueError,match='across operations'):
        validate_themes(response,dict(T1=wait,T2=wait),version=True)


@pytest.mark.parametrize('baseline_status',['normal','jank'])
def test_operation_input_keeps_saved_paired_baseline_and_difference_evidence(tmp_path,baseline_status):
    context,result=setup(tmp_path,[3])
    card=result['findings'].rows[0]['frame_card']
    card.update(baseline_match=dict(matched=True),baseline=dict(frame_status=baseline_status,
        frame_duration_ms=12,scheduler_states=[dict(name='Running',duration_ms=8)]),
        difference_results=[dict(root_cause='执行增量',status='supported',evidence='saved delta')],
        difference_investigation=dict(status='partial',unexplained_ns=1000),
        comparison_measurements=[dict(evidence='saved state comparison')],
        trace_evidence=dict(private_large_trace='excluded'))
    paths=ops._prepare(context,result,ops.select(result['overview']),lambda:None)
    path,count=next(iter(paths.values()))
    records=[json.loads(line) for line in path.read_text('utf-8').splitlines()]
    saved=records[1]
    for key in ('baseline','difference_results','difference_investigation'):
        assert all(saved[key].get(k)==v for k,v in card[key].items()) if isinstance(card[key],dict) else saved[key]==card[key]
    assert 'comparison_measurements' not in saved  # Also discard legacy saved card summaries.
    assert saved['comparison']==card['baseline_match']
    assert 'trace_evidence' not in saved
    assert count==len(records)


@pytest.mark.parametrize('executables',[1,2,3])
def test_operation_summaries_use_configured_codrax_pool_capacity(tmp_path,monkeypatch,executables):
    capacity=executables*3;count=capacity*2
    context,result=setup(tmp_path,list(range(count,0,-1)),executables)
    calls,state=transport(monkeypatch,barrier=Barrier(capacity))
    ops.add_summaries(context,result)
    assert len(calls)==count+1 and state['peak']==capacity
    assignment={operation:endpoint for kind,operation,endpoint in calls}
    assert assignment[None]=='fixture'
    assert [assignment['Op'+str(i)] for i in range(count)]==['fixture']*count


def test_operation_summary_concurrency_deduplicates_program_aliases(tmp_path,monkeypatch):
    context,result=setup(tmp_path,[1]*6,1)
    entry=context.manifest['config']['codrax']['executables'][0]
    context.manifest['config']['codrax']['executables'].append(dict(entry,id='same-program-alias'))
    calls,state=transport(monkeypatch,barrier=Barrier(3))
    ops.add_summaries(context,result)
    assert len(calls)==7 and state['peak']==3


def test_operation_summary_concurrency_is_bounded_by_selected_count(tmp_path,monkeypatch):
    context,result=setup(tmp_path,[2,1],3)
    calls,state=transport(monkeypatch,barrier=Barrier(2))
    ops.add_summaries(context,result)
    assert len(calls)==3 and state['peak']==2


def test_operation_summary_without_codrax_keeps_serial_report_fallback(tmp_path,monkeypatch):
    context,result=setup(tmp_path,[1]*6,0)
    calls,state=transport(monkeypatch)
    output=ops.add_summaries(context,result)
    assert len(calls)==7 and state['peak']==1
    assert output['overview']['agent_version_summary']['status']=='succeeded'


def test_ordinary_trace_preparation_failure_is_not_a_version_summary(tmp_path,monkeypatch):
    context,result=setup(tmp_path,[3])
    context.manifest['config'].pop('report_summary_scope')
    context.manifest['config']['summary_architecture']='langchain-framewise-codrax/1'
    result['report_layout']=dict(has_baseline=False)
    def fail(*a,**k):raise OSError('injected ordinary Trace preparation failure')
    monkeypatch.setattr(ops,'_prepare',fail)
    output=ops.add_summaries(context,result)
    assert 'agent_version_summary' not in output['overview']
    assert output['overview']['operation_comparison']['rows'][0]['agent_analysis']['status']=='failed'


@pytest.mark.parametrize('failure',['prepare','version_checkpoint','version_cache'])
def test_optional_summary_failure_still_publishes_base_report(tmp_path,monkeypatch,failure):
    from perfsage.vnext import run_publication
    from perfsage.vnext.frame_card_records import SCHEMA
    context,result=setup(tmp_path,[3]);transport(monkeypatch)
    original=copy.deepcopy(result['overview'])
    def fail(*a,**k):raise OSError('injected optional summary failure')
    if failure=='prepare':monkeypatch.setattr(ops,'_prepare',fail)
    elif failure=='version_checkpoint':monkeypatch.setattr(version_summary,'atomic_json',fail)
    else:
        ops.add_summaries(context,result)
        marker=next((context.run/'operation-summaries').glob('version-investigation-*/completed.json'))
        marker.write_text('{corrupt','utf-8')
    result['frame_card_schema']=SCHEMA
    state=dict(closed=False)
    monkeypatch.setattr(result['findings'],'close',lambda:state.update(closed=True),raising=False)
    def persist(context,validated,**kwargs):
        output=validated.result
        if not kwargs.get('terminal',True) and 'agent_version_summary' not in output['overview']:
            assert output['overview']['version_comparison']==original['version_comparison']
            return output
        summary=output['overview']['agent_version_summary']
        assert summary['status']==('failed' if failure=='prepare' else 'succeeded')
        if failure!='prepare':
            assert summary['synthesis_status']=='partial'
            assert summary['generation_mode']=='saved_operation_rollup'
        assert output['findings'] is result['findings']
        assert output['overview']['version_comparison']==original['version_comparison']
        if failure!='prepare':
            assert output['overview']['operation_comparison']['rows'][0]['agent_analysis']['status']=='succeeded'
        from perfsage.reporting import ReportRenderer
        from perfsage.vnext.legacy_report_adapter import _assemble_report
        from perfsage.vnext.report_models import ReportTotals,GroupCases,FrameCauseSummary,ReportAccounting
        data=_assemble_report(result={},profile=dict(pages=['overview'],has_baseline=True),comparison_summary={},
            totals=ReportTotals(1,1,1,0),frames=[],group_cases=GroupCases([],{}),roots=FrameCauseSummary([],[]),accounting=ReportAccounting([]))
        data['overview']['agent_version_summary']=output['overview']['agent_version_summary']
        html=ReportRenderer().render(data)
        assert ('版本总结生成失败' in html if failure=='prepare' else '版本总结（部分结果）' in html)
        assert 'injected optional' not in html
        (tmp_path/'base-report.html').write_text(html,'utf-8')
        return output
    monkeypatch.setattr(run_publication,'persist_analysis',persist)
    run_publication.publish_trace(context,result,[])
    assert state['closed'] and (tmp_path/'base-report.html').is_file()
    assert result['overview']==original


def test_cancellation_during_summary_error_stops_publication(tmp_path,monkeypatch):
    context,result=setup(tmp_path,[3]);state=dict(cancelled=False)
    def fail(*a,**k):
        state['cancelled']=True
        raise OSError('failure during cancellation')
    monkeypatch.setattr(ops,'_prepare',fail)
    with pytest.raises(native_unit.NativeUnitCancelled):
        ops.add_summaries(context,result,cancelled=lambda:state['cancelled'])


def test_failed_operation_retries_without_repeating_successes(tmp_path,monkeypatch):
    context,result=setup(tmp_path,[3,2,1])
    calls,_=transport(monkeypatch,failure='Op1')
    output=ops.add_summaries(context,result)
    assert output['overview']['agent_version_summary']['status']=='succeeded'
    analyses=[r['agent_analysis'] for r in output['overview']['operation_comparison']['rows']]
    assert [a['status'] for a in analyses]==['succeeded','failed','succeeded']
    assert analyses[1]==dict(status='failed',rank=2)
    assert output['overview']['agent_version_summary']['input_coverage']=='all_saved_frame_records'
    ops.add_summaries(context,output);assert len(calls)==5
    recovered_calls,_=transport(monkeypatch)
    recovered=ops.add_summaries(context,output)
    assert all(row['agent_analysis']['status']=='succeeded'
        for row in recovered['overview']['operation_comparison']['rows'])
    assert [call[1] for call in recovered_calls]==['Op1',None]


@pytest.mark.parametrize('synthesis_status',['partial','unavailable'])
def test_partial_summaries_are_visible_but_retried_on_next_invocation(tmp_path,monkeypatch,synthesis_status):
    context,result=setup(tmp_path,[3])
    calls,_=transport(monkeypatch)
    original=ops.invoke_summary
    def partial(*args,**kwargs):return dict(original(*args,**kwargs),synthesis_status=synthesis_status)
    monkeypatch.setattr(ops,'invoke_summary',partial)
    monkeypatch.setattr(summary_agent,'invoke_summary',partial)
    output=ops.add_summaries(context,result)
    analysis=output['overview']['operation_comparison']['rows'][0]['agent_analysis']
    assert analysis['status']=='succeeded' and analysis['synthesis_status']==synthesis_status
    assert output['overview']['agent_version_summary']['synthesis_status']==synthesis_status
    monkeypatch.setattr(ops,'invoke_summary',original)
    monkeypatch.setattr(summary_agent,'invoke_summary',original)
    recovered=ops.add_summaries(context,output)
    assert len(calls)==4
    assert recovered['overview']['agent_version_summary'].get('synthesis_status','complete')=='complete'
    ops.add_summaries(context,recovered)
    assert len(calls)==4


def test_cancelled_independent_operation_stops_publication(tmp_path,monkeypatch):
    context,result=setup(tmp_path,[3])
    transport(monkeypatch)
    def cancel(*args,**kwargs):raise native_unit.NativeUnitCancelled('cancelled')
    monkeypatch.setattr(ops,'invoke_summary',cancel)
    with pytest.raises(native_unit.NativeUnitCancelled):ops.add_summaries(context,result)


def test_tampered_saved_operation_is_rejected_without_extra_call(tmp_path,monkeypatch):
    context,result=setup(tmp_path,[3]);calls,_=transport(monkeypatch)
    output=ops.add_summaries(context,result)
    marker=next(path for path in (context.run/'operation-summaries').rglob('completed.json') if 'analysis' in json.loads(path.read_text('utf-8')))
    saved=json.loads(marker.read_text('utf-8'));report=saved['report']
    from pathlib import Path
    Path(report['html_path']).write_text('changed','utf-8')
    replay=ops.add_summaries(context,output)
    assert replay['overview']['operation_comparison']['rows'][0]['agent_analysis']['status']=='failed'
    assert len([call for call in calls if call[1] is not None])==1


def test_old_completed_operation_response_is_reused_without_model_call(tmp_path,monkeypatch):
    context,result=setup(tmp_path,[3]);calls,_=transport(monkeypatch)
    ops.add_summaries(context,result)
    marker=next(path for path in (context.run/'operation-summaries').rglob('completed.json') if 'analysis' in json.loads(path.read_text('utf-8')))
    saved=json.loads(marker.read_text('utf-8'));issues=saved['analysis'].pop('issues')
    report_path=Path(saved['report']['html_path'])
    legacy='<style>body{margin:24px}</style><p>已有结论</p><table><thead><tr><th>问题</th></tr></thead></table>'
    report_path.write_text(legacy,'utf-8')
    saved['report']['html_sha256']=ops.digest(report_path)
    saved['report'].pop('answer')
    marker.write_text(json.dumps(saved),'utf-8')
    (marker.parent/'response.json').write_text(json.dumps(dict(answer=dict(issues=issues))),'utf-8')
    replay=ops.add_summaries(context,result)
    assert len([call for call in calls if call[1] is not None])==1
    analysis=replay['overview']['operation_comparison']['rows'][0]['agent_analysis']
    assert analysis['html'].replace(ops.ISSUE_IMPACT_TABLE_STYLE,'',1)==legacy
    assert analysis['html'].count(ops.ISSUE_IMPACT_TABLE_STYLE)==1
    assert report_path.read_text('utf-8')==legacy


def test_missing_model_config_still_composes_visible_operation_failures(tmp_path,monkeypatch):
    context,result=setup(tmp_path,[3,2]);context.summary_model=None
    calls,_=transport(monkeypatch)
    output=ops.add_summaries(context,result)
    summary=output['overview']['agent_version_summary']
    assert summary['status']=='succeeded' and len(calls)==3


@pytest.mark.parametrize('has_baseline,version_scope,level',[(True,True,'medium'),(False,True,'medium'),(False,False,'high'),(False,False,'medium')])
def test_native_positive_operation_and_version_use_investigation_transport(tmp_path,monkeypatch,has_baseline,version_scope,level):
    from perfsage.vnext import tasks,summary_llm
    from perfsage.vnext.result_store import read_result
    from test_high_frame_agent import frames
    from test_workbench_execution import explicit_configuration
    target=tmp_path/'target.ftrace';target.write_text(frames(3),'utf-8')
    baseline=tmp_path/'baseline.ftrace';baseline.write_text(frames(1),'utf-8')
    config=explicit_configuration();config.update(analysis_intensity=level,report_summary_scope='version')
    if not version_scope:config.pop('report_summary_scope')
    # This test mocks the investigation transport; configure its CLI capability
    # explicitly instead of depending on a developer-machine executable.
    import sys
    config['codrax']=dict(enabled=False,semantic_version='fixture',executables=[dict(path=sys.executable)])
    calls=[]
    original='<p>保留自主归纳正文 & <b>帧内点位、冷热构成、操作时序</b></p>'
    def frame_report(endpoint,directory,packet,timeout,cancelled,*,argument_builder,**kwargs):
        calls.append(packet)
        assert timeout is None
        assert packet['analysis_task']==('trace_difference_analysis' if has_baseline else 'single_trace_interval_analysis')
        clips=packet['clips']
        assert 1<=len(clips)<=2 and len({clip['side'] for clip in clips})==len(clips)
        for clip in clips:
            assert clip['export_start_ns']==max(clip['trace_start_ns'],clip['start_ns']-200_000_000)
            assert clip['export_end_ns']==min(clip['trace_end_ns'],clip['end_ns']+200_000_000)
            receipt=clip['export_receipt']
            assert receipt['complete']
            assert (receipt['start_ns'],receipt['end_ns'])==(clip['export_start_ns'],clip['export_end_ns'])
            assert Path(clip['path']).is_file() and Path(clip['path']).stat().st_size>0
            assert Path(clip['path']).resolve() not in (target.resolve(),baseline.resolve())
        args=argument_builder(endpoint,packet,directory/'report.html',directory/'report.md',directory/'request.json')
        assert '--request' in args and '--log' not in args
        assert ('--htrace' in args)==(len(clips)==1)
        assert not any('frame-comparison' in value for value in args)
        assert str(target) not in args and str(baseline) not in args
        html=directory/'report.html';md=directory/'report.md'
        html.write_text('<h1>回答</h1>'+original,encoding='utf8');md.write_text('# 回答\n\nCodrax 原始逐帧结论',encoding='utf8')
        from perfsage.vnext.importer import digest
        return dict(html_path=str(html),markdown_path=str(md),html_sha256=digest(html),markdown_sha256=digest(md))
    monkeypatch.setattr('perfsage.vnext.agent_report.invoke_report',frame_report)
    async def aggregate(settings,evidence,packet,check,deadline,directory,investigations=None):
        if investigations is not None:
            investigations.delivered.update(investigations.targets)
            for identity in investigations.targets:
                candidate=investigations.candidates.get(identity)
                investigations.review([dict(target_observation_id=identity,decision='reference_only' if candidate else 'insufficient',candidate_observation_id=candidate or '',reason='saved candidate')])
        else:
            assert packet['summary_from_operations_only'] and packet['operation_summaries'][0]['frame_results']
            assert packet['operation_summaries'][0]['auxiliary_statistics']
        identity=next(iter(evidence.statistics.known));evidence.read(identity)
        answer=dict(summary='版本综合摘要' if investigations is None else '匹配复核',summary_evidence_refs=[identity],highlights=[],issues=[],other_issues='',limitations='Synthetic validation')
        return answer,dict(model_calls=1,model_timings=[],usage=[],tools=[],final_evidence_review=True,synthesis_status='complete')
    monkeypatch.setattr(summary_agent,'run_agent',aggregate)
    workspace=tmp_path/'engine'
    task=tasks.submit_trace_task(workspace,'native-compose',[str(target)],baseline=[str(baseline)] if has_baseline else None,configuration=config)
    completed=tasks.execute_task(workspace,task['run_id'],summary_model=dict(enabled=True,endpoints=[dict(
        id='fixture',url='https://model.invalid/chat/completions',model='fixture')]) if version_scope else None)
    assert completed['status']=='completed',completed
    result=read_result(completed['artifacts']['analysis.json'])
    if has_baseline:
        # Loose captures have no verified common execution or operation window.
        # Preserve the native statistics and stop before interval investigation.
        summary=result['overview']['agent_version_summary']
        assert summary['transport']=='saved-operation-statistics/1'
        assert summary['investigated_operation_count']==0 and not calls
        row,=result['overview']['operation_comparison']['rows']
        assert row['operation_evidence']['execution_flow']['executions'][0]['reason']=='execution_identity_unavailable'
        assert 'agent_analysis' not in row
        return
    if not version_scope and level!='high':
        assert not calls
        assert 'trace_frame_analysis' not in result['overview'] and 'agent_version_summary' not in result['overview']
        assert not list(workspace.rglob('trace-frame-analysis')) and not list(workspace.rglob('version-input.jsonl'))
        for row in result['overview']['operation_comparison']['rows']:
            assert '辅助统计与快速分析' in row['operation_statistics']['html']
        return
    if not version_scope:
        assert calls and 'agent_version_summary' not in result['overview']
        assert not list(workspace.rglob('version-input.jsonl'))
        assert not list(workspace.rglob('version-investigation-*'))
        ordinary=result['overview']['trace_frame_analysis']
        assert ordinary['status']=='succeeded' and ordinary['finished']==ordinary['total']==3
        assert not any(row.get('agent_analysis') for row in result['overview']['operation_comparison']['rows'])
        for row in result['overview']['operation_comparison']['rows']:
            assert '辅助统计与快速分析' in row['operation_statistics']['html']
        frames=[frame for group in ordinary['groups'] for frame in group['agent_analysis']['frame_comparisons']]
    else:
        summary=result['overview']['agent_version_summary']
        assert summary['schema']=='single-version-summary/1' and not calls
        assert '共 3 帧丢帧' in summary['html']
        row,=result['overview']['operation_comparison']['rows']
        assert row['operation_evidence']['summary_html'].startswith('<section><h2>操作总结</h2>')
        progress=Path(completed['artifacts']['analysis.json']).with_name('summary-progress.json')
        state=json.loads(progress.read_text('utf-8'))
        assert state['terminal_published'] and state['report_available'] and state['finished']==state['total']==1
        return
    assert len(frames)==3
    if not version_scope:
        cards={row['observation_id']:row['frame_card'] for row in result['findings'] if row.get('side')=='target'}
        for frame in frames:
            card=cards[frame['target_observation_id']]
            assert frame['report_scope']=={k:card.get(k) for k in ('app_name','test_scene_name','atom_scene_operation')}
    assert len({frame['investigation_id'] for frame in frames})==len(calls)>0
    assert len({packet['investigation_id'] for packet in calls})==len(calls)
    submitted=[identity for packet in calls for identity in packet['frames']]
    assert len(submitted)==len(set(submitted))==3
    assert set(submitted)=={frame['target_observation_id'] for frame in frames}
    assert all(frame['status']=='succeeded' and frame['report']['html_path'] for frame in frames)
    for investigation in {frame['investigation_id'] for frame in frames}:
        assert len({frame['report']['html_path'] for frame in frames if frame['investigation_id']==investigation})==1
    published=Path(completed['artifacts']['report.html']).read_text('utf-8')
    assert 'Codrax 原始逐帧结论' in unescape(published)


@pytest.mark.parametrize('length',[1601,8000])
def test_full_operation_answer_keeps_long_text_and_omits_question(tmp_path,length):
    path=tmp_path/'report.html';answer='证'*length
    path.write_text('<html><body><h1>问题</h1><p>PRIVATE_REQUEST</p><h1>回答</h1><p>'+answer+
        '</p><h2>逐帧证据</h2><p>TAIL_EVIDENCE</p></body></html>',encoding='utf-8')
    analysis=ops._analysis(dict(html_path=str(path)),tmp_path/'invocation')
    assert analysis['status']=='succeeded' and analysis['conclusion']==answer
    assert answer in analysis['html'] and 'TAIL_EVIDENCE' in analysis['html']
    assert 'PRIVATE_REQUEST' not in analysis['html'] and '<h1>问题</h1>' not in analysis['html']


def test_reading_fix_does_not_reuse_prior_operation_checkpoint(tmp_path,monkeypatch):
    context,result=setup(tmp_path,[3]);calls,_=transport(monkeypatch)
    current=ops.SCHEMA
    monkeypatch.setattr(ops,'SCHEMA','operation-agent-summary/4')
    ops.add_summaries(context,result)
    monkeypatch.setattr(ops,'SCHEMA',current)
    output=ops.add_summaries(context,result)
    assert len(calls)==4  # Both operation and version use new evidence generations.
    analysis=output['overview']['operation_comparison']['rows'][0]['agent_analysis']
    assert analysis['status']=='succeeded' and 'saved-evidence comparison' in analysis['html']
    assert len(list((context.run/'operation-summaries').rglob('completed.json')))==4
