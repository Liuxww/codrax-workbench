"""Position admission and ordering through the production native matcher."""
from hashlib import sha256

import pytest

from test_frame_matching_capture_overlap import _project_operation, _source, _trace
from test_frame_matching_local_tolerance import lane
from test_native_cleanup_matching_sync import execute, match_for
from test_native_frame_matching_m02 import actual_m02_candidate, isolated_marker_history


@pytest.mark.parametrize('events', [1, 2])
def test_paired_events_outside_callback_extent_still_separate_frames(tmp_path, lane, events):
    platform, callback, resume, pause = lane
    calls = [(100, resume, 1.2, 1.201), (100, pause, 1.3, 1.301)][:events]
    result = execute(tmp_path, [callback(41, 1.31, .08)], [callback(91, 1.10, .08)],
                     target_calls=calls, baseline_calls=calls, selected_platform=platform,
                     application_name='com.example.app')
    _, row, ref = match_for(result, 41)
    assert ref is None and row['sub_reason'] == 'event_segment_mismatch'


@pytest.mark.parametrize('gap', [.1, 1.])
def test_small_nonzero_score_cannot_buy_distant_jank_priority(tmp_path, lane, gap):
    platform, callback, _, _ = lane
    a = ('Shared',) + tuple('Left' + str(i) for i in range(10))
    b = tuple('Right' + str(i) for i in range(10)) + ('Shared',)
    result = execute(tmp_path, [callback(41, 1.5, .08, a)],
                     [callback(90, 1.5, .025, ('Other',)), callback(91, 1.5 + gap, .08, b)],
                     selected_platform=platform, application_name='com.example.app')
    _, row, ref = match_for(result, 41)
    assert ref['frame_identity'] == 90
    assert row['quality'] == 'low' and row['match_basis'] == 'same_operation_position'
    candidates = {c['frame_id']: c['score'] for c in row['preanalysis_candidates']}
    if gap == .1:
        assert 0 < candidates[91] < .25
    else:
        assert 91 not in candidates


@pytest.mark.parametrize('basis', [None, 'capture_envelope'])
def test_unlocated_or_distant_zero_score_is_unmatched(tmp_path, lane, basis):
    platform, callback, _, _ = lane
    result = execute(tmp_path, [callback(41, 1.5, .08)], [callback(91, 2.5, .02, ('Other',))],
                     selected_platform=platform, operation_window_basis=basis)
    _, row, ref = match_for(result, 41)
    assert ref is None and row['status'] == 'unmatched'


def test_equal_behavior_and_position_use_callback_duration(tmp_path, lane):
    platform, callback, _, _ = lane
    result = execute(tmp_path, [callback(41, 1.5, .08)],
                     [callback(90, 1.4, .055), callback(91, 1.6, .08)], selected_platform=platform)
    _, row, ref = match_for(result, 41)
    assert ref['frame_identity'] == 91
    assert row['similarity_components']['duration_similarity'] == pytest.approx(1)


def test_equal_behavior_prefers_nearer_position_before_jank_status(tmp_path, lane):
    platform, callback, _, _ = lane
    result = execute(tmp_path, [callback(41, 1.5, .08)],
                     [callback(90, 1.4, .08), callback(91, 1.5, .01)], selected_platform=platform)
    _, row, ref = match_for(result, 41)
    assert ref['frame_identity'] == 91
    assert row['preanalysis_candidates'][0]['frame_id'] == 91
    assert row['similarity_components']['operation_progress_residual_us'] == 0


def test_distant_single_event_does_not_extend_weak_search_by_seconds(tmp_path, lane):
    platform, callback, resume, _ = lane
    calls = [(100, resume, 1., 1.001)]
    result = execute(tmp_path, [callback(41, 7., .08, ('Target',))],
                     [callback(91, 8.5, .02, ('Other',))], operation_windows=[(1, 800000, 10000000)],
                     target_calls=calls, baseline_calls=calls, selected_platform=platform,
                     application_name='com.example.app')
    _, row, ref = match_for(result, 41)
    assert ref is None and row['sub_reason'] == 'event_position_mismatch'


@pytest.mark.parametrize('anchored', [False, True])
def test_extreme_duration_gap_needs_strong_calibration(tmp_path, lane, anchored):
    platform, callback, resume, _ = lane
    calls = [(100, resume, 1.49, 1.491)] if anchored else []
    result = execute(tmp_path, [callback(41, 1.5, .55)], [callback(91, 1.5, .006)],
                     target_calls=calls, baseline_calls=calls, selected_platform=platform,
                     application_name='com.example.app')
    _, _, ref = match_for(result, 41)
    assert bool(ref) == anchored


@pytest.mark.parametrize('position', [12, 26])
def test_extreme_duration_requires_local_drawing_progress(tmp_path, lane, position):
    platform, callback, _, _ = lane

    def sequence(first, index, duration):
        return [callback(first + i, 1. + i * .1, duration, ('BuildPanel', 'ReadMessages', 'RenderPanel'))
                if i == index else callback(first + i, 1. + i * .1, .005, ('Other',))
                for i in range(35)]

    result = execute(tmp_path, sequence(100, 12, .09), sequence(200, position, .002),
                     selected_platform=platform, operation_windows=[(1, 800000, 5000000)])
    _, row, ref = match_for(result, 112)
    if position == 12:
        assert ref['frame_identity'] == 212
        assert row['selection_evidence']['drawing_progress']['target'] == pytest.approx(12 / 34)
    else:
        assert 226 not in {c['frame_id'] for c in row.get('preanalysis_candidates', [])}
        assert ref is None or abs(ref['start_ns'] - 2_200_000_000) <= 250_000_000


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
def test_second_capture_uses_operation_coverage_despite_repeated_work(tmp_path, platform):
    sources, scopes = [], []
    for side in ('target', 'baseline'):
        for part in (0, 1):
            sid = side + str(part)
            offset = part * (100 if side == 'target' else 200)
            stamp = offset + .9 + (21 if part else 2)
            duration = .08 if (side == 'target') == bool(part) else .01
            path = tmp_path / (sid + '.ftrace')
            _trace(path, [(100 + part, stamp, duration, ('RepeatedPaint',))])
            data = path.read_text().replace('0.900000000:', f'{stamp - .2:.9f}:')
            if platform == 'harmony':
                data = data.replace('Choreographer#doFrame ', 'H:ReceiveVsync name:WM_app vsyncId:')
            path.write_text(data)
            sources.append(_source(sid, path, side=side, platform=platform,
                                   sha256=sha256(path.read_bytes()).hexdigest()))
            scopes.append(dict(source_id=sid, side=side, application_name='com.example.app',
                               test_case_name='case', test_case_execution_id='A', operation_index=1,
                               operation_name='scroll', start_us=offset * 1000000 + 900000,
                               end_us=offset * 1000000 + 30900000, time_domain='trace'))
    matching, _, _ = _project_operation(tmp_path, platform, sources, scopes)
    row, = matching['rows']
    assert row['baseline_frame_ref']['source_id'] == 'baseline1'
    assert row['baseline_frame_ref']['start_ns'] == 221_900_000_000
    assert [c['frame_id'] for c in row['preanalysis_candidates']] == [101]
