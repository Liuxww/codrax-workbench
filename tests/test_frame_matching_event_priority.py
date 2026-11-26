"""A key event's one-second boundary must not abruptly reverse correspondence."""
import pytest
from test_native_frame_matching_m02 import actual_m02_candidate,isolated_marker_history
from test_native_cleanup_matching_sync import execute,frame,match_for


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
def test_first_event_frame_uses_current_overlapping_operation(tmp_path, platform):
    frame_platform = 'harmony' if platform == 'harmony' else 'aosp'
    event = 'H:JsUIAbility::OnForeground' if platform == 'harmony' else 'ActivityResume'
    result = execute(tmp_path,
        [frame(40, 1.01, .06, platform=frame_platform), frame(41, 1.35, .004, platform=frame_platform)],
        [frame(90, 1.09, .004, platform=frame_platform), frame(91, 1.25, .004, platform=frame_platform)],
        target_calls=[(100, event, .99, .991)], baseline_calls=[(100, event, 1.08, 1.081)],
        operation_windows=[(1, 850000, 1200000), (2, 1050000, 1400000)],
        selected_platform=platform, application_name='com.example.app')
    _, row, reference = match_for(result, 40)
    assert reference['frame_identity'] == 90
    assert reference['scope']['operation_index'] == 1
    assert row['selection_tier'] == 'key_event_first_frame'
    assert [candidate['frame_id'] for candidate in row['preanalysis_candidates']] == [90]


def test_previous_operation_event_cannot_promote_first_frame(tmp_path):
    result = execute(tmp_path,
        [frame(40, 1.15, .06), frame(41, 1.42, .004)],
        [frame(90, 1.15, .004), frame(91, 1.42, .004)],
        target_calls=[(100, 'ActivityResume', 1.09, 1.091)],
        baseline_calls=[(100, 'ActivityResume', 1.09, 1.091)],
        operation_windows=[(1, 850000, 1100000), (2, 1100000, 1500000)],
        application_name='com.example.app')
    _, row, reference = match_for(result, 40)
    assert reference['scope']['operation_index'] == 2
    assert row['selection_tier'] != 'key_event_first_frame'


def test_equal_baseline_windows_share_candidate_without_duplicate_assignment(tmp_path):
    result = execute(tmp_path,
        [frame(40, 1.01, .06), frame(41, 1.25, .06)], [frame(90, 1.09, .004)],
        target_calls=[(100, 'ActivityResume', .99, .991)],
        baseline_calls=[(100, 'ActivityResume', 1.08, 1.081)],
        operation_windows={'target': [(1, 850000, 1200000), (2, 1050000, 1400000)],
                           'baseline': [(1, 850000, 1400000), (2, 850000, 1400000)]},
        application_name='com.example.app')
    matching, row, reference = match_for(result, 40)
    assert matching['counts'] == dict(baseline_jank=0, baseline_normal=1, unmatched=1)
    assert row['selection_tier'] == 'key_event_first_frame'
    assert reference['scope']['operation_index'] == 1
    assert reference['operation_alignment']['status'] == 'matched'


def test_frame_crossing_operation_end_cannot_get_first_frame_tier(tmp_path):
    result = execute(tmp_path,
        [frame(40, 1.12, .12)], [frame(90, 1.12, .01)],
        target_calls=[(100, 'ActivityResume', 1.10, 1.101)],
        baseline_calls=[(100, 'ActivityResume', 1.10, 1.101)],
        operation_windows=[(1, 850000, 1200000), (2, 1200000, 1400000)],
        application_name='com.example.app')
    _, row, _ = match_for(result, 40)
    assert row['selection_tier'] != 'key_event_first_frame'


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


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
@pytest.mark.parametrize('click,after_click,baseline_click_frame', [
    (1.094, 1.12, 91), (1.106, 1.145, 92),
])
def test_repeated_click_ambiguity_ends_at_next_paired_event(
        tmp_path, platform, click, after_click, baseline_click_frame):
    harmony = platform == 'harmony'
    frame_platform = 'harmony' if harmony else 'aosp'
    start = 'H:JsUIAbility::OnStart' if harmony else 'ActivityStart'
    resume = 'H:JsUIAbility::OnForeground' if harmony else 'ActivityResume'
    down, up = ('DispatchTouchEvent type:0', 'DispatchTouchEvent type:1') if harmony else ('ACTION_DOWN', 'ACTION_UP')

    def calls(clicks):
        events = [(100, start, .94, .941), (100, resume, 1.32, 1.321)]
        for stamp in clicks:
            events.extend([(100, down, stamp-.006, stamp-.005), (100, up, stamp, stamp+.001)])
        return events

    result = execute(tmp_path,
        [frame(40, .92, .004, (), platform=frame_platform),
         frame(41, after_click, .06, ('ClickWork',), platform=frame_platform),
         frame(42, 1.34, .08, ('AfterResumeWork',), platform=frame_platform)],
        [frame(90, .92, .004, (), platform=frame_platform),
         frame(91, 1.035, .004, ('ClickWork',), platform=frame_platform),
         frame(92, 1.235, .004, ('ClickWork',), platform=frame_platform),
         frame(93, 1.34, .004, ('AfterResumeWork',), platform=frame_platform)],
        target_calls=calls([click]), baseline_calls=calls([1., 1.2]),
        selected_platform=platform, application_name='com.example.app')

    _, after_b, b_ref = match_for(result, 41)
    _, after_c, c_ref = match_for(result, 42)
    assert b_ref['frame_identity'] == baseline_click_frame
    assert c_ref['frame_identity'] == 93
    assert after_b['matching_route'] == after_c['matching_route'] == 'aligned'
    assert after_b['correspondence_use'] == 'reference_only'
    assert after_c['correspondence_use'] == 'matched'
    for row in (after_b, after_c):
        ranked = row['preanalysis_candidates']
        assert 1 <= len(ranked) <= 5
        assert [item['rank'] for item in ranked] == list(range(1, len(ranked) + 1))
        assert all(item['side'] == 'baseline' and item['thread_id'] == 100 for item in ranked)
    for side in ('target', 'baseline'):
        field = side + '_event_position'
        assert after_b['selection_evidence'][field]['before_id'] == 2
        assert after_b['selection_evidence'][field]['before_ambiguous']
        assert after_c['selection_evidence'][field]['before_id'] == 3
        assert after_c['selection_evidence'][field]['elapsed_us'] == 20_000
        assert 'before_ambiguous' not in after_c['selection_evidence'][field]
