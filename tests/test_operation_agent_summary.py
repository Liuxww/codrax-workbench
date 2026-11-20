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
    from perfsage.vnext import run_publication
    from perfsage.vnext.frame_card_records import SCHEMA

    context,result=setup(tmp_path,[8,7,6,5,4,1,0,-5])
    context.manifest['config'].update(summary_architecture='langchain-framewise-codrax/1',analysis_intensity=level)
    result['frame_card_schema']=SCHEMA
    monkeypatch.setattr(result['findings'],'close',lambda:None,raising=False)
    publications=[];investigated=[]
    def persist(context,validated,*,terminal=True,**kwargs):
        publications.append((validated.result,terminal))
        return validated.result
    monkeypatch.setattr(run_publication,'persist_analysis',persist)

    def run(context,operation,*args,**kwargs):
        first,terminal=publications[0]
        assert not terminal and all(row.get('operation_statistics') for row in first['overview']['operation_comparison']['rows'])
        investigated.append(operation['frame_count_delta'])
        if operation['frame_count_delta']==8:
            finding=dict(status='succeeded',answer_markdown='## 结论\n- 本区间出现新增 & 等待，修正预分析判断。\n\n## 证据\n原始点位')
            return dict(status='succeeded',frame_comparisons=[finding,finding])
        return dict(status='failed')
    monkeypatch.setattr(ops,'_run',run)
    def version(context,combined,*args,**kwargs):
        rows=combined['overview']['operation_comparison']['rows']
        assert sum('agent_analysis' in row for row in rows)==expected
        return combined
    monkeypatch.setattr(version_summary,'add_investigation',version)
    output=run_publication.publish_trace(context,result,[])
    for snapshot in (publications[0][0],output):
        rows=snapshot['overview']['operation_comparison']['rows']
        assert len(rows)==8 and all(row['operation_statistics']['retained_statistics'] for row in rows)
    assert [terminal for _,terminal in publications]==[False]*(expected+2)+[True]
    first=next(row for row in publications[0][0]['overview']['operation_comparison']['rows'] if row['frame_count_delta']==8)
    revised=next(row for row in publications[-2][0]['overview']['operation_comparison']['rows'] if row['frame_count_delta']==8)
    assert first['operation_evidence'].get('summary_revision') is None
    assert 'ledger' in first['operation_evidence']
    assert revised['operation_evidence']['summary_revision']==2
    assert revised['operation_evidence']['ledger']==first['operation_evidence']['ledger']
    assert revised['operation_evidence']['summary_html'].count('本区间出现新增 &amp; 等待，修正已有记录判断。')==1
    assert '预分析' not in revised['operation_evidence']['summary_html']
    assert 'codrax agent' not in revised['operation_evidence']['summary_html']
    assert '原始点位' not in revised['operation_evidence']['summary_html']
    pending=[row for row in publications[0][0]['overview']['operation_comparison']['rows'] if 'agent_analysis' in row]
    assert len(pending)==expected and all(row['agent_analysis']['status']=='pending' for row in pending)
    assert sorted(investigated,reverse=True)==[8,7,6,5,4,1][:expected]


def test_agent_starts_only_after_first_operation_report_is_published(tmp_path,monkeypatch):
    from perfsage.vnext.frame_card_records import SCHEMA

    context,result=setup(tmp_path,[8])
    context.manifest['config']['summary_architecture']='langchain-framewise-codrax/1'
    result['frame_card_schema']=SCHEMA
    publications=[]
    calls=[]
    monkeypatch.setattr(ops,'_run',lambda *args,**kwargs:calls.append(True))
    def reject(snapshot,**kwargs):
        publications.append(snapshot)
        return False
    output=ops.add_summaries(context,result,on_progress=reject)
    assert len(publications)==1
    assert not calls
    assert output['overview']['operation_comparison']['rows'][0]['operation_evidence']['ledger']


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
def test_single_version_summarizes_top_counts_and_composes_version(tmp_path,monkeypatch,partial):
    context,result=setup(tmp_path,[1,6,3,5,4,2,0])
    result['report_layout']=dict(has_baseline=False)
    result['findings'].rows=[row for row in result['findings'].rows if row['side']=='target']
    target=sum(row['count'] for row in result['findings'].rows)
    result['overview']['version_comparison']=dict(target_frame_count=target)
    result['overview']['operation_comparison']=operation_comparison(result['findings'].rows,target,0,complete=not partial)
    calls,_=transport(monkeypatch)
    output=ops.add_summaries(context,result)
    assert len(calls)==6
    summary=output['overview']['agent_version_summary']
    assert summary['operation_count']==7 and 'Overall' in summary['html']
    assert '增量' not in summary['html'] and '基线影响' not in summary['html']
    for path in (context.run/'operation-summaries').rglob('input.jsonl'):
        header=json.loads(path.read_text('utf-8').splitlines()[0])
        if 'operation' not in header:continue
        assert header['operation']['has_baseline'] is False
        assert 'baseline_count' not in header['operation'] and 'frame_count_delta' not in header['operation']
    ops.add_summaries(context,output)
    assert len(calls)==6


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
        assert ('总结未生成' in html if failure=='prepare' else '版本总结（部分结果）' in html)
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
        assert '--request' in args and '--log' in args
        assert ('--htrace' in args)==(len(clips)==1)
        assert args.count('--log')==len(clips)+1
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
        assert summary['transport']==summary_agent.SCHEMA and summary['operation_count']==1
        analysis=result['overview']['operation_comparison']['rows'][0]['agent_analysis']
        frames=analysis['frame_comparisons']
        assert analysis['status']=='succeeded'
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
    if version_scope:
        assert original in unescape(analysis['html']) and '版本综合摘要' in summary['html']
        assert analysis['retained_statistics'] and not analysis['issues']
    published=Path(completed['artifacts']['report.html']).read_text('utf-8')
    if version_scope:assert '预分析根因统计' in unescape(published)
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
