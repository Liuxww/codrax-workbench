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
        assert summary['last_attempt']['reason']=='finish_reason=length, requested_max_output_tokens=16384'
    else:
        assert summary['phase']=='first' and summary['last_attempt']['status']=='succeeded'


def test_summary_rejects_repeating_a_measurement_from_the_overview():
    facts = dict(F1=dict(kind='measurement', target='293.217 ms', difference='+59.717 ms'))
    items = [dict(text='测量耗时 293.217 ms，差 +59.717 ms。', claim='measurement', refs=['F1'])]
    with pytest.raises(ValueError, match='repeats quantities'):
        _validate(dict(overview='目标测量多 +59.717 毫秒。', overview_refs=['F1'], items=items), facts)
    assert _validate(dict(overview='目标慢在测量阶段。', overview_refs=['F1'], items=items), facts)['items']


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


@pytest.mark.parametrize('available', [True, False])
@pytest.mark.parametrize('reject_revision', [True, False])
def test_operation_summary_revises_saved_facts_after_incomplete_investigation(monkeypatch, available, reject_revision):
    calls = []
    row = dict(target_count=4, operation_evidence=dict(
        summary_html='<section><h2>操作总结</h2><p>预分析观察到布局负载。</p></section>'),
        operation_statistics=dict(html='<p>原统计</p>'))

    async def request(settings, prompt, evidence, check, *, validate, **kwargs):
        calls.append(evidence['phase'])
        facts = evidence['facts']
        refs = ['F1']
        items = []
        if evidence['phase'] == 'revised':
            assert evidence['first_summary'] == dict(overview='布局耗时待核对。', items=[])
            coverage = evidence['investigation']
            assert coverage['intervals'] == 2 and coverage['failed'] == 1
            assert coverage['target_frames'] == 3
            assert coverage.get('with_structured_evidence', 0) == int(available)
            assert coverage['target_frames_with_structured_evidence'] == (2 if available else 0)
            roots = [ref for ref, fact in facts.items() if fact['kind'] == 'root']
            assert len(roots) == int(available)
            excerpts = [ref for ref, fact in facts.items() if fact['kind'] == 'investigation_excerpt']
            assert len(excerpts) == int(not available)
            if available:
                refs = roots
                assert len(facts[refs[0]]['frames']) == 2
                items = [dict(text='已调查样本观察到布局耗时 2 ms。', claim='mechanism', refs=refs)]
            else:
                assert facts[excerpts[0]]['observation']=='布局线程出现就绪等待 12 ms。'
                assert facts[excerpts[0]]['allowed_claims']==['investigation_observation']
                items = [dict(text='布局线程出现就绪等待。', claim='investigation_observation', refs=excerpts)]
            if reject_revision:
                items = [dict(text='耗时 999 ms。', claim='mechanism', refs=refs)]
        return validate(dict(overview='布局耗时待核对。', overview_refs=refs, items=items))

    monkeypatch.setattr(summary_agent, 'request_report_json', request)
    first = compose_operation_summary(row, SETTINGS, lambda: None, has_baseline=False)
    initial = first['operation_evidence']['operation_summary']
    assert initial['phase'] == 'first'
    assert 'operation_summary' not in row['operation_evidence']

    root = dict(side='target', mechanism='layout', summary='布局负载',
                impact_ms=2.0, impact_caliber='window_projection', causal_qualifier='frame_unproven')
    frames = [dict(investigation_id='shared', status='succeeded',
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
        assert summary['overview'] == initial['overview'] and summary['items'] == initial['items']
        assert summary['phase'] == 'first' and summary['last_attempt']['status'] == 'unavailable'
    else:
        assert summary['phase'] == 'revised'
        assert summary['last_attempt']['status'] == 'succeeded'
        if available:
            assert summary['items'][0]['causality'] == '帧级因果未证实'
        else:
            assert summary['items'][0]['text']=='Codrax 调查报告记录：布局线程出现就绪等待。'
        assert compose_operation_summary(revised, SETTINGS, lambda: None,
                                         has_baseline=False, investigation=analysis) is revised
        assert calls == ['first', 'revised']


def test_html_investigation_excerpt_cannot_supply_quantities_or_confirm_roots():
    frame = dict(comparison_id='one', status='partial', target_observation_id='f1',
        answer_html='<body><h1>问题</h1><p>输入指令</p><h1>回答</h1><p>布局线程就绪等待 12 ms。</p></body>')
    excerpts,coverage = _investigation_facts(dict(frame_comparisons=[frame]), lambda: None)
    excerpt,=excerpts
    assert excerpt['observation']=='布局线程就绪等待 12 ms。'
    assert coverage['with_investigation_text']==coverage['without_structured_evidence']==1
    facts={'F1':excerpt}
    answer=dict(overview='调查报告记录了等待现象。', overview_refs=['F1'], items=[])
    with pytest.raises(ValueError, match='unbound quantity'):
        _validate(dict(answer, overview='调查报告记录等待 12 ms。'),facts)
    for claim in ('mechanism','measurement','frame_cause','behavior'):
        with pytest.raises(ValueError,match='not supported'):
            _validate(dict(answer,items=[dict(text='布局线程出现就绪等待。',claim=claim,refs=['F1'])]),facts)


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


def test_first_summary_can_distinguish_observed_duration_from_review_threshold(monkeypatch):
    execution = dict(execution_id='a', source_ids=dict(target=['t'], baseline=['b']),
                     observed_windows={'t': (0, 1), 'b': (0, 1)},
                     duration_comparison=dict(target_ns=9_800_000_000, baseline_ns=10_000_000_000,
                                              delta_ns=-200_000_000, suspected=False))
    row = dict(operation_evidence=dict(summary_html='<p>同次操作均采到。</p>',
                                      execution_flow=dict(executions=[execution])))

    async def request(settings, prompt, evidence, check, *, validate, **kwargs):
        facts = evidence['facts']
        assert facts['F1']['duration_comparison'] == dict(
            paired_count=1, target_longer=0, target_shorter=1, flagged_count=0,
            delta_min='-0.200 秒', delta_max='-0.200 秒')
        return validate(dict(overview='同次操作对照中目标用时略短。应用行为差异未能核对。',
                             overview_refs=['F1', 'F2'], items=[]))

    monkeypatch.setattr(summary_agent, 'request_report_json', request)
    assert compose_operation_summary(row, SETTINGS, lambda: None, has_baseline=True)['operation_evidence'][
        'operation_summary']['last_attempt']['status'] == 'succeeded'


def test_version_summary_uses_accepted_measurements_from_both_operations(monkeypatch):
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

    async def request(settings, prompt, evidence, check, *, validate, **kwargs):
        assert evidence['scope'] == 'version'
        facts = evidence['facts']
        assert [fact['metric'] for fact in facts.values()] == ['measure', 'measure']
        assert [fact['operation'] for fact in facts.values()] == ['启动0', '启动1']
        assert evidence['shared_measurements'] == [dict(metric='measure', caliber='closed_sync_span',
            scope='comparable_stage', direction='slower', operation_refs={'启动0': ['F1'], '启动1': ['F2']})]
        with pytest.raises(ValueError, match='at least two operations'):
            validate(dict(overview='两项操作有共同差异。', overview_refs=['F1'], items=[]))
        return validate(dict(overview='两个启动样本都在 measure 阶段更慢。',
                             overview_refs=['F1', 'F2'], items=[
                                 dict(text='measure 在两项样本中分别多 2 ms 和 3 ms。', claim='measurement', refs=['F1', 'F2']),
                             ]))

    monkeypatch.setattr(summary_agent, 'request_report_json', request)
    assert '两个启动样本都在 measure 阶段更慢。' in compose_version_findings(rows, SETTINGS, lambda: None)
