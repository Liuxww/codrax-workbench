import pytest
from perfsage.frame_similarity import cosine, sequence_similarity, ordered_pairs


def test_cosine_is_normalized_and_not_duration_dependent():
    assert cosine({'a':2,'b':1},{'a':2,'b':1})==pytest.approx(1)
    assert cosine({'a':2},{'b':2})==0
    assert cosine({}, {}) is None


def test_sequence_order_and_rare_marker_weight():
    w={'common':.1,'rare':2}
    assert sequence_similarity(['common','rare'],['common','rare'],w)==1
    assert sequence_similarity(['common','rare'],['rare','common'],w)<1
    assert sequence_similarity(['common','rare'],['common'],w)<.1


def test_dynamic_programming_avoids_greedy_consumption_and_crossing():
    assert ordered_pairs([[.8,.9],[None,.95]])==[(0,0),(1,1)]
    assert ordered_pairs([[.1,None],[None,.2]])==[]


def test_time_only_breaks_equal_identity_scores_without_rejecting_drift():
    assert ordered_pairs([[.49,.48]],.45,[[0,1]])==[(0,0)]
    assert ordered_pairs([[.49,.49]],.45,[[0,1]])==[(0,1)]
    assert ordered_pairs([[.49]],.45,[[0]])==[(0,0)]


def test_candidate_clock_uses_event_segment_origin_when_available():
    from perfsage.frame_similarity import prepare, similarity
    a={'_operation_offset_us':10000,'_matching_offset_us':10000,'_behavior_profile':{'rare':1}}
    b={'_operation_offset_us':510000,'_matching_offset_us':10000,'_behavior_profile':{'rare':1}}
    views,weights=prepare([a,b],{})
    assert similarity(views[0],views[1],weights,40000) is not None
    b.pop('_matching_offset_us')
    views,weights=prepare([a,b],{})
    assert similarity(views[0],views[1],weights,40000) is None
