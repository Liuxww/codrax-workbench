import pytest

from perfsage.vnext import analysis_focus
from perfsage.vnext.operation_resources import DIMENSIONS, FOCUS_METRICS
from perfsage.vnext.resource_review import operation_review


def stage(index, delta, *, guest=False):
    coverage = dict(layer='host_or_guest_unresolved', main_thread_layer='guest') if guest else dict(layer='native')
    families = {}
    for key in DIMENSIONS:
        metric = FOCUS_METRICS[key][0]
        subject = 'main' if key == 'application_cpu' else '0'
        families[key] = dict(shared_metrics=[dict(metric=metric, object=subject, unit='ns',
                            target=2000000+delta, baseline=2000000, delta=delta)])
    return dict(coverage=dict(target=coverage, baseline=coverage), families=families,
                windows=dict(target=[0,5000000], baseline=[0,5000000]), execution_id='1', index=index)


@pytest.mark.parametrize('platform', ['aosp', 'harmony'])
def test_single_uses_observed_windows_not_unknown_zeros(platform):
    sample = dict(window=dict(id='w1'), source_id='s', execution='1', platform=platform, layer='native',
                  families=dict(application_cpu=dict(main_scheduler_coverage='incomplete',metrics=[
                     dict(object='main', metric='running_ns', unit='ns', value=6000000),
                     dict(object='main', metric='runnable_ns', unit='ns', value=0)])))
    review = operation_review([sample], single=True)
    assert review['status']=='partial' and '主线程调度覆盖不完整' in review['text']
    assert 'ms' not in review['text'] and '劣化' not in review['text']
    assert '6.000 ms' in ''.join(review['details']) and '0.000 ms' in ''.join(review['details'])
    assert 'memory' in review['missing'] and 'application_cpu' not in review['missing']
    assert all('baseline' not in m and m['window_id']=='w1' for m in review['examples'])
    sample['trace_integrity'] = dict(status='loss_observed')
    assert not operation_review([sample], single=True)['examples']


def test_guest_and_failed_query_cannot_inherit_other_layers():
    pair = stage(1, 10, guest=True)
    result = operation_review([pair], single=False)
    assert result['covered']=={'application_cpu':1} and '宿主资源未知' not in result['text']
    assert any('缺少宿主进程映射' in s for s in result['limits'])
    assert result['examples'][0]['layer']=='guest'
    pair['coverage']['target'] = dict(layer='host_or_guest_unresolved')
    assert operation_review([pair], single=False)['status']=='unavailable'
    assert operation_review([dict(reason='resource_query_failed')], single=True)['status']=='failed'


def test_resource_coverage_rechecked_after_retry_and_mixed_directions_retained():
    row=dict(app_name='app',test_scene_name='case',atom_scene_operation='scroll',
             operation_statistics=dict(comparison_coverage=dict(common_executions=1,comparable_frame_count_delta=0)),
             operation_evidence=dict(summary_html='可比统计',focus_coverage=dict(comparable_stages=1),
                  focus_measurements=[dict(metric=m,difference_ns=0) for m in ('running_ns','runnable_ns')]))
    key=analysis_focus.operation_id(row)
    receipt=dict(policy='version-goal/9',custom=False,goal='comparison',operation_limit=5,
                 selected=[key],platform='aosp',status='planned')
    assert 'system_resources' in analysis_focus.questions_for(receipt,key)[0]
    assert 'system_resources' not in analysis_focus.questions_for(dict(receipt,policy='version-goal/8'),key)[0]
    o=dict(operation_comparison=dict(rows=[row]),agent_version_summary=dict(status='succeeded',html='版本小结'))
    analysis_focus.publish(o,receipt,final=True)
    assert o['main_agent']['review']['open_goals']==[dict(operation_id=key,goal='system_resources')]
    review = operation_review([stage(1, 300000), stage(2, -400000), stage(3, 100000)], single=False)
    row['operation_evidence']['resource_review']=review
    analysis_focus.publish(o,receipt,final=True)
    assert o['main_agent']['completion']=='answered'
    assert '未见明显' in review['text'] and not review.get('highlight')
    assert '未见明显' in o['main_agent']['review']['resource_summary']
    assert o['agent_version_summary']['html'].count('未见明显')==1


def test_resource_headline_uses_largest_direct_wait_and_keeps_counterexample():
    stages=[stage(1,4000000),stage(2,15000000),stage(3,-1000000)]
    for s in stages:
        s['families']['application_cpu']['shared_metrics'][0]['metric']='runnable_ns'
    result=operation_review(stages,single=False)
    assert result['highlight']['stage_index']==2
    assert '等待 CPU' in result['text'] and '15 ms' in result['text']
    assert '缩短' in result['text'] and '覆盖' not in result['text']
    assert '内存' not in result['text'] and '内存' in ''.join(result['details'])
    assert '忙碌' not in result['text']


def test_busy_core_and_frequency_residence_do_not_establish_regression():
    pair=stage(1,10000000)
    pair['families']={k:v for k,v in pair['families'].items() if k in ('system_cpu','frequency_thermal')}
    result=operation_review([pair],single=False)
    assert not result.get('highlight') and '不足' in result['text']
    assert '正常' not in result['text']


def test_version_names_affected_operations_and_does_not_sum_waits():
    from perfsage.vnext.resource_review import version_review
    rows={}
    for name,delta in [('相册切换',15000000),('视频预览',15000000),('首页滑动',-1000000)]:
        pair=stage(1,delta)
        pair['families']['application_cpu']['shared_metrics'][0]['metric']='runnable_ns'
        rows[name]=dict(atom_scene_operation=name,operation_evidence=dict(resource_review=operation_review([pair],single=False)))
    checks=[dict(operation_id=k,goals={},gaps=[]) for k in rows]
    summary=version_review(checks,rows)
    assert '相册切换' in summary and '视频预览' in summary and '首页滑动' not in summary
    assert '15 ms' in summary and '30 ms' not in summary and '覆盖' not in summary
    assert '等待 CPU' in summary


def test_single_uses_existing_outlier_without_claiming_a_version_change():
    windows=[dict(execution=str(i),window=dict(id=str(i)),source_id=str(i),families=dict(
        application_cpu=dict(metrics=[dict(object='main',metric='runnable_ns',unit='ns',value=15000000 if i==5 else 1000000)])))
        for i in range(1,6)]
    lead=dict(execution='5',metric='runnable_ns',duration_ns=15000000,peers=4,peers_min_ns=1000000,peers_max_ns=1000000)
    result=operation_review(windows,single=True,leads=[lead])
    assert '执行 5' in result['text'] and '等待 CPU' in result['text']
    assert '基线' not in result['text'] and '劣化' not in result['text']
    assert result['highlight']['window_id']=='5'


def test_memory_reclaim_is_not_relabelled_as_a_main_thread_wait():
    pair=stage(1,5000000)
    pair['families']={'memory':pair['families']['memory']}
    pair['families']['memory']['shared_metrics'][0]['object']='mm_vmscan_direct_reclaim'
    result=operation_review([pair], single=False)
    assert '直接回收内存' in result['text'] and '是否阻塞' in result['text']
    assert '主线程等待' not in result['text']


def test_resources_are_not_inferred_from_one_side():
    pair=stage(1,0)
    for group in pair['families'].values():
        group.update(target=dict(metrics=group['shared_metrics']), shared_metrics=[])
    assert operation_review([pair], single=False)['status']=='unavailable'


def test_repeat_measurement_clears_query_failure_only_after_new_receipt(monkeypatch):
    from perfsage.vnext import operation_resources
    pair=stage(0,300000)
    execution=dict(execution_id='1',status='comparable',paired_sources=dict(target='target',baseline='baseline'),
                   stages=[dict(index=0,windows=pair['windows'])])
    row=dict(app_name='app',test_scene_name='case',atom_scene_operation='scroll',
             operation_evidence=dict(execution_flow=dict(executions=[execution])))
    questions=analysis_focus.questions_for(dict(policy='version-goal/9',custom=False,goal='comparison'),'op')
    calls=[]
    def collect(*args,**kwargs):
        calls.append(args[2]['stages'])
        if len(calls)==1:
            raise RuntimeError('resource query failed')
        return dict(stages=[pair])
    monkeypatch.setattr(operation_resources,'collect',collect)
    attempted=analysis_focus.measure(row,questions,object(),lambda:None)
    assert attempted['operation_evidence']['resource_review']['status']=='failed'
    result=analysis_focus.measure(attempted,questions,object(),lambda:None)['operation_evidence']
    assert result['resource_review']['status']=='answered' and 'focus_gap' not in result
    assert len(calls)==2 and calls[0]==calls[1]


def test_repeated_stage_reports_per_execution_range_and_preserves_counterexample():
    labels=[]
    pairs=[]
    for i,delta in enumerate([10000000,20000000]):
        pair=stage(0,delta,guest=True)
        pair['execution_id']=str(i)
        labels.append(dict(execution_id=str(i),index=0,start=dict(target=dict(kind='focus_gain')),
                           end=dict(target=dict(kind='focus_gain'))))
        pairs.append(pair)
    result=operation_review(pairs,single=False,stages=labels)
    assert '2 次执行' in result['text'] and '单次增加 10 ms 至 20 ms' in result['text']
    labels[0]['start']['target']['kind']='other'
    assert '单次增加' not in operation_review(pairs,single=False,stages=labels)['text']


@pytest.mark.parametrize('platform',['guest','aosp','harmony'])
def test_automatic_platform_summary_binds_only_current_report(tmp_path,monkeypatch,platform):
    from types import SimpleNamespace
    from perfsage.vnext import operation_agent_summary, summary_framewise
    config=dict(frame_platform='auto',summary_architecture=summary_framewise.ARCHITECTURE)
    context=SimpleNamespace(manifest=dict(config=config,sources=[]),report_platform=platform,run=tmp_path)
    monkeypatch.setenv('PERFSAGE_SUMMARY_FACT_REUSE','0')
    monkeypatch.setattr(operation_agent_summary,'_add_summaries',
                        lambda *a,source_inputs,**kw:source_inputs.configuration['frame_platform'])
    assert operation_agent_summary.add_summaries(context,dict(overview={}))==platform
    assert config['frame_platform']=='auto'
