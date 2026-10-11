from perfsage.frame_behavior_context import enrich_frames, compare_behavior
from perfsage.interaction_alignment import InteractionFrameMatcher


def frame(name, time, cost=34):
    return dict(app_name='app',test_scene_name='case',test_scene_trial_id='1',operation_ordinal='1',
        thread_id=1,process_name='app',trace_path_id=name[0],function_name=name,kernel_time=time,
        function_cost=cost,_vnext_start_ns=int(time*1000),_vnext_end_ns=int((time+cost*1000)*1000),_vnext_row_id=name)


def test_rare_preceding_marker_and_normal_frames_do_not_consume_baseline():
    a=frame('target',100000); normal=frame('normal',99000,1)
    b=frame('baseline',101000,5); decoy=frame('decoy',95000,34)
    a['_behavior_anchors']=(('serviceCreate: CreateServiceData',10000),)
    b['_behavior_anchors']=(('serviceCreate: CreateServiceData',11000),)
    for f in (a,normal,b,decoy): f['_operation_offset_us']=f['kernel_time']
    matches=InteractionFrameMatcher().match_target_frames([normal,a],[decoy,b],{'t::target'})[0]['alignment']['matches']
    assert len(matches)==1 and matches[0]['baseline_frame_key']=='b::baseline'
    assert any('serviceCreate' in r for r in matches[0]['reasons'])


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


def test_identical_candidates_are_not_forced():
    a=frame('target',0); b=frame('baseline',0); c=frame('candidate',0)
    result=InteractionFrameMatcher().match_target_frames([a],[b,c],{'t::target'})[0]['alignment']
    assert result['matches']==[]


def test_service_identity_ignores_binder_instance_and_prefers_first_frame_after():
    a=frame('target',100000); b=frame('baseline',101000,5); later=frame('later',117000,5)
    for frames,marker in (([a],dict(id='s',name='serviceCreate: CreateServiceData{token=android.os.BinderProxy@a9 className=AppService}',start_ns=90000000,end_ns=91000000)),
                          ([b,later],dict(id='s',name='serviceCreate: CreateServiceData{token=android.os.BinderProxy@b8 className=AppService}',start_ns=92000000,end_ns=93000000))):
        enrich_frames(frames,{'1':[marker]})
    # Real operation origin is earlier than the first observed frame.
    # Fixtures explicitly retain preceding marker context for this check.
    from perfsage.frame_behavior_context import anchor_name
    name=anchor_name('serviceCreate: CreateServiceData{token=android.os.BinderProxy@a9 className=AppService}')
    for f,offset,gap in ((a,10000,0),(b,9000,0),(later,25000,1)):
        f['_behavior_anchors']=((name,offset),);f['_behavior_anchor_gaps']={name:gap}
        f['_operation_offset_us']=f['kernel_time']
    match=InteractionFrameMatcher().match_target_frames([a],[b,later],{'t::target'})[0]['alignment']['matches']
    assert match[0]['baseline_frame_key']=='b::baseline'


def test_nameless_render_thread_is_linked_by_process_and_frame_id():
    from perfsage.frame_render_context import attach_render_context
    a=frame('target',100000);a['_vnext_vsync_id']=123
    raw=dict(thread_names={'2':'<...>'},thread_process_ids={'1':10,'2':10},functions={'2':[
        dict(id=20,name='DrawFrames 123',start_ns=101000000,end_ns=110000000),
        dict(id=21,name='Texture upload(98)',start_ns=102000000,end_ns=105000000)]})
    attach_render_context([a],raw)
    assert a['render_frame']['thread_id']==2
    assert 'Texture upload(<number>)' in a['_render_behavior_profile']


def test_drawing_frame_does_not_match_empty_animation_frame():
    a=frame('target',100000);b=frame('baseline',100000,1)
    a['_behavior_profile']={'draw':{'count':1,'duration_ms':15}}
    b['_behavior_profile']={'Choreographer#scheduleVsyncLocked':{'count':1,'duration_ms':.01}}
    a['_behavior_anchors']=b['_behavior_anchors']=(('animator:translationX',0),)
    assert not InteractionFrameMatcher().match_target_frames([a],[b],{'t::target'})[0]['alignment']['matches']


def test_repeated_rendering_keeps_alternatives_without_claiming_unique_pair():
    a=frame('target',100000);b=frame('baseline',100000);c=frame('candidate',100010)
    for f in (a,b,c):
        f['_render_behavior_profile']={'Texture upload':{'count':1,'duration_ms':3}}
        f['_operation_offset_us']=f['kernel_time']
    match=InteractionFrameMatcher().match_target_frames([a],[b,c],{'t::target'})[0]['alignment']['matches'][0]
    assert match['baseline_frame_key']=='b::baseline'
    assert len(match['equivalent_baseline_frame_keys'])==2
    assert any('不声称唯一' in r for r in match['reasons'])
