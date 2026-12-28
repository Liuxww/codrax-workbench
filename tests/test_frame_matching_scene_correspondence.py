"""Scene correspondence survives new work and radar evidence-window overlap."""
import pytest
from test_native_frame_matching_m02 import actual_m02_candidate, isolated_marker_history
from test_native_cleanup_matching_sync import execute, frame, match_for


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
def test_operation_suffix_does_not_split_frame_scope(tmp_path, platform):
    lane = 'harmony' if platform == 'harmony' else 'aosp'
    result = execute(tmp_path, [frame(41, 1.1, .08, platform=lane)],
                     [frame(91, 1.1, .006, platform=lane)], selected_platform=platform,
                     baseline_operation='open \t\r\n\u3000\xa0')
    _, row, ref = match_for(result, 41)
    assert row['status'] == 'baseline_normal'
    assert ref['scope']['operation_name'] == 'open'


@pytest.mark.parametrize('name', [' open', 'op en', 'op\nen'])
def test_significant_operation_spaces_remain_distinct(tmp_path, name):
    result = execute(tmp_path, [frame(41, 1.1, .08)], [frame(91, 1.1, .006)], baseline_operation=name)
    _, row, ref = match_for(result, 41)
    assert ref is None and row['sub_reason'] == 'no_same_operation_baseline'
    assert '缺少同名操作' in row['reason_summary']


def test_same_operation_without_baseline_frames_is_not_missing_name(tmp_path):
    result = execute(tmp_path, [frame(41, 1.1, .08)], [frame(91, 1.1, .006)],
                     baseline_operation='open\n', operation_windows={
                         'target': [(1, 800000, 2000000)], 'baseline': [(1, 1500000, 2000000)]})
    _, row, ref = match_for(result, 41)
    assert ref is None and row['sub_reason'] == 'no_same_operation_baseline'
    assert '同次操作窗口内没有可用帧' in row['reason_summary']


@pytest.mark.parametrize('platform', ['aosp', 'guest'])
@pytest.mark.parametrize('offset', [.04, .26, .45, -.26])
def test_async_service_has_no_key_event_vote_or_distance_veto(tmp_path, platform, offset):
    service = 'serviceCreate: CreateServiceData{className=com.example.app.MainService packageName=com.example.app}'
    start = 1.5 - offset
    result = execute(tmp_path, [frame(41, 1.5, .08)], [frame(91, 1.5, .006)],
                     target_calls=[(100, service, 1.48, 1.481)],
                     baseline_calls=[(100, service, start, start + .001)], selected_platform=platform)
    _, row, ref = match_for(result, 41)
    assert ref and ref['frame_identity'] == 91
    for side in ('target', 'baseline'):
        position = row['selection_evidence'].get(side + '_event_position', {})
        assert not position.get('before_id') and not position.get('after_id')
        assert 'frame_ordinal' not in position and 'reverse_frame_ordinal' not in position
    assert row['similarity_components']['key_event_priority_weight'] == 0
    assert 'same_ordinal_after' not in row['selection_evidence']


@pytest.mark.parametrize('platform', ['aosp', 'guest'])
def test_unique_service_call_is_behavior_but_not_a_segment_root(tmp_path, platform):
    service = 'serviceCreate: CreateServiceData{className=com.example.app.MainService packageName=com.example.app}'
    calls = [(100, 'InitCart', 1., 1.001), (100, service, 1.005, 1.006)]
    result = execute(tmp_path, [frame(41, 1.02, .08)], [frame(91, 1.02, .006)],
                     target_calls=calls, baseline_calls=calls, selected_platform=platform)
    _, row, ref = match_for(result, 41)
    assert ref['frame_identity'] == 91
    assert row['event_segment'] == 0
    assert any(p['name'].startswith('serviceCreate:') for p in row['anchor_evidence']['target']['rows'])


@pytest.mark.parametrize('platform', ['aosp', 'guest'])
def test_service_interleaving_preserves_ui_bracket_and_ordinal(tmp_path, platform):
    service = 'serviceCreate: CreateServiceData{className=com.example.app.Service packageName=com.example.app}'
    ui = [(100, 'ActivityResume', 1., 1.001), (100, 'MSG_WINDOW_FOCUS_CHANGED', 1.3, 1.301)]
    result = execute(tmp_path,
        [frame(40, 1.01, .005), frame(41, 1.08, .08), frame(42, 1.28, .005)],
        [frame(90, 1.01, .005), frame(91, 1.08, .08), frame(92, 1.28, .005)],
        target_calls=ui + [(100, service, 1.04, 1.041)],
        baseline_calls=ui + [(100, service, 1.2, 1.201)], selected_platform=platform)
    _, row, ref = match_for(result, 41)
    assert ref['frame_identity'] == 91
    for side in ('target', 'baseline'):
        position = row['selection_evidence'][side + '_event_position']
        assert (position['before_id'], position['after_id']) == (1, 2)
        assert (position['frame_ordinal'], position['reverse_frame_ordinal']) == (2, 2)
        assert position['after_meaning'] == 'MSG_WINDOW_FOCUS_CHANGED'


@pytest.mark.parametrize('separator,radar_ms,expected,priority', [
    (':', 0, 400, 'long_ordinary'), ('=', 0, 400, 'long_ordinary'),
    (' ', 0, 400, 'long_ordinary'), ('', 0, 400, 'long_ordinary'),
    (':', 4, 400, 'radar_normal'), (':', 130, 400, 'jank'),
])
def test_third_swipe_uses_admitted_nearby_frame(tmp_path, separator, radar_ms, expected, priority):
    def ui(identity, ms, markers, duration=.006):
        return frame(identity, 2 + ms / 1000, duration, markers, platform='harmony')

    touches = [(100, f'H:DispatchTouchEvent type{separator}{kind}, id:0', up + dt, up + dt + .001)
               for up in (1., 1.5, 2.) for kind, dt in [(0, -.05), (2, -.025), (1, 0)]]
    history = [ui(1000 + i, ms, ('ScrollLayout',))
               for i, ms in enumerate([*range(-980, -60, 32), 20])
               if not any(-58 < ms - t < 3 for t in (-1000, -500, 0))]
    paint = ('BusinessPaint', 'ListLayout', 'BuildWidgets')
    radar = 'H:JANK_FRAME_UNFILTERED: skipppedFrameTime={}(ms), filterType=0'
    near = paint + (radar.format(radar_ms),) if radar_ms else paint
    # Admission uses the callback at +340 ms, not the radar-adjusted work
    # window. The +600 ms callback is 260 ms away, outside the 250 ms gate.
    result = execute(tmp_path, history + [ui(41, 340, paint + (radar.format(130),), .010)],
        history + [ui(400, 400, near), ui(600, 600, paint[1:])] +
        [ui(ms, ms, ('OtherWork',)) for ms in range(650, 920, 25)],
        target_calls=touches + [(100, 'LongListPreparation', 2.070, 2.215)],
        baseline_calls=touches + [(100, 'LongListPreparation', 2.450, 2.595)],
        selected_platform='harmony', mode='jank_event_sync', application_name='com.example.app')
    _, row, ref = match_for(result, 41)
    evidence = row['selection_evidence']
    assert evidence['target_event_position']['before_id'] == 3
    assert evidence['target_event_position']['elapsed_us'] == 340000
    assert all(c['frame_id'] != 600 for c in row['preanalysis_candidates'])
    assert ref['frame_identity'] == expected
    assert evidence['baseline_event_position']['elapsed_us'] == expected * 1000
    assert row['baseline_priority'] == priority


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
def test_preceding_call_crossing_lookback_boundary(tmp_path, platform):
    lane = 'harmony' if platform == 'harmony' else 'aosp'
    calls = [(100, 'PrepareContent', 1.25, 1.495), (100, 'EndsAtBoundary', 1.26, 1.30)]
    result = execute(tmp_path, [frame(41, 1.5, .08, platform=lane)],
        [frame(901, 1.5, .006, platform=lane)], selected_platform=platform,
        target_calls=calls, baseline_calls=calls, application_name='com.example.app')
    _, row, _ = match_for(result, 41)
    for side in ('target', 'baseline'):
        points = {p['name']: p for p in row['anchor_evidence'][side]['rows']}
        assert points['PrepareContent']['start_ns'] == 1300000000
        assert points['PrepareContent']['end_ns'] == 1495000000
        assert 'EndsAtBoundary' not in points


def test_long_call_support_accounts_for_duration_and_end_gap(tmp_path):
    def compare(label, start, end):
        result = execute(tmp_path / label, [frame(41, 1.5, .08)], [frame(901, 1.5, .006)],
            target_calls=[(100, 'PrepareContent', 1.35, 1.495)],
            baseline_calls=[(100, 'PrepareContent', start, end)])
        _, row, _ = match_for(result, 41)
        return row['similarity_components'].get('preceding_call_support', 0)

    close = compare('same', 1.35, 1.495)
    assert close > compare('earlier', 1.31, 1.455) > 0
    assert close > compare('shorter', 1.45, 1.495) > 0
    assert compare('short', 1.494, 1.495) == 0


@pytest.mark.parametrize('platform', ['aosp', 'guest'])
def test_service_drift_preserves_the_other_ui_event_clock(tmp_path, platform):
    service = 'serviceCreate: CreateServiceData{className=com.example.app.MainService packageName=com.example.app}'
    def compare(path, extra):
        result = execute(path, [frame(41, 1.12, .08)], [frame(91, 1.14, .006)],
                         target_calls=[(100, 'ActivityResume', 1., 1.001)] + extra[:1],
                         baseline_calls=[(100, 'ActivityResume', 1., 1.001)] + extra[1:],
                         selected_platform=platform)
        _, row, ref = match_for(result, 41)
        assert ref['frame_identity'] == 91
        return row['similarity_components']['key_event_priority_weight']
    weight = compare(tmp_path/'resume', [])
    assert weight > 0
    assert compare(tmp_path/'mixed', [(100, service, 1.7, 1.701), (100, service, 1.2, 1.201)]) == weight


@pytest.mark.parametrize('platform', ['aosp', 'guest'])
def test_weak_service_timing_cannot_promote_unrelated_long_callback(tmp_path, platform):
    service = 'serviceCreate: CreateServiceData{className=com.example.app.MainService packageName=com.example.app}'
    calls = [(100, service, 1., 1.001)]
    paint = ('BuildCart', 'BindCart', 'PaintCart')
    result = execute(tmp_path, [frame(41, 1.111275, .08, paint)],
                     [frame(90, 1.150497, .005, paint), frame(91, 1.344477, .005, ('Other',))],
                     target_calls=calls, baseline_calls=calls, selected_platform=platform)
    _, row, ref = match_for(result, 41)
    assert {c['frame_id']: c['baseline_priority'] for c in row['preanalysis_candidates']} == {
        90: 'ordinary', 91: 'long_ordinary'}
    assert ref['frame_identity'] == 90


@pytest.mark.parametrize('platform', ['aosp', 'guest'])
def test_weak_callback_across_service_stays_eligible_without_status_bonus(tmp_path, platform):
    service = 'serviceCreate: CreateServiceData{className=com.example.app.MainService packageName=com.example.app}'
    calls = [(100, service, 1., 1.001)]
    paint = ('BuildCart', 'BindCart', 'PaintCart')
    result = execute(tmp_path, [frame(41, 1.111275, .08, paint)],
                     [frame(88, .89, .005, ('Other',)), frame(89, .989, .005, ('Other',)),
                      frame(90, 1.010, .005, ('Other',)), frame(91, 1.029, .005, paint)],
                     target_calls=calls, baseline_calls=calls, selected_platform=platform)
    _, row, ref = match_for(result, 41)
    assert {c['frame_id'] for c in row['preanalysis_candidates']} == {88, 89, 90, 91}
    assert ref['frame_identity'] == 91


def test_service_order_does_not_displace_comparable_jank(tmp_path):
    service = 'serviceCreate: CreateServiceData{token=android.os.BinderProxy@abc className=com.example.app.MainService packageName=com.example.app intent=null}'
    result = execute(tmp_path,
        [frame(41, 1.25, .20, ('BusinessPaint', 'GC: Wait For Completion Alloc'))],
        [frame(901, 1.05, .20, ('BusinessPaint',)),
         frame(902, 1.55, .005, ('BusinessPaint',))],
        target_calls=((100, service, 1.10, 1.11),),
        baseline_calls=((100, service.replace('@abc', '@def'), 1.40, 1.41),))
    _, row, reference = match_for(result, 41)
    assert reference['frame_identity'] == 901
    assert row['status'] == 'baseline_jank'
    assert row['selection_evidence']['scene_conflict'] == 0


def test_matching_quantity_kept_when_only_opposite_scene_candidate_exists(tmp_path):
    service = 'serviceCreate: CreateServiceData{token=token className=com.example.app.MainService packageName=com.example.app intent=null}'
    result = execute(tmp_path, [frame(41, 1.25, .20)], [frame(901, 1.05, .01)],
        target_calls=((100, service, 1.10, 1.11),),
        baseline_calls=((100, service, 1.40, 1.41),))
    matching, row, reference = match_for(result, 41)
    assert matching['counts']['unmatched'] == 0
    assert reference['frame_identity'] == 901
    assert row['correspondence_use'] == 'matched'


def test_radar_window_overlapping_previous_frame_locates_exact_vsync(tmp_path):
    result = execute(tmp_path,
        [frame(40, 1.10, .005),
         frame(41, 1.12, .01, ('BusinessPaint', 'jank_event_sync: jank_frames=8'))],
        [frame(901, 1.10, .005), frame(902, 1.12, .01)], mode='jank_event_sync')
    _, row, reference = match_for(result, 41)
    assert row.get('reason') != 'target_frame_not_located'
    assert reference is not None


def test_sdk_and_application_services_do_not_calibrate_callbacks(tmp_path):
    primary = 'serviceCreate: CreateServiceData{token=token className=com.example.app.PlayerService packageName=com.example.app intent=null}'
    sdk = 'serviceCreate: CreateServiceData{token=token className=com.vendor.sdk.Helper packageName=com.example.app intent=null}'
    result = execute(tmp_path,
        [frame(40, 1.12, .001), frame(41, 1.25, .20, ('BusinessPaint', 'GC: Wait For Completion Alloc'))],
        [frame(899, 1.42, .001), frame(901, 1.49, .005), frame(902, 1.55, .005)],
        target_calls=((100, primary, 1.10, 1.11), (100, sdk, 1.18, 1.19)),
        baseline_calls=((100, primary, 1.40, 1.41), (100, sdk, 1.48, 1.485)))
    _, row, reference = match_for(result, 41)
    assert reference['frame_identity'] == 901
    assert row['similarity_components']['key_event_priority_weight'] == 0
    assert row['selection_evidence']['scene_conflict'] == 0


def test_selected_pair_cannot_borrow_other_candidates_event_calibration(tmp_path):
    result = execute(tmp_path,
        [frame(39, 1., .001, ('ActivityResume',)), frame(40, 1.02, .001),
         frame(41, 1.9, .08, ('DistinctiveWork',))],
        [frame(899, 1., .001, ('ActivityResume',)), frame(900, 1.02, .001),
         frame(901, 1.91, .005, ('UnrelatedWork',)), frame(902, 2.01, .005, ('DistinctiveWork',))])
    matching, row, reference = match_for(result, 41)
    assert matching['counts']['unmatched'] == 0
    assert reference['frame_identity'] == 902
    assert row['matching_route'] == 'aligned'
    assert row['correspondence_use'] == 'matched'


def test_distant_anchor_is_context_for_reference_behavior(tmp_path):
    result = execute(tmp_path,
        [frame(39, 1., .001, ('ActivityResume',)), frame(40, 1.01, .001),
         frame(41, 2.8, .08, ('GenericPaint',))],
        [frame(899, 1., .001, ('ActivityResume',)), frame(900, 1.01, .001),
         frame(901, 2.81, .005, ('DifferentPaint',)), frame(902, 3.9, .005, ('GenericPaint',))],
        operation_window_basis='capture_envelope')
    matching, row, reference = match_for(result, 41)
    assert matching['counts']['unmatched'] == 0
    assert reference['frame_identity'] == 901
    assert row['correspondence_use'] == 'matched'
    evidence=row['selection_evidence']
    tail, = matching['drawing_stages'][0]['missing']
    assert (tail['side'], tail['signal'], tail['start_us']) == ('baseline','event_tail',3_100_000)
    assert evidence['reference_position_residual_us']==10_000
    assert evidence['reference_event_time_weight'] < 1e-6
    assert evidence['reference_position_band'] is None
    assert evidence['ranking_score'] == evidence['identity_score']


@pytest.mark.parametrize(('selected_platform', 'frame_platform', 'resume'), [
    ('aosp', 'aosp', 'ActivityResume'),
    ('guest', 'aosp', 'ActivityResume'),
    ('harmony', 'harmony', 'H:JsUIAbility::OnForeground'),
])
@pytest.mark.parametrize('by_event', [False, True], ids=['operation-progress', 'paired-event-time'])
def test_ambiguous_behavior_uses_position_for_reference(tmp_path, selected_platform, frame_platform, resume, by_event):
    def row(identity, start, duration, markers):
        return frame(identity, start, duration, markers, platform=frame_platform)

    events = ((100, resume, 1., 1.001),) if by_event else ()
    # Leave the key-event proximity window so the test reaches the fallback.
    target_start = 2.4 if by_event else 1.7
    result = execute(tmp_path,
        [row(40, 1.25, .005, ('OtherWork',)), row(41, target_start, .08, ('BusinessPaint',))],
        [row(900, 1.05, .005, ('OtherWork',)), row(901, target_start-.08, .005, ('BusinessPaint',)),
         row(902, target_start, .005, ('BusinessPaint',))],
        target_calls=events, baseline_calls=events,
        operation_window_basis='capture_envelope' if by_event else None,
        selected_platform=selected_platform, application_name='com.example.app')
    _, match, reference = match_for(result, 41)
    assert reference['frame_identity'] == 902
    assert match['matching_route'] == 'aligned'
    assert match['correspondence_use'] == 'matched'
    evidence = match['selection_evidence']['position_reference']
    assert evidence['near_behavior_candidates'] >= 2
    assert evidence['residual_us'] == pytest.approx(0.)
    residuals = [candidate['residual_us'] for candidate in evidence['alternatives']]
    assert any(delta > 0 for delta in residuals)
    assert residuals == sorted(residuals)
    assert match['selection_evidence']['ranking_score'] == match['selection_evidence']['identity_score']
    if by_event:
        assert evidence['basis'] == 'paired_event_time_or_progress'
    else:
        assert evidence['basis'] == 'trusted_operation_progress'
        assert evidence['target_progress'] == pytest.approx(evidence['baseline_progress'])


@pytest.mark.parametrize('selected_platform,frame_platform', [
    ('aosp', 'aosp'), ('guest', 'aosp'), ('harmony', 'harmony'),
])
def test_long_observed_frame_gap_supplies_preceding_behavior(tmp_path, selected_platform, frame_platform):
    result = execute(tmp_path,
        [frame(40, 1., .005, (), platform=frame_platform),
         frame(41, 1.75, .08, ('TargetOnly',), platform=frame_platform)],
        [frame(900, 1., .005, (), platform=frame_platform),
         frame(901, 1.1, .005, (), platform=frame_platform),
         frame(902, 1.85, .005, ('BaselineOnly',), platform=frame_platform)],
        target_calls=((100, 'AcrossPreviousFrameEnd', .98, 1.07),
                      (100, 'BusinessGapMarker', 1.46, 1.47)),
        baseline_calls=((100, 'AcrossPreviousFrameEnd', 1.08, 1.17),
                        (100, 'BusinessGapMarker', 1.56, 1.57)),
        selected_platform=selected_platform, operation_window_basis='capture_envelope',
        application_name='com.example.app')
    _, row, reference = match_for(result, 41)
    assert reference['frame_identity'] == 902
    assert row['selection_evidence']['identity_score'] > 0
    for side, previous_end in [('target', 1005000000), ('baseline', 1105000000)]:
        points = {point['name']: point for point in row['anchor_evidence'][side]['rows']}
        assert points['BusinessGapMarker']['relation'] == 'preceding'
        assert points['AcrossPreviousFrameEnd']['start_ns'] == previous_end


@pytest.mark.parametrize('selected_platform,frame_platform', [
    ('aosp', 'aosp'), ('guest', 'aosp'), ('harmony', 'harmony'),
])
def test_preceding_burst_supports_pair_beyond_local_context(tmp_path, selected_platform, frame_platform):
    def burst(start):
        return tuple((100, name, start + delta, start + delta + .001)
                     for name, delta in [('LoadMetadata', 0), ('ReadPayload', .003), ('CacheDecoded', .006)])

    result = execute(tmp_path,
        [frame(40, 1.32, .005, (), platform=frame_platform),
         frame(41, 1.45, .08, ('TargetOnly',), platform=frame_platform)],
        [frame(901, .98, .005, ('OtherOnly',), platform=frame_platform),
         frame(902, 1.48, .005, ('OtherOnly',), platform=frame_platform)],
        target_calls=burst(1.08), baseline_calls=burst(1.1),
        selected_platform=selected_platform, operation_window_basis='capture_envelope',
        application_name='com.example.app')
    _, row, reference = match_for(result, 41)
    evidence = row['selection_evidence']['preceding_burst']
    assert reference['frame_identity'] == 902
    assert evidence['shared_point_count'] == 3
    assert set(evidence['shared_points']) == {'LoadMetadata', 'ReadPayload', 'CacheDecoded'}
    assert evidence['target_start_ns'] == 1080000000
    assert row['selection_evidence']['identity_score'] > evidence['local_identity_score']
    assert row['correspondence_use'] == 'matched'


def test_system_window_does_not_borrow_app_bind_first_frame(tmp_path):
    first = ('VRI[lite]-relayoutWindow#first=true', 'draw-VRI[lite]')
    redraw = ('draw-VRI[lite]',)
    result = execute(tmp_path,
        [frame(1, .9, .001), frame(41, 1.25, .14, first, tid=200, name='ll.splashscreen')],
        [frame(2, .9, .001), frame(901, 1.10, .11, first, tid=300, name='ll.splashscreen'),
         frame(902, 1.30, .001, redraw, tid=300, name='ll.splashscreen')],
        target_calls=((100, 'bindApplication', 1.10, 1.11),),
        baseline_calls=((100, 'bindApplication', 1.15, 1.16),))
    # Shell splash screens are excluded at application-frame admission.
    matching = result['analysis']['comparison_contract']['frame_matching']
    assert not result['analysis']['metrics']
    assert not matching['rows'] and not matching['baseline_references']


@pytest.mark.parametrize('duration', [.001, .005])
def test_window_phase_conflict_needs_comparable_duration(tmp_path, duration):
    result = execute(tmp_path,
        [frame(41, 1.25, .08, ('VRI[lite]-relayoutWindow#first=true',))],
        [frame(901, 1.25, duration, ('draw-VRI[lite]',))])
    matching, row, reference = match_for(result, 41)
    if duration == .001:
        assert reference is None and matching['counts']['unmatched'] == 1
        assert row['sub_reason'] == 'event_position_mismatch'
        return
    assert matching['counts']['unmatched'] == 0
    assert reference['frame_identity'] == 901
    assert row['correspondence_use'] == 'matched'
    assert row['quality'] == 'low'


def test_explicit_app_dispatcher_channel_keeps_cross_process_input_anchor(tmp_path):
    result = execute(tmp_path,
        [frame(40, .9, .001), frame(41, 1.25, .08, ('TargetPaint',))],
        [frame(899, .9, .001), frame(900, .91, .001, tid=200, name='InputDispatcher'),
         frame(901, 1.25, .005, ('NormalPaint',)), frame(902, 1.5, .02, ('TargetPaint',))],
        target_calls=((100, 'ACTION_DOWN', 1.10, 1.1001), (100, 'ACTION_UP', 1.101, 1.1011)),
        baseline_calls=((200, 'publishMotionEvent(inputChannel=com.example.app, action=0)', 1.10, 1.1001),
                        (200, 'publishMotionEvent(inputChannel=com.example.app, action=1)', 1.101, 1.1011)),
        application_name='com.example.app')
    _, row, reference = match_for(result, 41)
    # The dispatcher still supplies the same anchor. Only 902 paints the target work.
    assert reference['frame_identity'] == 902
    evidence = row['selection_evidence']
    assert evidence['target_event_position']['before_id'] == evidence['baseline_event_position']['before_id'] > 0
    assert evidence['target_event_position']['elapsed_us'] == 149000
    assert evidence['baseline_event_position']['elapsed_us'] == 399000


@pytest.mark.parametrize('window',['DocumentWindow','PlayerWindow'])
@pytest.mark.parametrize('extra',[(),('inflate','ImageDecoder#decodeDrawable','GC: Wait For Completion Alloc')])
@pytest.mark.parametrize('near_phase_known',[True,False])
def test_reference_prefers_relayout_scene_over_nearer_ordinary_draw(tmp_path,window,extra,near_phase_known):
    relayout=(f'VRI[{window}]-relayoutWindow#first=false/params=true',f'draw-VRI[{window}]')
    result=execute(tmp_path,
        [frame(39,1.,.001,('ActivityResume',)),frame(40,1.01,.001),frame(41,2.8,.08,relayout+extra)],
        [frame(899,1.,.001,('ActivityResume',)),frame(900,1.01,.001),
         frame(901,2.5,.005,relayout),frame(902,2.81,.005,(f'draw-VRI[{window}]',) if near_phase_known else ('AnimationOnly',))],
        operation_window_basis='capture_envelope')
    matching,row,reference=match_for(result,41)
    assert matching['counts']['unmatched']==0 and reference['frame_identity']==901
    scope=reference['scope']
    assert scope['do_frame_end_ns']-scope['do_frame_start_ns']==5_000_000
    assert row['selection_evidence']['target_window_phase']=='relayout'
    assert row['selection_evidence']['baseline_window_phase']=='relayout'
    assert row['selection_evidence']['window_phase_support']==1
    assert row['correspondence_use']=='matched'


@pytest.mark.parametrize('markers',[('draw-VRI[Document]',),('AnimationOnly',)])
def test_relayout_phase_is_preference_not_candidate_gate(tmp_path,markers):
    result=execute(tmp_path,
        [frame(41,2.8,.08,('VRI[Document]-relayoutWindow#first=false','draw-VRI[Document]'))],
        [frame(901,2.81,.005,markers)])
    matching,row,reference=match_for(result,41)
    assert matching['counts']['unmatched']==0 and reference['frame_identity']==901
    assert (row['selection_evidence']['scene_conflict']>0)==(markers==('draw-VRI[Document]',))


def test_global_count_precedes_relayout_stage_agreement(tmp_path):
    relayout=('VRI[Document]-relayoutWindow#first=false','draw-VRI[Document]')
    redraw=('draw-VRI[Document]',)
    result=execute(tmp_path,[frame(41,2.8,.08,relayout),frame(42,3.1,.08,redraw)],
        [frame(901,2.81,.005,redraw),frame(902,3.,.005,relayout)])
    matching=result['analysis']['comparison_contract']['frame_matching']
    assert matching['counts']['unmatched']==0 and len(matching['baseline_references'])==2
    assert match_for(result,41)[2]['frame_identity']==901
    assert match_for(result,42)[2]['frame_identity']==902


def test_same_relayout_phase_keeps_admitted_nearby_candidate(tmp_path):
    relayout=('VRI[Document]-relayoutWindow#first=false','draw-VRI[Document]')
    result=execute(tmp_path,
        [frame(39,1.,.001,('ActivityResume',)),frame(40,1.01,.001),
         frame(41,2.8,.08,relayout+('DistinctiveWork',))],
        [frame(899,1.,.001,('ActivityResume',)),frame(900,1.01,.001),
         frame(901,2.81,.005,relayout),frame(902,3.8,.02,relayout+('DistinctiveWork',))],
        operation_window_basis='capture_envelope')
    matching,row,ref=match_for(result,41)
    tail, = matching['drawing_stages'][0]['missing']
    assert (tail['side'], tail['signal'], tail['start_us']) == ('baseline','event_tail',3_000_000)
    assert ref['frame_identity']==901
    assert [c['frame_id'] for c in row['preanalysis_candidates']]==[901]
