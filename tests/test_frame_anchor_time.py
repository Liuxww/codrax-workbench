import pytest
from perfsage.frame_anchor_time import anchor_time, combine, decay_scale, paired_event_catalog
from perfsage.frame_behavior_context import enrich_frames


def test_click_time_confidence_decays_with_distance_and_requires_paired_anchor():
    a={'_interaction_v2':{'anchor':('click',1),'offset_us':10000}}
    b={'_interaction_v2':{'anchor':('click',1),'offset_us':12000}}
    near=anchor_time(a,b,40000,100000)
    a['_interaction_v2']['offset_us']+=500000
    b['_interaction_v2']['offset_us']+=500000
    far=anchor_time(a,b,40000,100000)
    assert near['similarity']==pytest.approx(far['similarity'])
    assert near['confidence']>far['confidence']*100
    b['_interaction_v2']['anchor']=('click',2)
    assert anchor_time(a,b,40000,100000)['confidence']==0


def test_event_can_cross_short_frames_without_ordinal_matching():
    frames=[dict(thread_id=1,kernel_time=i*1000,_vnext_start_ns=i*1000000,
                 _vnext_end_ns=i*1000000+500000,_vnext_row_id=i) for i in range(1,8)]
    enrich_frames(frames,{'1':[dict(id=99,parent_id=None,name='RareEvent',start_ns=0,end_ns=100000)]})
    assert frames[-1]['_event_anchors']==(('RareEvent',7000),)
    assert not any(n=='RareEvent' for n,_ in frames[-1]['_behavior_anchors'])
    value=anchor_time(frames[-1],{'_event_anchors':(('RareEvent',8000),)},40000,100000)
    assert value['confidence']>.9


def test_unknown_anchor_does_not_apply_operation_start_time_penalty():
    timing=anchor_time({}, {},40000,100000)
    assert combine(.49,timing)==.49
    assert decay_scale([])>0


def test_late_candidate_cannot_escape_recent_target_event_by_missing_local_context():
    target={'_operation_offset_us':60000,'_event_anchors':(('RootEvent',60000),)}
    near={'_operation_offset_us':90000,'_event_anchors':(('RootEvent',90000),)}
    late={'_operation_offset_us':250000,'_event_anchors':()}
    catalog=paired_event_catalog([target],[near,late])
    near_time=anchor_time(target,near,40000,100000,catalog)
    late_time=anchor_time(target,late,40000,100000,catalog)
    assert near_time['anchor']==late_time['anchor']=='RootEvent'
    assert near_time['confidence']==late_time['confidence']
    assert near_time['similarity']>late_time['similarity']
