from perfsage.frame_event_segments import segment_operations


def frame(time,events=(),lifecycle=None):
    row={'_operation_offset_us':time,'kernel_time':time,'_event_anchors':tuple((name,time-start) for name,start in events)}
    if lifecycle:
        row['_lifecycle_anchor']=lifecycle[0]
        row['_lifecycle_offset_us']=time-lifecycle[1]
        row['_lifecycle_semantic_identity']='MainActivity'
    return row


def test_explicit_boundary_is_half_open_and_does_not_require_frame_number():
    a=[frame(99,lifecycle=(('resume',1),100)),frame(100,lifecycle=(('resume',1),100))]
    b=[frame(199,lifecycle=(('resume',1),200)),frame(200,lifecycle=(('resume',1),200))]
    result=segment_operations(a,b)
    assert result['target_segments']==[0,1]
    assert result['baseline_segments']==[0,1]


def test_isolated_unique_event_cannot_hard_cut():
    result=segment_operations([frame(1000,(('Service',0),))],[frame(2000,(('Service',500),))])
    assert result['boundaries']==[]
    assert result['unconfirmed_root_count']==1
    assert result['target_segments']==result['baseline_segments']==[0]


def test_paired_neighbourhood_supplies_monotone_smaller_segments():
    a=[frame(10000,(('Create',0),('Start',1000)))]
    b=[frame(11000,(('Create',2000),('Start',3000)))]
    result=segment_operations(a,b)
    assert [b['name'] for b in result['boundaries']]==['Create','Start']
    assert all(b['support'] for b in result['boundaries'])


def test_crossed_event_neighbourhood_does_not_cut():
    result=segment_operations([frame(10000,(('Create',0),('Start',1000)))],
                              [frame(10000,(('Create',1000),('Start',0)))])
    assert not result['boundaries']


def test_without_paired_evidence_keeps_operation_scope():
    result=segment_operations([frame(1000,(('A',0),))],[frame(1000,(('B',0),))])
    assert result['basis']=='operation_only_no_confirmed_boundaries'
