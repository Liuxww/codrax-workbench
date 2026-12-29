"""Unified event alignment preserves candidate capacity and report admission."""
import pytest

from test_native_cleanup_matching_sync import execute, frame, match_for, write_trace


def test_selected_baseline_without_window_stays_paired_but_unmeasured(tmp_path):
    result = execute(tmp_path, [frame(41, 1.5, .08)],
                     [frame(901, 1.5, .01), frame(902, 1.8, .2, ('Other',))], frame_cards=True)
    matching, row, reference = match_for(result, 41)
    assert row['matching_route'] == 'aligned'
    assert row['correspondence_use'] == 'matched'
    assert reference['frame_identity'] == 901
    finding = next(f for f in result['analysis']['findings']
                   if f['observation_id'] == row['target_observation_id'])
    assert finding['comparison']['status'] == 'paired'
    assert finding['scope']['frame_window_status'] == 'unavailable'
    assert 'frame_attribution_difference' not in finding
    assert matching['route_counts'] == dict(aligned=1, unmatched=0)


def test_calibrated_first_frame_is_strict(tmp_path):
    result = execute(tmp_path,
        [frame(39, 1., .001, ('ActivityResume',)), frame(41, 1.01, .15, ('TargetOnly',))],
        [frame(899, 1., .001, ('ActivityResume',)), frame(901, 1.01, .005, ('FirstOnly',)),
         frame(902, 1.3, .2, ('LongestOnly',))])
    _, row, reference = match_for(result, 41)
    assert row['matching_route'] == 'aligned'
    assert reference['frame_identity'] == 901
    assert row['selection_tier'] == 'key_event_first_frame'


def test_reference_capacity_exhaustion_does_not_reuse_baseline(tmp_path):
    result = execute(tmp_path,
        [frame(41, 1.5, .08), frame(42, 1.8, .08)], [frame(901, 1.5, .01)])
    matching = result['analysis']['comparison_contract']['frame_matching']
    assert len(matching['rows']) == 2
    matched=[row for row in matching['rows'] if row['status']!='unmatched']
    assert len(matched)==1 and matching['counts']['unmatched']==1
    assert all(row['matching_route'] == 'aligned' and row['correspondence_use'] == 'matched' for row in matched)
    assert len({row['baseline_observation_id'] for row in matched}) == 1
    assert len(matching['baseline_references']) == 1


def test_batch_reference_queries_one_unique_baseline(tmp_path):
    result = execute(tmp_path,
        [frame(41 + i, 1. + i * .11, .08) for i in range(24)],
        [frame(901, 1., .01)])
    matching = result['analysis']['comparison_contract']['frame_matching']
    assert matching['route_counts'] == dict(aligned=1, unmatched=23)
    assert len(matching['baseline_references']) == 1
    references = [finding for finding in result['analysis']['findings']
                  if finding.get('metric_kind') == 'jank_reference']
    assert len(references) == 1


def test_unmarked_radar_baseline_is_normal(tmp_path):
    result = execute(tmp_path,
        [frame(41, 1.5, .01, ('BusinessPaint', 'jank_event_sync: jank_frames=8'))],
        [frame(901, 1.5, .01, ('BusinessPaint',))], mode='jank_event_sync')
    matching, row, reference = match_for(result, 41)
    assert row['status'] == 'baseline_normal'
    assert reference is not None
    assert len(matching['baseline_references']) == 1


def test_no_same_operation_is_not_referenced(tmp_path):
    result = execute(tmp_path, [frame(41, 1.5, .08)], [frame(901, 1.5, .01)],
                     baseline_operation='different')
    _, row, reference = match_for(result, 41)
    assert row['status'] == 'unmatched'
    assert reference is None


def test_missing_events_on_baseline_allow_reference(tmp_path):
    result = execute(tmp_path,
        [frame(39, 1., .001, ('ActivityResume',)), frame(41, 1.5, .08)],
        [frame(901, 1.5, .01)])
    _, row, _ = match_for(result, 41)
    assert row['matching_route'] == 'aligned'
    assert row['correspondence_use'] == 'matched'


@pytest.mark.parametrize('windowed', [False, True])
def test_fallback_keeps_existing_feature_demand(tmp_path, windowed):
    result = execute(tmp_path, [frame(41, 1.5, .08)],
        [frame(901, 1.5, .01), frame(902, 1.8, .2),
         frame(903, 2.1, .1, tid=200, name='UnrelatedWorker')], windowed=windowed)
    matching, _, _ = match_for(result, 41)
    scope = matching['matching_audit']['population']['matching_feature_scope']
    assert scope['candidate_frames'] == 3
    assert scope['threads'] == 2
    assert scope['anomaly_discovery_preserved'] is True


def test_capacity_shortage_keeps_one_to_one_assignment(tmp_path):
    result = execute(tmp_path,
        [frame(39, 1., .001, ('ActivityResume',)),
         frame(41, 1.01, .08), frame(42, 1.1, .08), frame(43, 1.19, .08)],
        [frame(899, 1., .001, ('ActivityResume',)), frame(901, 1.01, .01)])
    matching = result['analysis']['comparison_contract']['frame_matching']
    assert any(row['status'] == 'unmatched' for row in matching['rows'])
    paired = [row for row in matching['rows'] if row['status'] != 'unmatched']
    assert all(row['matching_route'] == 'aligned' for row in paired)
    assert len({row['baseline_observation_id'] for row in paired}) == len(paired)


def test_aligned_first_frame_is_preserved_in_group_assignment(tmp_path):
    result = execute(tmp_path,
        [frame(41, .9, .08), frame(39, 2.5, .001, ('ActivityResume',)),
         frame(42, 2.51, .08)],
        [frame(899, 2.5, .001, ('ActivityResume',)), frame(901, 2.51, .01)])
    matching = result['analysis']['comparison_contract']['frame_matching']
    assert all(row['matching_route'] == 'aligned' for row in matching['rows'])
    strict = next(row for row in matching['rows'] if row['correspondence_use'] == 'matched')
    references = {row['observation_id']: row for row in matching['baseline_references']}
    assert references[strict['baseline_observation_id']]['frame_identity'] == 901


def cross_execution(tmp_path, *, admit_baseline):
    import hashlib
    from perfsage import native_unit
    from perfsage.vnext.native_execution import _request
    from test_native_parallel_1_sources_scopes import _config, _source
    sources, scopes = [], []
    captures = [('target-A', 'target', 'A', 41, .08),
                ('baseline-B', 'baseline', 'B', 901, .01)]
    if admit_baseline:
        captures.append(('target-B', 'target', 'B', 42, .08))
    for sid, side, execution, identity, duration in captures:
        path = tmp_path / sid / 'capture.ftrace'
        write_trace(path, [frame(identity, 1.5, duration)])
        source = _source(sid, path, side=side, platform='all',
                         test_case_name='case', test_case_execution_id=execution)
        source['sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
        sources.append(source)
        scopes.append(dict(source_id=sid, side=side, application_name='shared.app',
            test_case_name='case', test_case_execution_id=execution, operation_index=1,
            operation_name='open', start_us=800000, end_us=4000000, time_domain='trace'))
    config = _config('frame_duration')
    config['frame_platform'] = 'all'
    config['jank_detection']['frame_duration_ms'] = 50
    manifest = dict(run_id='cross-reference', config=config, sources=sources,
                    metrics=[], local_scopes=scopes, comparison_context={})
    request = _request(manifest, 'cross-reference', 'cross-reference', native_unit.implementation_identity())
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path / 'facts' / source['source_id']))
                               for source in sources]
    return native_unit.execute(request)


@pytest.mark.parametrize('admit_baseline', [False, True])
def test_cross_execution_never_borrows_a_frame_even_if_already_admitted(tmp_path, admit_baseline):
    result = cross_execution(tmp_path, admit_baseline=admit_baseline)
    matching = result['analysis']['comparison_contract']['frame_matching']
    targets = {f['observation_id']: f for f in result['analysis']['findings']}
    row = next(row for row in matching['rows']
               if targets[row['target_observation_id']]['source_id'] == 'target-A')
    demand = matching['matching_audit']['population']['matching_feature_scope']
    assert demand['candidate_frames'] == (3 if admit_baseline else 1)
    assert row['status'] == 'unmatched'
    assert not row.get('baseline_observation_id')
    if admit_baseline:
        # B may use its own baseline; A must not consume or reuse it.
        assert len(matching['baseline_references']) == 1
    else:assert matching['baseline_references']==[]


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
def test_missing_baseline_operation_preserves_target_without_claiming_a_new_frame(tmp_path, platform):
    lane = 'harmony' if platform == 'harmony' else 'aosp'
    result = execute(tmp_path,
        [frame(40, 1., .008, platform=lane), frame(41, 1.5, .08, platform=lane)],
        [frame(900, 1., .008, platform=lane), frame(901, 1.5, .01, platform=lane)],
        selected_platform=platform, baseline_operation='close', frame_cards=True)
    matching, match, baseline = match_for(result, 41)
    assert match['status'] == 'unmatched' and baseline is None
    assert match['comparison_exclusion'] == 'missing_operation'
    assert matching['counts']['unmatched'] == 0
    assert matching['comparison_exclusions'] == {'missing_operation': 1}
    target = next(f for f in result['analysis']['findings']
                  if f['observation_id'] == match['target_observation_id'])
    ledger = target['frame_attribution']
    # AOSP/guest cover the interval from the preceding callback end (1.008)
    # to this end (1.580). Harmony covers the callback from 1.500 to 1.580.
    duration = 80_000 if platform == 'harmony' else 572_000
    assert ledger['duration_us'] == ledger['totals_us']['load'] == duration
    assert ledger['breakdown_us']['load']['main'] == duration
    assert target['comparison']['frame_match']['comparison_exclusion'] == 'missing_operation'
    assert not target.get('frame_attribution_difference')


def test_report_counts_selected_baseline_as_match(tmp_path):
    from perfsage.vnext.legacy_report_adapter import adapt
    result = execute(tmp_path, [frame(40, 1., .008), frame(41, 1.5, .08)],
                     [frame(900, 1., .008), frame(901, 1.5, .01)], frame_cards=True)
    report = adapt(result['analysis'])
    overview = report['frame']['overview']
    assert overview['matched_frame_count'] == 1
    assert 'reference_frame_count' not in overview
    assert overview['unmatched_frame_count'] == 0
    card, = report['frame']['items']
    assert card['baseline_match']['matched'] is True
    assert 'reference_only' not in card['baseline_match']
    assert card['target']['frame_attribution_difference']['status'] == 'measured'
    assert card['target']['frame_attribution_difference']['duration_us'] == 70000
