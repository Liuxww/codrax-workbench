from types import SimpleNamespace

import pytest

from perfsage.vnext.attribution_review import change_title, is_new_issue, version_impact_headlines
from perfsage.vnext.ledger_overview import project_heads
from perfsage.vnext.operation_behavior_report import aligned_operation_statistics, target_frame_balance
from perfsage.vnext.operation_summary import comparison_wording, paired_issue_facts
from perfsage.vnext.version_summary import _frame


@pytest.mark.parametrize('platform,domain', [('guest','ui'),('aosp','ui'),('harmony','rs')])
def test_sixth_qualified_baseline_issue_prevents_new_even_outside_pairs(platform,domain):
    ledger=dict(platform=platform,domain=domain,duration_us=10000,totals_us=dict(load=10000),
                breakdown_us=dict(load=dict(main=10000)),functions=[
                    dict(name=name,role='main',load_us=us,display_title=name+'高负载')
                    for name,us in zip(('a','b','c','d','e','draw','small'),(1800,1700,1600,1500,1400,500,499))])
    card=dict(target=dict(vsync_id=12,frame_attribution=ledger))
    project_heads([card])
    key=['load','main','draw']
    assert key not in card['ledger_heads']['single_keys']
    base=_frame(dict(side='baseline',metric_kind='jank',observation_id='b',frame_card=card))
    current=dict(side='target',metric_kind='jank',source_id='s',frame_metrics=dict(vsync_id=3))
    plan=SimpleNamespace(targets=['t'],rows={'t':current,'b':base},sources={},operation=dict(baseline_count=1))
    account=target_frame_balance(plan,dict(executions=[]))
    keys=account['baseline_issue_keys']
    assert [platform,domain,*key] in keys
    assert [platform,domain,'load','main','small'] not in keys
    issue=dict(key=key,title='draw',target_us=2000,baseline_us=0)
    frame=dict(platform=platform,domain=domain,observation_id='t',status='normal',
               frame_attribution_difference=dict(issue_operands=[issue]))
    fact,=paired_issue_facts([frame],keys)
    assert not is_new_issue(fact)
    assert is_new_issue(next(paired_issue_facts([frame],[])))


def test_a_root_title_and_signed_pair_sample_have_independent_populations():
    root=dict(kind='preanalysis_root',category='function_load',points=['traversal'],name='视图树遍历高负载')
    totals=dict(operations=1,delta_ns=37022000,pairs=4)
    assert change_title(root,totals,{'op':(4,0)},{'op':{}})=='视图树遍历负载增加，帧均负载增加 9.255 ms，目标 4 帧，基线 0 帧，新增 4 次丢帧'
    assert change_title(root,totals,{'op':(4,2)},{'op':{}}).endswith('增加 2 次丢帧')
    assert change_title(root,totals,{'op':(4,5)},{'op':{}}).endswith('减少 1 次丢帧')
    assert '新增' not in change_title(root,totals,{'op':(4,None)},{'op':{}})
    hidden=dict(operation_evidence=dict(frame_count_balance=dict(baseline_issue_keys=[['guest','ui','load','main','traversal']])))
    assert change_title(root,totals,{'op':(4,0)},{'op':hidden}).endswith('增加 4 次丢帧')
    pair=dict(scope='issue_comparison',frames=8,positive_frames=6,delta_us=39969,
              increased_only=dict(target_us=118045,baseline_us=77752))
    facts=dict(R=root,P=pair)
    item=dict(title='视图树遍历负载增加',priority='P1',refs=['R','P'],
              text='新增区间6帧正差累计+39.969 ms。6帧正差，同口径累计+39.969 ms。')
    assert 'impact_scope' not in version_impact_headlines([item],facts,single=False)[0]
    assert comparison_wording(item,facts)=='6 帧耗时增加。6 帧增加，全部 8 帧净增 39.969 ms。'


def test_three_tables_use_independent_jank_observations():
    document=('<details class="root-statistics-section"><summary><h3 style="display:inline">预分析根因统计</h3>'
              '</summary></details><!-- operation-difference-details -->')
    frame=dict(observation_id='t',status='normal',baseline_observation_id='normal',
               frame_attribution_difference=dict(duration_us=100))
    ex=dict(frame_refs=dict(baseline=['b','unpaired','b']))
    evidence=dict(frame_count_balance=dict(target_frames=[frame]),execution_flow=dict(executions=[ex]))
    html,_=aligned_operation_statistics(dict(baseline_count=2),evidence,document)
    assert html.index('目标比基线劣化')<html.index('目标丢帧单帧')<html.index('基线丢帧单帧')
    assert 'data-frame-ledger="baseline" data-observations="b unpaired"' in html
    assert 'normal' not in html


def test_guest_background_uses_only_observed_core_time_in_the_highlighted_stage():
    from perfsage.vnext.resource_review import operation_review
    from test_default_resource_review import stage

    first=stage(0,20000000,guest=True)
    second=stage(1,5000000,guest=True)
    cpu=first['families']['system_cpu']
    for side,busy in [('target',800),('baseline',600)]:
        cpu[side]=dict(metrics=[dict(metric=metric,object='0',value=value) for metric,value in
                                [('observed_ns',1000),('busy_ns',busy)]])
    review=operation_review([first,second],single=False)
    assert '目标 80.0%、基线 60.0%' in review['text']
    assert '尚不能判定存在宿主争用' in review['text']
    assert 'system_cpu' not in review['covered']
    del cpu['baseline']
    assert '忙碌占比' not in operation_review([first,second],single=False)['text']


def test_operation_lead_respects_coverage_and_keeps_single_frame_outlier_separate():
    from perfsage.vnext.operation_story import operation_lead

    row=dict(operation_statistics=dict(comparison_coverage=dict(comparable_frame_count_delta=1)))
    frames=[dict(target=i,status='normal',execution_id=i,frame_attribution_difference=dict(
            duration_us=100000,totals_us=dict(load=60000,sleep=wait))) for i,wait in [(1,2000),(2,35000)]]
    evidence=dict(frame_count_balance=dict(target_frames=frames))
    revision=dict(jank_review=dict(normal_pairs=2),overview=dict(text='主线程等待增加。'))
    text=operation_lead(row,evidence,revision,{})
    assert '多丢 1 帧' in text and '帧均增加 60.000 ms' in text
    assert '目标帧 2（+35.000 ms）' in text
    frames[1]['excluded']=True
    assert not operation_lead(row,evidence,revision,{})
