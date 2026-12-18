"""Intentional /5 policy changes through raw ftrace -> production C++ unit."""
import pytest

from test_native_frame_matching_m02 import (
    actual_m02_candidate, isolated_marker_history, one_pair, run_raw,
)


def test_disjoint_jank_yields_to_ordinary_even_in_longest_fallback(tmp_path):
    _, _, document = one_pair(tmp_path,
        target=[(41, 1., .08, ('TargetOnly',))],
        baseline=[(901, 1., .01, ('ShortOnly',)),
                  (902, 1.5, .2, ('LongOnly',))])
    row, = document['rows']
    assert row['status'] == 'baseline_normal'
    assert row['baseline_frame_ref']['start_ns'] == 1000000000
    assert row['similarity_components']['identity_score'] == 0
    assert row['match_basis'] == 'longest_baseline_fallback'
    method = document['matching_audit']['groups'][0]['algorithm_detail']
    assert method['minimum_similarity'] == 0
    assert method['assignment_policy'] == 'compatible_jank_then_radar_normal_then_long_ordinary_then_ordinary_then_evidence'
    assert not document['matching_audit']['unmatched_evidence']


@pytest.mark.parametrize('operations', [False, True])
def test_one_unrelated_candidate_still_matches(tmp_path, operations):
    _, _, document = one_pair(tmp_path, operations=operations,
        target=[(41, 1., .08, ('TargetOnly',))],
        baseline=[(901, 1., .01, ('BaselineOnly',))])
    assert document['counts'] == dict(baseline_jank=0, baseline_normal=1, unmatched=0)
    assert len(document['baseline_references']) == 1


@pytest.mark.parametrize('work',['TargetOnly','BaselineOnly'])
def test_uncalibrated_equal_scores_do_not_prefer_longest_reference(tmp_path,work):
    # Reference selection uses behavior/position; duration is not identity.
    _, _, document = run_raw(tmp_path, [
        ('target', 'target', [(41, 1., .08, (work,))]),
        ('baseline-short', 'baseline', [(901, 1., .064, ('BaselineOnly',))]),
        ('baseline-long', 'baseline', [(902, 1., .1, ('BaselineOnly',))]),
    ], operations=True)
    row, = document['rows']
    if work=='TargetOnly':
        assert row['status']=='unmatched'
        assert not document['baseline_references']
        return
    assert row['status'] == 'baseline_jank'
    assert row['baseline_frame_ref']['source_id'] == 'baseline-short'
    assert row['baseline_frame_ref']['end_ns'] - row['baseline_frame_ref']['start_ns'] == 64000000
    assert row['correspondence_use'] == 'reference_only'
    assert document['counts']['unmatched'] == 0


def test_exact_equal_candidates_are_deterministic_and_not_rejected(tmp_path):
    _, _, document = run_raw(tmp_path, [
        ('target', 'target', [(41, 1., .08, ('TargetOnly',))]),
        ('baseline-a', 'baseline', [(901, 1., .01, ('BaselineOnly',))]),
        ('baseline-b', 'baseline', [(902, 1., .01, ('BaselineOnly',))]),
    ], operations=True)
    row, = document['rows']
    assert row['status'] == 'baseline_normal'
    assert row['ambiguous'] is True  # informational, never a rejection gate
    assert document['counts']['unmatched'] == 0


@pytest.mark.parametrize('work',['BaselineB','TargetB'])
def test_longest_fallback_does_not_starve_later_target(tmp_path,work):
    _, _, document = one_pair(tmp_path, operations=True,
        target=[(41, 1., .08, ('TargetA',)), (42, 1.4, .08, ('TargetB',))],
        baseline=[(901, 1., .01, ('BaselineA',)), (902, 1.4, .2, (work,))])
    if work=='BaselineB':
        assert document['counts']==dict(baseline_jank=0,baseline_normal=1,unmatched=1)
        return
    assert document['counts'] == dict(baseline_jank=1, baseline_normal=1, unmatched=0)
    pairs = [(r['target_frame_ref']['start_ns'], r['baseline_frame_ref']['start_ns'])
             for r in document['rows']]
    assert pairs == [(1000000000, 1000000000), (1400000000, 1400000000)]
    assert len({r['baseline_observation_id'] for r in document['rows']}) == 2


def test_missing_swipe_calibration_is_reference_only(tmp_path):
    swipe = ('ACTION_DOWN', 'ACTION_MOVE', 'ACTION_UP')
    _, _, document = one_pair(tmp_path, operations=True,
        target=[(1, .95, .001, swipe), (41, 1., .08, ('TargetA',)),
                (2, 1.2, .001, swipe), (42, 1.25, .08, ('TargetB',)),
                (3, 1.5, .001, swipe), (43, 1.55, .08, ('TargetC',))],
        baseline=[(900, .95, .001, swipe), (901, 1., .01, ('BaselineA',)),
                  (902, 1.25, .01, ('BaselineB',)), (903, 1.55, .01, ('BaselineC',))])
    assert document['counts'] == dict(baseline_jank=0, baseline_normal=3, unmatched=0)
    assert all(r['matching_route'] == 'aligned' for r in document['rows'])
    strict = [r for r in document['rows'] if r['correspondence_use'] == 'matched']
    references = [r for r in document['rows'] if r['correspondence_use'] == 'reference_only']
    assert len(strict) == 1 and strict[0]['selection_tier'] == 'key_event_first_frame'
    assert len(references) == 2
    assert all(r['correspondence_use'] == 'reference_only' for r in references)


def test_missing_input_capture_is_not_proof_of_failed_execution(tmp_path):
    _, _, document = one_pair(tmp_path, operations=True,
        target=[(1, .95, .001, ('ACTION_DOWN', 'ACTION_MOVE', 'ACTION_UP')),
                (41, 1., .08, ('TargetOnly',))],
        baseline=[(901, 1., .01, ('BaselineOnly',))])
    assert document['counts']['baseline_normal'] == 1
    assert document['counts']['unmatched'] == 0


def test_different_operation_still_does_not_match(tmp_path):
    _, _, document = one_pair(tmp_path, operations='wrong')
    assert document['counts']['unmatched'] == 1
    assert document['rows'][0]['sub_reason'] == 'no_same_operation_baseline'


def test_low_score_population_keeps_all_possible_pairs(tmp_path):
    count = 64
    _, _, document = one_pair(tmp_path,
        target=[(41 + i, 1. + i * .1, .08, ('TargetOnly',)) for i in range(count)],
        baseline=[(901 + i, 1. + i * .1, .005 + i * .0001, ('BaselineOnly',))
                  for i in range(count)])
    assert document['counts'] == dict(baseline_jank=0, baseline_normal=count, unmatched=0)
    assert len({r['baseline_observation_id'] for r in document['rows']}) == count


@pytest.mark.parametrize('operation_name', ['open_panel', 'refresh_list', 'edit_item', 'custom_action'])
def test_missing_later_operation_instances_is_not_specific_to_swipes(tmp_path, operation_name):
    from perfsage import native_unit
    from test_native_frame_matching_m02 import _config, _source, _trace, _request, digest
    sources = []
    scopes = []
    for side, frames in [
        ('target', [(41, 1., .08, ('TargetA',)), (42, 1.4, .08, ('TargetB',)),
                    (43, 1.8, .08, ('TargetC',))]),
        ('baseline', [(901, 1., .01, ('BaselineA',))]),
    ]:
        path = tmp_path / (side + '.ftrace')
        _trace(path, frames)
        sources.append(_source(side, path, side=side, sha256=digest(path)))
        for index in range(3 if side == 'target' else 1):
            start = 900000 + index * 400000
            scopes.append(dict(source_id=side, side=side, application_name='com.example.app',
                test_case_name='case', test_case_execution_id='A', operation_index=index + 1,
                operation_name=operation_name, start_us=start, end_us=start + 300000,
                time_domain='trace'))
    config = _config('frame_duration')
    config['frame_platform'] = 'aosp'
    manifest = dict(run_id='generic-operation', config=config, sources=sources, metrics=[],
                    local_scopes=scopes, comparison_context={})
    request = _request(manifest, 'generic-operation', 'generic-operation',
                       native_unit.implementation_identity())
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path / 'facts' / source['source_id']))
                               for source in sources]
    result = native_unit.execute(request)['analysis']['comparison_contract']['frame_matching']
    assert result['counts'] == dict(baseline_jank=0, baseline_normal=1, unmatched=2)
    matched = [r for r in result['rows'] if r['status'] != 'unmatched']
    assert len(matched) == 1 and matched[0]['target_frame_ref']['start_ns'] == 1000000000
    # Later steps share the same named pool. Only the first target can use its sole frame.
    assert all(r['sub_reason'] == 'baseline_candidates_occupied' and '不能重复使用' in r['reason_summary']
               for r in result['rows'] if r['status'] == 'unmatched')
