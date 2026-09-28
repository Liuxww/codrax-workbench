from perfsage.vnext.cross_frame_anomaly import discover,_association_p_value


def test_sparse_association_uses_exact_one_sided_fisher_probability():
    assert abs(_association_p_value(3,3,0,8)-1/165)<1e-10
    assert abs(_association_p_value(2,8,0,8)-.23333333333333334)<1e-10


def test_normal_frames_from_same_traces_are_paired_not_independent_replicates():
    rows=[observation(identity,3,6_000_000) for identity in ('a','b','c')]
    controls=with_normal_controls(rows,count=8)[3:]
    for index in range(3):controls[index]['source_id']=rows[index]['source_id']
    patterns=discover(rows+controls,has_baseline=True)
    assert patterns
    assert all(row['reportable'] is False for row in patterns)
    assert all(row['counterexample_validation']['significance_test']=='one_sided_mcnemar_exact'
               for row in patterns)
    assert all(row['counterexample_validation']['paired_sources']==3 for row in patterns)
    assert all(row['counterexample_validation']['p_value']==.125 for row in patterns)


def observation(identity,call_delta,running_delta_ns,phase=.25):
    start=100_000_000;duration=100_000_000
    function_start=start+int(duration*phase)
    return {'observation_id':identity,'source_id':'trace-'+identity,'side':'target','metric_kind':'jank',
        'selection':{'selected':True},'scope':{'application':'reader','operation':'scroll'},
        'start_ns':start,'end_ns':start+duration,'result':{'functions':[{
            'id':1,'parent_id':None,'name':'inflateRow','start_ns':function_start,
            'end_ns':function_start+10_000_000,'states_ns':{'running':8_000_000}}]},
        'comparison':{'status':'paired','function_deltas':[{
            'function':'inflateRow','call_delta':call_delta,
            'target_calls':10+call_delta,'baseline_calls':10,
            'exclusive_running_delta_ns':running_delta_ns,
            'target_exclusive_running_ns':20_000_000+running_delta_ns,
            'baseline_exclusive_running_ns':20_000_000}],
            'resource_delta':{}}}


def normal_observation(identity,call_delta=0,running_delta_ns=0,phase=.25):
    row=observation(identity,call_delta,running_delta_ns,phase)
    row['selection']={'selected':False}
    return row


def with_normal_controls(rows,count=8,hit_count=0):
    controls=[]
    for index in range(count):
        hit=index<hit_count
        controls.append(normal_observation('normal-%d' % index,3 if hit else 0,
                                           4_000_000 if hit else 0))
    return rows+controls


def test_discovers_repeated_function_call_and_running_changes_in_characteristic_range():
    rows=[observation('a',3,6_000_000),observation('b',5,4_000_000),observation('c',2,5_000_000)]
    patterns=discover(with_normal_controls(rows),has_baseline=True)
    assert [row['title'] for row in patterns]==['inflateRowRunning增加','inflateRow调用次数增加']
    calls=next(row for row in patterns if row['delta']['metric']=='function_call_count')
    assert calls['affected_frames']==3 and calls['population_frames']==3
    assert calls['delta']['median_value']==3
    assert calls['evidence']['characteristic_range']=='帧内20%～40%'
    assert calls['analysis_purpose']=='cross_frame_anomaly_discovery'
    assert calls['reportable'] is True
    assert calls['counterexample_validation']['normal_hits']==0
    assert calls['counterexample_validation']['relative_risk']>2
    assert calls['counterexample_validation']['q_value']<=.05


def test_does_not_publish_one_off_or_inconsistent_function_change():
    rows=[observation('a',4,5_000_000),observation('b',0,0),observation('c',0,0)]
    assert discover(rows,has_baseline=True)==[]


def test_single_dataset_uses_robust_cohort_wording_instead_of_claiming_version_increase():
    rows=[]
    for index in range(8):
        row=observation(str(index),0,0)
        calls=4 if index in (6,7) else 1
        row['result']['functions']=[dict(row['result']['functions'][0],id=position+1,
            start_ns=row['start_ns']+25_000_000+position*1000,
            end_ns=row['start_ns']+30_000_000+position*1000,
            states_ns={'running':2_000_000 if index in (6,7) else 100_000})
            for position in range(calls)]
        rows.append(row)
    patterns=discover(rows,has_baseline=False)
    assert {row['kind'] for row in patterns}=={'function_concentration_pattern'}
    assert all('增加' not in row['title'] for row in patterns)
    assert all(row['affected_frames']==2 for row in patterns)


def test_discovers_repeated_resource_change_without_calling_it_a_root_cause():
    rows=[observation('a',0,0),observation('b',0,0),observation('c',0,0)]
    for row in rows:
        row['comparison']['resource_delta']={
            'competing_running_delta_ns':{'RenderWorker-1':4_000_000},
            'io_duration_delta_ns':3_000_000}
    patterns=discover(with_normal_controls(rows),has_baseline=True)
    resource=[row for row in patterns if row['kind']=='resource_change_pattern']
    assert {row['title'] for row in resource}=={'RenderWorker-1线程CPU占用增加','IO等待时长增加'}
    assert all(row['explanation']['root_cause_required'] is False for row in resource)


def test_rejects_pattern_that_is_equally_common_in_normal_frames():
    rows=[observation('a',3,6_000_000),observation('b',4,5_000_000),observation('c',2,4_000_000)]
    patterns=discover(with_normal_controls(rows,count=8,hit_count=8),has_baseline=True)
    assert patterns
    assert all(row['reportable'] is False for row in patterns)
    assert all(row['status']=='rejected_normal_feature' for row in patterns)


def test_marks_missing_normal_population_as_insufficient_instead_of_confirming():
    rows=[observation('a',3,6_000_000),observation('b',4,5_000_000),observation('c',2,4_000_000)]
    patterns=discover(rows,has_baseline=True)
    assert patterns
    assert all(row['reportable'] is False for row in patterns)
    assert all(row['status']=='insufficient_control' for row in patterns)


def test_single_dataset_discovers_specific_competing_thread_and_validates_normal_frames():
    rows=[]
    for index in range(8):
        row=observation('jank-%d' % index,0,0)
        row['comparison']={}
        row['result']['resource_context']={'runnable_running_threads':(
            [{'thread_name':'RenderWorker-9','thread_id':99,'running_ns':8_000_000}]
            if index in (6,7) else [])}
        row['result']['kernel_wait_context']={}
        rows.append(row)
    controls=[]
    for index in range(8):
        row=normal_observation('normal-resource-%d' % index)
        row['comparison']={};row['result']['resource_context']={'runnable_running_threads':[]}
        row['result']['kernel_wait_context']={};controls.append(row)
    patterns=discover(rows+controls,has_baseline=False)
    resource=[row for row in patterns if row['kind']=='resource_concentration_pattern']
    assert len(resource)==1
    assert resource[0]['title']=='RenderWorker-9线程CPU竞争时长分布'
    assert resource[0]['affected_frames']==2
    assert resource[0]['reportable'] is False
    assert resource[0]['status']=='not_significant'
    assert resource[0]['counterexample_validation']['normal_hits']==0
    assert resource[0]['counterexample_validation']['q_value']>.05


def test_resource_feature_common_in_normal_frames_is_rejected():
    rows=[]
    for index in range(8):
        row=observation('jank-common-%d' % index,0,0);row['comparison']={}
        row['result']['resource_context']={'runnable_running_threads':(
            [{'thread_name':'Worker-1','thread_id':88,'running_ns':8_000_000}] if index in (6,7) else [])}
        row['result']['kernel_wait_context']={};rows.append(row)
    controls=[]
    for index in range(8):
        row=normal_observation('normal-common-%d' % index);row['comparison']={}
        row['result']['resource_context']={'runnable_running_threads':[
            {'thread_name':'Worker-2','thread_id':89,'running_ns':8_000_000}]}
        row['result']['kernel_wait_context']={};controls.append(row)
    patterns=discover(rows+controls,has_baseline=False)
    resource=[row for row in patterns if row['kind']=='resource_concentration_pattern']
    assert resource and all(row['reportable'] is False for row in resource)


def test_cross_frame_function_pattern_prefers_semantic_stage_over_percentage_bucket():
    rows=[]
    for identity in ('a','b','c'):
        row=observation(identity,3,5_000_000)
        child=dict(row['result']['functions'][0],id=2,parent_id=1,name='inflateRow')
        parent=dict(id=1,parent_id=None,name='performMeasure',start_ns=row['start_ns']+10_000_000,
                    end_ns=row['start_ns']+70_000_000,states_ns={'running':1_000_000})
        row['result']['functions']=[parent,child];rows.append(row)
    patterns=discover(with_normal_controls(rows),has_baseline=True)
    calls=next(row for row in patterns if row.get('kind')=='function_change_pattern' and
               row['delta']['metric']=='function_call_count')
    assert calls['evidence']['phase_bucket_range']=='帧内20%～40%'
    assert calls['evidence']['characteristic_range']=='Measure阶段'
    assert calls['evidence']['stage']['kind']=='semantic'


def test_cross_frame_resource_pattern_uses_function_context_and_keeps_frame_page_independent():
    rows=[]
    for index in range(8):
        row=observation('io-stage-%d' % index,0,0);row['comparison']={}
        row['result']['functions']=[{'id':1,'parent_id':None,'name':'performDraw',
            'start_ns':row['start_ns']+20_000_000,'end_ns':row['start_ns']+80_000_000,
            'states_ns':{'running':1_000_000}}]
        row['result']['resource_context']={}
        row['result']['kernel_wait_context']={'io_intervals':(
            [{'start_ns':row['start_ns']+30_000_000,'end_ns':row['start_ns']+40_000_000}]
            if index in (6,7) else []),'blocked_reasons':[]}
        rows.append(row)
    controls=[]
    for index in range(8):
        row=normal_observation('io-normal-%d' % index);row['comparison']={}
        row['result']['resource_context']={};row['result']['kernel_wait_context']={'io_intervals':[]}
        controls.append(row)
    pattern=next(row for row in discover(rows+controls,has_baseline=False)
                 if row.get('kind')=='resource_concentration_pattern')
    assert pattern['evidence']['characteristic_range']=='Draw阶段'
    assert pattern['evidence']['stage']['source_function']=='performDraw'
