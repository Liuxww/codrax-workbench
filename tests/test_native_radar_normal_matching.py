"""Radar absence means normal; candidate preference stays in the C++ unit."""
import pytest

from test_native_cleanup_matching_sync import execute, frame, match_for


@pytest.mark.parametrize('windowed', [False, True])
@pytest.mark.parametrize('count', [None, 'invalid', 0, 6, 7])
def test_radar_only_classifies_counts_above_six_as_jank(tmp_path, windowed, count):
    markers = ('BusinessPaint',) + (() if count is None else (f'jank_event_sync: jank_frames={count}',))
    result = execute(tmp_path,
        [frame(41, 1.5, .01, ('BusinessPaint', 'jank_event_sync: jank_frames=8'))],
        # Isolate classification from candidate-ranking policy. Otherwise an
        # invalid marker can change behavior similarity and select frame 900.
        [frame(901, 1.5, .2, markers)],
        mode='jank_event_sync', windowed=windowed)
    _, row, reference = match_for(result, 41)
    assert row['status'] == ('baseline_jank' if count == 7 else 'baseline_normal')
    assert reference['frame_identity'] == 901
    assert row['correspondence_use'] == 'reference_only'


@pytest.mark.parametrize('windowed', [False, True])
@pytest.mark.parametrize('count', [0, 2, 6, 7])
def test_stronger_behavior_precedes_radar_candidate(tmp_path, windowed, count):
    result = execute(tmp_path,
        [frame(41, 1.5, .01, ('BusinessPaint', 'jank_event_sync: jank_frames=8'))],
        [frame(900, 1., .005), frame(901, 1.5, .2),
         frame(902, 1.8, .005, ('OtherPaint', f'jank_event_sync: jank_frames={count}'))],
        mode='jank_event_sync', windowed=windowed)
    matching, row, reference = match_for(result, 41)
    assert reference['frame_identity'] == 901
    assert row['status'] == 'baseline_normal'
    population=next(source for source in matching['matching_audit']['population']['sources']
                    if source['side']=='baseline')
    assert population['anomaly_frames']==int(count==7)
    candidates = matching['matching_audit']['groups'][0]['algorithm_detail']
    assert candidates['candidate_preference'] == 'key_event_then_position_then_score_then_radar_duration'


@pytest.mark.parametrize('windowed', [False, True])
def test_unmarked_references_prefer_behavior_and_operation_position(tmp_path, windowed):
    result = execute(tmp_path,
        [frame(41, 1.5, .01, ('BusinessPaint', 'jank_event_sync: jank_frames=8'))],
        [frame(900, 1., .005), frame(901, 1.5, .005),
         frame(902, 2.3, .005, ('OtherPaint',))],
        mode='jank_event_sync', windowed=windowed)
    _, row, reference = match_for(result, 41)
    assert row['status'] == 'baseline_normal'
    assert reference['frame_identity'] == 901


def test_key_event_correspondence_precedes_radar_preference(tmp_path):
    result = execute(tmp_path,
        [frame(39, 1., .001, ('ActivityResume',)),
         frame(41, 1.01, .15, ('BusinessPaint', 'jank_event_sync: jank_frames=8'))],
        [frame(899, 1., .001, ('ActivityResume',)), frame(901, 1.01, .005),
         frame(902, 1.3, .01, ('BusinessPaint', 'jank_event_sync: jank_frames=9'))],
        mode='jank_event_sync')
    _, row, reference = match_for(result, 41)
    assert row['matching_route'] == 'aligned'
    assert reference['frame_identity'] == 901


def test_radar_normal_target_never_creates_anomaly_from_long_duration(tmp_path):
    result = execute(tmp_path, [frame(41, 1.5, .5)], [frame(901, 1.5, .5)],
                     mode='jank_event_sync')
    matching = result['analysis']['comparison_contract']['frame_matching']
    assert matching['rows'] == []
    assert not any(f.get('metric_kind') == 'jank' for f in result['analysis']['findings'])


@pytest.mark.parametrize('windowed', [False, True])
def test_guest_radar_mode_matches_unmarked_normal_baseline(tmp_path, windowed):
    result = execute(tmp_path,
        [frame(41, 1.5, .01, ('BusinessPaint', 'jank_event_sync: jank_frames=8'))],
        [frame(900, 1., .005), frame(901, 1.5, .2)],
        mode='jank_event_sync', windowed=windowed, selected_platform='guest')
    _, row, reference = match_for(result, 41)
    assert row['status'] == 'baseline_normal'
    assert reference['frame_identity'] == 901
