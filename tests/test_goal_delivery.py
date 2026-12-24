"""Version issue count, evidence gaps and terminal workbench publication."""
import asyncio
import json

import pytest

from perfsage.vnext import analysis_focus, goal_review, operation_summary, summary_agent
from perfsage.vnext.finding_evidence import operation_key
from perfsage.workbench import worker


@pytest.mark.parametrize('single',[True,False])
def test_priority_is_not_an_issue_quota(monkeypatch,single):
    names=['锁等待','主线程计算','就绪延迟','资源读取','视图布局']
    facts={f'F{i}':dict(kind='root',point=name,operation='启动') for i,name in enumerate(names)}
    issues=[dict(priority='P1' if i<2 else 'P2',title=name,text=name+'耗时较长',
                 claim='mechanism',refs=[ref],reason='有直接量测',limit='')
            for i,(name,ref) in enumerate(zip(names,facts))]
    async def respond(settings,prompt,evidence,check,**kwargs):
        assert '最多三条' not in prompt
        return kwargs['validate'](dict(overview='启动阶段有多个慢点',overview_refs=['F0'],
            items=issues,_version_run=dict(evidence_reads=[list(facts)])))
    monkeypatch.setattr(summary_agent,'request_report_json',respond)
    answer=asyncio.run(operation_summary.request_version_findings({},facts,[],lambda:None,
                         catalog=dict(single_version=single,operations={})))
    assert [i['title'] for i in answer['items']]==names
    row=dict(app_name='app',test_scene_name='用例',atom_scene_operation='启动')
    key=operation_key(row)
    ir=dict(overview=answer['overview'],items=[dict(i,case_count=1) for i in answer['items']],
            bindings={ref:dict(operation_id=key) for ref in facts},
            operation_findings=[dict(operation_id=key,decision_key=k) for k in ('D1','D2','D3')])
    audit=dict(dispositions=[dict(decision_key='D1',decision='merged',issue=4,reason='已纳入'),
                             dict(decision_key='D2',decision='deferred',issue=0,reason='缺少<线程>')],
               unresolved=['D3'])
    html=operation_summary.version_findings_html(ir,[row],facts,audit)
    main,more=html.split('<details class="version-deferred">')
    assert 'version-more' not in html and main.count('class="version-issue"')==len(names)
    assert [main.index(name) for name in names]==sorted(main.index(name) for name in names)
    assert '已纳入' not in html and '缺少&lt;线程&gt;' in more and '未完成复核' in more
    assert main.count('data-version-operation-row="0"')==len(names)
    assert more.count('data-version-operation-row="0"')==2


def test_terminal_goals_are_separate_from_engine_success(tmp_path,monkeypatch):
    receipt=dict(final=True,completion='open',status='planned',review=dict(gap_summary='缺少操作窗口'))
    result=dict(platform_reports=dict(guest=dict(overview=dict(main_agent=receipt)),
                harmony=dict(overview=dict(main_agent=dict(final=True,status='no_operations',completion='open')))))
    outcome=goal_review.delivery(result)
    assert outcome==dict(status='open',platforms={'guest':'缺少操作窗口'})
    path=tmp_path/'analysis.json'
    path.write_text(json.dumps(dict(goal_outcome=outcome)),encoding='utf8')
    monkeypatch.setattr('perfsage.workbench.artifacts._controlled',lambda store,project,p:p)
    monkeypatch.setattr(worker,'optional_input_summary',lambda *args:dict(input_error_count=0))
    engine=dict(status='completed',artifacts={'analysis.json':str(path)})
    def publish():
        return worker.publication_summary(None,dict(project_id='project'),{},engine)
    status,summary=publish()
    assert status=='partial' and summary['goal_outcome']==outcome
    assert engine['status']=='completed'
    receipt.update(final=False)
    assert goal_review.delivery(result) is None
    receipt.update(final=True,completion='answered')
    assert goal_review.delivery(result) is None
    path.write_text('{}',encoding='utf8')
    assert publish()==('completed',dict(input_error_count=0))
    engine['status']='failed'
    assert publish()[0]=='failed'


def test_custom_goal_is_projected_without_exposing_the_user_prompt():
    focus=dict(final=True,completion='open',questions=[dict(topic='private')])
    outcome=goal_review.delivery(dict(overview=dict(analysis_focus=focus)))
    assert 'default' in outcome['platforms'] and 'private' not in str(outcome)


@pytest.mark.parametrize('platform',['harmony','aosp','guest'])
def test_missing_catalog_then_complete_measurement_replaces_gap(platform):
    row=dict(app_name='app',test_scene_name='冷启动',atom_scene_operation='未提供操作',
        operation_statistics=dict(comparison_coverage=dict(common_executions=1,comparable_frame_count_delta=1)))
    evidence=row['operation_evidence']=dict(summary_html='统计',focus_coverage=dict(comparable_stages=0),
        execution_flow=dict(scope_catalog_status='not_installed',executions=[
            dict(coverage_gaps=dict(target={'s':'operation_window_unavailable'}))]))
    key=operation_key(row)
    receipt=dict(policy='version-goal/10',custom=False,goal='comparison',operation_limit=5,
                 selected=[key],platform=platform,status='planned')
    overview=dict(operation_comparison=dict(rows=[row]),agent_version_summary=dict(status='succeeded',html='版本'))
    analysis_focus.publish(overview,receipt,final=True)
    assert 'scope_catalog.py' not in overview['agent_version_summary']['html']
    assert 'scope_catalog.py' in goal_review.delivery(dict(overview=overview))['platforms']['default']
    assert '系统资源证据不足' in goal_review.delivery(dict(overview=overview))['platforms']['default']
    evidence.update(focus_coverage=dict(comparable_stages=1),
        focus_measurements=[dict(metric=m,difference_ns=0) for m in ('running_ns','runnable_ns')],
        resource_review=dict(status='answered',total=1,covered={},limits=[]))
    overview['agent_version_summary']['version_input_coverage']=dict(unresolved_findings=1)
    analysis_focus.publish(overview,receipt,final=True)
    assert overview['main_agent']['review']['open_goals']==[dict(operation_id=None,goal='version_coverage')]
    overview['agent_version_summary']['version_input_coverage']['unresolved_findings']=0
    analysis_focus.publish(overview,receipt,final=True)
    assert goal_review.delivery(dict(overview=overview)) is None
    assert '部分完成' not in overview['agent_version_summary']['html']


def test_guest_scheduler_and_host_limit_are_kept_separate():
    evidence=dict(summary_html='统计',focus_coverage=dict(comparable_stages=2,
                  gaps=[dict(reason='main_scheduler_incomplete')]),
                  resource_review=dict(status='unavailable',limits=['仅核实客体主线程，宿主资源未知']))
    row=dict(app_name='app',test_scene_name='冷启动',atom_scene_operation='启动',operation_evidence=evidence)
    receipt=dict(policy='version-goal/10',custom=False,goal='comparison',operation_limit=5,
                 selected=[operation_key(row)],platform='guest',status='planned')
    overview=dict(operation_comparison=dict(rows=[row]),agent_version_summary=dict(status='succeeded',html='版本'))
    analysis_focus.publish(overview,receipt,final=True)
    summary=overview['main_agent']['review']['gap_summary']
    assert '主线程调度记录未覆盖完整阶段' in summary and '宿主资源未知' in summary
