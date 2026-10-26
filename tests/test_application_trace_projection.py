from copy import deepcopy
from perfsage.vnext.application_trace_projection import special_jank


def test_application_resources_do_not_require_operation_metadata():
    from perfsage.vnext.application_trace_projection import attach
    finding=dict(side='target',source_id='s',observation_id='frame',scope=dict(application='app'))
    measurement=dict(finding,resource_measurements=dict(schema='native-resource-measurements/1',
        summary=dict(median_cpu_frequency=1880000,binder_pair_count=25),
        coverage={field:dict(complete=False,status='partial')
                  for field in ('median_cpu_frequency','binder_pair_count')}))
    result=dict(findings=[finding],native_scope_measurements=[measurement])
    before=deepcopy(result);report={}
    attach(report,result)
    html=report['application_resource_previews']['app']
    assert '目标已记录值中位数（覆盖不完整）' in html
    assert '<td>1.88（1 帧）</td>' in html
    assert '<td>25（1 帧）</td>' in html
    assert '覆盖不完整</td><td>未测量</td><td>不可比较' in html
    assert result==before


def test_application_resource_baselines_require_unique_source_and_same_application():
    from perfsage.vnext.application_trace_projection import attach
    resource=dict(schema='native-resource-measurements/1',summary=dict(binder_pair_count=7),
                  coverage=dict(binder_pair_count=dict(complete=True)))
    def row(side,source,identity,app):
        return dict(side=side,source_id=source,observation_id=identity,scope=dict(application=app),
                    resource_measurements=resource)
    target=row('target','s','t','app');baseline=row('baseline','b','b','other')
    result=dict(findings=[target,baseline],native_scope_measurements=[target,baseline],
                operation_comparisons=[dict(target_observation_id='t',comparison=dict(baseline_observation_ids=['b']))])
    report={};attach(report,result)
    assert '7</td><td>未测量</td><td>不可比较' in report['application_resource_previews']['app']
    baseline['scope']['application']='app'
    attach(report,result)
    assert '7</td><td>7</td><td>0' in report['application_resource_previews']['app']
    result['findings'].append(row('baseline','different-source','b','app'))
    attach(report,result)
    assert '7</td><td>未测量</td><td>不可比较' in report['application_resource_previews']['app']


def test_partial_resource_values_never_enter_complete_sample_difference():
    from perfsage.vnext.application_trace_projection import resource_previews
    def row(identity,value,complete):
        return dict(source_id='s',observation_id=identity,resource_measurements=dict(
            schema='native-resource-measurements/1',summary=dict(binder_pair_count=value),
            coverage=dict(binder_pair_count=dict(complete=complete,status='complete' if complete else 'partial'))))
    samples=[dict(target=row('t',4,True),baselines=[row('b',2,True)]),
             dict(target=row('partial',100,False),baselines=[])]
    html=resource_previews({'app':samples},show_partial=True)['app']
    assert '<td>4</td><td>2</td><td>2</td><td>次</td><td>1/2 · 1/1</td>' in html
    assert '<td>100（1 帧）</td><td>未记录</td>' in html


def test_explicit_startup_frame_counts_keep_sources_and_deduplicate():
    def frame(source,side,stamp,fault,kind='cold',app='app'):
        return dict(source_id=source,side=side,thread_id=1,start_ns=stamp,end_ns=stamp+1,
                    is_jank=fault,scope=dict(application_name=app,startup_type=kind))
    target=frame('t','target',1,True)
    rows=[target,target,frame('t','target',2,True),frame('b','baseline',1,False),
          frame('other','target',1,True,app='other')]
    original=deepcopy(rows)
    result=special_jank(dict(operation_frame_observations=dict(rows=rows)))
    assert result['app']==[dict(startup_type='cold',target_count=2,baseline_count=0,delta=2)]
    assert result['other'][0]['baseline_count'] is None
    assert result['other'][0]['delta'] is None
    assert rows==original


def test_case_name_does_not_infer_cold_start_and_unknown_frame_is_not_normal():
    row=dict(source_id='s',side='target',thread_id=1,start_ns=1,end_ns=2,is_jank=None,
             scope=dict(application='app',test_case_name='cold startup',startup_type='cold'))
    assert special_jank(dict(operation_frame_observations=dict(rows=[row])))=={}

    row['is_jank']=True;row['scope'].pop('startup_type')
    assert special_jank(dict(operation_frame_observations=dict(rows=[row])))=={}


def test_special_frame_types_overlap_but_remain_within_operation():
    row=dict(source_id='s',side='target',thread_id=1,start_ns=1,end_ns=2,is_jank=True,
             scope=dict(application='app',test_case_name='case',operation_index='1',operation_name='tap',
                        startup_type='cold',frame_types=['first_frame','click_frame']))
    second=deepcopy(row);second['start_ns']=3;second['end_ns']=4;second['scope']['operation_index']=2
    result=special_jank(dict(operation_frame_observations=dict(rows=[row,row,second])),by_operation=True)
    assert len(result)==2
    first=result[('app','case',1,'tap')]
    assert len(first)==3 and all(item['target_count']==1 for item in first)
