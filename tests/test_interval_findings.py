from perfsage.interval_findings import interval_findings


def data():
    result={}
    for side in ('target','baseline'):
        result[side+'_events']=[dict(timestamp=t,status='input',type='click',thread_name='app') for t in (0,100)]
        result[side+'_frames']=[dict(trace_path_id=side,function_name=str(t),kernel_time=t,process_name='app') for t in (10,20,110,120)]
    result['target_jank_keys']={'target::10','target::20'}
    result['baseline_jank_keys']={'baseline::110','baseline::120'}
    return result


def test_local_increase_detected_even_when_operation_janks_equal():
    output=interval_findings(data(),{'test_scene_trial_id':'a'},'difference')
    assert len(output)==1
    assert output[0]['interval_evidence']['event_ordinal']==1
    assert output[0]['impact']['affected_frames']==2
    assert output[0]['impact']['expected_benefit_frames'] is None
    assert output[0]['result_type']=='phenomenon'


def test_changed_sequence_not_force_aligned():
    value=data();value['baseline_events'][1]['type']='swipe'
    assert interval_findings(value,{},'difference')==[]


def test_no_baseline_frames_is_not_zero():
    value=data();value['baseline_frames']=value['baseline_frames'][2:]
    assert interval_findings(value,{},'difference')==[]


def test_no_difference_claim_in_single_dataset():
    assert interval_findings(data(),{},'optimization')==[]
