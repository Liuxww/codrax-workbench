import pytest

from perfsage.vnext import summary_agent
from perfsage.vnext.operation_summary import _investigation_facts, _validate, compose_operation_summary, compose_version_findings
from perfsage.vnext.summary_investigation_json import root_proves_frame_cause


SETTINGS = dict(endpoints=[dict(id='test', url='https://offline.invalid', model='fixture')])


@pytest.mark.parametrize('always_truncated',[False,True])
def test_operation_summary_repairs_truncated_sdk_json(tmp_path, monkeypatch, always_truncated):
    import json
    import httpx

    calls = []
    row = dict(target_count=4, operation_evidence=dict(summary_html='<p>预分析观察到布局负载。</p>'))
    def reply(request):
        payload=json.loads(request.content)
        calls.append((payload['messages'][0]['content'], payload['max_tokens'], payload['messages'][1]['content']))
        assert payload['max_completion_tokens']==payload['max_tokens']
        if always_truncated or len(calls)==1:
            finish,content='length','{"overview": "TRUNCATED_SENTINEL'
        else:
            finish='stop'
            content=json.dumps(dict(overview='布局耗时待核对。', overview_refs=['F1'], items=[]))
        return httpx.Response(200,json=dict(id='fixture', object='chat.completion', created=0,
            model='deepseek-fixture', choices=[dict(index=0, finish_reason=finish,
                message=dict(role='assistant', content=content))]))

    class OfflineClient(httpx.AsyncClient):
        def __init__(self, **kwargs):
            super().__init__(transport=httpx.MockTransport(reply), **kwargs)

    monkeypatch.setattr(httpx,'AsyncClient',OfflineClient)
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path/'slots'))
    settings=dict(endpoints=[dict(id='test',url='https://offline.invalid/chat/completions',model='deepseek-fixture',api_key='fixture')])
    result = compose_operation_summary(row, settings, lambda: None, has_baseline=False)
    summary = result['operation_evidence']['operation_summary']
    assert len(calls)==(summary_agent.MODEL_RETRIES+1 if always_truncated else 2)
    assert [tokens for _,tokens,_ in calls]==[8192]+[16384]*(len(calls)-1)
    assert all(evidence==calls[0][2] for _,_,evidence in calls)
    assert summary_agent.TRUNCATED_JSON_FEEDBACK not in calls[0][0]
    assert all(summary_agent.TRUNCATED_JSON_FEEDBACK in prompt and 'TRUNCATED_SENTINEL' not in prompt
               for prompt,_,_ in calls[1:])
    if always_truncated:
        assert 'phase' not in summary
        assert summary['last_attempt']['reason_code']=='summary_response_rejected'
        assert summary['last_attempt']['reason']=='finish_reason=length, requested_max_output_tokens=16384'
    else:
        assert summary['phase']=='first' and summary['last_attempt']['status']=='succeeded'


def test_selected_comparison_keeps_request_failure_receipt_without_summary_html(monkeypatch):
    async def fail(*args,**kwargs):
        raise TimeoutError('test timeout')
    monkeypatch.setattr(summary_agent,'request_report_json',fail)
    row=dict(target_count=4,baseline_count=2)
    result=compose_operation_summary(row,SETTINGS,lambda:None,has_baseline=True)
    receipt=result['operation_evidence']['operation_summary']['last_attempt']
    assert (receipt['status'],receipt['reason_code'],receipt['error_type'])==(
        'unavailable','summary_request_failed','TimeoutError')


def test_selected_comparison_records_unusable_summary_endpoint():
    row=dict(target_count=4,baseline_count=2,operation_evidence=dict(summary_html='<p>原始统计</p>'))
    result=compose_operation_summary(row,SETTINGS,lambda:None,has_baseline=True)
    assert result['operation_evidence']['operation_summary']['last_attempt']['reason_code']=='summary_endpoint_unavailable'


def test_summary_rejects_repeating_a_measurement_from_the_overview():
    facts = dict(F1=dict(kind='measurement', target='293.217 ms', difference='+59.717 ms'))
    items = [dict(text='测量耗时 293.217 ms，差 +59.717 ms。', claim='measurement', refs=['F1'])]
    with pytest.raises(ValueError, match='repeats quantities'):
        _validate(dict(overview='目标测量多 +59.717 毫秒。', overview_refs=['F1'], items=items), facts)
    assert _validate(dict(overview='目标慢在测量阶段。', overview_refs=['F1'], items=items), facts)['items']


def test_operation_overview_keeps_judgment_and_qualitative_context():
    from perfsage.vnext.operation_summary_evidence import operation_overview_wording

    overview = '主要慢点在渲染遍历。两个共同阶段未见行为差异。采集只覆盖了前台阶段。'
    assert operation_overview_wording(overview) == '主要慢点在渲染遍历。采集只覆盖了前台阶段。'


def test_langchain_operation_summary_can_fetch_one_work_metric(monkeypatch,tmp_path):
    import json
    import httpx

    calls=[]
    def reply(request):
        payload=json.loads(request.content)
        calls.append(payload)
        assert 'response_format' not in payload
        assert any(tool['function']['name']=='read_frame_work' for tool in payload['tools'])
        if len(calls)==1:
            message={'role':'assistant','content':None,'tool_calls':[{'id':'call-work','type':'function',
                'function':{'name':'read_frame_work','arguments':json.dumps({'observation_id':'f','metric':'layout'})}}]}
            finish='tool_calls'
        else:
            result=json.loads(payload['messages'][-1]['content'])
            assert payload['messages'][-1]['tool_call_id']=='call-work'
            assert result['reference']=='T1' and result['evidence']['difference']=='+4.000 ms'
            assert result['evidence']['scope']=='comparable_stage'
            message={'role':'assistant','content':json.dumps(dict(overview='目标布局更慢。',overview_refs=['T1'],
                items=[dict(text='layout 阶段目标多 4.000 ms。',claim='measurement',refs=['T1'])]))}
            finish='stop'
        return httpx.Response(200,json=dict(id='fixture',object='chat.completion',created=0,
            model='deepseek-fixture',choices=[dict(index=0,finish_reason=finish,message=message)]))

    class OfflineClient(httpx.AsyncClient):
        def __init__(self,**kwargs):
            super().__init__(transport=httpx.MockTransport(reply),**kwargs)

    monkeypatch.setattr(httpx,'AsyncClient',OfflineClient)
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path/'slots'))
    settings=dict(endpoints=[dict(id='test',url='https://offline.invalid/chat/completions',model='deepseek-fixture',api_key='fixture')])
    row=dict(operation_evidence=dict(summary_html='<p>可比阶段已保存。</p>'))
    analysis=dict(status='succeeded',frame_comparisons=[dict(status='succeeded',comparison_id='one',
        context_basis='comparable_stage',target_frame=dict(observation_id='f',vsync_id=1),
        investigation_json=dict(comparisons=[dict(metric='layout',delta=4000000,
            baseline=dict(value=3000000,coverage='complete'),
            current=dict(value=7000000,caliber='closed_sync_span',coverage='complete'))]))])
    updated=compose_operation_summary(row,settings,lambda:None,has_baseline=True,investigation=analysis)
    result=updated['operation_evidence']['operation_summary']
    assert result['last_attempt']['status']=='succeeded' and result['items'][0]['refs']==['T1']
    assert result['supplemental_evidence']['T1']['difference']=='+4.000 ms'
    assert len(calls)==2


def test_operation_evidence_tools_do_not_take_a_whole_stage(monkeypatch):
    from perfsage.vnext import operation_resources
    from perfsage.vnext.operation_summary_tools import evidence_tools

    frame=dict(observation_id='f',vsync_id=11,source_id='target',thread_id=9,start_ns=10,end_ns=30)
    stage=dict(execution_id='run',index=1,windows={'target':[5,35]},families={'cpu':{
        'shared_metrics':[{'metric':'running'},{'metric':'runnable'}]}})
    row=dict(app_name='app',operation_evidence=dict(
        execution_flow=dict(executions=[dict(execution_id='run',stages=[stage],
            behavior=dict(event_differences=[{'position':'whole'},{'position':'stage'}]))],stages=[stage]),
        resources=dict(stages=[stage])))
    investigation=dict(frame_comparisons=[dict(target_frame=frame,baseline_frames=[dict(vsync_id=21),dict(vsync_id=22)],
        matching_review=dict(decision='reference_only'))])
    seen=[]
    monkeypatch.setattr(operation_resources,'observe_target_frame',
        lambda inputs,application,focal,check: seen.append(focal) or {'scheduler':{'running_ns':1800000}})
    facts={}
    tools,_=evidence_tools(row,investigation,[],facts,lambda:None,object())
    read={function.__name__:function for function in tools}
    assert read['read_execution']('run')['evidence']['execution_id']=='run'
    behavior=read['read_behavior']('run',1)['evidence']
    assert behavior['differences']==[{'position':'stage'}] and behavior['allowed_claims']==['behavior']
    assert read['read_behavior_stage']('run',1)['evidence']['windows']=={'target':[5,35]}
    assert read['read_frame_match']('f',1)['evidence']['candidate']=={'vsync_id':22}
    assert read['read_resource']('run',1,'cpu',1)['evidence']['metric']=={'metric':'runnable'}
    assert read['read_target_scheduler']('other')=={'status':'not_admitted'}
    first=read['read_target_scheduler']('f')
    assert read['read_target_scheduler']('f')==first
    assert first['evidence']['scheduler']=={'running_ns':'1.800 ms'}
    assert seen==[frame]


@pytest.mark.parametrize('reminder', [
    '该量不是整帧耗时',
    '但仍属已保存帧根因统计',
    '这反映该根因在目标侧覆盖更广，但不能把记录影响相加为整帧耗时或直接解释整段操作差',
])
def test_summary_keeps_evidence_scope_without_repeating_internal_rules(reminder):
    facts = {'F1':dict(kind='preanalysis_root', impact='85.735 ms')}
    finding = '目标侧记录影响 85.735 ms，基线缺少同口径量测'
    answer = dict(overview='目标侧记录到优先级反转。', overview_refs=['F1'],
                  items=[dict(text=f'{finding}；{reminder}。', claim='mechanism', refs=['F1'])])
    assert _validate(answer,facts)['items'][0]['text'] == finding.replace('记录影响','影响')+'。'


@pytest.mark.parametrize('metric', ['DrawFrames', 'Choreographer#doFrame 3550', 'H:ReceiveVsync', 'frame.window_duration'])
def test_summary_does_not_accept_frame_container_timing_as_a_finding(metric):
    frame = dict(status='succeeded', comparison_id='one', target_frame=dict(observation_id='f', vsync_id=1),
                 investigation_json=dict(comparisons=[dict(metric=metric, delta=2_000_000,
                     baseline=dict(value=3_000_000, coverage='complete'),
                     current=dict(value=5_000_000, caliber='closed_sync_span', coverage='complete'))]))
    facts, _ = _investigation_facts(dict(frame_comparisons=[frame]), lambda: None)
    assert facts[0]['kind'] == 'frame_context'
    with pytest.raises(ValueError, match='top-level frame timing'):
        _validate(dict(overview='未定位到具体环节。', overview_refs=['F1'],
                       items=[dict(text='目标帧多 2 ms。', claim='measurement', refs=['F1'])]), {'F1': facts[0]})


def test_root_impact_and_linked_samples_do_not_authorize_frame_cause_or_count():
    facts = {
        'F1': dict(kind='root', side='target', frame_cause_confirmed=False,
                   measurement='18 ms', frames={'one': 1, 'two': 2}),
        'F2': dict(kind='preanalysis', observation='调查涉及 2 帧'),
    }
    def validate(text, claim):
        return _validate(dict(overview='观察到就绪等待。', overview_refs=['F1'],
                              items=[dict(text=text, claim=claim, refs=['F1', 'F2'])]), facts)
    with pytest.raises(ValueError, match='not supported'):
        validate('就绪等待拖慢该帧。', 'frame_cause')
    with pytest.raises(ValueError, match='without an affected-frame statistic'):
        validate('就绪等待影响 2 帧。', 'mechanism')
    assert validate('目标侧记录到 18 ms 的就绪等待。', 'mechanism')['items'][0]['claim'] == 'mechanism'


def test_measured_stage_must_be_named_and_merged_with_same_topic_statistics():
    facts = dict(F1=dict(kind='measurement', metric='FlushLayoutTask', caliber='closed_sync_span',
                        difference='+5 ms', topic='phase:flushlayouttask'),
                 F2=dict(kind='preanalysis_root', name='布局高负载', topic='phase:flushlayouttask',
                         target=dict(affected='2 帧')))
    def validate(items):
        return _validate(dict(overview='布局阶段出现差异。', overview_refs=['F1'], items=items), facts)
    with pytest.raises(ValueError, match='must name its measured metric'):
        validate([dict(text='完整同步区间耗时多 5 ms。', claim='measurement', refs=['F1'])])
    measurement = dict(text='FlushLayoutTask 多 5 ms。', claim='measurement', refs=['F1'])
    with pytest.raises(ValueError, match='same primary topic'):
        validate([measurement, dict(text='布局高负载影响 2 帧。', claim='mechanism', refs=['F2'])])
    combined = dict(measurement, text='FlushLayoutTask 多 5 ms，预分析记录布局高负载影响 2 帧。',
                    refs=['F1', 'F2'])
    assert validate([combined])['items']
    facts['F2']['topic']='mechanism:layout'
    with pytest.raises(ValueError, match='repeated preanalysis'):
        validate([combined, dict(text='布局高负载影响 2 帧。',claim='mechanism',refs=['F2'])])


@pytest.mark.parametrize('evidence_warning', [False, True])
def test_revised_summary_merges_single_frame_measurements(evidence_warning, monkeypatch):
    metrics = ['traversal', 'draw-VRI', 'postAndWait', 'measure', 'Binder']

    def frame(identity, names):
        comparisons = [dict(metric=name, baseline=dict(value=2_000_000, coverage='complete'),
                            current=dict(value=8_000_000, coverage='complete', caliber='closed_sync_span'),
                            delta=6_000_000) for name in names]
        return dict(status='succeeded', investigation_id=identity, context_basis='comparable_stage',
                    target_frame=dict(observation_id=identity), investigation_json=dict(comparisons=comparisons))

    async def request(settings, prompt, evidence, check, *, validate, **kwargs):
        findings = [dict(text=f'{fact["metric"]} 多 6 ms。', claim='measurement', refs=[ref])
                    for ref, fact in evidence['facts'].items() if fact['kind'] == 'measurement']
        overview = '布局遍历变慢。'
        if evidence_warning:
            overview = '布局遍历多 9 ms。'
        return validate(dict(overview=overview, overview_refs=findings[0]['refs'], items=findings))

    monkeypatch.setattr(summary_agent, 'request_report_json', request)
    row = dict(operation_evidence=dict(summary_html='<p>预分析记录了布局负载。</p>'))
    analysis = dict(status='succeeded', frame_comparisons=[frame('same-sample', metrics),
                                                           frame('other-sample', ['ComposeLayers'])])
    revised = compose_operation_summary(row, SETTINGS, lambda: None, has_baseline=True, investigation=analysis)
    summary = revised['operation_evidence']['operation_summary']
    main, independent = summary['items']
    assert main['text'] == 'traversal 多 6 ms。'
    assert main['sample_observations'] == [f'{metric} 多 6 ms。' for metric in metrics[1:]]
    assert len(main['refs']) == 5
    assert independent['text'] == 'ComposeLayers 多 6 ms。'
    assert 'sample_observations' not in independent
    assert ('validation_warning' in summary) == evidence_warning


@pytest.mark.parametrize('available', [True, False])
@pytest.mark.parametrize('reject_revision', [True, False])
def test_operation_summary_revises_saved_facts_after_incomplete_investigation(monkeypatch, available, reject_revision):
    calls = []
    row = dict(target_count=4, operation_evidence=dict(
        summary_html='<section><h2>操作总结</h2><p>预分析观察到布局负载。</p></section>'),
        operation_statistics=dict(html='<p>原统计</p>',retained_statistics=[
            dict(title='布局负载',root_group_ref='layout-group',root_cause_id='function_load',
                 statistics=dict(target_frames=2))]))

    async def request(settings, prompt, evidence, check, *, validate, **kwargs):
        calls.append(evidence['phase'])
        facts = evidence['facts']
        refs = ['F1']
        layout=next(ref for ref,fact in facts.items() if fact['kind']=='preanalysis_root')
        items = [dict(text='布局阶段有负载。',claim='mechanism',refs=[layout])]
        if evidence['phase'] == 'revised':
            assert evidence['first_summary'] == dict(overview='观察到布局负载。', items=['布局阶段有负载。'])
            assert facts[layout]['root_group_ref']=='layout-group'
            coverage = evidence['investigation']
            assert coverage['intervals'] == 2 and coverage['failed'] == 1
            assert coverage['target_frames'] == 3
            assert coverage.get('with_structured_evidence', 0) == int(available)
            assert coverage['target_frames_with_structured_evidence'] == (2 if available else 0)
            roots = [ref for ref, fact in facts.items() if fact['kind'] == 'root']
            assert len(roots) == int(available)
            excerpts = [ref for ref, fact in facts.items() if fact['kind'] == 'investigation_excerpt']
            assert len(excerpts) == 1
            assert facts[(roots or excerpts)[0]]['preanalysis_groups_by_frame']=={
                'f0':['layout-group'],'f1':['layout-group']}
            if available:
                refs = roots
                assert len(facts[refs[0]]['frames']) == 2
                items = [dict(text='已调查样本观察到布局耗时 2 ms。', claim='mechanism', refs=[*refs,layout])]
            else:
                assert facts[excerpts[0]]['observation']=='布局线程出现就绪等待 12 ms。'
                assert facts[excerpts[0]]['allowed_claims']==['investigation_observation']
                items = [dict(text='布局阶段有负载，调查样本中布局线程出现就绪等待。', claim='mechanism', refs=[layout,*excerpts])]
            if reject_revision:
                items = [dict(text='耗时 999 ms。', claim='mechanism', refs=refs)]
        return validate(dict(overview='观察到布局负载。', overview_refs=refs, items=items))

    monkeypatch.setattr(summary_agent, 'request_report_json', request)
    first = compose_operation_summary(row, SETTINGS, lambda: None, has_baseline=False)
    initial = first['operation_evidence']['operation_summary']
    assert initial['phase'] == 'first'
    assert 'operation_summary' not in row['operation_evidence']

    root = dict(side='target', mechanism='layout', summary='布局负载',
                impact_ms=2.0, impact_caliber='window_projection', causal_qualifier='frame_unproven')
    frames = [dict(investigation_id='shared', status='succeeded',
                   preanalysis_root_groups=['layout-group'],
                   answer_markdown='# 问题\n\n输入指令\n\n# 回答\n\n布局线程出现就绪等待 12 ms。',
                   target_frame=dict(observation_id=f'f{i}', vsync_id=i),
                   investigation_json=dict(roots=[root] if available else [], comparisons=[]))
              for i in range(2)]
    frames.append(dict(comparison_id='failed', status='failed', target_observation_id='f2',
                       target_frame=dict(observation_id='f2')))
    analysis = dict(status='partial', frame_comparisons=frames)
    revised = compose_operation_summary(first, SETTINGS, lambda: None, has_baseline=False, investigation=analysis)
    summary = revised['operation_evidence']['operation_summary']
    assert calls == ['first', 'revised']
    assert revised['operation_statistics'] == row['operation_statistics']
    assert revised['operation_evidence']['summary_html'] == row['operation_evidence']['summary_html']
    if reject_revision:
        assert summary['overview']['text'] == initial['overview']['text'] and summary['items'][0]['text'] == '耗时 999 ms。'
        assert summary['phase'] == 'revised' and summary['last_attempt']['status'] == 'succeeded'
        assert 'unbound quantity' in summary['last_attempt']['validation_warning']
    else:
        assert summary['phase'] == 'revised'
        assert summary['last_attempt']['status'] == 'succeeded'
        if available:
            assert summary['items'][0]['causality'] == '帧级因果未证实'
        else:
            finding,=summary['items']
            assert finding['text']=='布局阶段有负载，调查样本中布局线程出现就绪等待。'
            assert len(finding['refs'])==2
        assert compose_operation_summary(revised, SETTINGS, lambda: None,
                                         has_baseline=False, investigation=analysis) is revised
        assert calls == ['first', 'revised']


@pytest.mark.parametrize('overview, kinds, warning', [
    ('', ['execution_coverage'], 'non-empty summary'),
    ('较长总述。' * 40, ['execution_coverage'], 'at most 145'),
    ('目标发现布局等待。', ['execution_coverage'], 'both execution and application behavior'),
    ('目标发现布局等待。', ['execution_coverage', 'application_behavior'], 'cite frame-prefix startup'),
])
def test_operation_summary_publishes_despite_overview_validation(monkeypatch, overview, kinds, warning):
    async def request(settings, prompt, evidence, check, *, validate, **kwargs):
        facts = evidence['facts']
        assert {'execution_coverage', 'application_behavior', 'startup_frame_evidence'} <= {
            fact['kind'] for fact in facts.values()}
        refs = [ref for ref, fact in facts.items() if fact['kind'] in kinds]
        return validate(dict(overview=overview, overview_refs=refs,
                             items=[dict(text='布局线程有等待。', claim='mechanism', refs=[])]))

    monkeypatch.setattr(summary_agent, 'request_report_json', request)
    row = dict(operation_evidence=dict(execution_flow=dict(executions=[dict(execution_id='run')]),
        startup_frame_evidence=[dict(side='target', state='unknown', reason='fixture')]))
    summary = compose_operation_summary(row, SETTINGS, lambda: None, has_baseline=True)[
        'operation_evidence']['operation_summary']
    assert summary['overview']['text'] == (overview or '布局线程有等待。')
    assert summary['phase'] == 'first' and summary['last_attempt']['status'] == 'succeeded'
    assert warning in summary['last_attempt']['validation_warning']


def test_operation_summary_omits_unconfirmed_sentences_without_promoting_them(monkeypatch):
    async def request(settings, prompt, evidence, check, *, validate, **kwargs):
        return validate(dict(overview='记录到布局等待。影响待确认。', overview_refs=['F1'], items=[
            dict(text='锁竞争可能是根因。', claim='mechanism', refs=['F1']),
            dict(text='布局线程出现等待。影响范围待复核。', claim='mechanism', refs=['F1'])]))

    monkeypatch.setattr(summary_agent, 'request_report_json', request)
    row = dict(target_count=1, operation_evidence=dict(summary_html='<p>记录到布局等待。</p>'))
    summary = compose_operation_summary(row, SETTINGS, lambda: None, has_baseline=False)[
        'operation_evidence']['operation_summary']
    assert summary['overview']['text'] == '记录到布局等待。'
    assert [item['text'] for item in summary['items']] == ['布局线程出现等待。']


def test_frame_binding_failure_preserves_original_report_for_operation_summary(tmp_path, monkeypatch):
    from perfsage.vnext.summary_framewise import _saved_interval_output

    (tmp_path/'report.md').write_text('# 回答\n\n布局线程出现就绪等待 12 ms。', encoding='utf-8')
    output = _saved_interval_output(tmp_path, [], handoff={'investigation_id': 'frame'}, observation_id='f1')
    assert output['frame_binding_error'] == 'ValueError: Codrax final artifact is missing the Workbench frame result'
    assert output['investigation_json']['reason_code'] == 'frame_binding_failed'
    frame = dict(output, status='partial', comparison_id='frame', target_observation_id='f1')
    async def request(settings, prompt, evidence, check, *, validate, **kwargs):
        fact = evidence['facts']['F1']
        assert fact['kind'] == 'investigation_excerpt'
        assert fact['observation'] == '布局线程出现就绪等待 12 ms。'
        return validate(dict(overview='调查报告记录了 12 ms 的等待。', overview_refs=['F1'], items=[]))

    monkeypatch.setattr(summary_agent, 'request_report_json', request)
    result = compose_operation_summary({}, SETTINGS, lambda: None, has_baseline=False,
                                       investigation=dict(frame_comparisons=[frame]))
    summary = result['operation_evidence']['operation_summary']
    assert summary['overview']['text'] == '调查报告记录了 12 ms 的等待。'
    assert summary['last_attempt']['status'] == 'succeeded'


def test_html_investigation_excerpt_cannot_supply_quantities_or_confirm_roots():
    frame = dict(comparison_id='one', status='partial', target_observation_id='f1',
        answer_html='<body><h1>问题</h1><p>输入指令</p><h1>回答</h1><p>布局线程就绪等待 12 ms。</p></body>')
    excerpts,coverage = _investigation_facts(dict(frame_comparisons=[frame]), lambda: None)
    excerpt,=excerpts
    assert excerpt['observation']=='布局线程就绪等待 （数值未核验）。'
    assert coverage['with_investigation_text']==coverage['without_structured_evidence']==1
    facts={'F1':excerpt}
    answer=dict(overview='调查报告记录了等待现象。', overview_refs=['F1'], items=[])
    with pytest.raises(ValueError, match='unbound quantity'):
        _validate(dict(answer, overview='调查报告记录等待 12 ms。'),facts)
    for claim in ('mechanism','measurement','frame_cause','behavior','investigation_observation'):
        with pytest.raises(ValueError,match='Integrate'):
            _validate(dict(answer,items=[dict(text='布局线程出现就绪等待。',claim=claim,refs=['F1'])]),facts)
    facts['F2']=dict(kind='preanalysis_root',root_group_ref='layout')
    excerpt['preanalysis_groups_by_frame']={'f1':['io']}
    with pytest.raises(ValueError,match='share a target observation'):
        _validate(dict(answer,items=[dict(text='布局阶段出现就绪等待。',claim='mechanism',refs=['F2','F1'])]),facts)


@pytest.mark.parametrize('basis,expected', [('frame', True), ('operation_reference', False)])
def test_reference_window_cannot_confirm_frame_cause(basis, expected):
    root = dict(side='target', source_id='trace', causal_qualifier='proven',
                window_scope=dict(role='requested_scope_principal',
                                  query_window_start_ts=1.0, query_window_end_ts=2.0),
                query_subject_scope=dict(request_binding='requested_thread_id', query_target=dict(tid=7)))
    record = dict(context_basis=basis, investigation_target_ids=['f1'],
                  target_frame=dict(source_id='trace', thread_id=7, start_ns=10**9, end_ns=2*10**9))
    assert root_proves_frame_cause(record, root) is expected


def test_codrax_evidence_preserves_mechanism_and_breakdown_semantics():
    frame = dict(status='succeeded', comparison_id='one', context_basis='operation_reference',
                 target_frame=dict(observation_id='f', vsync_id=7),
                 investigation_json=dict(roots=[dict(
                     side='target', mechanism='priority_inversion', summary='低优先级依赖候选',
                     impact_ms=12.0, impact_caliber='effective_attribution', causal_qualifier='proven',
                     mechanism_qualifier='lower_priority_dependency_candidate',
                     impact_breakdown=dict(runnable_seconds=.009, running_deficit_seconds=.003))]))
    evidence, _ = _investigation_facts(dict(frame_comparisons=[frame]), lambda: None)
    root = evidence[0]
    assert root['scope'] == 'reference'
    assert root['causal_qualifier'] == 'proven' and root['frame_cause_confirmed'] is False
    assert root['mechanism_qualifier'] == 'lower_priority_dependency_candidate'
    assert root['impact_breakdown'] == dict(runnable='9.000 ms', running_deficit='3.000 ms')
    assert 'affected' not in root


def test_report_json_repair_reuses_the_retry_budget_with_validation_feedback(monkeypatch):
    import asyncio
    attempts = []

    async def request(settings, prompt, evidence, check, **kwargs):
        attempts.append(prompt)
        return {'attempt': len(attempts)}

    def validate(response):
        if response['attempt'] == 1:
            raise ValueError('first reference cannot support this claim')
        return response

    monkeypatch.setattr(summary_agent, 'request_operation_json', request)
    assert asyncio.run(summary_agent.request_report_json(
        SETTINGS, 'prompt', {}, lambda: None, max_tokens=100, validate=validate, repair_validation=True))
    assert attempts[0] == 'prompt'
    assert 'first reference cannot support this claim' in attempts[1]


def test_report_json_retries_invalid_tool_response_with_saved_evidence(monkeypatch):
    import asyncio
    import json

    attempts = []
    evidence = {'facts': {'F1': 'saved'}}

    async def request(settings, prompt, supplied, check, **kwargs):
        attempts.append(kwargs.get('evidence_tools', ()))
        if len(attempts) == 1:
            supplied['facts']['T1'] = 'read during the first attempt'
            raise json.JSONDecodeError('Expecting value', '', 0)
        assert supplied['facts'] == {'F1': 'saved', 'T1': 'read during the first attempt'}
        return {'overview': 'reviewed'}

    monkeypatch.setattr(summary_agent, 'request_operation_json', request)
    assert asyncio.run(summary_agent.request_report_json(
        SETTINGS, 'prompt', evidence, lambda: None, max_tokens=100, evidence_tools=(len,))) == {'overview': 'reviewed'}
    assert attempts == [(len,), ()]


def test_paired_window_states_replace_unstructured_wait_claim_for_operation_only(monkeypatch):
    report = """主线程单侧有一段 19 ms 连续睡眠。

| 对比项 | 基线 doFrame | 目标 doFrame | 差值 |
|---|---|---|---|
| 主线程 sleep 整窗 | 10 ms | 20 ms | 推算 +10 ms |
| 主线程 runnable 整窗 | 3 ms | 4 ms | +2 ms |
| 遍历内 sleep | 8 ms | 22 ms | +14 ms |
"""
    comparison = dict(metric='layout', baseline=dict(value=30_000_000, coverage='complete'),
                      current=dict(value=45_000_000, coverage='complete', caliber='closed_sync_span'),
                      delta=15_000_000)
    frame = dict(status='succeeded', investigation_id='window', context_basis='comparable_stage',
                 target_frame=dict(observation_id='f1'), answer_markdown=report,
                 investigation_json=dict(comparisons=[comparison]))
    facts, _ = _investigation_facts(dict(frame_comparisons=[frame]), lambda: None,
                                   include_report_text=True, review_comparison=True)
    assert [fact['metric'] for fact in facts] == ['主线程整窗 sleep', 'layout']
    assert (facts[0]['baseline'], facts[0]['target'], facts[0]['difference']) == ('10 ms', '20 ms', '+10 ms')
    assert not facts[0]['frame_cause_confirmed']
    original, _ = _investigation_facts(dict(frame_comparisons=[frame]), lambda: None, include_report_text=True)
    assert original[-1]['kind'] == 'investigation_excerpt'
    assert '19 ms 连续睡眠' in original[-1]['observation']

    async def request(settings, prompt, evidence, check, **kwargs):
        assert any(fact.get('metric') == '主线程整窗 sleep' for fact in evidence['facts'].values())
        assert not any(fact.get('category') == 'sleep_dependency' for fact in evidence['facts'].values())
        assert evidence['first_summary'] == dict(overview='', items=['布局阶段变慢。'])

    monkeypatch.setattr(summary_agent, 'request_report_json', request)
    first = dict(phase='first', overview=dict(text='观察到单侧等待 19 ms。'),
                 items=[dict(text='等待为 19 ms。'), dict(text='布局阶段变慢。')])
    row = dict(operation_statistics=dict(retained_statistics=[dict(
        title='单侧等待', root_cause_id='sleep_dependency', statistics=dict(target_frames=1, target_ns=19_000_000))]),
        operation_evidence=dict(operation_summary=first))
    revised = compose_operation_summary(row, SETTINGS, lambda: None, has_baseline=True,
                                        investigation=dict(frame_comparisons=[frame]))
    retained = revised['operation_evidence']['operation_summary']
    assert retained['overview'] == first['overview']
    assert retained['items'] == first['items']


def test_comparison_summary_passes_each_side_startup_evidence(monkeypatch):
    row = dict(target_count=3, baseline_count=1,
               operation_statistics=dict(retained_statistics=[dict(title='测量高负载',
                   statistics=dict(target_frames=2, target_ns=50_000_000,
                                   baseline_comparison=dict(target_frames=1, target_ns=10_000_000)))]),
               operation_evidence=dict(summary_html='<p>操作级可比 1 次。</p>'),
               startup_state_comparison=dict(status='unknown', executions=[
                   dict(side='target', state='cold', reason='bindApplication_observed'),
                   dict(side='baseline', state='unknown', reason='operation_bounds_unavailable'),
               ]))

    async def request(settings, prompt, evidence, check, *, validate, **kwargs):
        startup = evidence['facts']['F2']
        assert startup['step'] == 2
        assert startup['status'] == 'unknown'
        assert startup['executions'] == [
            dict(side='target', state='cold', reason='bindApplication_observed'),
            dict(side='baseline', state='unknown', reason='原生启动识别未取得操作起止点'),
        ]
        assert '双侧均有 Trace 覆盖的同次操作' in prompt
        assert evidence['facts']['F4'] == dict(kind='preanalysis_root', name='测量高负载',
            target=dict(affected='2 帧', recorded_impact='50.000 ms'),
            baseline=dict(affected='1 帧', recorded_impact='10.000 ms'), allowed_claims=['mechanism'])
        return validate(dict(overview='基线未取得操作起止点，尚不能确认两侧启动条件是否不同。',
                             overview_refs=['F2'], items=[]))

    monkeypatch.setattr(summary_agent, 'request_report_json', request)
    summary = compose_operation_summary(row, SETTINGS, lambda: None, has_baseline=True)
    assert summary['operation_evidence']['operation_summary']['last_attempt']['status'] == 'succeeded'


@pytest.mark.parametrize('case', ['similar', 'incomplete', 'flagged'])
def test_first_summary_can_distinguish_observed_duration_from_review_threshold(monkeypatch, case):
    flagged = case == 'flagged'
    delta = -200_000_000 if not flagged else -3_000_000_000
    execution = dict(execution_id='a', source_ids=dict(target=['t'], baseline=['b']),
                     observed_windows={'t': (0, 1), 'b': (0, 1)},
                     duration_comparison=dict(target_ns=10_000_000_000 + delta, baseline_ns=10_000_000_000,
                                              delta_ns=delta, suspected=flagged,
                                              trace_coverage_complete=case != 'incomplete'))
    row = dict(operation_evidence=dict(summary_html='<p>同次操作均采到。</p>',
                                      execution_flow=dict(executions=[execution])))

    async def request(settings, prompt, evidence, check, *, validate, **kwargs):
        facts = evidence['facts']
        assert facts['F1']['duration_comparison'] == dict(
            paired_count=1, similar_covered_count=int(case == 'similar'), flagged_count=int(flagged))
        differences = facts['F1']['suspected_duration_differences']
        answer = dict(overview_refs=['F1', 'F2'], items=[])
        if flagged:
            assert differences == [dict(target='7.000 秒', baseline='10.000 秒', delta='-3.000 秒',
                                        direction='目标用时更短', magnitude='3.000 秒')]
            return validate(dict(answer, overview='目标用时短 3.000 秒。应用行为差异未能核对。'))
        assert differences == []
        with pytest.raises(ValueError, match='unbound quantity'):
            _validate(dict(answer, overview='同次操作对照中目标用时短 0.200 秒。'), facts)
        return validate(dict(answer, overview='同次操作执行用时接近，具备对照参考价值。' if case == 'similar'
                             else '两侧已有时长记录，部分区间覆盖待核对。'))

    monkeypatch.setattr(summary_agent, 'request_report_json', request)
    assert compose_operation_summary(row, SETTINGS, lambda: None, has_baseline=True)['operation_evidence'][
        'operation_summary']['last_attempt']['status'] == 'succeeded'


@pytest.mark.parametrize('unsupported',[False, True])
def test_version_summary_uses_accepted_measurements_from_both_operations(monkeypatch,caplog,unsupported):
    rows = []
    for i, delta in enumerate((2, 3)):
        sample = dict(metric='measure', delta=delta * 10**6,
                      baseline=dict(value=10**6, coverage='complete'),
                      current=dict(value=(delta + 1) * 10**6, caliber='closed_sync_span', coverage='complete'))
        frame = dict(status='succeeded', comparison_id=str(i), context_basis='comparable_stage',
                     target_frame=dict(observation_id=str(i), vsync_id=i),
                     investigation_json=dict(comparisons=[sample]))
        rows.append(dict(atom_scene_operation=f'启动{i}', agent_analysis=dict(frame_comparisons=[frame]),
                         operation_evidence=dict(operation_summary=dict(overview=dict(text='测量阶段耗时增加。'),
                                                                        items=[]))))
    rows[1]['operation_evidence']['operation_summary']['validation_warning'] = 'draft fixture'

    calls=[]
    async def request(settings, prompt, evidence, check, **kwargs):
        calls.append(1)
        assert evidence['scope'] == 'version'
        facts = evidence['facts']
        assert [fact['metric'] for fact in facts.values()] == ['measure', 'measure']
        assert [fact['operation'] for fact in facts.values()] == ['启动0', '启动1']
        assert [entry['operation'] for entry in evidence['prior']] == ['启动0']
        assert evidence['shared_measurements'] == [dict(metric='measure', caliber='closed_sync_span',
            scope='comparable_stage', direction='slower', operation_refs={'启动0': ['F1'], '启动1': ['F2']})]
        if unsupported:
            return dict(overview='目标样本多 987 ms。',overview_refs=['F1'],items=[
                dict(text='观察到差异。',claim='measurement',refs=['missing'])])
        return dict(overview='两个启动样本都在 measure 阶段更慢。',
                             overview_refs=['F1', 'F2'], items=[
                                 dict(text='measure 在两项样本中分别多 2 ms 和 3 ms。', claim='measurement', refs=['F1', 'F2']),
                             ])

    monkeypatch.setattr(summary_agent, 'request_operation_json', request)
    html,warning=compose_version_findings(rows, SETTINGS, lambda: None)
    assert len(calls)==1
    if unsupported:
        assert '目标样本多 987 ms。' in html and '观察到差异。' in html
        assert all(reason in warning for reason in ('unbound quantity','at least two operations',"claim 'measurement'"))
        assert 'published_with_warning' in caplog.text and 'summary_model_retry' not in caplog.text
    else:
        assert '两个启动样本都在 measure 阶段更慢。' in html and warning is None


def test_planner_skips_do_not_count_as_investigation_intervals():
    from perfsage.vnext.operation_summary import _investigation_facts
    frames = [dict(target_observation_id='a', status='failed'),
              dict(target_observation_id='b', status='not_investigated')]
    facts, coverage = _investigation_facts(dict(frame_comparisons=frames), lambda: None)
    assert not facts
    assert coverage['target_frames'] == 2
    assert coverage['intervals'] == coverage['without_structured_evidence'] == coverage['failed'] == 1
    assert coverage['not_investigated'] == 1
