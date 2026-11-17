"""A key event's one-second boundary must not abruptly reverse correspondence."""
import pytest
from test_native_frame_matching_m02 import actual_m02_candidate,isolated_marker_history
from test_native_cleanup_matching_sync import execute,frame,match_for


@pytest.mark.parametrize('stamp',[1.999,2.001])
def test_one_second_boundary_does_not_displace_closer_candidate(tmp_path,stamp):
    result=execute(tmp_path,
        [frame(39,1.,.001,('ActivityResume',)),frame(40,1.01,.001),
         frame(41,stamp,.08,('TargetOnly',))],
        [frame(899,1.,.001,('ActivityResume',)),frame(900,1.01,.001),
         frame(901,1.75,.01,('EarlyOnly',)),frame(902,2.001,.01,('AlignedOnly',))])
    matching,row,reference=match_for(result,41)
    assert matching['counts']['unmatched']==0
    assert reference['frame_identity']==902
    assert 0<row['similarity_components']['key_event_priority_weight']<1


def test_one_second_boundary_before_next_event_is_also_smooth(tmp_path):
    result=execute(tmp_path,
        [frame(39,1.,.001,('ActivityResume',)),frame(40,1.01,.001),
         frame(41,2.001,.08,('TargetOnly',)),frame(42,3.,.001,('ActivityPause',))],
        [frame(899,1.,.001,('ActivityResume',)),frame(900,1.01,.001),
         frame(901,1.999,.01,('AlignedOnly',)),frame(902,2.25,.01,('LateOnly',)),
         frame(903,3.,.001,('ActivityPause',))])
    _,row,reference=match_for(result,41)
    assert reference['frame_identity']==901
    assert 0<row['similarity_components']['key_event_priority_weight']<1


def test_quarter_second_offset_boundary_has_continuous_weight_and_alignment(tmp_path):
    measurements=[]
    for index,stamp in enumerate((1.649999,1.650001)):
        result=execute(tmp_path/str(index),
            [frame(39,1.,.001,('ActivityResume',)),frame(40,1.01,.001),frame(41,1.4,.08)],
            [frame(899,1.,.001,('ActivityResume',)),frame(900,1.01,.001),frame(901,stamp,.01)])
        _,row,reference=match_for(result,41)
        assert reference['frame_identity']==901
        measurements.append(row['similarity_components'])
    for field in ('key_event_priority_weight','key_event_time_similarity'):
        assert 0<measurements[0][field]<1
        assert 0<measurements[1][field]<1
        assert abs(measurements[0][field]-measurements[1][field])<.0001
