"""Overview membership follows the visible frame head, never evidence admission."""
from perfsage.vnext.problem_overview import aggregate
from perfsage.vnext.external_report import _frame_summary


def test_pending_frame_heads_keep_separate_evidence_and_count_without_impact():
    from perfsage.vnext.ledger_overview import project_heads
    scattered = dict(duration_us=21000, totals_us=dict(load=21000), breakdown_us=dict(load=dict(main=21000)),
                     functions=[dict(name=f'fn{i}', role='main', load_us=1000, calls=1) for i in range(21)])
    pending = dict(duration_us=10000, totals_us=dict(load=10000), breakdown_us=dict(load=dict(main=10000)))
    frames = [dict(frame_key=key, target=dict(frame_attribution=ledger))
              for key, ledger in [('small', scattered), ('pending', pending)]]
    project_heads(frames)
    first, second = [frame['ledger_heads']['single'] for frame in frames]
    assert '低于帧长的 5%' in first['evidence'] and '1.050 ms' in first['evidence']
    assert '高负载 10.000 ms' in second['evidence'] and '未标记执行' in second['evidence']
    assert first['impact_us'] is second['impact_us'] is None
    findings = {key: dict(observation_id=key, count=1) for key in ('small', 'pending')}
    core, distribution = aggregate(frames, findings, 2, displayed_first=True, complete_counts=True)
    for items in (core, distribution):
        assert [(row['root_cause'], row['affected_frames']) for row in items] == [('原因待确认', 2)]
    assert core[0]['measured_impact_ms'] is None and core[0]['unknown_impact_frames'] == 2


def test_visible_difference_head_does_not_override_batch_or_distribution():
    frame=dict(frame_key='one',baseline_match=dict(matched=True),conclusion_mode='difference',
        difference_results=[dict(root_cause='差异原因待确认',root_cause_id='unknown')],
        target=dict(analysis_results=[dict(root_cause='目标执行负载',root_cause_id='function_load')],
            displayed_primary_problem=dict(label='过期结论',key='old',impact_ns=None,
                spans=[],exact_attribution=False,mechanism='unknown',evidence='')))
    finding=dict(observation_id='one',count=3,scope={})
    for page in (frame,_frame_summary(frame)):
        core,distribution=aggregate([page],{'one':finding},3,displayed_first=True,complete_counts=True)
        assert [(row['root_cause'],row['affected_frames']) for row in core]==[('目标执行负载',3)]
        assert [(row['root_cause'],row['affected_frames']) for row in distribution]==[('目标执行负载',3)]


def test_unsupported_visible_head_is_not_reclassified_as_unresolved():
    frame=dict(frame_key='one',target=dict(analysis_results=[dict(root_cause='已显示的具体原因',
        root_cause_id='function_load',status='insufficient')],problem_causes=[]))
    core,_=aggregate([frame],{'one':dict(observation_id='one',count=1)},1,
        displayed_first=True,complete_counts=True)
    assert core[0]['root_cause']=='已显示的具体原因'


def test_missing_head_and_explicit_unresolved_share_one_filter_bucket():
    frames=[dict(frame_key='empty',target={}),dict(frame_key='named',target=dict(
        analysis_results=[dict(root_cause='原因待确认',root_cause_id='unknown')]))]
    findings={key:dict(observation_id=key,count=1) for key in ('empty','named')}
    core,_=aggregate(frames,findings,2,displayed_first=True,complete_counts=True)
    assert len(core)==1 and core[0]['affected_frames']==2


def test_sparse_running_moves_only_eligible_unresolved_counts_and_baseline():
    from copy import deepcopy
    from perfsage.vnext.problem_overview import with_baseline_counts
    unknown='未知CPU执行耗时(函数覆盖不足)'
    labels=['原因待确认','原因待确认','measure高负载','供给不足','CPU调度延迟','线程高负载','线程IO阻塞']
    frames=[dict(frame_key=str(i),target=dict(analysis_results=[dict(root_cause=label)]))
        for i,label in enumerate(labels)]
    findings={str(i):dict(observation_id=str(i),count=i+1,side='target') for i in range(len(frames))}
    before=deepcopy(frames)
    _,original=aggregate(frames,findings,28,displayed_first=True,complete_counts=True)
    frames[0]['target']['frame_local_observation']=dict(domain='frame_local_absolute',
        root_cause=unknown,root_cause_id='unknown_cpu_execution',impact_duration_ns=None,causal_claim=False)
    core,updated=aggregate(frames,findings,28,displayed_first=True,complete_counts=True)
    counts=lambda rows:{r['root_cause']:r['affected_frames'] for r in rows}
    expected=counts(original);expected['原因待确认']-=1;expected[unknown]=1
    assert counts(updated)==expected and sum(counts(updated).values())==28
    observation=next(r for r in core if r['root_cause']==unknown)
    assert observation['measured_impact_ms'] is None and observation['unknown_impact_frames']==1
    assert frames[1:]==before[1:]
    assert frames[0]['target']['analysis_results']==before[0]['target']['analysis_results']
    baseline=deepcopy(frames)
    baseline_findings={f['frame_key']:dict(observation_id=f['frame_key'],side='baseline',
        metric_kind='jank',count=i+1) for i,f in enumerate(baseline)}
    compared=with_baseline_counts(updated,baseline_findings,baseline)
    assert {r['root_cause']:r['baseline_count'] for r in compared}==expected
    compact=[_frame_summary(f) for f in frames]
    _,external=aggregate(compact,findings,28,displayed_first=True,complete_counts=True)
    assert counts(external)==expected


def test_sparse_running_observation_remains_batch_head_with_visible_difference():
    frame=dict(frame_key='one',baseline_match=dict(matched=True),conclusion_mode='difference',
        difference_results=[dict(root_cause='CPU调度延迟',root_cause_id='cpu_scheduling_delay')],
        target=dict(frame_local_observation=dict(domain='frame_local_absolute',
            root_cause='未知CPU执行耗时(函数覆盖不足)',root_cause_id='unknown_cpu_execution')))
    for row in (frame,_frame_summary(frame)):
        core,distribution=aggregate([row],{'one':dict(observation_id='one',count=1)},1,
            displayed_first=True,complete_counts=True)
        assert core[0]['root_cause']=='未知CPU执行耗时(函数覆盖不足)'
        assert distribution[0]['root_cause']=='未知CPU执行耗时(函数覆盖不足)'


def test_distribution_uses_each_sides_own_first_cause_even_when_difference_groups_merge():
    from perfsage.vnext.problem_overview import with_baseline_counts
    pages=[];findings={}
    for key,side,label,weight in [('a','target','负载',2),('b','target','调度',3),
            ('c','target',None,1),('d','baseline','调度',4),('e','baseline','阻塞',2)]:
        card=dict(frame_key=key,baseline_match=dict(matched=True),conclusion_mode='difference',
            difference_results=[dict(root_cause='双帧差异',rank=1)],
            target=dict(analysis_results=[dict(root_cause=label),dict(root_cause='第二条')] if label else []))
        if key=='c':
            card['difference_investigation']=dict(attribution=dict(primary=dict(label='差异待确认')))
        findings[key]=dict(observation_id=key,count=weight,side=side,metric_kind='jank',frame_card=card)
        if side=='target':pages.append(card)
    core,distribution=aggregate(pages+[pages[0]],findings,6,displayed_first=True,complete_counts=True)
    assert {r['root_cause']:r['affected_frames'] for r in core}=={'调度':3,'负载':2,'原因待确认':1}
    roots=with_baseline_counts(distribution,findings)
    assert [(r['root_cause'],r['affected_frames'],r['baseline_count'],r['total_frame_ratio']) for r in roots]==[
        ('调度',3,4,50.0),('负载',2,0,33.3),('原因待确认',1,0,16.7),('阻塞',0,2,0)]


def test_three_platform_ledger_heads_exclude_stale_titles_and_missing_differences():
    from perfsage.vnext.problem_overview import with_baseline_counts
    from perfsage.vnext.report_issue_projection import issues_from_core
    from perfsage.vnext.ledger_overview import project_heads

    for platform in ('android', 'guest', 'openharmony-ui', 'openharmony-rs'):
        def card(key, status, amount):
            ledger=dict(revision=4, duration_us=10000, totals_us=dict(supply=amount),
                        breakdown_us=dict(supply=dict(frequency_ramp=amount)))
            return dict(frame_key=key, baseline_match=dict(matched=status=='unavailable'),
                        target=dict(frame_attribution=ledger, frame_attribution_difference=dict(status=status),
                                    analysis_results=[dict(root_cause='旧标题')]))
        cards=[card('new','new_frame',9000),card('missing','unavailable',7000),card('base','none',3000)]
        project_heads(cards)
        summaries=[_frame_summary(c) for c in cards]
        by_id={c['frame_key']:dict(observation_id=c['frame_key'], metric_kind='jank', count=1,
               scope=dict(report_platform=platform),side='baseline' if c is summaries[-1] else 'target',
               frame_card=c) for c in summaries}
        core,dist=aggregate(summaries[:2],by_id,2,displayed_first=True,complete_counts=True,has_baseline=True)
        row,=with_baseline_counts(dist,by_id)
        assert row['affected_frames']==2 and row['baseline_count']==1
        assert '提频慢' in row['root_cause'] and '新增' not in row['root_cause']
        issue,=issues_from_core(core)
        assert issue['root_cause']==row['root_cause'] and issue['representative_frame_keys']==['missing','new']
        assert '新增' in summaries[0]['ledger_heads']['difference']['label']
        assert summaries[1]['ledger_heads']['difference'] is None
        assert core[0]['measured_impact_ms']==16 and '影响时长' in core[0]['summary']
        single,=aggregate(summaries[:2],by_id,2,displayed_first=True,complete_counts=True)[0]
        assert core==[single] and single['affected_frames']==2


def test_difference_threshold_uses_net_slowdown_or_target_duration():
    from perfsage.vnext.ledger_overview import project_heads
    for platform in ('android','guest','openharmony-ui','openharmony-rs'):
        cards=[]
        for net,amount in [(165878,8293),(165878,8294),(165878,16681),
                           (0,20654),(0,20655),(-2000,20654),(-2000,20655)]:
            ledger=dict(revision=5,duration_us=413081,totals_us=dict(supply=amount),
                        breakdown_us=dict(supply=dict(frequency_ramp=amount)))
            delta=dict(ledger,status='measured',duration_us=net,target_duration_us=413081,
                       baseline_duration_us=413081-net)
            cards.append(dict(baseline_match=dict(matched=True),target=dict(
                platform=platform,frame_attribution=ledger,frame_attribution_difference=delta)))
        project_heads(cards)
        rows=[card['ledger_heads']['difference'] for card in cards]
        assert [row and row['impact_us'] for row in rows]==[None,8294,16681,None,20655,None,20655]
        assert cards[2]['ledger_heads']['single_keys']==[]


def test_pending_is_a_fallback_per_panel_after_threshold_and_before_ranking():
    from perfsage.vnext.ledger_overview import project_heads
    costs=dict(revision=5,duration_us=10000,totals_us=dict(load=9500,supply=500),
               breakdown_us=dict(load=dict(main=9500),supply=dict(frequency_ramp=500)))
    cards=[dict(baseline_match=dict(matched=status=='measured'),target=dict(
        frame_attribution=costs,frame_attribution_difference=dict(costs,status=status,target_duration_us=10000)))
        for status in ('measured','new_frame')]
    delta=dict(costs,status='measured',duration_us=10001,target_duration_us=20001)
    cards.append(dict(baseline_match=dict(matched=True),target=dict(
        frame_attribution=costs,frame_attribution_difference=delta)))
    project_heads(cards)
    for card in cards:
        single=card['ledger_heads']['single']
        assert '提频慢' in single['label'] and single['impact_us']==500
    for card in cards[:2]:
        head=card['ledger_heads']['difference']
        assert '提频慢' in head['label'] and head['impact_us']==500
    assert cards[2]['ledger_heads']['difference']['label']=='高负载·耗时增加，原因待确认'


def test_wait_without_worker_detail_cannot_outrank_visible_regression():
    from perfsage.vnext.ledger_overview import project_heads
    from perfsage.report_html_projection import project_frame_fields
    costs=dict(revision=5,duration_us=10000,totals_us=dict(sleep=8000,supply=2000),
               breakdown_us=dict(sleep=dict(common_parent=8000),supply=dict(frequency_ramp=2000)))
    card=dict(frame_key='match',baseline_match=dict(matched=True),target=dict(
        frame_attribution=costs,frame_attribution_difference=dict(costs,status='measured')))
    project_heads([card])
    assert '提频慢' in card['ledger_heads']['difference']['label']
    assert 'ledger_heads' not in project_frame_fields(card)

    delta=card['target']['frame_attribution_difference']
    delta['wait_rows']=dict(sleep=[dict(part='blocker_load', role='main',thread_name='Worker',
                                        target_us=9000,baseline_us=1000,impact_us=8000)])
    detailed=dict(card)
    del detailed['ledger_heads']
    project_heads([detailed])
    head=detailed['ledger_heads']['difference']
    assert '负载增加' in head['label']
    assert '主线程被Worker阻塞' in head['label']
    assert '基线 1.000 ms → 目标 9.000 ms' in head['evidence']
