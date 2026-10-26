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
    assert 'worker</td><td>4</td>' in html
    assert 'CPU争用线程 Running / worker' not in html
    assert '1/3 · 0/0' in html


def test_frequency_samples_with_known_units_are_converted_before_comparison():
    def row(identity,unit):
        return dict(source_id='trace',observation_id=identity,resource_measurements=dict(
            schema='native-resource-measurements/1',summary=dict(median_cpu_frequency=1000),
            units=dict(median_cpu_frequency=unit),coverage=dict(median_cpu_frequency=dict(complete=True))))
    html=_resource_tables([dict(target=row('t','kHz'),baselines=[row('b','MHz')])])
    assert '<td>0.001</td><td>1</td><td>-0.999</td><td>GHz</td>' in html
    assert '目标样本' not in html


def test_legacy_native_khz_and_frequency_limit_use_ghz():
    resource=dict(schema='native-resource-measurements/1',
        summary=dict(median_cpu_frequency=558000,median_cpu_max_limit=1720000),
        coverage={field:dict(complete=True) for field in ('median_cpu_frequency','median_cpu_max_limit')})
    row=dict(source_id='trace',observation_id='t',resource_measurements=resource)
    before=deepcopy(row)
    html=_resource_tables([dict(target=row,baselines=[])])
    assert '<td>0.558</td><td>未测量</td><td>不可比较</td><td>GHz</td>' in html
    assert '<td>1.72</td><td>未测量</td><td>不可比较</td><td>GHz</td>' in html
    assert row==before


def test_unrecognized_frequency_unit_remains_unknown():
    row=dict(source_id='trace',observation_id='t',resource_measurements=dict(
        schema='native-resource-measurements/1',summary=dict(median_cpu_frequency=558000),
        units=dict(median_cpu_frequency='unknown'),coverage=dict(median_cpu_frequency=dict(complete=True))))
    html=_resource_tables([dict(target=row,baselines=[])])
    assert '单位未知</td><td>未测量</td><td>不可比较</td><td>GHz</td>' in html
    assert '558000' not in html


def test_system_resources_limit_competing_threads_to_top_ten_in_existing_table():
    def row(side):
        values={'worker-%02d'%i:i*1000000 for i in range(13)}
        if side=='baseline':values={name:value/2 for name,value in values.items()}
        return dict(source_id=side,observation_id=side,resource_measurements=dict(
            schema='native-resource-measurements/1',summary=dict(competing_running_ns=values,io_duration_ns=3e6),
            coverage=dict(competing_running_ns=dict(complete=True),io_duration_ns=dict(complete=True))))
    samples=[dict(target=row('target'),baselines=[row('baseline')])]
    before=deepcopy(samples);html=_resource_tables(samples)
    assert html.count('<table ')==5 and html.count('<tr><td>worker-')==10
    assert html.index('worker-12')<html.index('worker-11')<html.index('worker-03')
    assert 'worker-02' not in html and 'worker-00' not in html
    assert 'worker-12</td><td>12</td><td>6</td><td>6</td>' in html
    assert 'IO等待</td><td>3</td><td>3</td><td>0</td>' in html
    assert samples==before


def test_runnable_same_cpu_occupants_are_separate_from_whole_frame_running():
    sample=dict(source_id='trace',observation_id='frame',resource_measurements=dict(
        schema='native-resource-measurements/1',summary=dict(
            competing_running_ns={'other CPU':99_000_000},
            runnable_same_cpu_running_ns={'worker (TID 20)':2_000_000}),
        coverage={field:dict(complete=True) for field in ('competing_running_ns','runnable_same_cpu_running_ns')}))
    html=_resource_tables([dict(target=sample,baselines=[])])
    assert '同期其他线程' in html and 'Runnable 期间同 CPU 占用' in html
    assert 'worker (TID 20)</td><td>2</td>' in html
    assert '不证明抢占责任' in html and '未达阈值' in html
    assert html.count('<table ')==6
    sample['resource_measurements']['coverage']['runnable_same_cpu_running_ns']=dict(complete=False,status='partial')
    html=_resource_tables([dict(target=sample,baselines=[])])
    assert 'worker (TID 20)</td><td>覆盖不完整</td>' in html
    assert 'worker (TID 20)</td><td>2</td>' not in html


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


def test_resource_categories_keep_tables_pagers_and_summaries_separate():
    import re
    def measured(side,scale):
        values=dict(median_cpu_frequency=1000000*scale,median_cpu_max_limit=1500000*scale,
            cpu_idle_ns=1000000*scale,interrupt_ns={'irq':2000000*scale},
            competing_running_ns={'worker':3000000*scale},binder_pair_count=4*scale,
            blocked_callers={'lock':5*scale},io_duration_ns=6000000*scale)
        return dict(source_id=side,observation_id=side,resource_measurements=dict(
            schema='native-resource-measurements/1',summary=values,
            coverage={field:dict(complete=True) for field in values}))
    samples=[dict(target=measured('target',2),baselines=[measured('baseline',1)])]
    before=deepcopy(samples);html=_resource_tables(samples)
    sections=dict(re.findall(r'data-resource-category="([^"]+)">(.*?)</section>',html))
    assert list(sections)==['cpu','contention','ipc','blocking','io']
    expected={'cpu':['帧内 CPU 频率','CPU空闲','中断占用'],
        'contention':['worker'],'ipc':['IPC调用次数'],
        'blocking':['阻塞调用 / lock'],'io':['IO等待']}
    for category,texts in expected.items():
        section=sections[category]
        assert section.count('<table ')==1 and section.count('data-resource-page-status')==1
        assert 'resource-difference-summary' in section
        assert all(text in section for text in texts)
        assert all(text not in sections[other] for text in texts for other in sections if other!=category)
    assert '<td>2</td><td>1</td><td>1</td><td>GHz</td>' in sections['cpu']
    assert 'Top 10' in sections['contention'] and 'Top 10' not in sections['io']
    assert samples==before
