"""Overview membership follows the visible frame head, never evidence admission."""
from perfsage.vnext.problem_overview import aggregate
from perfsage.vnext.external_report import _frame_summary


def test_visible_difference_head_overrides_target_and_stale_summary():
    frame=dict(frame_key='one',baseline_match=dict(matched=True),conclusion_mode='difference',
        difference_results=[dict(root_cause='差异原因待确认',root_cause_id='unknown')],
        target=dict(analysis_results=[dict(root_cause='目标执行负载',root_cause_id='function_load')],
            displayed_primary_problem=dict(label='过期结论',key='old',impact_ns=None,
                spans=[],exact_attribution=False,mechanism='unknown',evidence='')))
    finding=dict(observation_id='one',count=3,scope={})
    for page in (frame,_frame_summary(frame)):
        core,distribution=aggregate([page],{'one':finding},3,displayed_first=True,complete_counts=True)
        assert [(row['root_cause'],row['affected_frames']) for row in core]==[('差异原因待确认',3)]
        assert distribution[0]['root_cause']=='差异原因待确认'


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


def test_sparse_running_observation_does_not_replace_visible_comparison_difference():
    frame=dict(frame_key='one',baseline_match=dict(matched=True),conclusion_mode='difference',
        difference_results=[dict(root_cause='CPU调度延迟',root_cause_id='cpu_scheduling_delay')],
        target=dict(frame_local_observation=dict(domain='frame_local_absolute',
            root_cause='未知CPU执行耗时(函数覆盖不足)',root_cause_id='unknown_cpu_execution')))
    for row in (frame,_frame_summary(frame)):
        _,distribution=aggregate([row],{'one':dict(observation_id='one',count=1)},1,
            displayed_first=True,complete_counts=True)
        assert distribution[0]['root_cause']=='CPU调度延迟'
