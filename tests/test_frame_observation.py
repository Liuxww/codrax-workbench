import pytest
from perfsage.frame_observation import FrameObservationReview


def test_only_exact_frame_evidence_is_reused():
    review=FrameObservationReview({'problems':[{'problem_id':'p','title':'extra calls',
        'evidence':[{'frame_key':'a','value_us':3000}]}]})
    a=review({'frame_key':'a'},{'function_cost':120})
    b=review({'frame_key':'b'},{'function_cost':110})
    assert a['summary']=='extra calls'
    assert b['source']=='frame_measurements'
    assert a['status']==b['status']=='phenomenon'
    assert not a['root_causes'] and not b['root_causes']


def test_no_measurements_is_not_success():
    with pytest.raises(ValueError,match='no usable measurements'):
        FrameObservationReview({})({'frame_key':'a'},{'function_cost':float('nan')})
