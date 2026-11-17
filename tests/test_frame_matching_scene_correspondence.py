"""Scene correspondence survives new work and radar evidence-window overlap."""
from test_native_frame_matching_m02 import actual_m02_candidate, isolated_marker_history
from test_native_cleanup_matching_sync import execute, frame, match_for


def test_service_scene_selects_normal_baseline_after_corresponding_creation(tmp_path):
    service = 'serviceCreate: CreateServiceData{token=android.os.BinderProxy@abc className=com.example.app.MainService packageName=com.example.app intent=null}'
    result = execute(tmp_path,
        [frame(41, 1.25, .20, ('BusinessPaint', 'GC: Wait For Completion Alloc'))],
        [frame(901, 1.05, .20, ('BusinessPaint',)),
         frame(902, 1.55, .005, ('BusinessPaint',))],
        target_calls=((100, service, 1.10, 1.11),),
        baseline_calls=((100, service.replace('@abc', '@def'), 1.40, 1.41),))
    _, _, reference = match_for(result, 41)
    assert reference['frame_identity'] == 902


def test_matching_quantity_kept_when_only_opposite_scene_candidate_exists(tmp_path):
    service = 'serviceCreate: CreateServiceData{token=token className=com.example.app.MainService packageName=com.example.app intent=null}'
    result = execute(tmp_path, [frame(41, 1.25, .20)], [frame(901, 1.05, .01)],
        target_calls=((100, service, 1.10, 1.11),),
        baseline_calls=((100, service, 1.40, 1.41),))
    matching, row, reference = match_for(result, 41)
    assert matching['counts']['unmatched'] == 0
    assert reference['frame_identity'] == 901
    assert row['correspondence_use'] == 'reference_only'


def test_radar_window_overlapping_previous_frame_locates_exact_vsync(tmp_path):
    result = execute(tmp_path,
        [frame(40, 1.10, .005),
         frame(41, 1.12, .01, ('BusinessPaint', 'jank_event_sync: jank_frames=8'))],
        [frame(901, 1.10, .005), frame(902, 1.12, .01)], mode='jank_event_sync')
    _, row, reference = match_for(result, 41)
    assert row.get('reason') != 'target_frame_not_located'
    assert reference is not None


def test_sdk_service_interleaving_does_not_replace_application_scene_time(tmp_path):
    primary = 'serviceCreate: CreateServiceData{token=token className=com.example.app.PlayerService packageName=com.example.app intent=null}'
    sdk = 'serviceCreate: CreateServiceData{token=token className=com.vendor.sdk.Helper packageName=com.example.app intent=null}'
    result = execute(tmp_path,
        [frame(40, 1.12, .001), frame(41, 1.25, .20, ('BusinessPaint', 'GC: Wait For Completion Alloc'))],
        [frame(899, 1.42, .001), frame(901, 1.49, .005), frame(902, 1.55, .005)],
        target_calls=((100, primary, 1.10, 1.11), (100, sdk, 1.18, 1.19)),
        baseline_calls=((100, primary, 1.40, 1.41), (100, sdk, 1.48, 1.485)))
    _, row, reference = match_for(result, 41)
    assert reference['frame_identity'] == 902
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
    assert row['matching_route'] == 'strict'
    assert row['correspondence_use'] == 'reference_only'
