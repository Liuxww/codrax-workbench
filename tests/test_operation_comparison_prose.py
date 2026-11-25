import pytest

from perfsage.vnext import operation_agent_summary, operation_ledger, operation_mechanism_summary, summary_agent
from perfsage.vnext.operation_behavior_report import render_behavior


def _application_record(execution='full.1.2.3', occurrence=1, *, positive_side, layer='guest', end=30):
    sources = {'target':'trace-target','baseline':'trace-baseline'}
    windows = dict.fromkeys(sources.values(),(10,end))
    captures = [dict(side=side,source_id=source,start_ns=10,end_ns=end,
                     applications=[dict(application='app.A',layer=layer,role='foreground_candidate')]
                     if side==positive_side else []) for side,source in sources.items()]
    return dict(execution_id=execution,occurrence=occurrence,paired_sources=sources,operation_windows=windows,
                observed_windows=windows,behavior=dict(captures=captures,application_difference=False,
                    order_difference=False,event_differences=[]))


@pytest.mark.parametrize('different', [None,'execution','occurrence','interval','layer'])
def test_complementary_application_evidence_requires_the_same_comparison_scope(different):
    left = _application_record(positive_side='target')
    right = _application_record(positive_side='baseline',
        execution='full.8.2.3' if different=='execution' else 'full.1.2.3',
        occurrence=2 if different=='occurrence' else 1,
        end=35 if different=='interval' else 30,layer='host' if different=='layer' else 'guest')
    checks, details = [], []
    assert render_behavior([left,right],application_checks=checks,comparison_details=details)==[]
    assert details==[]
    if different is None:
        assert len(checks)==1 and '目标 app.A，基线 app.A' in checks[0]
    else:
        assert len(checks)==2 and all('待核实' in row for row in checks)
        assert not any('目标 app.A，基线 app.A' in row for row in checks)
        assert all('trace-target' in row and 'trace-baseline' in row for row in checks)


def test_application_switch_requires_distinct_positive_activations():
    record=_application_record(positive_side='target')
    target = record['behavior']['captures'][0]
    target['applications'].append(dict(application='app.B',layer='guest',role='foreground_candidate'))
    checks=[]
    assert render_behavior([record],application_checks=checks,comparison_details=[])==[]
    assert '目标应用归属不明确' in checks[0]
    target['events']=[dict(application=app,layer='guest',activation=True,timestamp_ns=ns)
                      for ns,app in enumerate(('app.A','app.B'),10)]
    checks=[]
    assert render_behavior([record],application_checks=checks,comparison_details=[])==[]
    assert '目标观测到应用切换' in checks[0]


def test_comparison_editor_uses_the_same_facts_for_model_and_deterministic_draft(monkeypatch):
    proof = dict(source_id='trace-target',observation_id='frame',
                 baseline_source_id='trace-baseline',baseline_observation_id='base-frame',
                 target_contribution_ns=8_000_000,baseline_contribution_ns=2_000_000,contribution_delta_ns=6_000_000)
    frame = dict(side='target',observation_id='frame',metric_kind='jank')
    root = dict(title='基线未知的锁',statistics=dict(target_frames=1,target_ns=2_000_000))
    statistics=[root]
    def groups(frames, stats):
        assert list(frames)==[frame] and stats==statistics
        return dict(groups=[dict(direction='target_increase',evidence_level='admitted_attribution',
            title='主线程负载',attribution_scope='frame_thread',frame_members=[dict(evidence=[proof,proof])])])
    monkeypatch.setattr(operation_mechanism_summary,'operation_mechanism_groups',groups)
    execution = _application_record(positive_side='target')
    execution['observed_windows']={'trace-target':execution['observed_windows']['trace-target']}
    execution['behavior']['captures']=[c for c in execution['behavior']['captures'] if c['side']=='target']
    execution.update(status='unverified',reason='operation_trace_coverage',counts=dict(target=2,baseline=1),
                     source_ids=dict(target=['trace-target'],baseline=['trace-baseline']),
                     coverage_gaps=dict(baseline={'trace-baseline':'operation_outside_trace'}))
    summary, details = operation_ledger.render_sections(operation=dict(target_count=2,baseline_count=1,
        count_comparison_available=True),coverage=dict(common_executions=1),
        execution_flow=dict(executions=[execution],windows={'trace-target':(10,30)}),
        preanalysis_statistics=statistics,mechanism_frames=[frame])
    assert '基线未知的锁' not in summary and '实际运行的应用待核实' not in summary
    assert '目标 8.000 ms，基线 2.000 ms，差值 +6.000 ms' in details
    row = dict(operation_evidence=dict(summary_html=summary,details_html=details))
    check = lambda: None
    deterministic=operation_agent_summary.edit_operation_summary(row,None,check)['operation_evidence']
    assert deterministic['editor_receipt']==dict(status='deterministic',input_fact_count=2)
    html = deterministic['summary_html']
    assert html.index('多 1 帧') < html.index('主线程负载') < html.index('计时或采集覆盖不完整')
    assert '1 个目标丢帧' in html and html.count('6.00 ms')==1

    async def response(settings,prompt,payload,check,*,validate,**kwargs):
        [section]=payload['sections']
        assert [fact['evidence_grade'] for fact in section['facts']]==['admitted_attribution','coverage_limit']
        paragraphs=[dict(topic=topic['topic'],title=topic['titles'][0],text=topic['draft'])
                    for topic in reversed(section['topics'])]
        if settings.get('invalid'):
            paragraphs[0]['text']+='导致 99 帧丢帧。'
        return validate({'sections':[dict(section=section['section'],paragraphs=paragraphs)]})
    monkeypatch.setattr(summary_agent,'request_report_json',response)
    verified=operation_agent_summary.edit_operation_summary(row,{'enabled':True},check)['operation_evidence']
    assert verified['editor_receipt']['status']=='langchain_verified' and verified['editor_receipt']['input_fact_count']==2
    assert verified['summary_html']==html and verified['details_html']==details
    failed=operation_agent_summary.edit_operation_summary(row,{'invalid':True},check)['operation_evidence']
    assert failed['editor_receipt']['status']=='deterministic_fallback' and failed['editor_receipt']['input_fact_count']==2
    assert failed['summary_html']==html and failed['details_html']==details
