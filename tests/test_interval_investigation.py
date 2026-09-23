from types import SimpleNamespace

from perfsage.analysis_state import AnalysisState
from perfsage.interval_investigation import investigate_intervals
from perfsage.problem_impact import estimate_impact, restrict_to_target_janks


def data(jank=True, count=1, delta=112):
    result={}
    for side in ('target','baseline'):
        rows=[dict(app_name='app', test_scene_name='case', test_scene_trial_id=str(trial),
            operation_ordinal=1, atom_scene_operation='browse', thread_id=42,
            trace_path_id=side+str(trial), function_name=str(i),
            kernel_time=1000000+i*1000, function_cost=8+(delta if side=='target' else 0))
            for trial in range(count) for i in range(4)]
        result[side+'_frames']=rows
        result[side+'_jank_keys']={r['trace_path_id']+'::'+r['function_name'] for r in rows[:1]} if jank and side=='target' else set()
        result[side+'_jank']=[r for r in rows if r['trace_path_id']+'::'+r['function_name'] in result[side+'_jank_keys']]
        result[side+'_events']=[]
        result[side+'_operations']=[]
    return result


class Provider:
    def __init__(self, fail=False): self.requests=[]; self.fail=fail
    def extract_threads(self, requests):
        self.requests.extend(requests)
        return [dict(error=ValueError('retry') if self.fail else None,
            payload=dict(function_trees=[dict(function_name='decode',start_time_us=r['start_time_us'],
                duration_us=60000 if r['side']=='target' else 4000,children=[])])) for r in requests]


def test_bounded_extract_cache_and_only_jank_impact(tmp_path):
    provider=Provider()
    reader=SimpleNamespace(trace_provider=provider,state=AnalysisState(tmp_path/'s.db','x'),fact_version='v1')
    findings,audit=investigate_intervals([],reader,data(count=10))
    assert audit['selected_windows']<=3 and audit['request_count']<=12
    assert findings and findings[0]['impact']['affected_frames']==1
    assert findings[0]['impact']['expected_benefit_frames'] is None
    assert not findings[0]['interval_trace_evidence']['causal_claim']
    calls=len(provider.requests)
    again,audit=investigate_intervals([],reader,data(count=10))
    assert again==findings and len(provider.requests)==calls and audit['extracted_requests']==0
    assert {r['side'] for r in provider.requests}=={'target','baseline'}


def test_failures_are_retryable_not_zero(tmp_path):
    provider=Provider(fail=True)
    reader=SimpleNamespace(trace_provider=provider,state=AnalysisState(tmp_path/'s.db','x'))
    findings,audit=investigate_intervals([],reader,data())
    assert not findings and audit['failed_requests']==2
    provider.fail=False
    findings,audit=investigate_intervals([],reader,data())
    assert findings and audit['extracted_requests']==2


def test_normal_small_difference_no_queries_and_large_difference_explicit_risk():
    provider=Provider(); reader=SimpleNamespace(trace_provider=provider)
    assert investigate_intervals([],reader,data(jank=False,delta=2))[1]['request_count']==0
    findings,audit=investigate_intervals([],reader,data(jank=False,delta=30))
    assert findings and findings[0]['impact']['affected_frames']==0
    assert findings[0]['non_jank_effect']['frame_count']==4
    assert findings[0]['non_jank_effect']['mean_duration_ms']==38


def test_explained_janks_do_not_extract_again_and_request_budget_is_hard():
    provider=Provider(); reader=SimpleNamespace(trace_provider=provider)
    original=dict(result_type='root_cause',impact=estimate_impact(['target0::0'],[]))
    assert investigate_intervals([original],reader,data())[1]['request_count']==0
    assert investigate_intervals([],reader,data(),max_requests=1)[1]['request_count']==0


def test_normal_members_have_explicit_mean_not_jank_count():
    from perfsage.scoped_preview import impact_label,issues
    p=dict(problem_id='x',title='decode',impact=estimate_impact(['a','b'],[]),action='generic advice')
    p=restrict_to_target_janks([p],set(),{'a':20,'b':30})[0]
    assert p['impact']['affected_frames']==0
    assert '25' in impact_label(p) and '不影响丢帧' in impact_label(p)
    html=issues([p],'difference')
    assert 'generic advice' not in html and '处理方向' not in html
    unknown=restrict_to_target_janks([dict(impact={'affected_frames':1000})],{'jank'})[0]
    assert unknown['impact']['affected_frames'] is None


def test_distribution_hides_normal_only_operations():
    from perfsage.scoped_preview import scope_filters
    quiet=('app','case','normal','quiet-operation')
    jank=('app','case','jank','jank-operation')
    groups={quiet:{'target':[dict(trace_id='t',frame_id='1',_jank=False)],'baseline':[]},
            jank:{'target':[dict(trace_id='t',frame_id='2',_jank=True)],'baseline':[]}}
    html=scope_filters([quiet,jank],groups,'difference','操作分析')
    assert 'quiet-operation' not in html and 'jank-operation' in html


def test_many_jank_windows_never_exceed_three_or_twelve_requests():
    source=data(count=10)
    source['target_jank_keys']={r['trace_path_id']+'::'+r['function_name'] for r in source['target_frames']}
    provider=Provider()
    findings,audit=investigate_intervals([],SimpleNamespace(trace_provider=provider),source)
    assert audit['selected_windows']==3 and audit['request_count']==6
    assert len(provider.requests)==6
    from perfsage.scoped_preview import evidence_tables,impact_label
    assert '操作开始后' in evidence_tables(findings[0],'difference')
    assert '区间内丢帧' in impact_label(findings[0])


def test_no_local_counterpart_does_not_extract_whole_operation_as_local():
    source=data()
    for side,stamp in [('target',1000000),('baseline',3000000)]:
        for row in source[side+'_frames']:
            row['kernel_time'] += stamp
        # Force unmatched event sequence and a baseline with no local-time frames.
        first=source[side+'_frames'][0]
        source[side+'_operations']=[dict(first,atom_scene_operate_begin_time=0)]
        source[side+'_events']=[dict(first,timestamp=stamp,type='resume' if side=='target' else 'pause')]
    provider=Provider()
    _,audit=investigate_intervals([],SimpleNamespace(trace_provider=provider),source)
    assert audit['request_count']==0


class StateProvider(Provider):
    def __init__(self, mode='sleep'):
        super().__init__()
        self.mode=mode

    def extract_threads(self, requests):
        results=super().extract_threads(requests)
        for request,result in zip(requests,results):
            node=result['payload']['function_trees'][0]
            target=request['side']=='target'
            states=dict(running_time_ms=1,runnable_time_ms=0,sleep_time_ms=59 if target else 3,
                        uninterruptible_sleep_time_ms=0,io_wait_time_ms=0)
            if self.mode=='running':
                states.update(running_time_ms=57 if target else 1,sleep_time_ms=3)
            if self.mode=='partial':
                states=dict(running_time_ms=1)
            if self.mode=='missing_baseline' and not target:
                states={}
            node.update(states)
        return results


def test_interval_uses_tree_sleep_states_and_cached_results(tmp_path):
    provider=StateProvider()
    reader=SimpleNamespace(trace_provider=provider,state=AnalysisState(tmp_path/'s.db','x'))
    findings,audit=investigate_intervals([],reader,data())
    first=findings[0]
    assert 'Sleep等待增加 14.00 ms' in first['title']
    assert '未区分' not in first['title'] and 'Running执行增加' not in first['title']
    assert '上游线程' in first['action']
    assert first['operation_comparison']['metrics'][0]['state']=='sleep'
    again,audit=investigate_intervals([],reader,data())
    assert again==findings and audit['extracted_requests']==0


def test_interval_running_increase_is_distinct_from_waiting():
    findings,_=investigate_intervals([],SimpleNamespace(trace_provider=StateProvider('running')),data())
    assert 'Running执行增加 14.00 ms' in findings[0]['title']
    assert 'Sleep等待增加' not in findings[0]['title']
    assert '自身独占CPU时间' in findings[0]['action']


def test_partial_or_missing_baseline_states_are_not_filled_with_zero():
    for mode in ('partial','missing_baseline'):
        findings,_=investigate_intervals([],SimpleNamespace(trace_provider=StateProvider(mode)),data())
        p=findings[0]
        assert 'Sleep等待增加' not in p['title'] and 'Running执行增加' not in p['title']
        metric=p['operation_comparison']['metrics'][0]
        assert metric['state_unavailable_reason']=='missing_function_state_fields'
        if mode=='partial':
            assert '其余状态未完整提供' in p['title']
        else:
            assert metric['state_coverage']['baseline']==[]


def test_interval_sleep_retains_real_function_instances_for_later_blocker_link():
    provider=StateProvider()
    findings,_=investigate_intervals([],SimpleNamespace(trace_provider=provider),data())
    intervals=findings[0]['function_wait_intervals']
    assert {r['side'] for r in intervals}=={'target','baseline'}
    target=next(r for r in intervals if r['side']=='target')
    assert target['end_time_us']-target['start_time_us']==60000
    assert target['sleep_time_ms']==59 and target['function_name']=='decode'
    assert set(target['frame_keys'])=={'target0::'+str(i) for i in range(4)}
