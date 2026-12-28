"""Operation clocks and local exceptions through the production native matcher."""
import pytest
from test_native_frame_matching_m02 import actual_m02_candidate, isolated_marker_history
from test_native_cleanup_matching_sync import execute, frame, match_for


@pytest.fixture(params=['aosp', 'guest', 'harmony'])
def lane(request):
    platform = request.param
    harmony = platform == 'harmony'

    def callback(identity, stamp, duration, markers=('BuildCart', 'BindCart', 'PaintCart')):
        return frame(identity, stamp, duration, markers, platform='harmony' if harmony else 'aosp')

    return platform, callback, ('H:JsUIAbility::OnForeground' if harmony else 'ActivityResume'), (
        'H:JsUIAbility::OnBackground' if harmony else 'ActivityPause')


@pytest.mark.parametrize('previous', [True, False])
@pytest.mark.parametrize('gap,basis,accepted', [
    (.060, None, True), (.061, None, False), (.010, 'capture_envelope', False)])
def test_single_event_uses_only_close_trusted_operation_offsets(tmp_path, lane, previous, gap, basis, accepted):
    platform, callback, resume, _ = lane
    # Distinct clock origins. Both event distances exceed the near/far band.
    x, y = (1.6, 1.2) if previous else (2.4, 2.8)
    result = execute(tmp_path, [callback(41, 2., .08)], [callback(91, 3. + gap, .006)],
        target_calls=[(100, resume, x, x + .001)], baseline_calls=[(100, resume, y + 1, y + 1.001)],
        operation_windows={'target': [(1, 800000, 4000000)], 'baseline': [(1, 1800000, 5000000)]},
        operation_window_basis=basis, selected_platform=platform, application_name='com.example.app')
    _, row, ref = match_for(result, 41)
    assert bool(ref) == accepted
    if accepted:
        assert row['similarity_components']['operation_offset_gap_us'] == pytest.approx(60000)


def test_single_drifting_event_cannot_veto_same_operation_offset_twice(tmp_path, lane):
    platform, callback, resume, _ = lane
    result = execute(tmp_path, [callback(41, 1.5, .08)], [callback(91, 1.51, .006)],
        target_calls=[(100, resume, 1.45, 1.451)], baseline_calls=[(100, resume, 1., 1.001)],
        selected_platform=platform, application_name='com.example.app')
    _, row, ref = match_for(result, 41)
    assert ref['frame_identity'] == 91
    assert row['similarity_components']['operation_offset_gap_us'] == pytest.approx(10000)


def test_focus_still_separates_nearby_callbacks(tmp_path, lane):
    platform, callback, _, pause = lane
    event = pause if platform == 'harmony' else 'MSG_WINDOW_FOCUS_CHANGED'
    calls = [(100, event, 1.2, 1.201)]
    result = execute(tmp_path,
        [callback(41, 1.16, .06), callback(42, 1.25, .005)],
        [callback(90, 1.10, .005), callback(91, 1.21, .06)],
        target_calls=calls, baseline_calls=calls, selected_platform=platform,
        application_name='com.example.app')
    _, row, ref = match_for(result, 41)
    assert ref['frame_identity'] == 90
    assert 91 not in {c['frame_id'] for c in row['preanalysis_candidates']}


@pytest.mark.parametrize('first,duration,delta,shared,accepted', [
    (True, .048, .110, True, True), (False, .048, .110, True, False),
    (False, .078, .110, True, True), (False, .078, .120, True, False),
    (False, .052, .110, True, False), (False, .078, .110, False, False)])
def test_progress_exception_requires_local_evidence(tmp_path, lane, first, duration, delta, shared, accepted):
    platform, callback, resume, pause = lane
    calls = [(100, resume, 1., 1.001), (100, pause, 1.5, 1.501)]
    # 500 ms bracket, 100 ms progress limit. A first callback can be normal.
    prefix = [] if first else [callback(10, 1.01, .005, ('Other',))]
    candidate = callback(91, 1.12 + delta, duration) if shared else callback(91, 1.12 + delta, duration, ('Other',))
    result = execute(tmp_path, prefix + [callback(41, 1.12, .055 if first else .08)],
        prefix + [candidate], target_calls=calls, baseline_calls=calls, selected_platform=platform,
        application_name='com.example.app')
    _, row, ref = match_for(result, 41)
    assert (ref is not None and ref['frame_identity'] == 91) == accepted
    if accepted:
        assert row['similarity_components']['progress_excess_us'] == pytest.approx(10000)
        assert row['similarity_components']['duration_similarity'] == pytest.approx(duration / (.055 if first else .08))


@pytest.mark.parametrize('swap', [False, True])
def test_long_pair_precedes_reverse_normal_fallback(tmp_path, lane, swap):
    platform, callback, resume, pause = lane
    calls = [(100, resume, 1., 1.001), (100, pause, 1.5, 1.501)]
    target = [callback(40, 1.12, .006), callback(41, 1.23, .08)]
    baseline = [callback(91, 1.12, .078)]
    if swap:
        target, baseline = baseline, target
    result = execute(tmp_path, target, baseline, target_calls=calls, baseline_calls=calls, frame_cards=True,
        selected_platform=platform, application_name='com.example.app')
    matching, row, ref = match_for(result, 91 if swap else 41)
    reverse, = matching['reverse_by_observation'].values()
    assert reverse['status'] == row['status'] == 'baseline_jank'
    assert reverse['baseline_observation_id'] == row['target_observation_id']
    assert list(matching['reverse_by_observation']) == [reverse['target_observation_id']]
    assert reverse['frame_duration_features']['target'] == row['frame_duration_features']['baseline']
    assert ref['frame_identity'] == (41 if swap else 91)
