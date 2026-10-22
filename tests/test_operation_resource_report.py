from copy import deepcopy
from perfsage.vnext.operation_report import _resource_groups, _resource_tables


def test_operation_resources_use_native_medians_and_unique_baseline_samples():
    def measured(side,identity,value):
        return dict(side=side,source_id=side,observation_id=identity,
                    resource_measurements=dict(schema='native-resource-measurements/1',
                      summary=dict(io_duration_ns=value,binder_pair_count=0),
                      coverage={field:dict(complete=True) for field in ('io_duration_ns','binder_pair_count')}))
    baseline=measured('baseline','b',2000000)
    samples=[dict(target=measured('target','t'+str(i),v),baselines=[baseline]) for i,v in enumerate((0,4000000,100000000))]
    before=deepcopy(samples)
    html=_resource_tables(samples)
    assert '<td>4</td><td>2</td><td>2</td><td>ms</td><td>3/3 · 1/1</td>' in html
    assert '<td>0</td><td>0</td><td>0</td>' in html
    assert '未测量</td><td>未测量</td><td>不可比较' in html
    assert 'operation-resource-sample' not in html
    assert samples==before


def test_resources_cannot_bind_baseline_from_another_operation():
    scope=dict(application_name='app',test_case_name='case',operation_index='1',operation_name='scroll')
    findings={'t':dict(side='target',source_id='ts',scope=scope),'b':dict(side='baseline',source_id='bs',scope=dict(scope,operation_index=2))}
    result=dict(native_scope_measurements=[dict(side=side,source_id=sid,observation_id=obs) for side,sid,obs in [('target','ts','t'),('baseline','bs','b')]],operation_comparisons=[dict(target_observation_id='t',comparison=dict(baseline_observation_ids=['b'],resource_delta={'binder_pair_count_delta':10}))])
    rows=_resource_groups(result,findings)[('app','case',1,'scroll')]
    assert rows[0]['baselines']==[]
    assert rows[0]['comparison']=={}
    findings['b']['scope']=scope
    assert len(_resource_groups(result,findings)[('app','case',1,'scroll')][0]['baselines'])==1


def test_no_resource_samples_stays_unknown():
    assert '暂无资源样本' in _resource_tables([])


def test_null_resource_measurement_stays_unknown_without_hiding_measured_side():
    target=dict(source_id='target',observation_id='t',resource_measurements=None)
    baseline=dict(source_id='baseline',observation_id='b',resource_measurements=dict(
        schema='native-resource-measurements/1',summary=dict(io_duration_ns=2000000),
        coverage=dict(io_duration_ns=dict(complete=True))))
    html=_resource_tables([dict(target=target,baselines=[baseline])])
    assert 'IO等待</td><td>未测量</td><td>2</td><td>不可比较' in html
    assert '0/1 · 1/1' in html


def test_partial_and_absent_object_samples_are_not_zero_filled():
    def row(identity,value,complete):
        return dict(source_id='trace',observation_id=identity,resource_measurements=dict(
            schema='native-resource-measurements/1',summary=dict(competing_running_ns=value),
            coverage=dict(competing_running_ns=dict(complete=complete))))
    samples=[dict(target=row('t1',{'worker':4000000},True),baselines=[]),
             dict(target=row('t2',{},True),baselines=[]),
             dict(target=row('t3',{'worker':100000000},False),baselines=[])]
    html=_resource_tables(samples)
    assert 'CPU争用线程 Running / worker</td><td>4</td>' in html
    assert '1/3 · 0/0' in html


def test_frequency_samples_with_different_units_are_not_combined():
    def row(identity,unit):
        return dict(source_id='trace',observation_id=identity,resource_measurements=dict(
            schema='native-resource-measurements/1',summary=dict(median_cpu_frequency=1000),
            units=dict(median_cpu_frequency=unit),coverage=dict(median_cpu_frequency=dict(complete=True))))
    html=_resource_tables([dict(target=row('t','kHz'),baselines=[row('b','MHz')])])
    assert '单位不一致，未汇总' in html
    assert '目标样本' not in html


def test_system_resources_limit_competing_threads_to_top_ten_in_existing_table():
    def row(side):
        values={'worker-%02d'%i:i*1000000 for i in range(13)}
        if side=='baseline':values={name:value/2 for name,value in values.items()}
        return dict(source_id=side,observation_id=side,resource_measurements=dict(
            schema='native-resource-measurements/1',summary=dict(competing_running_ns=values,io_duration_ns=3e6),
            coverage=dict(competing_running_ns=dict(complete=True),io_duration_ns=dict(complete=True))))
    samples=[dict(target=row('target'),baselines=[row('baseline')])]
    before=deepcopy(samples);html=_resource_tables(samples)
    assert html.count('<table ')==1 and html.count('<tr><td>CPU争用线程 Running / worker-')==10
    assert html.index('worker-12')<html.index('worker-11')<html.index('worker-03')
    assert 'worker-02' not in html and 'worker-00' not in html
    assert 'worker-12</td><td>12</td><td>6</td><td>6</td>' in html
    assert 'IO等待</td><td>3</td><td>3</td><td>0</td>' in html
    assert samples==before


def test_partial_coverage_is_distinguished_from_missing_measurements():
    sample=dict(source_id='trace',observation_id='frame',resource_measurements=dict(
        schema='native-resource-measurements/1',summary=dict(io_duration_ns=9000000),
        coverage=dict(io_duration_ns=dict(complete=False,status='partial'))))
    before=deepcopy(sample)
    html=_resource_tables([dict(target=sample,baselines=[])])
    assert 'IO等待</td><td>覆盖不完整</td><td>未测量</td><td>不可比较' in html
    assert '0/1 · 0/0' in html and sample==before


def test_resource_wiring_uses_same_application_binding_as_operation_timeline():
    from test_operation_target_jank_filter import saved_result,append_execution
    from perfsage.vnext.operation_report import previews
    result=saved_result();append_execution(result,target=True,baseline=False)
    result['native_scope_measurements']=[]
    for side,value in (('target',4000000),('baseline',2000000)):
        scope=deepcopy(result['operation_frame_observations']['rows'][0]['scope'])
        # Application is stored separately from the operation scope, as in
        # native saved findings. The timeline already resolves it by source/tid.
        finding=dict(side=side,source_id=side,observation_id=side,thread_id=10,
                     scope=dict(scope))
        result['findings'].append(finding)
        result['native_scope_measurements'].append(dict(side=side,source_id=side,
            observation_id=side,resource_measurements=dict(schema='native-resource-measurements/1',
                summary=dict(io_duration_ns=value),coverage=dict(io_duration_ns=dict(complete=True)))))
        result['findings'].append(dict(side=side,source_id=side,thread_id=10,
                                      scope=dict(application='app-A')))
        del finding['scope']['application']
    result['operation_comparisons']=[dict(target_observation_id='target',
        comparison=dict(baseline_observation_ids=['baseline']))]
    before=deepcopy(result)
    page=previews(result)['pages']['operation']
    assert 'IO等待</td><td>4</td><td>2</td><td>2</td><td>ms</td>' in page
    assert result==before


def test_resource_summary_uses_the_same_native_medians_and_keeps_missing_unknown():
    from perfsage.vnext.operation_resource_summary import summary_table
    def row(side,value):
        return dict(source_id=side,observation_id=side,resource_measurements=dict(
            schema='native-resource-measurements/1',summary=dict(io_duration_ns=value),
            coverage=dict(io_duration_ns=dict(complete=True))))
    summaries=[]
    html=summary_table([dict(target=row('target',4e6),baselines=[row('baseline',2e6)])],summary_out=summaries)
    assert summaries==['IO等待中位数由2变为4 ms（增加2 ms）']
    assert 'IO等待</td><td>4</td><td>2</td><td>2</td>' in html
    summaries=[]
    summary_table([dict(target=row('target',4e6),baselines=[])],summary_out=summaries)
    assert summaries==[]
