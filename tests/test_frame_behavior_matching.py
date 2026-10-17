from perfsage.frame_behavior_context import enrich_frames, compare_behavior


def frame(name, time, cost=34):
    return dict(app_name='app',test_scene_name='case',test_scene_trial_id='1',operation_ordinal='1',
        thread_id=1,process_name='app',trace_path_id=name[0],function_name=name,kernel_time=time,
        function_cost=cost,_vnext_start_ns=int(time*1000),_vnext_end_ns=int((time+cost*1000)*1000),_vnext_row_id=name)




def test_behavior_inclusive_duplicates_are_union_and_small_cost_is_not_finding():
    frames=[frame('t1',0),frame('t2',100000)]
    rows=[]
    for f in frames:
        a=f['_vnext_start_ns']
        rows.extend([dict(id='outer',name='RV OnLayout',start_ns=a,end_ns=a+10000000),
                     dict(id='inner',name='RV OnLayout',start_ns=a+1000000,end_ns=a+5000000),
                     dict(id='tiny',name='decode tiny',start_ns=a,end_ns=a+100000)])
    enrich_frames(frames,{'1':rows})
    assert frames[0]['_behavior_profile']['RV OnLayout']['duration_ms']==10
    findings=compare_behavior(frames,[frame('b',0)])
    assert len(findings)==1 and findings[0]['name']=='RV OnLayout'
    assert not findings[0]['causal_claim']










