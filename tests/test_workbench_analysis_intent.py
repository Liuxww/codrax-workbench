"""Regression cases for workbench analysis questions and scoped answers."""
import json
from types import SimpleNamespace

import pytest
from test_workbench_app import service

from perfsage.workbench.report_references import ReportReferences
from perfsage.workbench.contracts import WorkbenchError


def test_task_freezes_focus_before_reuse_and_rejects_unsupported_scopes(service):
    from perfsage.workbench.inputs import prepare_dataset

    app,client,headers,project,_=service
    base='/api/workbench/v1/projects/'+project['id']
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    datasets=[]
    for side in ('target','baseline'):
        trace=b'     demo-10 (   10) [000] .... 1.000001: tracing_mark_write: B|10|doFrame\n     demo-10 (   10) [000] .... 1.020001: tracing_mark_write: E\n'
        item=client.post(base+'/uploads',params=dict(name=side+'.ftrace',side=side),content=trace,headers=headers).json()
        prepare_dataset(app.state.store,item['id'])
        datasets.append(item['id'])
    def submit(key,**kw):
        payload=dict(kind='trace',dataset_ids=datasets,dataset_roles=dict(zip(datasets,('target','baseline'))),
                     profile_id=profile,request_key=key)
        return client.post(base+'/jobs',headers=headers,json=dict(payload,**kw))

    first=submit('a',analysis_intent='  核实 Layout  ')
    assert first.status_code==202,first.text
    job=first.json()['id']
    with app.state.store.db() as db:
        stored=db.execute('SELECT * FROM jobs WHERE id=?',(job,)).fetchone()
        frozen=json.loads(stored['request'])
    assert frozen['analysis_intent']=='核实 Layout'
    assert submit('b',analysis_intent='核实 Layout').json()['id']==job
    assert submit('c',analysis_intent='核实渲染等待').json()['id']!=job
    ordinary=submit('d').json()['id']
    assert ordinary!=job and submit('e',analysis_intent=' ').json()['id']==ordinary
    with app.state.store.db() as db:
        default_job=db.execute('SELECT * FROM jobs WHERE id=?',(ordinary,)).fetchone()
        automatic=json.loads(default_job['request'])
    assert automatic['workbench_agent_policy']=='version-goal/14' and 'analysis_intent' not in automatic
    assert submit('f',analysis_intent='x'*4097).status_code==400
    assert submit('g',kind='startup',analysis_intent='x').status_code==400
    assert submit('h',dataset_ids=datasets[:1],dataset_roles={datasets[0]:'target'},analysis_intent='x').status_code==400
    from perfsage.workbench import worker
    submitted=worker.submit_analysis(app.state.store,stored,frozen)
    assert submitted['run_id']
    workspace=worker.execution_workspace(app.state.store,stored)
    completed=worker.tasks.execute_task(workspace,submitted['run_id'],defer_retention=True)
    assert completed['status']=='completed',completed
    run=worker.tasks.task_execution_directory(workspace,submitted['run_id'])
    manifest=json.loads((run/'import.json').read_text(encoding='utf8'))
    assert manifest['config']['analysis_intent_id'].startswith('focus/1:')
    assert manifest['config']['workbench_agent_policy']=='version-goal/7'
    assert manifest['config']['report_summary_scope']=='version'
    assert '核实 Layout' not in json.dumps(manifest,ensure_ascii=False)
    from perfsage.output_branding import report_path
    page=report_path(run).read_text(encoding='utf8')
    assert '分析关注点' not in page and '未找到对应操作' in page
    assert '核实 Layout' not in page
    from perfsage.vnext.result_store import read_result
    default_run=worker.submit_analysis(app.state.store,default_job,automatic)
    workspace=worker.execution_workspace(app.state.store,default_job)
    completed=worker.tasks.execute_task(workspace,default_run['run_id'],defer_retention=True)
    assert completed['status']=='completed'
    run=worker.tasks.task_execution_directory(workspace,default_run['run_id'])
    saved=read_result(run/'analysis.json')
    for part in (saved.get('platform_reports') or {'all':saved}).values():
        receipt=part['overview']['main_agent']
        assert receipt['goal']=='comparison' and receipt['status']=='no_operations'
        assert receipt['final'] and receipt['review']['version_available']
        assert 'analysis_focus' not in part['overview']
    page=report_path(run).read_text(encoding='utf8')
    assert '分析关注点' not in page and '没有可供调查的操作' in page

    # Simulate an existing client retry after an upgrade, on this disposable project only.
    from perfsage.workbench.contracts import request_digest
    for policy in ('version-goal/6','version-goal/5','version-goal/4','version-goal/3','version-goal/2','version-goal/1',None):
        old=dict(automatic)
        if policy:
            old['workbench_agent_policy']=policy
        else:
            del old['workbench_agent_policy']
        with app.state.store.db(write=True) as db:
            db.execute('UPDATE jobs SET request=?,request_digest=? WHERE id=?',
                       (json.dumps(old),request_digest(old),ordinary))
            alias='analysis-request:'+request_digest([project['id'],default_job['creator'],'e'])
            db.execute('UPDATE settings SET value=? WHERE key=?',
                       (json.dumps(dict(job=ordinary,digest=request_digest(old))),alias))
        assert submit('d').json()['id']==ordinary
        assert submit('d',analysis_intent='核对新增目标').status_code==409
        assert submit('e').json()['id']==ordinary
        assert submit('e',analysis_intent='核对新增目标').status_code==409


@pytest.mark.parametrize("text,claim", [
    ("多出的4帧全部来自仅目标侧采集：导航线程视图3帧与Worker 1帧。", "多出的4次全部出现在导航应用上"),
    ("多出的4帧全部来自仅目标侧采集：导航线程视图3帧与Worker 1帧。", "导航场景中多记录了 4 次卡顿"),
    ("可比样本丢帧净差为 0。", "可比样本丢帧净差为 0，没有证据说明启动变慢"),
    ("可比样本丢帧净差为 0。", "启动没有变慢"),
    ("可比样本丢帧净差 +0 帧，丢帧数持平。", "可以排除局部耗时增加"),
    ("无法确认应用或进程归属。原始标签可能是线程名。", "四帧都来自地图应用"),
    ("无法确认应用或进程归属。", "后台线程应用多了 1 帧"),
])
def test_real_excerpt_does_not_prove_wrong_scope(text, claim):
    refs = ReportReferences()
    refs.register(dict(status='ready', job_id='test', excerpts=[dict(text=text)]), '', findings=True)
    with pytest.raises(WorkbenchError) as error:
        refs.finish(claim+'[1]', repair_scope=True)
    assert error.value.code == 'unsupported_performance_scope'
    assert claim not in refs.finish(claim+'[1]')['reply']
    assert text in refs.finish(text+'[1]', repair_scope=True)['reply']


def test_focus_admission_keeps_zero_and_negative_deltas_and_existing_budget():
    from perfsage.vnext.analysis_focus import admit
    operations = [dict(operation_id=str(i), frame_count_delta=-i, target_count=0)
                  for i in range(6)]
    questions = [dict(id='Q1', operations=['5','0','1','2','3','4'], explicit=True)]
    selected, deferred = admit(operations, [], questions, 'medium')
    assert [op['operation_id'] for op in selected] == ['5','0','1','2','3']
    assert deferred == ['4']
    assert len(admit(operations, [], questions, 'high')[0]) == 6
    assert not admit(operations, [], questions, 'low')[0]


def test_answered_counts_release_slots_without_readmitting_on_resume():
    from perfsage.vnext.analysis_focus import allocate_followup, operation_id
    row=dict(app_name='a',test_scene_name='c',atom_scene_operation='滑动',
             operation_statistics=dict(comparison_coverage=dict(comparable_frame_count_delta=0)))
    key=operation_id(row)
    plan=dict(defaults=['1','2','3','4','5'],selected=[key,'1','2','3','4'],deferred=['5'],
              questions=[dict(id='Q1',topic='是否减少丢帧',metric='jank',markers=[],operations=[key])])
    decision=allocate_followup(plan,[row])
    assert decision['statistics_only']==[key] and decision['backfill']==['5'] and not decision['deferred']
    assert allocate_followup(decision,[]) is decision
    row['operation_statistics']['comparison_coverage']['common_executions']=0
    assert allocate_followup(plan,[row])['deferred']==['5']


def test_main_agent_uses_catalogue_and_resumes_without_replanning(monkeypatch):
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage
    from perfsage.vnext import analysis_focus

    class LocalModel(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            assert [t.name for t in tools] == ['list_operations']
            return self

    model=LocalModel(responses=[
        AIMessage(content='',tool_calls=[dict(name='list_operations',args=dict(search='首次滑动'),id='call')]),
        AIMessage(content=json.dumps(dict(questions=[
            dict(topic='首次滑动主线程耗时是否下降',operations=[65],explicit=True,metric='running_ns',source_quote='首次滑动'),
            dict(topic='工作是否延后',operations=[65],explicit=False,metric='mechanism',
                 expected_signal='同一内容只布局一次',counterexample='下一帧再次布局')]))),
    ])
    monkeypatch.setattr('langchain_openai.ChatOpenAI',lambda **kw:model)
    operations=[dict(operation_id=str(i),app_name='app',test_scene_name='场景',target_count=0,baseline_count=1,
                     atom_scene_operation='首次滑动' if i==65 else '点击') for i in range(1,66)]
    settings=dict(endpoints=[dict(model='test',url='https://test.invalid/chat/completions',api_key='test')],
                  analysis_intent='核实首次滑动优化')
    context=SimpleNamespace(manifest=dict(config=dict(analysis_intent_id='focus/1:abc')))
    plan,selected=analysis_focus.plan(context,settings,operations,[],lambda:None)
    assert plan['status']=='planned'
    assert plan['inspected']==65
    assert plan['questions'][0]['source_span']==[2,6] and 'source_quote' not in plan['questions'][0]
    from perfsage.vnext.summary_framewise import _interval_prompt
    prompt=_interval_prompt({},'调查',dict(focus_questions=analysis_focus.questions_for(plan,'65')))
    assert '同一内容只布局一次' in prompt and '下一帧再次布局' in prompt and 'source_span' not in prompt
    assert [op['operation_id'] for op in selected]==['65']
    assert analysis_focus.plan(context,None,operations,[],lambda:None,plan)==(plan,selected)


def test_published_answers_are_scoped_and_refresh_once():
    from perfsage.vnext import analysis_focus
    row=dict(app_name='a',test_scene_name='c',atom_scene_operation='首页',target_count=0,baseline_count=2,
             operation_statistics=dict(comparison_coverage=dict(comparable_frame_count_delta=0)))
    key=analysis_focus.operation_id(row)
    receipt=dict(status='planned',questions=[dict(id='Q1',topic='丢帧变化',operations=[key],metric='jank'),
        dict(id='Q2',topic='其他<script>',operations=[],metric='mechanism')],deferred=[])
    overview=dict(operation_comparison=dict(rows=[row]),agent_version_summary=dict(html='常规结论'))
    for final in (False,True):
        analysis_focus.publish(overview,receipt,final=final)
    html=overview['agent_version_summary']['html']
    assert html.count('分析关注点')==1 and html.endswith('常规结论')
    assert '净差 +0 帧' in html and '未定位' in html and '<script>' not in html
    assert overview['analysis_focus']['answers'][0]['operations'][0]['status']=='answered'


@pytest.mark.parametrize('platform',['aosp','harmony','guest'])
def test_focus_without_jank_anchors_uses_native_stage(tmp_path,platform):
    from perfsage.vnext.analysis_focus import measure
    from perfsage.vnext.summary_sources import SummarySourceInputs
    from test_native_parallel_1_sources_scopes import _config

    sources=[]
    bounds={}
    for side,ms in [('target',4),('baseline',6)]:
        trace=tmp_path/(side+'.ftrace')
        trace.write_text(
            'idle-0 (0) [000] .... 0.999: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=app next_pid=12 next_prio=120\n'
            'app-12 (12) [000] .... 1.000: tracing_mark_write: B|12|Layout\n'
            f'app-12 (12) [000] .... 1.00{ms}: sched_switch: prev_comm=app prev_pid=12 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120\n'
            'idle-0 (0) [000] .... 1.008: sched_waking: comm=app pid=12 prio=120 target_cpu=000\n'
            'app-12 (12) [000] .... 1.009: tracing_mark_write: E|12\n',encoding='utf8')
        sources.append(dict(source_id=side,side=side,path=str(trace),status='observed',format='text_ftrace',platform=platform))
        bounds[side]=[1_000_000_000,1_008_000_000]
    inputs=SummarySourceInputs(tmp_path,dict(sources=sources,config=_config()))
    execution=dict(execution_id='r',paired_sources=dict(target='target',baseline='baseline'),status='comparable',
                   stages=[dict(index=0,windows=bounds)])
    row=dict(app_name='app',test_scene_name='c',atom_scene_operation='首页',target_count=0,baseline_count=0,
             operation_evidence=dict(execution_flow=dict(executions=[execution])))
    questions=[dict(id='Q1',metric='running_ns',markers=[])]
    result=measure(row,questions,inputs,lambda:None)['operation_evidence']
    if platform=='guest':
        assert not result['focus_measurements']
        assert {gap['reason'] for gap in result['focus_coverage']['gaps']}=={'guest_main_unverified'}
        from perfsage.vnext.operation_resources import collect
        stage=execution['stages'][0]
        stage.update(layer='guest',execution_id='r')
        scope=dict(status='confirmed',**{side:dict(status='confirmed',application='app',layer='guest',
                   main_thread=dict(thread_id=12)) for side in bounds})
        execution.update(event_scope_complete=True,behavior=dict(application_scope=scope,
            captures=[dict(side=side,source_id=side,platform='guest') for side in bounds]))
        confirmed=measure(row,questions,inputs,lambda:None)['operation_evidence']
        assert confirmed['focus_coverage']['main_thread_layer']=='guest' and 'gaps' not in confirmed['focus_coverage']
        fact,=confirmed['focus_measurements']
        assert fact['difference']=='-2.000 ms'
        assert fact['coverage']['target']['main_thread_layer']=='guest'
        assert fact['coverage']['target']['layer']=='host_or_guest_unresolved'
        packet=collect(inputs,None,dict(stages=[stage],executions=[execution]),lambda:None,
                       include_frame_evidence=False,application='app')
        families=packet['stages'][0]['families']
        assert {m['metric'] for m in families['application_cpu']['shared_metrics']}=={'running_ns','runnable_ns'}
        assert not families['system_cpu']['shared_metrics']
        scope['baseline']['layer']='host'
        assert not measure(row,questions,inputs,lambda:None)['operation_evidence']['focus_measurements']
        scope['baseline'].update(layer='guest',main_thread=dict(thread_id=13))
        assert not measure(row,questions,inputs,lambda:None)['operation_evidence']['focus_measurements']
    else:
        fact,=result['focus_measurements']
        assert (fact['target'],fact['baseline'],fact['difference'])==('4.000 ms','6.000 ms','-2.000 ms')
        from perfsage.vnext.analysis_focus import operation_id, publish
        from perfsage.workbench.report_findings import project
        overview=dict(operation_comparison=dict(rows=[dict(row,operation_evidence=result)]),
                      agent_version_summary=dict(status='succeeded',html='常规分析'))
        publish(overview,dict(status='planned',deferred=[],questions=[
            dict(questions[0],topic='首次滑动运行是否变快',operations=[operation_id(row)])]),final=True)
        assert '下降 1 个' in overview['agent_version_summary']['html']
        record=project(None,dict(overview=overview))
        assert any(section=='operation' and '首页' in text and '-2.000 ms' in text for section,_,_,text in record)
    execution['status']='reference'
    assert measure(row,questions,inputs,lambda:None)['operation_evidence']['focus_measurements']==[]


def test_focus_integrates_before_first_publication_and_survives_resume(tmp_path,monkeypatch):
    from test_operation_agent_summary import setup
    from perfsage.vnext import operation_agent_summary as ops, summary_agent, summary_editor

    context,result=setup(tmp_path,[-2],executables=0)
    context.manifest['config'].update(summary_architecture='langchain-framewise-codrax/1',analysis_intent_id='focus/1:abc')
    context.summary_model['analysis_intent']='关注 Op0 丢帧变化'
    calls=[]
    async def answer(settings,prompt,evidence,check,**kw):
        if evidence.get('scope')=='workbench_focus':
            calls.append(evidence)
            return dict(questions=[dict(topic='滑动丢帧是否减少',operations=[1],explicit=True,metric='jank')])
        return None
    monkeypatch.setattr(summary_agent,'request_operation_json',answer)
    monkeypatch.setattr(summary_editor,'edit',lambda config,html,check:(html,dict(status='test')))
    published=[]
    output=ops.add_summaries(context,result,on_progress=lambda r,**kw:published.append(r))
    summary=output['overview']['agent_version_summary']
    assert '滑动丢帧是否减少' in summary['html']
    assert published and '滑动丢帧是否减少' in published[0]['overview']['agent_version_summary']['html']
    assert len(output['overview']['analysis_focus']['selected'])==1
    assert output['overview']['operation_comparison']['rows'][0]['operation_evidence']['focus_questions']
    assert '关注 Op0' not in json.dumps(output['overview'],ensure_ascii=False)
    restored=ops.add_summaries(context,output,resume_investigation=True)
    assert restored['overview']['agent_version_summary']['html'].count('分析关注点')==1
    assert len(calls)==1


def test_focus_findings_bound_to_current_operation_and_revision(monkeypatch):
    from perfsage.vnext import analysis_focus, summary_agent
    from perfsage.vnext.finding_evidence import bind_findings

    row=dict(app_name='app',test_scene_name='c',atom_scene_operation='滑动')
    op=analysis_focus.operation_id(row)
    question=dict(id='Q1',topic='布局是否后移',metric='mechanism',markers=[],operations=[op])
    summary=dict(input_id='rev1',overview=dict(text='概述',refs=[]),
                 items=[dict(text='同一列表下一帧出现布局调用。',refs=['F1'])])
    summary['finding_ir']=bind_findings(summary,dict(F1=dict(kind='measurement')),summary['input_id'],operation_id=op)
    row['operation_evidence']=dict(focus_questions=[question],operation_summary=summary)
    calls=[]
    async def reply(settings,prompt,packet,check,**kw):
        calls.append(packet)
        return dict(links=dict(Q1='0',Q2='1'))
    monkeypatch.setattr(summary_agent,'request_operation_json',reply)
    row=analysis_focus.link_findings(row,dict(enabled=True),lambda:None)
    assert analysis_focus.link_findings(row,dict(enabled=True),lambda:None) is row
    assert len(calls)==1
    overview=dict(operation_comparison=dict(rows=[row]),agent_version_summary=dict(status='succeeded',html=''))
    receipt=dict(questions=[question],deferred=[],status='planned')
    analysis_focus.publish(overview,receipt,final=False)
    assert '同一列表下一帧' in overview['agent_version_summary']['html']
    answer=overview['analysis_focus']['answers'][0]['operations'][0]
    assert answer['refs']==['F1'] and answer['input_id']=='rev1' and answer['status']=='partial'
    summary['input_id']='rev2'
    analysis_focus.publish(overview,receipt,final=True)
    assert '同一列表下一帧' not in overview['agent_version_summary']['html']
    assert '无法确认机制生效' in overview['operation_comparison']['rows'][0]['operation_evidence']['focus_html']


def test_low_intensity_shows_scope_without_summary_or_agent(tmp_path):
    from test_operation_agent_summary import setup
    from perfsage.vnext.operation_agent_summary import add_summaries
    context,result=setup(tmp_path,[-2],executables=0)
    context.manifest['config'].update(analysis_intensity='low',analysis_intent_id='focus/1:abc')
    overview=add_summaries(context,result)['overview']
    assert not overview.get('agent_version_summary')
    assert '仅生成基础统计' in overview['analysis_focus']['html']
