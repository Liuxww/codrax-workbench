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
    assert '未保存可明确归属' in _resource_tables([])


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
