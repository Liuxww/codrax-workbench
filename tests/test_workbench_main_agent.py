"""Default goals share the workbench decision loop and the existing execution budget."""
import pytest

from perfsage.vnext import analysis_focus, operation_agent_summary as ops, summary_agent, summary_editor
from perfsage.vnext.operation_count_projection import operation_comparison
from test_operation_agent_summary import setup


def task(tmp_path, monkeypatch, *, single=False):
    context,result=setup(tmp_path,[6,5,4,3,2,-3,0],executables=0)
    context.manifest['config'].update(workbench_agent_policy='version-goal/1',report_summary_scope='version',
                                      summary_architecture='langchain-framewise-codrax/1')
    if single:
        result['report_layout']=dict(has_baseline=False)
        result['findings'].rows=[r for r in result['findings'].rows if r['side']=='target']
        target=sum(row['count'] for row in result['findings'].rows)
        result['overview']['version_comparison']=dict(target_frame_count=target)
        result['overview']['operation_comparison']=operation_comparison(result['findings'].rows,target,0)
    calls=[]
    async def respond(settings,prompt,packet,check,**kw):
        if isinstance(packet,dict) and packet.get('scope')=='workbench_focus':
            calls.append(packet)
            selected=next(r for r in packet['catalogue']['rows'] if r['operation']=='Op5')
            assert ('baseline' in selected) is not single
            return dict(priorities=[dict(index=selected['index'], check='bottleneck' if single else 'gain')])
        return None
    monkeypatch.setattr(summary_agent,'request_operation_json',respond)
    monkeypatch.setattr(summary_editor,'edit',lambda config,html,check,**kw:(html,dict(status='test')))
    return context,result,calls


def test_single_version_user_focus_reaches_selected_frame_groups(tmp_path,monkeypatch):
    from perfsage.vnext import single_version_summary
    from perfsage.vnext.trace_frame_analysis import frame_groups
    context,result,_=task(tmp_path,monkeypatch,single=True)
    context.manifest['config'].update(workbench_agent_policy='version-goal/7',analysis_intent_id='focus/1:single')
    context.summary_model['analysis_intent']='重点查 Op5 调度延迟'
    async def respond(settings,prompt,packet,check,**kw):
        if not isinstance(packet,dict) or 'request' not in packet:return None
        assert '缺少基线' in packet['goal'] and packet['request']=='重点查 Op5 调度延迟'
        op=next(r for r in packet['catalogue']['rows'] if r['operation']=='Op5')
        return dict(questions=[dict(topic='调度延迟',goal='measurement',metric='runnable_ns',explicit=True,
            operations=[op['index']],source_quote='Op5 调度延迟')])
    monkeypatch.setattr(summary_agent,'request_operation_json',respond)
    output=ops.add_summaries(context,result)
    overview=output['overview']
    assert overview['main_agent']['status']=='planned'
    keys=single_version_summary.selected_operation_keys(overview,context.manifest['config'])
    groups=frame_groups(output,operation_keys=keys)
    group=next(g for g in groups if g['atom_scene_operation']=='Op5')
    question,=group['focus_questions']
    assert question['origin']=='user' and question['metric']=='runnable_ns'


@pytest.mark.parametrize('single',[False, True])
def test_default_agent_controls_selection_and_reuses_decision(tmp_path,monkeypatch,single):
    from perfsage.vnext import single_version_summary
    from perfsage.vnext.trace_frame_analysis import frame_groups
    context,result,calls=task(tmp_path,monkeypatch,single=single)
    original=result['overview']['operation_comparison']['rows']
    published=[]
    output=ops.add_summaries(context,result,on_progress=lambda r,**kw:published.append(r))
    overview=output['overview']
    receipt=overview['main_agent']
    assert len(calls)==1 and receipt['status']=='planned' and receipt['planning_ms']>=0
    assert receipt['goal']==('single' if single else 'comparison')
    assert receipt['final'] and receipt['review']['version_available']
    assert len(receipt['selected'])==5 and len(receipt['deferred'])==1
    assert published[0]['overview']['main_agent']['selected']==receipt['selected']
    assert 'analysis_focus' not in overview and '分析关注点' not in overview['agent_version_summary']['html']
    rows=overview['operation_comparison']['rows']
    assert [r['atom_scene_operation'] for r in rows]==[r['atom_scene_operation'] for r in original]
    assert all('operation_statistics' in r for r in rows)
    selected=next(r for r in rows if r['atom_scene_operation']=='Op5')
    assert analysis_focus.operation_id(selected)==receipt['selected'][0]
    assert selected['operation_evidence']['focus_questions'][0]['metric']=='goal'
    if single:
        keys=single_version_summary.selected_operation_keys(overview,context.manifest['config'])
        groups=frame_groups(output,operation_keys=keys)
        assert len(groups)==5 and any(g['atom_scene_operation']=='Op5' and g['focus_questions'] for g in groups)
        restored=ops.add_summaries(context,output)
    else:
        assert selected['frame_count_delta']<0
        restored=ops.add_summaries(context,output,resume_investigation=True)
    assert restored['overview']['main_agent']['selected']==receipt['selected'] and len(calls)==1


def test_invalid_priority_retains_normal_budget_and_no_repeat(tmp_path,monkeypatch):
    context,result,_=task(tmp_path,monkeypatch)
    async def invalid(*args,**kw):
        return dict(priorities=[dict(index=999,check='risk')])
    monkeypatch.setattr(summary_agent,'request_operation_json',invalid)
    operations=ops.select(result['overview'],statistics_only=True)
    defaults=ops.select(result['overview'])
    receipt,selected=analysis_focus.plan(context,context.summary_model,operations,defaults,lambda:None)
    assert selected==defaults and receipt['status']=='unavailable' and receipt['reason']=='ValueError'
    assert analysis_focus.plan(context,None,operations,defaults,lambda:None,receipt)[0] is receipt


@pytest.mark.parametrize('single',[False,True])
def test_low_and_legacy_tasks_never_start_new_decision(tmp_path,monkeypatch,single):
    context,result,calls=task(tmp_path,monkeypatch,single=single)
    config=context.manifest['config']
    config['analysis_intensity']='low'
    assert 'main_agent' not in ops.add_summaries(context,result)['overview']
    config['analysis_intensity']='medium'
    config.pop('workbench_agent_policy')
    assert 'main_agent' not in ops.add_summaries(context,result)['overview']
    assert not calls


@pytest.mark.parametrize('policy',['version-goal/1','version-goal/7','version-goal/8'])
def test_batch_review_drives_single_frame_investigation_without_expanding_or_replanning(tmp_path,monkeypatch,policy):
    from perfsage.vnext import single_version_summary
    from perfsage.vnext.trace_frame_analysis import frame_groups
    from perfsage.vnext.summary_framewise import _interval_prompt
    context,result,calls=task(tmp_path,monkeypatch,single=True)
    context.manifest['config']['workbench_agent_policy']=policy
    context.manifest['config']['codrax']['executables']=[dict(id='synthetic')]
    original=summary_agent.request_operation_json
    async def respond(settings,prompt,packet,check,**kw):
        if isinstance(packet,dict) and packet.get('stage')=='review':
            calls.append(packet)
            return dict(followups=[dict(index=1,check='timing'),dict(index=2,check='coverage'),
                                   dict(index=999,check='path')])
        return await original(settings,prompt,packet,check,**kw)
    monkeypatch.setattr(summary_agent,'request_operation_json',respond)
    output=ops.add_summaries(context,result)
    overview=output['overview']
    receipt=overview['main_agent']
    assert receipt['review_ms']>=0 and receipt['reviewed_operations']==5
    assert len(calls)==2 and receipt['followups']=={receipt['selected'][0]:'timing'}
    groups=frame_groups(output,operation_keys=single_version_summary.selected_operation_keys(overview,context.manifest['config']))
    op=next(g for g in groups if g['operation_id']==receipt['selected'][0])
    if policy in ('version-goal/7','version-goal/8'):
        assert [q['origin'] for q in op['focus_questions']]==['single_default','followup']
        assert all([q['origin'] for q in g['focus_questions']]==['single_default'] for g in groups if g!=op)
    prompt=_interval_prompt({},'调查',op)
    assert '唤醒关系' in prompt and '双侧实测' not in prompt and len(groups)==5
    restored=ops.add_summaries(context,output)
    assert restored['overview']['main_agent']['followups']==receipt['followups'] and len(calls)==2


def test_large_catalogue_uses_one_langchain_loop_and_one_bounded_review(monkeypatch):
    import json
    from types import SimpleNamespace
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage
    class LocalModel(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    model=LocalModel(responses=[
        AIMessage(content='',tool_calls=[dict(name='list_operations',args=dict(search='最后滑动'),id='find')]),
        AIMessage(content=json.dumps(dict(priorities=[dict(index=4000,check='risk')]))),
        AIMessage(content=json.dumps(dict(followups=[dict(index=1,check='transfer')]))),
    ])
    monkeypatch.setattr('langchain_openai.ChatOpenAI',lambda **kw:model)
    rows=[dict(app_name='app',test_scene_name='case',atom_scene_operation='最后滑动' if i==3999 else str(i),
               target_count=1,baseline_count=1,frame_count_delta=0) for i in range(4000)]
    operations=[dict(row,operation_id=analysis_focus.operation_id(row)) for row in rows]
    context=SimpleNamespace(manifest=dict(config=dict(workbench_agent_policy='version-goal/1',analysis_intensity='high')))
    settings=dict(endpoints=[dict(model='test',url='https://test.invalid/chat/completions',api_key='test')])
    receipt,selected=analysis_focus.plan(context,settings,operations,operations[:100],lambda:None)
    assert receipt['inspected']==65 and selected[0]['operation_id']==operations[-1]['operation_id']
    reviewed=analysis_focus.refine(receipt,rows,settings,lambda:None)
    assert reviewed['reviewed_operations']==64 and reviewed['followups']=={operations[-1]['operation_id']:'transfer'}
    assert reviewed['selected']==receipt['selected'] and len(selected)==101


def test_comparison_review_only_routes_operations_with_windows(tmp_path,monkeypatch):
    from perfsage.vnext import operation_execution_flow
    context,result,calls=task(tmp_path,monkeypatch)
    context.manifest['config']['codrax']['executables']=[dict(id='synthetic')]
    original=summary_agent.request_operation_json
    async def respond(settings,prompt,packet,check,**kw):
        if isinstance(packet,dict) and packet.get('stage')=='review':
            calls.append(packet)
            return dict(followups=[dict(index=1,check='coverage')])
        return await original(settings,prompt,packet,check,**kw)
    monkeypatch.setattr(summary_agent,'request_operation_json',respond)
    def flow(plan,*args,**kwargs):
        if plan.operation['atom_scene_operation']=='Op0':
            return dict(windows={'source-target':[[0,500]],'source-baseline':[[0,500]]},stages=[],executions=[])
        return dict(windows={},stages=[],executions=[])
    monkeypatch.setattr(operation_execution_flow,'review_execution_flow',flow)
    sent=[]
    def investigate(context,operation,*args,**kwargs):
        sent.append(operation)
        return dict(status='failed',frame_comparisons=[])
    monkeypatch.setattr(ops,'_run',investigate)
    early=[]
    output=ops.add_summaries(context,result,on_progress=lambda r,**kw:early.append(r))
    assert len(calls)==2 and [r['operation'] for r in calls[-1]['operations']]==['Op0']
    assert len(sent)==1 and sent[0]['atom_scene_operation']=='Op0'
    assert sent[0]['focus_questions'][-1]['topic']==analysis_focus.FOLLOWUP['coverage']
    receipt=output['overview']['main_agent']
    assert early[0]['overview']['main_agent']['final'] is False
    assert receipt['final'] and receipt['review']['failed_investigations']==1
    again=ops.add_summaries(context,early[0],resume_investigation=True)
    assert len(calls)==2 and again['overview']['main_agent']['followups']==receipt['followups']


@pytest.mark.parametrize('custom',[False,True])
def test_replan_uses_one_vacant_slot_and_dispatches_only_reviewed_windows(tmp_path,monkeypatch,custom):
    from perfsage.vnext import operation_execution_flow
    context,result,_=task(tmp_path,monkeypatch)
    config=context.manifest['config']
    config['workbench_agent_policy']='version-goal/2'
    config['codrax']['executables']=[dict(id='synthetic')]
    if custom:
        config['analysis_intent_id']='focus/1:test'
        context.summary_model['analysis_intent']='核对前六个操作的工作后移'
    reviews=[]
    async def respond(settings,prompt,packet,check,**kw):
        if not isinstance(packet,dict) or packet.get('scope')!='workbench_focus':
            return None
        if packet.get('stage')=='review':
            reviews.append(packet)
            tools={t.__name__:t for t in kw['evidence_tools']}
            choices=tools['list_candidates']()['rows']
            reviews.append(choices)
            index=next(r['index'] for r in choices if r['operation']=='Op5')
            reviews.append(tools['read_operation_evidence'](index))
            reviews.append(tools['read_operation_evidence'](999))
            return dict(followups=[dict(index=i,check='transfer') for i in [999,index,index,index+1]])
        if custom:
            indices={r['operation']:r['index'] for r in packet['catalogue']['rows']}
            return dict(questions=[dict(topic='是否工作后移',operations=[indices[f'Op{i}'] for i in range(6)],
                                        metric='mechanism',explicit=True)])
        return dict(priorities=[])
    monkeypatch.setattr(summary_agent,'request_operation_json',respond)
    def flow(plan,*args,**kwargs):
        enabled=plan.operation['atom_scene_operation']!='Op0'
        return dict(windows={'source-target':[[0,500]],'source-baseline':[[0,500]]} if enabled else {},
                    stages=[],executions=[])
    monkeypatch.setattr(operation_execution_flow,'review_execution_flow',flow)
    sent=[]
    def investigate(context,operation,*args,**kwargs):
        sent.append(operation)
        return dict(status='failed',frame_comparisons=[])
    monkeypatch.setattr(ops,'_run',investigate)
    early=[]
    output=ops.add_summaries(context,result,on_progress=lambda r,**kw:early.append(r))
    field='analysis_focus' if custom else 'main_agent'
    receipt=output['overview'][field]
    assert reviews[0]['available_slots']==1 and reviews[3]==dict(status='unknown_operation')
    assert {r['operation'] for r in reviews[1]}==({'Op5'} if custom else {'Op5','Op6'})
    assert reviews[2]['raw_target']==1 and reviews[2]['raw_baseline']==4
    assert len(sent)==len(receipt['deep_operations'])==receipt['operation_limit']==5
    assert {op['atom_scene_operation'] for op in sent}=={f'Op{i}' for i in range(1,6)}
    extra=next(op for op in sent if op['atom_scene_operation']=='Op5')
    assert receipt['added']==[extra['operation_id']] and extra['operation_id'] not in receipt['deferred']
    assert extra['focus_questions'][-1]['topic']==analysis_focus.FOLLOWUP['transfer']
    assert not early[0]['overview'][field]['final'] and receipt['final']
    if custom:
        assert receipt['answers'][0]['status']=='insufficient'
    else:
        assert output['overview']['agent_version_summary']['html'].count('本次重点核对')==1
    sent.clear()
    restored=ops.add_summaries(context,early[0],resume_investigation=True)
    assert restored['overview'][field]['deep_operations']==receipt['deep_operations']
    assert len(reviews)==4 and len(sent)==5


@pytest.mark.parametrize('platform',['harmony','guest','aosp'])
def test_goal_review_rejects_wrong_scope_and_stale_findings(platform):
    from perfsage.vnext.finding_evidence import bind_findings
    from perfsage.workbench.report_findings import project
    row=dict(app_name='app',test_scene_name='case',atom_scene_operation='滑动',baseline_count=2,target_count=5,
             operation_statistics=dict(comparison_coverage=dict(common_executions=1,comparable_frame_count_delta=0)))
    key=analysis_focus.operation_id(row)
    revision=dict(input_id='v1',overview=dict(text='摘要',refs=[]),
        items=[dict(text='可比阶段有差异',claim='measurement',refs=['M']),
               dict(text='仅为线索',claim='frame_cause',refs=['R'])])
    facts=dict(M=dict(kind='measurement',scope='comparable_stage',difference='+1 ms',platform=platform),
               R=dict(kind='root',frame_cause_confirmed=False,side='target'))
    revision['finding_ir']=bind_findings(revision,facts,'v1',operation_id=key)
    row['operation_evidence']=dict(operation_summary=revision)
    overview=dict(operation_comparison=dict(rows=[row]),agent_version_summary=dict(status='succeeded',html='原文'))
    receipt=dict(status='planned',goal='comparison',selected=[key],operation_limit=5,platform=platform)
    def assess():
        analysis_focus.review(overview,receipt,final=True)
        return overview['main_agent']['review']['operations'][0]['goals']
    goals=assess()
    assert goals['comparable_jank']['status']=='answered' and goals['comparable_jank']['comparable_delta']==0
    assert goals['measurement']['status']=='partial' and goals['measurement']['input_id']=='v1'
    assert goals['frame_cause']['status']==goals['experience']['status']=='insufficient'
    assert '持平仍可能存在局部变慢' in overview['agent_version_summary']['html']
    assert any('可比样本丢帧净差 +0 帧' in text for _,_,_,text in project(None,dict(overview=overview)))
    row['operation_statistics']['comparison_coverage']['common_executions']=0
    facts['M']['scope']='reference'
    assert assess()['measurement']['status']==assess()['comparable_jank']['status']=='insufficient'
    facts['M']['scope']='paired_frame'
    revision['finding_ir']['bindings']['M']['operation_id']='other'
    assert assess()['measurement']['status']=='insufficient'
    revision['input_id']='v2'
    assert assess()['measurement']['status']=='insufficient'
    assert overview['agent_version_summary']['html'].count('本次重点核对')==1


def test_review_langchain_only_admits_delivered_operations_and_stops_at_budget(monkeypatch):
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage

    class LocalModel(FakeMessagesListChatModel):
        def bind_tools(self,tools,**kwargs):
            assert {t.name for t in tools}=={'read_operation_evidence','list_candidates'}
            return self

    model=LocalModel(responses=[
        AIMessage(content='',tool_calls=[dict(name='list_candidates',args=dict(search='最后滑动'),id='find')]),
        AIMessage(content='',tool_calls=[dict(name='read_operation_evidence',args=dict(index=30),id='read')]),
        AIMessage(content='{"followups":[{"index":29,"check":"timing"},{"index":30,"check":"path"},{"index":6,"check":"transfer"}]}')
    ])
    monkeypatch.setattr('langchain_openai.ChatOpenAI',lambda **kw:model)
    rows=[dict(app_name='app',test_scene_name='case',atom_scene_operation='最后滑动' if i==29 else str(i),
               target_count=1,baseline_count=1,frame_count_delta=0) for i in range(30)]
    keys=[analysis_focus.operation_id(row) for row in rows]
    receipt=dict(status='planned',selected=keys[:4],custom=False,goal='comparison',operation_limit=5,
                 questions=[],deferred=[],platform='guest')
    settings=dict(endpoints=[dict(model='test',url='https://test.invalid/chat/completions',api_key='test')])
    reviewed=analysis_focus.refine(receipt,rows,settings,lambda:None,eligible=keys[:4])
    assert reviewed['added']==[keys[-1]] and reviewed['reviewed_operations']==21
    assert reviewed['followups']=={keys[-1]:'path'}
    assert analysis_focus.refine(reviewed,rows,settings,lambda:None,eligible=keys[:4]) is reviewed


def test_replan_handles_timeout_and_propagates_cancellation(monkeypatch):
    from perfsage import native_unit
    rows=[dict(app_name='app',test_scene_name='case',atom_scene_operation='Op',target_count=1,baseline_count=2)]
    receipt=dict(status='planned',selected=[],custom=False,goal='comparison',operation_limit=5,
                 questions=[],deferred=[],platform='aosp')
    async def slow(*args,**kw):
        raise TimeoutError()
    monkeypatch.setattr(summary_agent,'request_operation_json',slow)
    result=analysis_focus.refine(receipt,rows,dict(enabled=True),lambda:None,eligible={})
    assert result['review_error']=='TimeoutError' and not result['added']
    def cancel():
        raise native_unit.NativeUnitCancelled('stop')
    with pytest.raises(native_unit.NativeUnitCancelled):
        analysis_focus.refine(receipt,rows,dict(enabled=True),cancel,eligible={})


def test_no_default_candidate_does_not_consume_deep_slot_for_answered_count():
    row=dict(app_name='app',test_scene_name='case',atom_scene_operation='滑动',
             operation_statistics=dict(comparison_coverage=dict(common_executions=1,comparable_frame_count_delta=-1)))
    key=analysis_focus.operation_id(row)
    receipt=dict(selected=[key],defaults=[],deferred=[],operation_limit=5,custom=True,
                 questions=[dict(id='Q1',topic='是否减少丢帧',metric='jank',markers=[],operations=[key])])
    decision=analysis_focus.allocate_followup(receipt,[row])
    assert decision['statistics_only']==[key] and decision['backfill']==[]


def test_single_v2_reviews_only_target_measurements(tmp_path,monkeypatch):
    context,result,_=task(tmp_path,monkeypatch,single=True)
    context.manifest['config']['workbench_agent_policy']='version-goal/2'
    output=ops.add_summaries(context,result)
    receipt=output['overview']['main_agent']
    goals=receipt['review']['operations'][0]['goals']
    assert set(goals)=={'observed_frames','measurement','frame_cause'}
    assert goals['observed_frames']['raw_target']==1
    assert '目标侧实测' in output['overview']['agent_version_summary']['html']


def test_default_version_rollup_keeps_preliminary_report_but_records_failed_synthesis(tmp_path,monkeypatch):
    from perfsage.vnext import operation_execution_flow
    context,result,_=task(tmp_path,monkeypatch)
    config=context.manifest['config']
    config['workbench_agent_policy']='version-goal/8'
    config['codrax']['executables']=[dict(id='synthetic')]
    def flow(plan,*args,**kwargs):
        windows={'source-target':[[0,500]],'source-baseline':[[0,500]]} if plan.operation['atom_scene_operation']=='Op0' else {}
        return dict(windows=windows,stages=[],executions=[])
    monkeypatch.setattr(operation_execution_flow,'review_execution_flow',flow)
    monkeypatch.setattr(ops,'_run',lambda *a,**kw:dict(status='succeeded',frame_comparisons=[]))
    def fallback(context,result,*args,**kwargs):
        return dict(result,overview=dict(result['overview'],agent_version_summary=dict(
            status='succeeded',generation_mode='saved_operation_rollup',synthesis_status='partial',
            error_type='TimeoutError',html='仅含操作小结')))
    monkeypatch.setattr(ops.version_summary,'add_investigation',fallback)
    progress=[]
    def observe(result,**kwargs):
        progress.append(result['overview']['main_agent']['completion'])
    out=ops.add_summaries(context,result,on_progress=observe)['overview']
    assert progress and set(progress)=={'in_progress'}
    assert out['main_agent']['completion']=='open'
    assert dict(operation_id=None,goal='version_fallback') in out['main_agent']['review']['open_goals']
    assert out['agent_version_summary']['synthesis_status']=='partial'
    assert '版本总结未完整生成' in out['agent_version_summary']['html']
    assert '仅含操作小结' not in out['agent_version_summary']['html']


@pytest.mark.parametrize('platform',['aosp','guest','harmony'])
def test_unprompted_comparison_measures_selected_operations(tmp_path,monkeypatch,platform):
    context,result,calls=task(tmp_path,monkeypatch)
    context.report_platform=platform
    context.manifest['config']['workbench_agent_policy']='version-goal/8'
    seen=[]
    def measure(row,questions,inputs,check):
        assert questions[0]['probes']==['running_ns','runnable_ns']
        seen.append(analysis_focus.operation_id(row))
        return dict(row,operation_evidence=dict(row.get('operation_evidence') or {},
                    focus_questions=questions,focus_measurements=[],focus_coverage=dict(comparable_stages=0)))
    monkeypatch.setattr(analysis_focus,'measure',measure)
    overview=ops.add_summaries(context,result)['overview']
    receipt=overview['main_agent']
    assert seen and sorted(seen)==sorted(receipt['selected'])
    assert receipt['platform']==platform==calls[0]['platform']
    assert not receipt['custom'] and 'request' not in calls[0] and 'analysis_focus' not in overview
    assert all(c['stage_checks']['running_ns']['direction']=='unknown' for c in receipt['review']['operations'])
    assert '未找到双侧可比阶段' in receipt['review']['observation']
    assert receipt['completion']=='open'


def test_unprompted_flat_count_keeps_opposite_stage_changes():
    row=dict(app_name='app',test_scene_name='case',atom_scene_operation='评论加载',
             target_count=1,baseline_count=1,
             operation_statistics=dict(comparison_coverage=dict(common_executions=1,comparable_frame_count_delta=0)),
             operation_evidence=dict(focus_coverage=dict(comparable_stages=3,
                 gaps=[dict(reason='main_scheduler_incomplete')]),
                focus_measurements=[dict(metric='running_ns',difference_ns=d,execution=1,stage_index=i,
                    difference=f'{d/1e6:+.3f} ms') for i,d in enumerate((-14000000,14000000))]))
    key=analysis_focus.operation_id(row)
    receipt=dict(status='planned',goal='comparison',custom=False,selected=[key],operation_limit=5,
                 platform='aosp',policy='version-goal/8')
    o=dict(operation_comparison=dict(rows=[row]),agent_version_summary=dict(status='succeeded',html='原文'))
    analysis_focus.publish(o,receipt,final=True)
    review=o['main_agent']['review']['operations'][0]
    assert review['comparable_delta']==0
    assert review['goals']['measurement']['source']=='stage_checks'
    assert review['stage_checks']['running_ns']['direction']=='mixed'
    html=o['agent_version_summary']['html']
    assert '评论加载的丢帧数持平，但' in html and '+14.000 ms' in html and '2/3' in html
    assert '主线程调度记录未覆盖完整阶段' in html
    analysis_focus.publish(o,o['main_agent'],final=True)
    assert o['agent_version_summary']['html']==html


@pytest.mark.parametrize('platform',['aosp','guest','harmony'])
def test_default_single_verifies_nonleading_frame_fact_without_adopting_prose(platform):
    from perfsage.vnext.finding_evidence import bind_findings
    row=dict(app_name='reader',test_scene_name='首页',atom_scene_operation='滑动',target_count=2)
    key=analysis_focus.operation_id(row)
    revision=dict(input_id='r1',overview=dict(text='小结',refs=[]),
        items=[dict(text='未经核实的推论',claim='mechanism',refs=['A','B'])])
    facts=dict(A=dict(kind='preanalysis_root'),B=dict(kind='root',scope='single_side',side='target',
        platform=platform,point='measure',measurement='49.600 ms',frame_cause_confirmed=True,
        frames={'observation':201},receipt_id='frame-201'))
    ir=revision['finding_ir']=bind_findings(revision,facts,'r1',operation_id=key)
    row['operation_evidence']=dict(operation_summary=revision)
    o=dict(operation_comparison=dict(rows=[row]),agent_version_summary=dict(status='succeeded',html='版本小结'))
    receipt=dict(policy='version-goal/8',custom=False,goal='single',operation_limit=5,
                 selected=[key],platform=platform,status='planned')
    def audit():
        analysis_focus.publish(o,receipt,final=True)
        return o['main_agent']['review']['operations'][0]
    initial=audit()
    assert initial['confirmed_example']['ref']=='B'
    for goal in ('measurement','frame_cause'):
        assert initial['goals'][goal]['status']=='partial'
        assert initial['goals'][goal]['evidence_id']==initial['confirmed_example']['evidence_id']
    assert o['main_agent']['completion']=='answered'
    revision['last_attempt']=dict(phase='revised',status='unavailable',reason_code='summary_request_failed')
    failed=audit()
    assert failed['confirmed_example']==initial['confirmed_example']
    assert failed['gaps']==['summary_revision_failed'] and o['main_agent']['completion']=='open'
    revision['last_attempt']=dict(phase='revised',status='succeeded')
    revision['validation_warning']='boundary'
    checked=audit()
    assert checked['gaps']==['summary_warning']
    assert checked['confirmed_example']['frames']=={'observation':201} and not checked['linked_findings']
    assert o['main_agent']['completion']=='open'
    assert '未经核实的推论' not in o['agent_version_summary']['html']
    ir['input_id']='old'
    assert 'confirmed_example' not in audit()
    ir['input_id']='r1'
    ir['bindings']['B']['fact']['measurement']='1000 ms'
    assert 'confirmed_example' not in audit()


@pytest.mark.parametrize('platform',['aosp','harmony','guest'])
def test_default_failed_revision_keeps_evidence_until_successful_retry(platform):
    attempt=dict(phase='revised',status='unavailable',reason_code='summary_request_failed',
                 error_type='ValueError',reason='private detail',investigation={'target_frames':2})
    summary=dict(phase='first',overview=dict(text='保留首稿'),last_attempt=attempt)
    row=dict(app_name='app',test_scene_name='case',atom_scene_operation='首页<滑动>',
             operation_statistics=dict(comparison_coverage=dict(common_executions=1,comparable_frame_count_delta=-1)),
             operation_evidence=dict(operation_summary=summary,focus_coverage=dict(comparable_stages=1),
                 focus_measurements=[dict(metric=m,difference_ns=0) for m in ('running_ns','runnable_ns')]))
    key=analysis_focus.operation_id(row)
    o=dict(operation_comparison=dict(rows=[row]),agent_version_summary=dict(status='succeeded',html='版本小结'),
           main_agent=dict(policy='version-goal/8',custom=False,goal='comparison',operation_limit=5,
                           selected=[key],platform=platform,status='planned'))
    def publish(final=True):
        analysis_focus.publish(o,o['main_agent'],final=final)
        return o['main_agent']
    assert publish(False)['completion']=='in_progress'
    result=publish()
    assert result['completion']=='open'
    assert result['review']['open_goals']==[dict(operation_id=key,goal='summary_revision_failed')]
    check=result['review']['operations'][0]
    assert check['summary_available'] and check['comparable_delta']==-1
    assert check['summary_attempt']==dict(phase='revised',status='unavailable',
         reason_code='summary_request_failed',error_type='ValueError',published_phase='first')
    html=o['agent_version_summary']['html']
    assert '首页&lt;滑动&gt;' in html and '首稿' in html and 'private detail' not in html
    assert publish()==result and o['agent_version_summary']['html']==html
    o['main_agent']['review_error']='TimeoutError'
    summary.update(phase='revised',last_attempt=dict(phase='revised',status='succeeded'))
    assert publish()['review']['open_goals']==[dict(operation_id=None,goal='initial_review')]
    assert '首轮复核未完成' in o['agent_version_summary']['html']
    o['main_agent'].pop('review_error')
    o['main_agent']['post_review']=dict(reason='review_failed')
    assert publish()['review']['open_goals']==[dict(operation_id=None,goal='post_review')]
    assert '首轮复核未完成' not in o['agent_version_summary']['html']
    o['main_agent']['post_review']=dict(reason='no_new_evidence')
    assert publish()['completion']=='answered'
    assert o['main_agent']['review']['open_goals']==[]
    assert '首稿' not in o['agent_version_summary']['html']
    assert o['agent_version_summary']['html'].count('<!-- goal-review -->')==1
    assert '深查后的复核未完成' not in o['agent_version_summary']['html']
    summary.clear()
    summary['last_attempt']=dict(phase='first',status='unavailable',reason_code='summary_response_rejected')
    assert publish()['review']['open_goals']==[dict(operation_id=key,goal='summary_failed')]
    assert '保留首稿' not in o['agent_version_summary']['html']


def test_default_stage_review_only_closes_complete_comparable_results():
    row=dict(app_name='app',test_scene_name='case',atom_scene_operation='scroll',
             operation_statistics=dict(comparison_coverage=dict(common_executions=1,comparable_frame_count_delta=0)),
             operation_evidence=dict(summary_html='可比统计',focus_coverage=dict(comparable_stages=1),
                 focus_measurements=[dict(metric=m,difference_ns=0) for m in ('running_ns','runnable_ns')]))
    receipt=dict(policy='version-goal/8',custom=False,goal='comparison',operation_limit=5,
                 selected=[analysis_focus.operation_id(row)],platform='aosp',status='planned')
    o=dict(operation_comparison=dict(rows=[row]),agent_version_summary=dict(status='succeeded',html='版本小结'))
    analysis_focus.publish(o,receipt,final=False)
    assert o['main_agent']['completion']=='in_progress'
    analysis_focus.publish(o,receipt,final=True)
    assert o['main_agent']['completion']=='answered'
    assert o['main_agent']['review']['open_goals']==[]
    for fields,goal in [
        (dict(status='failed'),'version_summary'),
        (dict(synthesis_status='partial',editor_receipt=dict(status='deterministic_fallback')),'version_fallback'),
        (dict(editor_receipt=dict(status='published_with_warning')),'version_warning'),
        (dict(investigation_editor_receipt=dict(status='deterministic_fallback')),'version_fallback'),
    ]:
        o['agent_version_summary']=dict(dict(status='succeeded',html='版本小结'),**fields)
        analysis_focus.publish(o,receipt,final=True)
        assert o['main_agent']['completion']=='open'
        assert o['main_agent']['review']['open_goals']==[dict(operation_id=None,goal=goal)]
    o['agent_version_summary']=dict(status='succeeded',html='版本小结',editor_receipt=dict(status='deterministic'))
    analysis_focus.publish(o,receipt,final=True)
    assert o['main_agent']['completion']=='answered'
    row['agent_analysis']=dict(status='failed',frame_comparisons=[dict(status='succeeded')])
    analysis_focus.publish(o,receipt,final=True)
    assert o['main_agent']['review']['operations'][0]['gaps']==['investigation']
    row['agent_analysis'].update(status='succeeded',synthesis_status='partial')
    analysis_focus.publish(o,receipt,final=True)
    assert o['main_agent']['review']['operations'][0]['investigation']=='partial'
    assert o['main_agent']['completion']=='open'
    row.pop('agent_analysis')
    row['operation_statistics']['comparison_coverage']['common_executions']=0
    analysis_focus.publish(o,receipt,final=True)
    assert o['main_agent']['completion']=='open'
    assert o['main_agent']['review']['operations'][0]['gaps']==['no_comparison']


@pytest.mark.parametrize('custom,window',[(False,True),(True,True),(False,False)])
def test_post_review_dispatch_and_resume_only_the_new_operation(tmp_path,monkeypatch,custom,window):
    from perfsage.vnext import operation_execution_flow, operation_summary
    from perfsage.vnext.finding_evidence import bind_findings
    context,result,_=task(tmp_path,monkeypatch)
    config=context.manifest['config']
    config.update(workbench_agent_policy='version-goal/3')
    config['codrax']['executables']=[dict(id='synthetic')]
    if custom:
        config['analysis_intent_id']='focus/1:post'
        context.summary_model['analysis_intent']='核对工作是否后移'
    packets=[]
    async def respond(settings,prompt,packet,check,**kw):
        if not isinstance(packet,dict) or packet.get('scope')!='workbench_focus':
            return None
        if 'findings' in packet:
            return dict(links={})
        packets.append(packet)
        if packet.get('stage')=='review':
            return dict(followups=[])
        if packet.get('stage')=='post_review':
            index=next(r['index'] for r in packet['candidates']['rows'] if r['operation']=='Op5')
            return dict(followups=[dict(index=index,check='transfer',evidence=1,question_id='Q1')])
        if custom:
            indices={r['operation']:r['index'] for r in packet['catalogue']['rows']}
            return dict(questions=[dict(topic='是否工作后移',operations=[indices[f'Op{i}'] for i in range(6)],
                                        metric='mechanism',explicit=True)])
        return dict(priorities=[])
    monkeypatch.setattr(summary_agent,'request_operation_json',respond)
    def flow(plan,*args,**kw):
        name=plan.operation['atom_scene_operation']
        valid=name=='Op0' or (name=='Op5' and window)
        return dict(windows={'source-target':[[0,500]],'source-baseline':[[0,500]]} if valid else {},
                    stages=[],executions=[])
    monkeypatch.setattr(operation_execution_flow,'review_execution_flow',flow)
    sent=[]
    inputs=[]
    def investigate(context,operation,path,*args,**kwargs):
        sent.append(operation['atom_scene_operation'])
        inputs.append((ops.digest(path),operation['focus_questions']))
        return dict(status='succeeded',frame_comparisons=[])
    monkeypatch.setattr(ops,'_run',investigate)
    def compose(row,*args,investigation=None,**kwargs):
        if not investigation:
            return row
        key=analysis_focus.operation_id(row)
        revision=dict(input_id='rev-'+key,phase='revised',overview=dict(text='已核对',refs=[]),
                      items=[dict(text='后续操作出现相同任务',claim='mechanism',refs=['F'])])
        revision['finding_ir']=bind_findings(revision,dict(F=dict(kind='root',side='target',thread_id=52)),
                                             revision['input_id'],operation_id=key)
        return dict(row,operation_evidence=dict(row['operation_evidence'],operation_summary=revision))
    monkeypatch.setattr(operation_summary,'compose_operation_summary',compose)
    monkeypatch.setattr(ops.version_summary,'add_investigation',lambda ctx,combined,*args,**kw:combined)
    snapshots=[]
    output=ops.add_summaries(context,result,on_progress=lambda r,**kw:snapshots.append(r))
    field='analysis_focus' if custom else 'main_agent'
    assert [p.get('stage') for p in packets]==[None,'review','post_review']
    assert packets[-1]['operations'][0]['new_evidence'][0]['thread_id']==52
    receipt=output['overview'][field]
    post=receipt['post_review']
    assert receipt['final'] and post['available_slots']==4
    assert post['triggers'][post['added'][0]]['operation_id']==receipt['deep_operations'][0]
    if not window:
        assert post['reason']=='no_window' and sent==['Op0']
        assert '补查候选缺少可用窗口' in output['overview']['agent_version_summary']['html']
        return
    assert sent==['Op0','Op5'] and len(receipt['deep_operations'])==2
    assert post['reason']=='supplement' and post['admitted']==post['added']
    body=output['overview']['agent_version_summary']['html']
    assert body.count('已追加调查 1 项操作')==1 and '正在补查' not in body
    assert '从「App / Case / Op0」的线索出发，补查「App / Case / Op5」' in body
    checkpoint=next(s for s in snapshots if s['overview'][field].get('post_review'))
    assert not checkpoint['overview'][field]['final']
    sent.clear()
    restored=ops.add_summaries(context,checkpoint,resume_investigation=True)
    assert restored['overview'][field]['post_review']==post
    assert sent==['Op5'] and len(packets)==3
    assert inputs[-1]==inputs[-2]
    sent.clear()
    ops.add_summaries(context,restored,resume_investigation=True)
    assert not sent and len(packets)==3


@pytest.mark.parametrize('platform',['harmony','guest','aosp'])
def test_post_evidence_requires_a_new_scoped_primary_fact(platform):
    from perfsage.vnext.finding_evidence import bind_findings
    row=dict(app_name='app',test_scene_name='case',atom_scene_operation='滑动',agent_analysis=dict(status='succeeded'))
    key=analysis_focus.operation_id(row)
    receipt=dict(operation_limit=5,deep_operations=[key])
    def revision(phase,tid,scope='paired_frame',owner=key):
        item=dict(text=phase,claim='measurement',refs=['M'])
        summary=dict(input_id=phase,phase=phase,overview=dict(text='摘要',refs=[]),items=[item])
        facts=dict(M=dict(kind='measurement',platform=platform,thread_id=tid,scope=scope,difference='+1 ms'))
        summary['finding_ir']=bind_findings(summary,facts,phase,operation_id=owner)
        return dict(row,operation_evidence=dict(operation_summary=summary))
    def changes(after):
        return analysis_focus.new_evidence([revision('first',1)],[after],receipt,lambda:None)
    assert not changes(revision('revised',1))
    assert not changes(revision('revised',2,'reference'))
    assert not changes(revision('revised',2,owner='other'))
    assert changes(revision('revised',2))[key][0]['platform']==platform


def test_post_review_stops_on_budget_missing_evidence_and_invalid_trigger(monkeypatch):
    rows=[dict(app_name='app',test_scene_name='case',atom_scene_operation=name,target_count=2,baseline_count=1)
          for name in ('A','B','C')]
    a,b,c=map(analysis_focus.operation_id,rows)
    goals=[dict(id='Q1',metric='mechanism',topic='工作转移',markers=[],operations=[a,b]),
           dict(id='Q2',metric='mechanism',topic='布局',markers=[],operations=[c])]
    receipt=dict(status='planned',goal='comparison',selected=[a],deferred=[b,c],custom=True,questions=goals,
                 platform='guest',deep_operations=[a],operation_limit=2)
    findings={a:[dict(number=1,input_id='rev',finding_id='finding',evidence_id='ev')]}
    calls=[]
    async def respond(settings,prompt,packet,check,**kw):
        calls.append(packet)
        return dict(followups=[dict(index=2,check='timing',evidence=1,question_id='Q2'),
                               dict(index=2,check='path',evidence=2,question_id='Q1'),
                               dict(index=1,check='path',evidence=1,question_id='Q1')])
    monkeypatch.setattr(summary_agent,'request_operation_json',respond)
    def review(r=receipt,changes=findings):
        return analysis_focus.refine(r,rows,dict(enabled=True),lambda:None,new_findings=changes)['post_review']
    assert review(dict(receipt,operation_limit=1))['reason']=='budget_exhausted'
    assert review(changes={})['reason']=='no_new_evidence'
    assert not calls
    assert review()['reason']=='invalid_selection'
    assert [r['operation'] for r in calls[0]['candidates']['rows']]==['B']
    async def slow(*args,**kw):
        raise TimeoutError
    monkeypatch.setattr(summary_agent,'request_operation_json',slow)
    assert review()['reason']=='review_failed'


@pytest.mark.parametrize('platform',['harmony','guest','aosp'])
def test_v4_evaluates_the_goal_not_just_the_jank_metric(monkeypatch,platform):
    from types import SimpleNamespace
    from perfsage.workbench.report_findings import project
    row=dict(app_name='WorkerThread_Sy',test_scene_name='case',atom_scene_operation='滑动',
             target_count=26,baseline_count=4,frame_count_delta=22,
             agent_analysis=dict(comparison_coverage=dict(common_executions=2,excluded_test_execution_frames=22,
                                 comparable_frame_count_delta=0)))
    binding=dict(target_frame='f',title='调度等待增加',execution_id='E1')
    ledger=dict(frames=[dict(identity='f',frame_id=899,side='target',source_id='S1',thread_id=11)],
                findings=[dict(kind='performance',direction='target',records=[binding])])
    row['operation_evidence']=dict(comparison_ledger=ledger)
    key=analysis_focus.operation_id(row)
    context=SimpleNamespace(manifest=dict(config=dict(workbench_agent_policy='version-goal/4',
                            analysis_intent_id='focus/1:trial')),report_platform=platform)
    goals=['count','local','performance','ownership','experience','mechanism',None]
    async def answer(settings,prompt,packet,check,**kw):
        return dict(questions=[dict(topic='后台线程应用' if goal=='ownership' else '原始问题',explicit=True,
                                    operations=[1],metric='jank',goal=goal) for goal in goals])
    monkeypatch.setattr(summary_agent,'request_operation_json',answer)
    receipt,_=analysis_focus.plan(context,dict(analysis_intent='记录都归这个应用吗？'),
                                  [dict(row,operation_id=key)],[],lambda:None)
    assert receipt['status']=='planned'
    assert not analysis_focus.allocate_followup(receipt,[row])['statistics_only']
    pure=dict(receipt,questions=receipt['questions'][:1])
    assert analysis_focus.allocate_followup(pure,[row])['statistics_only']==[key]
    overview=dict(operation_comparison=dict(rows=[row]),agent_version_summary=dict(status='succeeded',html='正文'))
    analysis_focus.publish(overview,receipt,final=False)
    analysis_focus.publish(overview,receipt,final=True)
    answers=overview['analysis_focus']['answers']
    assert [a['goal'] for a in answers if a['status']=='answered']==['count']
    assert answers[1]['operations'][0]['local_signal']['source_id']=='S1'
    assert answers[1]['operations'][0]['local_signal']['thread_id']==11
    html=overview['agent_version_summary']['html']
    for text in ('原始差值 +22 帧','排除 22 帧','共同执行 2 次','可比样本丢帧净差 +0 帧','不能排除局部变慢',
                 '目标帧 899','无法确认应用或进程归属','无法确认体验变化','无法确认机制生效','WorkerThread_Sy'):
        assert text in html
    assert '后台线程应用' not in html and html.count('分析关注点')==1
    excerpts=project(None,dict(overview=overview))
    assert any('WorkerThread_Sy' in line and '不能排除局部变慢' in line for section,_,_,line in excerpts if section=='operation')
    ledger['frames'][0]['side']='baseline'
    analysis_focus.publish(overview,receipt,final=True)
    assert '目标帧 899' not in overview['agent_version_summary']['html']

    async def duration(settings,prompt,packet,check,**kw):
        assert set(packet['catalogue']['rows'][0])=={'index','app','case','operation'}
        assert kw['evidence_tools'][0](include_raw=True)['rows'][0]['delta']==22
        return dict(questions=[dict(topic='主线程排队耗时变化',explicit=True,
                                    operations=[1],metric='runnable_ns',goal='count'),
                               dict(topic='丢帧净差',explicit=True,operations=[1],metric='jank',goal='measurement')])
    monkeypatch.setattr(summary_agent,'request_operation_json',duration)
    timing,_=analysis_focus.plan(context,dict(analysis_intent='主线程排队时间短了多少？'),
                                 [dict(row,operation_id=key)],[],lambda:None)
    assert timing['questions'][0]['goal']=='measurement'
    assert timing['questions'][1]['goal']=='count'
    assert not analysis_focus.allocate_followup(timing,[row])['statistics_only']
    analysis_focus.publish(overview,timing,final=True)
    assert '主线程排队耗时变化' in overview['agent_version_summary']['html']
    assert overview['analysis_focus']['answers'][0]['status']=='insufficient'
    assert overview['analysis_focus']['answers'][1]['status']=='answered'


@pytest.mark.parametrize('model,override,expected',[
    ('deepseek-flash',None,'disabled'),('deepseek-flash','enabled','enabled'),('test',None,None)])
def test_v4_limits_only_scoped_decisions_and_reports_exhaustion(monkeypatch,model,override,expected):
    import asyncio
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage
    seen=[]
    class LocalModel(FakeMessagesListChatModel):
        def bind_tools(self,tools,**kwargs):
            return self
    def create(**options):
        body=options.get('extra_body',{})
        seen.append((body.get('thinking',{}).get('type'),body.get('response_format')))
        return LocalModel(responses=[AIMessage(content='',response_metadata={'finish_reason':'length'})])
    monkeypatch.setattr('langchain_openai.ChatOpenAI',create)
    endpoint=dict(model=model,url='https://test.invalid/chat/completions',api_key='test',thinking=override)
    for policy in ['version-goal/5','version-goal/4','version-goal/3']:
        with pytest.raises(summary_agent.FocusOutputLimit):
            asyncio.run(summary_agent.request_operation_json(dict(endpoints=[endpoint]),'json',
                dict(scope='workbench_focus',policy=policy),lambda:None,max_tokens=1024))
    assert seen==[(expected,dict(type='json_object') if model=='deepseek-flash' else None)]*2+[(override,None)]


@pytest.mark.parametrize('platform',['harmony','aosp','guest'])
def test_performance_checks_follow_admission_without_replanning(monkeypatch,platform):
    from types import SimpleNamespace
    config=dict(workbench_agent_policy='version-goal/5',analysis_intent_id='focus/1:sim')
    ctx=SimpleNamespace(manifest=dict(config=config),report_platform=platform)
    ops=[dict(app_name='a',test_scene_name='c',atom_scene_operation=str(i),target_count=1,
              baseline_count=1,frame_count_delta=0) for i in range(1,8)]
    for row in ops:
        row['operation_id']=analysis_focus.operation_id(row)
    keys=[r['operation_id'] for r in ops]
    calls=[]
    async def model(settings,prompt,packet,check,**kw):
        calls.append(packet.get('stage','plan'))
        if 'stage' in packet:
            return dict(followups=[dict(index=packet['candidates']['rows'][0]['index'],check='path')])
        return dict(questions=[dict(topic='优化效果',goal='performance',explicit=True,metric='mechanism',operations=[1,2,3,4,5,6]),
                               dict(topic='计数',goal='count',metric='jank',explicit=True,operations=[1]),
                               dict(topic='耗时',goal='measurement',metric='running_ns',explicit=True,operations=[2]),
                               dict(topic='仅数量',goal='count',metric='jank',explicit=True,operations=[7])])
    monkeypatch.setattr(summary_agent,'request_operation_json',model)
    settings=dict(analysis_intent='看看改动有没有收益')
    first,selected=analysis_focus.plan(ctx,settings,ops,[],lambda:None)
    assert first['selected']==[keys[i] for i in [0,1,6,2,3]] and first['deferred']==keys[4:6]
    assert all(q.get('origin')=='performance_check' and not q['explicit'] for q in first['questions'][4:])
    assert len(first['questions'])==6
    def metrics(receipt,key):
        return sorted(q['metric'] for q in analysis_focus.questions_for(receipt,key) if q['id']!='followup')
    for key in keys[:4]:
        assert metrics(first,key)==['jank','mechanism','running_ns']
    assert metrics(first,keys[-1])==['jank']
    assert metrics(first,keys[4])==['mechanism']
    resumed,again=analysis_focus.plan(ctx,settings,ops,[],lambda:None,first)
    assert resumed==first and again==selected and calls==['plan']
    updated=analysis_focus.refine(first,ops,settings,lambda:None,eligible=set(keys[1:]))
    assert updated['added']==[keys[4]] and calls==['plan','review']
    assert metrics(updated,keys[4])==['jank','mechanism','running_ns']
    assert metrics(first,keys[4])==['mechanism']
    assert metrics(updated,keys[5])==['mechanism']
    config['workbench_agent_policy']='version-goal/4'
    old,_=analysis_focus.plan(ctx,settings,ops,[],lambda:None)
    assert old['selected']==first['selected'] and len(old['questions'])==4


def test_large_focus_keeps_examples_in_overview_and_details_in_operation():
    row=dict(app_name='app',test_scene_name='case',atom_scene_operation='评论加载',target_count=2,baseline_count=2)
    key=analysis_focus.operation_id(row)
    measurements=[dict(metric='running_ns',execution=i,stage_index=0,caliber='主线程 Running',
                       baseline='20 ms',target='21 ms' if i==2000 else '19 ms',
                       difference='+1 ms' if i==2000 else '-1 ms',difference_ns=1000000 if i==2000 else -1000000)
                  for i in range(1,2001)]
    row['operation_evidence']=dict(focus_measurements=measurements,focus_coverage=dict(comparable_stages=2000))
    receipt=dict(policy='version-goal/5',custom=True,status='planned',operation_limit=5,deferred=[],questions=[
        dict(id='Q1',goal='performance',topic='优化效果',operations=[key],metric='jank',markers=[])])
    receipt=analysis_focus._complete_performance_checks(receipt,[key])
    overview=dict(operation_comparison=dict(rows=[row]),agent_version_summary=dict(status='succeeded',html='原文'))
    analysis_focus.publish(overview,receipt,final=True)
    body=overview['agent_version_summary']['html']
    detail=overview['operation_comparison']['rows'][0]['operation_evidence']['focus_html']
    assert '下降 1999 个，上升 1 个' in body and '执行 2000 阶段' in body and '执行 1 阶段' in body
    assert '执行 999 阶段' not in body and '执行 999 阶段' in detail
    assert body.endswith('原文') and detail.count('差值 ')==2000
    assert overview['analysis_focus']['answers'][1]['operations'][0]['measurement_indices']==list(range(2000))
    measurements[-1].update(difference='-8 ms',difference_ns=-8000000,target='12 ms')
    receipt['review_error']='APIStatusError'
    analysis_focus.publish(overview,receipt,final=True)
    body=overview['agent_version_summary']['html']
    assert '模型复核未完成' in body and '差值 -8 ms' in body and '差值 -1 ms' in body
    assert '执行 999 阶段' not in body and body.count('分析关注点')==1


@pytest.mark.parametrize('platform',['aosp','harmony','guest'])
def test_goal_and_opposite_tail_reach_both_summary_agents_without_extra_panel(monkeypatch,platform):
    from perfsage.vnext import operation_summary
    row=dict(app_name='app',test_scene_name='case',atom_scene_operation='评论加载',target_count=2,baseline_count=2,
             operation_statistics=dict(comparison_coverage=dict(common_executions=2000,comparable_frame_count_delta=0)))
    key=analysis_focus.operation_id(row)
    receipt=dict(policy='version-goal/6',custom=True,status='planned',platform=platform,operation_limit=5,
        deferred=[],questions=[dict(id='Q1',goal='performance',topic='延后构建能改善评论加载吗？',
                                    operations=[key],metric='jank',markers=[])])
    receipt=analysis_focus._complete_performance_checks(receipt,[key])
    measurements=[dict(kind='measurement',scope='comparable_stage',metric='running_ns',execution=i,
        stage_index=0,caliber='主线程 Running',baseline='20 ms',target='21 ms' if i==2000 else '19 ms',
        difference='+1 ms' if i==2000 else '-1 ms',difference_ns=1000000 if i==2000 else -1000000)
        for i in range(1,2001)]
    evidence=row['operation_evidence']=dict(focus_questions=analysis_focus.questions_for(receipt,key),
        focus_measurements=measurements,focus_coverage=dict(comparable_stages=2000))
    evidence['focus_facts']=analysis_focus.summary_facts(row)
    settings=dict(endpoints=[dict(model='test')])
    prepared=operation_summary._prepare_operation_summary(row,settings,lambda:None,
        has_baseline=True,investigation=None,source_inputs=None)
    received=[]
    async def capture(settings,facts,prior,check,catalog):
        received.append((facts,catalog['operations']['评论加载']['focus_questions']))
    monkeypatch.setattr(operation_summary,'request_version_findings',capture)
    operation_summary.synthesize_version([row],settings,lambda:None)
    assert len(received)==1
    for facts,questions in [(prepared['payload']['facts'],prepared['payload']['focus_questions']),*received]:
        assert '延后构建' in questions[0]['topic']
        counts,coverage,first,last=list(facts.values())[:4]
        assert '可比样本丢帧净差 +0 帧' in counts['observation']
        assert '下降 1999 个，上升 1 个' in coverage['observation']
        assert (first['execution'],last['execution'])==(1,2000)
    overview=dict(operation_comparison=dict(rows=[row]),agent_version_summary=dict(status='succeeded',html='原文'))
    analysis_focus.publish(overview,receipt,final=True)
    assert overview['agent_version_summary']['html']=='原文'
    assert 'html' not in overview['analysis_focus'] and 'focus_html' not in evidence
    assert overview['analysis_focus']['answers'][1]['operations'][0]['measurement_indices']==list(range(2000))


@pytest.mark.parametrize('scope',['workbench_focus','operation_comparison'])
def test_terra_tool_decisions_read_text_blocks_without_reasoning(monkeypatch,scope):
    import asyncio
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage
    from perfsage.vnext.summary_llm import MODEL_RETRIES

    class LocalModel(FakeMessagesListChatModel):
        def bind_tools(self,tools,**kwargs):
            return self

    def create(**options):
        assert options['max_retries']==(MODEL_RETRIES if scope=='workbench_focus' else 0)
        return LocalModel(responses=[AIMessage(content=[dict(type='reasoning',summary=[]),
            dict(type='text',text='{"questions":'),dict(type='text',text='[]}')])])

    monkeypatch.setattr('langchain_openai.ChatOpenAI',create)
    settings=dict(endpoints=[dict(model='gpt-6.1-terra',url='https://api.openai.com/v1/chat/completions',api_key='test')])
    result=asyncio.run(summary_agent.request_operation_json(settings,'JSON',
        dict(scope=scope,policy='version-goal/6'),lambda:None,max_tokens=1024))
    assert result==dict(questions=[])


def test_focus_summary_keeps_improvement_and_its_causal_limit(monkeypatch):
    from perfsage.vnext import operation_summary
    row=dict(app_name='app',test_scene_name='case',atom_scene_operation='首页滑动',target_count=1,baseline_count=2,
        operation_statistics=dict(comparison_coverage=dict(common_executions=1,comparable_frame_count_delta=-1)))
    ev=row['operation_evidence']=dict(focus_questions=[dict(topic='卡片复用能减少丢帧吗？')],focus_measurements=[])
    ev['focus_facts']=analysis_focus.summary_facts(row)
    lead='可比丢帧减少 1 帧。无法确认卡片复用是否生效。'
    async def respond(settings,prompt,packet,check,**kwargs):
        assert '卡片复用' in packet['focus_questions'][0]['topic']
        assert '不能把指标变化归因于改动' in prompt
        assert '未完整落入单个共同阶段' in prompt
        return kwargs['validate'](dict(overview=lead,overview_refs=['F1'],items=[]))
    monkeypatch.setattr(summary_agent,'request_report_json',respond)
    result=operation_summary.compose_operation_summary(row,dict(endpoints=[dict(model='test')]),lambda:None,has_baseline=True)
    assert result['operation_evidence']['operation_summary']['overview']['text']==lead
