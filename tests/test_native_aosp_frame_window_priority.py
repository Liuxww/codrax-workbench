"""Window priority is independent of the frozen anomaly detector."""
import pytest
from test_native_cleanup_matching_sync import execute,frame,match_for
from perfsage.vnext.legacy_report_adapter import adapt


@pytest.mark.parametrize('windowed',[False,True])
@pytest.mark.parametrize('marker',['BusinessPaint','jank_event_sync: jank_frames=invalid'])
def test_previous_doframe_end_is_last_window_and_does_not_create_jank(tmp_path,windowed,marker):
    # Keep matching signatures aligned; this test varies the evidence-window
    # basis, not the correspondence policy's preference for the same work.
    result=execute(tmp_path,[frame(40,1.,.005),frame(41,1.5,.1,(marker,))],
        [frame(900,1.,.005),frame(901,1.5,.005,(marker,))],
        baseline_calls=[(100,'BetweenFramesWork',1.2,1.3)],windowed=windowed)
    _,row,reference=match_for(result,41)
    assert reference['frame_identity']==901
    assert row['status']=='baseline_normal'  # 500 ms window must not reclassify a 5 ms doFrame.
    assert row['frame_duration_features']['baseline']['matching_duration_ns']==500000000
    assert row['frame_duration_features']['baseline']['duration_source']=='previous_do_frame_end'
    assert reference['start_ns']==1005000000 and reference['end_ns']==1505000000
    assert reference['scope']['previous_do_frame_end_ns']==1005000000
    target=next(f for f in result['analysis']['findings'] if f['observation_id']==row['target_observation_id'])
    assert target['start_ns']==1005000000 and target['end_ns']==1600000000
    baseline=next(f for f in result['analysis']['findings'] if f['observation_id']==reference['observation_id'])
    assert any(f['name']=='BetweenFramesWork' for f in baseline['result']['functions'])
    card=next(f for f in adapt(result['analysis'])['frame']['items'] if f.get('baseline'))
    assert card['target']['frame_duration_ms']==595
    assert card['baseline']['frame_duration_ms']==500
    assert card['baseline']['frame_status']=='normal'


@pytest.mark.parametrize('count',[None,3,8])
@pytest.mark.parametrize('windowed',[False,True])
def test_counter_then_onvsync_then_previous_end_without_detector_change(tmp_path,count,windowed):
    markers=('BusinessPaint',) if count is None else ('BusinessPaint',f'jank_event_sync: jank_frames={count}')
    result=execute(tmp_path,[frame(40,1.,.005),frame(41,1.5,.1,markers)],
        [frame(900,1.,.005),frame(901,1.5,.005,markers)],
        target_calls=[(100,'Choreographer#onVsync 41',1.4,1.4001)],
        baseline_calls=[(100,'Choreographer#onVsync 901',1.4,1.4001)],windowed=windowed)
    _,row,reference=match_for(result,41)
    assert reference['frame_identity']==901
    expected_start=1_400_000_000 if count is None else 1_500_200_000-count*16_600_000
    assert (reference['start_ns'],reference['end_ns'])==(expected_start,1_505_000_000)
    expected=1_505_000_000-expected_start
    assert reference['end_ns']-reference['start_ns']==expected
    assert row['frame_duration_features']['baseline']['duration_source']==('on_vsync' if count is None else 'jank_frames')
    assert row['status']=='baseline_normal'  # frame_duration detector still sees the original 5 ms slice.
    card=next(f for f in adapt(result['analysis'])['frame']['items'] if f.get('baseline'))
    assert card['baseline']['frame_duration_ms']==expected/1e6


@pytest.mark.parametrize('windowed',[False,True])
def test_first_frame_keeps_jank_but_has_no_invented_duration_or_analysis(tmp_path,windowed):
    result=execute(tmp_path,[frame(41,1.5,.1)], [frame(901,1.5,.06)],windowed=windowed)
    _,row,reference=match_for(result,41)
    assert row['status']=='baseline_jank'
    for side in ('target','baseline'):
        assert row['frame_duration_features'][side]['matching_duration_ns'] is None
        assert row['frame_duration_features'][side]['duration_source']=='unavailable'
    target=next(f for f in result['analysis']['findings'] if f['observation_id']==row['target_observation_id'])
    assert target['count']==1
    assert target['analysis_status']=='unassessed'
    assert not target.get('functions')
    assert not target.get('hypotheses')
    baseline=next(f for f in result['analysis']['findings'] if f['observation_id']==reference['observation_id'])
    assert baseline['analysis_status']=='unassessed'
    card=next(f for f in adapt(result['analysis'])['frame']['items'] if f.get('baseline'))
    assert card['target']['frame_duration_ms'] is None
    assert card['baseline']['frame_duration_ms'] is None
