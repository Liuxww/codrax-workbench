"""Exact AOSP callback boundaries through production parsing, matching and reports."""
import pytest
from test_native_cleanup_matching_sync import execute, frame, match_for
from perfsage.vnext.legacy_report_adapter import adapt


@pytest.mark.parametrize('windowed',[False,True])
@pytest.mark.parametrize('marker',['BaselineOnly','jank_event_sync: jank_frames=invalid'])
def test_onvsync_window_reaches_matching_facts_and_report(tmp_path,windowed,marker):
    result=execute(tmp_path,[frame(41,1.5,.1,('TargetOnly',))],
        [frame(901,1.5,.005,(marker,)),frame(902,1.52,.06,('OtherOnly',))],
        baseline_calls=[(100,'Choreographer#onVsync 901',1.4,1.4001),
                        (100,'BeforeDoFrameWork',1.42,1.46)],windowed=windowed)
    _,row,reference=match_for(result,41)
    # The longer actual doFrame must no longer win the longest-frame fallback.
    assert reference['frame_identity']==901
    assert row['frame_duration_features']['baseline']['actual_duration_ns']==5000000
    assert row['frame_duration_features']['baseline']['matching_duration_ns']==105000000
    assert row['frame_duration_features']['baseline']['duration_source']=='on_vsync'
    assert reference['start_ns']==1400000000 and reference['end_ns']==1505000000
    assert reference['scope']['do_frame_start_ns']==1500000000
    assert reference['analysis_window_basis']=='on_vsync_to_do_frame_end'
    finding=next(f for f in result['analysis']['findings'] if f['observation_id']==reference['observation_id'])
    assert finding['start_ns']==1400000000
    assert sum(finding['result']['states_ns'].values())==105000000
    assert any(f['name']=='BeforeDoFrameWork' for f in finding['result']['functions'])
    card=next(f for f in adapt(result['analysis'])['frame']['items'] if f.get('baseline'))
    assert card['baseline']['frame_duration_ms']==105


@pytest.mark.parametrize('windowed',[False,True])
def test_onvsync_delay_does_not_change_jank_detection(tmp_path,windowed):
    result=execute(tmp_path,[frame(41,1.5,.005)], [frame(901,1.5,.005)],
        target_calls=[(100,'Choreographer#onVsync 41',1.4,1.4001)],
        baseline_calls=[(100,'Choreographer#onVsync 901',1.45,1.4501)],windowed=windowed)
    assert not result['analysis']['comparison_contract']['frame_matching']['rows']
    assert not any(f.get('side')=='target' and f.get('metric_kind')=='jank'
                   for f in result['analysis']['findings'])


@pytest.mark.parametrize('callbacks',[
    [(100,'Choreographer#onVsync 999',1.4,1.4001)],
    [(100,'Choreographer#onVsync 901',1.501,1.5011)],
    [(100,'Choreographer#onVsync 901',1.4,1.4001),(100,'Choreographer#onVsync 901',1.45,1.4501)],
])
def test_wrong_late_or_ambiguous_callback_without_predecessor_is_unavailable(tmp_path,callbacks):
    result=execute(tmp_path,[frame(41,1.5,.1)], [frame(901,1.5,.005)],baseline_calls=callbacks)
    _,row,reference=match_for(result,41)
    assert reference['start_ns']==1500000000
    assert row['frame_duration_features']['baseline']['duration_source']=='unavailable'
    assert row['frame_duration_features']['baseline']['matching_duration_ns'] is None
    assert reference['scope']['frame_window_status']=='unavailable'


def test_same_frame_id_on_other_thread_does_not_supply_callback(tmp_path):
    result=execute(tmp_path,[frame(41,1.5,.1)],
        [frame(901,1.5,.005),frame(999,1.,.001,tid=200,name='other.app')],
        baseline_calls=[(200,'Choreographer#onVsync 901',1.4,1.4001)])
    _,_,reference=match_for(result,41)
    assert reference['thread_id']==100 and reference['start_ns']==1500000000


def test_baseline_without_callback_does_not_inherit_target_window(tmp_path):
    result=execute(tmp_path,[frame(41,1.5,.1)], [frame(901,1.5,.005)],
        target_calls=[(100,'Choreographer#onVsync 41',1.4,1.4001)])
    _,_,reference=match_for(result,41)
    assert reference['start_ns']==1500000000
    assert 'on_vsync_start_ns' not in reference['scope']
    assert reference['scope']['analysis_window_basis']=='unavailable'


@pytest.mark.parametrize('windowed',[False,True])
def test_batch_onvsync_windows_keep_frame_identity(tmp_path,windowed):
    result=execute(tmp_path,[frame(41+i,1+i*.3,.1) for i in range(8)],
        [frame(901+i,1+i*.3,.005) for i in range(8)],
        baseline_calls=[(100,f'Choreographer#onVsync {901+i}',.9+i*.3,.9001+i*.3) for i in range(8)],
        windowed=windowed)
    references=result['analysis']['comparison_contract']['frame_matching']['baseline_references']
    assert len(references)==8
    assert len({r['frame_identity'] for r in references})==8
    for reference in references:
        assert reference['end_ns']-reference['start_ns']==105000000
        assert reference['scope']['do_frame_start_ns']-reference['start_ns']==100000000


@pytest.mark.parametrize('count',[3,8])
@pytest.mark.parametrize('windowed',[False,True])
def test_valid_jank_counter_has_priority_over_onvsync(tmp_path,count,windowed):
    result=execute(tmp_path,[frame(41,1.5,.01,('BusinessPaint','jank_event_sync: jank_frames=9'))],
        [frame(901,1.5,.005,('BusinessPaint',f'jank_event_sync: jank_frames={count}'))],
        baseline_calls=[(100,'Choreographer#onVsync 901',1.,1.0001)],
        mode='jank_event_sync',windowed=windowed)
    _,row,reference=match_for(result,41)
    assert reference['end_ns']-reference['start_ns']==count*16_600_000+4_800_000
    assert row['frame_duration_features']['baseline']['duration_source']=='jank_frames'
