"""Medium single-version dispatch, without a model or a live service."""
from contextlib import nullcontext
import subprocess
from types import SimpleNamespace

import pytest

from perfsage import codrax_runtime
from perfsage.vnext import agent_report, analysis_focus, run_publication, single_version_summary
# Load the investigation planner before the dispatch-only stubs below.
# Its direct import must never retain a stub after monkeypatch teardown.
from perfsage.vnext import frame_investigation, summary_framewise, summary_trace_intervals, trace_frame_analysis as trace
from perfsage.workbench import processes
from test_trace_frame_analysis import ordinary


@pytest.mark.parametrize('platform',['android','harmony','guest'])
def test_automatic_followup_samples_without_reusing_or_cutting_deadline(tmp_path,monkeypatch,platform):
    assert frame_investigation.plan_interval_groups is summary_trace_intervals.plan_interval_groups
    context,result=ordinary(tmp_path,'medium',deltas=[2])
    context.config=context.manifest['config']
    context.config.update(report_summary_scope='version')
    context.config['codrax']['executables']=context.config['codrax']['executables'][:1]
    overview=result['overview']
    row=overview['operation_comparison']['rows'][0]
    key=analysis_focus.operation_id(row)
    receipt=dict(policy='version-goal/10',custom=False,goal='single',selected=[key],status='planned',
                 platform=platform,followups={key:'timing'},operation_limit=5)
    overview.update(main_agent=receipt,agent_version_summary=dict(schema=single_version_summary.SCHEMA))
    questions=analysis_focus.questions_for(receipt,key)
    row['operation_evidence']=dict(focus_questions=questions)
    first=result['findings'].rows[0]
    result['findings'].rows.extend(dict(first,observation_id=i,start_ns=n,end_ns=n+500)
                                   for i,n in [('second',1000),('third',2000)])
    result['frame_problem_index']=dict(groups=[dict(id='g',members=['target-0','second'])],
        representatives=[dict(group_id='g',observation_id='second')])
    progress=[]
    context.summary_observer=progress.append
    calls=[]
    def investigate(plan,group,deadline,cancelled):
        assert deadline is None and plan.operation['focus_questions']==questions and not plan.group_checks
        calls.extend(group['target_ids'])
        return dict(status='succeeded')
    monkeypatch.setattr(run_publication,'persist_analysis',lambda context,validated,**kw:validated.result)
    monkeypatch.setattr(summary_trace_intervals,'plan_interval_groups',
        lambda inputs,targets:([dict(id=i,target_ids=[i]) for i in targets],{}))
    monkeypatch.setattr(summary_framewise.FramewisePlan,'_submit_clip_batches',lambda *a:({},{}))
    monkeypatch.setattr(summary_framewise.FramewisePlan,'investigate_group',investigate)
    output=run_publication.publish_trace(context,result,[])
    stage=output['overview']['trace_frame_analysis']
    assert calls==['second']
    assert (stage['finished'],stage['deferred'],stage['failed'],stage['total'])==(1,2,0,3)
    assert progress[-1]['frame_progress']['deferred']==2
    frames=stage['groups'][0]['agent_analysis']['frame_comparisons']
    assert [f['status'] for f in frames]==['not_investigated','succeeded','not_investigated']
    assert not any(f.get('answer_markdown') for f in frames if f['status']=='not_investigated')
    overview=output['overview']
    overview['agent_version_summary'].update(html='结论',status='succeeded')
    analysis_focus.review(overview,receipt,final=True)
    assert overview['main_agent']['review']['frame_coverage']['deferred']==2
    assert '另有 2 帧仅保留预分析' not in overview['agent_version_summary']['html']
    assert overview['main_agent']['review']['operations'][0]['investigation']=='succeeded'


def test_no_cross_operation_seed_or_narrowing_special_requests():
    index=dict(groups=[dict(id='g',members=['a','b','c','d'])],
               representatives=[dict(group_id='g',observation_id='a')])
    groups=[dict(operation_id='x',target_ids=['a','b']),dict(operation_id='y',target_ids=['c','d'])]
    assert trace.representative_scope(index,groups)=={'a','c'}
    for origin in ['user','derived','followup','unknown']:
        groups[1]['focus_questions']=[dict(origin=origin)]
        assert trace.representative_scope(index,groups,automatic_followups=True)=={'a','c','d'}


def test_limit_stops_queued_dispatch_without_converting_pending_to_failure(tmp_path,monkeypatch):
    context,result=ordinary(tmp_path,'medium',deltas=[1,2,3])
    context.manifest['config']['codrax']['executables']=context.manifest['config']['codrax']['executables'][:1]
    calls=[]
    budget=trace.FrameBudget(sample=False,notify=lambda n:None)
    def investigate(plan,group,deadline,cancelled):
        calls.extend(group['target_ids'])
        if len(calls)==1:return dict(status='succeeded')
        budget.rate_limit(3)
        return dict(status='failed')
    monkeypatch.setattr(summary_trace_intervals,'plan_interval_groups',
        lambda inputs,targets:([dict(id=i,target_ids=[i]) for i in targets],{}))
    monkeypatch.setattr(summary_framewise.FramewisePlan,'_submit_clip_batches',lambda *a:({},{}))
    monkeypatch.setattr(summary_framewise.FramewisePlan,'investigate_group',investigate)
    out=trace.analyze(context,result,trace.frame_groups(result),resume_investigation=True,budget=budget)
    stage=out['overview']['trace_frame_analysis']
    assert calls==['target-0','target-1']
    assert stage['stop_reason']=='rate_limited' and stage['status']=='partial'
    assert (stage['finished'],stage['failed'],stage['deferred'])==(2,1,1)
    assert stage['groups'][-1]['agent_analysis']['frame_comparisons'][0]['reason']=='rate_limited'


def test_only_consecutive_renderer_rate_limits_stop_active_attempt(tmp_path,monkeypatch):
    seen=[]
    budget=trace.FrameBudget(sample=True,notify=lambda n,waiting=False:seen.append('waiting' if waiting else n))
    limited='↻ 正在重新请求模型 (第 1/5 次,等 8s) · 被临时限流'
    lines=['› 分析 · 第 1 轮 · 等待模型响应 已 30s',limited,'→ Investigating',limited,'↻ retrying model request (attempt 1/5, in 8s) · stream stalled',
           limited,'› 分析 · 第 1 轮 · 等待模型响应 已 30s',limited,limited]
    clock=[0.]
    class Process:
        stdin=SimpleNamespace(close=lambda:None)
        returncode=None
        def wait(self,timeout):
            clock[0]+=1
            with (tmp_path/'agent.log').open('a',encoding='utf8') as log:
                log.write(lines.pop(0)+'\n')
            raise subprocess.TimeoutExpired('test',timeout)
    monkeypatch.setattr(agent_report,'time',SimpleNamespace(monotonic=lambda:clock[0]))
    monkeypatch.setattr(codrax_runtime,'running',lambda *args:nullcontext())
    monkeypatch.setattr(processes,'ProcessTree',lambda *args,**kw:SimpleNamespace(
        process=Process(),pid=123,sample=lambda:None,terminate=lambda:None,close=lambda:None))
    with pytest.raises(agent_report.CodraxRateLimited):
        agent_report.invoke_report(dict(id='test',path='test'),tmp_path,{},None,lambda:False,
            argument_builder=lambda *args:[],task_name='test',endpoint_admitted=True,
            watch_progress=True,frame_budget=budget)
    assert not lines and seen==['waiting',1,0,1,0,1,2,3] and budget.reason=='rate_limited'
