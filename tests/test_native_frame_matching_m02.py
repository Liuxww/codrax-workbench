"""M02 author scenarios through raw ftrace -> the actual native unit boundary.

Use a freshly built explicit candidate. This file neither builds/replaces a
library nor implements a Python matching oracle. The M01 tests remain the
unaltered historical gap inventory; this suite asserts the additive contract.
"""
from contextlib import nullcontext
import copy
import hashlib
import json
import os
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext.native_checkpoints import _save_outcome
from perfsage.vnext.native_execution import _request
from perfsage.vnext.native_result_projection import trace_result
from test_native_frame_matching_parity import _trace
from test_native_parallel_1_sources_scopes import _config, _source


ROOT = Path(__file__).resolve().parents[1]
REVISION = 'frame-matching-audit/1'


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@pytest.fixture(scope='module', autouse=True)
def actual_m02_candidate():
    supplied = os.environ.get('PERFSAGE_NATIVE_LIBRARY')
    assert supplied, 'M02 requires a freshly built explicit native candidate'
    candidate = Path(supplied).resolve()
    build = json.loads(candidate.with_suffix(candidate.suffix + '.build.json').read_text('utf8'))
    assert digest(candidate) == build['artifact_sha256']
    assert all(digest(path) == sha for path, sha in build['sources'].items())
    assert native_unit.implementation_identity() == dict(abi=1, artifact_sha256=digest(candidate))
    yield
    assert digest(candidate) == build['artifact_sha256']
    assert all(digest(path) == sha for path, sha in build['sources'].items())


@pytest.fixture(autouse=True)
def isolated_marker_history(tmp_path, monkeypatch):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'markers.sqlite'))


def run_raw(tmp_path, populations, *, operations=False, reverse_sources=False,
            overrides=None, wrapped=False, unavailable_baseline=False, save=False, frame_cards=False):
    """Each tuple is (source identity, side, frames); all facts originate in ftrace."""
    sources = []
    for sid, side, frames in populations:
        path = tmp_path / (sid + '.ftrace')
        _trace(path, frames)
        sources.append(_source(sid, path, side=side, sha256=digest(path)))
    if unavailable_baseline:
        sources.append(_source('unavailable-baseline', tmp_path / 'absent.ftrace',
                               side='baseline', status='unavailable', sha256='missing'))
    if reverse_sources:
        sources.reverse()
    config = _config('frame_duration')
    config['frame_platform'] = 'aosp'
    config.update(overrides or {})
    local_scopes = []
    if operations:
        for source in sources:
            name = ('open' if source['side'] == 'target' else 'close') if operations == 'wrong' else 'open'
            local_scopes.append(dict(source_id=source['source_id'], side=source['side'],
                application_name='com.example.app', test_case_name='case',
                test_case_execution_id='A', operation_index=1, operation_name=name,
                start_us=900000, end_us=3000000, time_domain='trace'))
    manifest = dict(run_id='m02', config=config, sources=sources, metrics=[],
                    local_scopes=local_scopes, comparison_context={})
    request = _request(manifest, 'm02-unit-' + sources[0]['source_id'], 'm02-fingerprint',
                       native_unit.implementation_identity())
    if config.get('frame_fact_window_ms') is not None:
        request['frame_fact_window_ms']=config['frame_fact_window_ms']
    if wrapped:
        # Preserve all existing selectors/budget fields while testing the
        # production's two supported manifest shapes.
        request['manifest']['manifest'] = copy.deepcopy(manifest)
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path / 'facts' / source['source_id']))
                               for source in sources if source['status'] == 'observed']
    if frame_cards:
        request.update(output_profile='report', final_frame_results=True, frame_cards_only=True)
    outcome = native_unit.execute(request)
    if frame_cards:
        return outcome, manifest, request
    analysis = trace_result(outcome['analysis'], manifest)
    document = analysis['comparison_contract']['frame_matching']
    assert document['matching_audit']['revision'] == REVISION
    assert document['matching_audit']['mechanism_check_complete'] is None
    assert document['matching_audit']['causal_claim'] is False
    assert document['matching_audit']['score_semantics'] == 'uncalibrated_similarity_not_accuracy'
    if save:
        ref = _save_outcome(tmp_path / 'receipts', request, outcome, nullcontext, lambda: False)
        return outcome, analysis, document, manifest, ref
    return outcome, analysis, document


def one_pair(tmp_path, target=None, baseline=None, **options):
    return run_raw(tmp_path, [
        ('target', 'target', target or [(41, 1., .08, ('BusinessPaint',))]),
        ('baseline', 'baseline', baseline or [(901, 1., .01, ('BusinessPaint',))])], **options)


def operation_candidates(count, *, exact_tie=False, control_duration=.001):
    """Distinctive marker plus real normal controls, without changing policies.

    A marker in every one of >=8 frames has zero existing IDF weight. Separate
    normal frames avoid that mistaken fixture premise. Tiny duration changes
    break score ties; exact_tie deliberately keeps all durations identical.
    """
    target = [(30, 1., .001, ('OtherBusiness',)),
              (41, 1.01, .08, ('BusinessPaint',))]
    populations = [('target', 'target', target)]
    for index in range(count):
        duration = .01 if exact_tie else .01 + index * .0001
        baseline = [(800, 1., control_duration, ('OtherBusiness',)),
                    (901, 1.01, duration, ('BusinessPaint',))]
        populations.append(('baseline-%d' % index, 'baseline', baseline))
    return populations


def inventory(document):
    return {row['source_id']: row for row in document['matching_audit']['population']['sources']}


def test_shared_anchor_original_refs_components_method_and_normal_control(tmp_path):
    outcome, analysis, document = one_pair(tmp_path)
    row, = document['rows']
    assert row['status'] == 'baseline_normal' and row['score'] > 0
    assert row['match_basis'] in ('behavior', 'position', 'position_and_behavior', 'operation_anchors')
    assert row['target_frame_key'].startswith('target::')
    assert row['baseline_frame_key'].startswith('baseline::')
    assert row['target_frame_ref'] == dict(source_id='target', side='target', thread_id=100,
                                         source_call=0, start_ns=1000000000, end_ns=1080000000,
                                         process_id=None, process_name=None, thread_name=None, thread_role=None)
    assert row['baseline_frame_ref']['source_id'] == 'baseline'
    assert row['similarity_components']['identity_score'] > 0
    assert isinstance(row['event_segment'], int)
    assert row['segment_basis'] is None or row['segment_basis']['cross_capture_physical_link'] is False
    assert row['audit_evidence_status'] == 'recorded'
    assert any(anchor['name'] == 'BusinessPaint' and anchor['thread_id'] == 100
               for anchor in row['anchor_evidence']['target']['rows'])
    assert row['anchor_evidence']['target']['scope'] == 'existing_local_feature_query'
    group, = document['matching_audit']['groups']
    assert row['match_audit_group_id'] == group['group_id']
    method = group['algorithm_detail']
    assert method['name'] == 'dual_route_frame_correspondence/5-no-gate'
    assert method['minimum_similarity'] == 0 and method['time_sigma_us'] > 0
    assert method['population_model']['supervised_pair_count'] == 0
    reference, = document['baseline_references']
    assert reference['count'] == 0 and reference['is_anomalous'] is False
    assert reference['analysis_depth'] == 'shallow'
    finding = next(f for f in analysis['findings'] if f.get('observation_id') == row['target_observation_id'])
    business = finding['comparison']['frame_match']
    business_fields = {'score', 'quality', 'reasons', 'reason_summary', 'pair_difference', 'match_basis',
                       'equivalent_baseline_frame_keys', 'target_observation_id', 'baseline_observation_id',
                       'status', 'correspondence_use', 'reference_scope', 'codrax_context', 'preanalysis_candidates', 'baseline_priority'}
    assert business['baseline_priority'] == 'ordinary'
    assert business == {key: row[key] for key in business_fields}
    assert [c['frame_id'] for c in business['preanalysis_candidates']] == [901]
    assert business['codrax_context'] == row['codrax_context']
    assert business['codrax_context']['schema'] == 'aligned-trace-context/1'
    assert 'anchor_evidence' not in business and 'target_frame_ref' not in business
    assert finding['comparison']['causal_claim'] is False
    assert 'analysis' not in outcome['receipt']['payload']  # no invented alternate receipt schema


def test_no_shared_behavior_uses_explicit_longest_fallback(tmp_path):
    _, analysis, document = one_pair(tmp_path,
        target=[(41, 1., .08, ('TargetOnly',))], baseline=[(901, 1., .01, ('BaselineOnly',))])
    row, = document['rows']
    assert row['status'] == 'baseline_normal'
    assert row['match_basis'] == 'longest_baseline_fallback'
    assert row['similarity_components']['identity_score'] == 0
    assert document['matching_audit']['unmatched_evidence'] == []
    assert len(document['baseline_references']) == 1
    assert len(analysis['comparison_contract']['frame_matches']) == 1


def test_inserted_normal_frame_changes_neither_formal_cardinality_nor_detector_population(tmp_path):
    _, _, document = one_pair(tmp_path,
        target=[(40, .98, .006, ('ShortWork',)), (41, 1.1, .08, ('BusinessPaint',))])
    assert document['counts'] == dict(baseline_jank=0, baseline_normal=1, unmatched=0)
    assert inventory(document)['target']['frame_count'] == 2
    assert inventory(document)['target']['normal_frames'] == 1
    assert inventory(document)['target']['anomaly_frames'] == 1
    assert document['matching_audit']['groups'][0]['target_frame_count'] == 2
    assert document['target_jank_frames'] == 1


def test_missing_frame_is_unmatched_and_never_reuses_a_baseline(tmp_path):
    _, analysis, document = one_pair(tmp_path,
        target=[(41, 1., .08, ('BusinessPaint',)), (42, 1.4, .08, ('BusinessPaint',))])
    assert document['counts'] == dict(baseline_jank=0, baseline_normal=1, unmatched=1)
    added, = (f for f in analysis['findings'] if
              f.get('comparison', {}).get('frame_match', {}).get('status') == 'unmatched')
    delta = added['frame_attribution_difference']
    ledger = added['frame_attribution']
    assert delta['status'] == 'new_frame' and delta['basis'] == 'unmatched_target'
    assert delta['baseline_duration_us'] == delta['decrease_us'] == 0
    assert delta['increase_us'] == delta['duration_us'] == ledger['duration_us']
    assert delta['totals_us'] == ledger['totals_us']
    assert delta['breakdown_us'] == ledger['breakdown_us']
    paired = [row for row in document['rows'] if row['status'] != 'unmatched']
    assert len({row['baseline_observation_id'] for row in paired}) == 1
    rejected, = document['matching_audit']['unmatched_evidence']
    # Both targets are eligible; one-to-one baseline capacity is exhausted.
    assert rejected['reason'] == 'order_or_candidate_ambiguity'
    assert rejected['candidate_count'] == 1
    assert rejected['candidates'][0]['admitted'] is True


def test_main_thread_near_candidates_lower_quality_without_adding_pairs(tmp_path):
    _, _, document = run_raw(tmp_path, operation_candidates(2), operations=True)
    row, = document['rows']
    assert document['counts']['baseline_normal'] == 1
    assert row['quality'] == 'low' and row['ambiguous'] is True
    assert row['near_candidate_count'] == 2
    # The 1 ms control is 10 ms from the mapped position. It is available
    # for inspection without replacing the selected 10 ms callback.
    assert [c['frame_id'] for c in row['preanalysis_candidates']] == [901, 800]
    assert document['baseline_references'][0]['frame_identity'] == 901
    assert row['equivalent_baseline_frame_keys'] == []
    assert len(row['near_candidate_frame_keys']) == 2
    assert row['near_candidates_omitted'] == 0 and row['near_candidates_truncated'] is False
    assert not any('近似' in reason for reason in row['reasons'])
    assert len(document['baseline_references']) == 1
    assert document['matching_audit']['groups'][0]['baseline_frame_count'] == 4


def test_alternative_lists_are_bounded_and_omissions_are_explicit(tmp_path):
    from perfsage.vnext import completed_frames
    from perfsage.vnext.frame_card_records import prepare
    from perfsage.vnext.summary_framewise import FramewisePlan
    from perfsage.vnext.version_summary import _frame

    populations = operation_candidates(9)
    _, _, document = run_raw(tmp_path, populations, operations=True)
    row, = document['rows']
    assert row['status'] == 'baseline_normal' and document['counts']['baseline_normal'] == 1
    assert row['equivalent_baseline_frame_keys'] == []
    assert len(row['near_candidate_frame_keys']) == 5
    assert row['near_candidate_count'] == 9
    assert row['near_candidates_omitted'] == 4 and row['near_candidates_truncated'] is True
    assert row['quality'] == 'low'
    assert document['matching_audit']['groups'][0]['baseline_frame_count'] == 18
    assert len(document['baseline_references']) == 1

    ranked = row['preanalysis_candidates']
    assert 1 < len(ranked) <= 5
    assert [item['rank'] for item in ranked] == list(range(1, len(ranked) + 1))
    assert len({(item['source_id'], item['thread_id'], item['start_ns'], item['end_ns']) for item in ranked}) == len(ranked)
    assert all(item['side'] == 'baseline' and item['execution_id'] == 'A' and item['thread_id'] == 100 and
               item['start_ns'] < item['end_ns'] for item in ranked)
    outcome, manifest, request = run_raw(tmp_path, populations, operations=True, frame_cards=True)
    prepared = prepare(outcome, manifest)
    completed_frames.save(tmp_path, request, prepared, nullcontext, lambda: False)
    saved, _ = completed_frames.load(tmp_path, request)
    records = saved['analysis']['findings']
    target = next(item for item in records if item['observation_id'] == row['target_observation_id'])
    assert target['frame_card']['preanalysis_candidates'] == ranked
    facts = tmp_path / 'summary-facts.jsonl'
    facts.write_text(json.dumps(_frame(target)) + chr(10), encoding='utf8')
    plan = FramewisePlan(tmp_path, manifest, {'operation_id': 'open'}, facts, [])
    assert plan.rows[target['observation_id']]['preanalysis_candidates'] == ranked


def test_anchor_cap_keeps_real_refs_and_explicit_omission_count(tmp_path):
    names = ('Alpha', 'Bravo', 'Charlie', 'Delta', 'Echo', 'Foxtrot', 'Golf', 'Hotel', 'India', 'Juliet',
             'Kilo', 'Lima', 'Mike', 'November', 'Oscar', 'Papa', 'Quebec', 'Romeo', 'Sierra', 'Tango')
    markers = tuple('Business' + name for name in names)
    _, _, document = one_pair(tmp_path, target=[(41, 1., .08, markers)], baseline=[(901, 1., .01, markers)])
    anchors = document['rows'][0]['anchor_evidence']['target']
    assert anchors['eligible'] == 20
    assert len(anchors['rows']) == 8 and anchors['omitted'] == 12 and anchors['truncated'] is True
    assert len({row['name'] for row in anchors['rows']}) == 8
    assert all(row['source_id'] == 'target' and row['thread_id'] == 100 for row in anchors['rows'])
    # The retained proof follows marker order even when the scoring weights tie.
    for side in ('target', 'baseline'):
        proof = document['rows'][0]['anchor_evidence'][side]
        assert [(row['start_ns'], row['end_ns'], row['relation']) for row in proof['rows']] == [
            (1_000_000_000 + i * 100_000, 1_000_050_000 + i * 100_000, 'in_frame')
            for i in range(1, 9)]


def test_exact_tie_is_reported_without_rejecting_the_pair(tmp_path):
    _, _, document = run_raw(tmp_path, operation_candidates(7, exact_tie=True), operations=True)
    row, = document['rows']
    assert row['status'] == 'baseline_normal'
    assert row['ambiguous'] is True and row['quality'] == 'low'
    assert row['near_candidate_count'] == 7
    assert len(row['near_candidate_frame_keys']) == 5
    assert row['near_candidates_omitted'] == 2 and row['near_candidates_truncated'] is True
    assert document['matching_audit']['unmatched_evidence'] == []
    assert len(document['baseline_references']) == 1
    assert document['matching_audit']['groups'][0]['baseline_frame_count'] == 14


def test_normal_target_keeps_baseline_anomaly_inventory_without_false_full_check(tmp_path):
    _, analysis, document = one_pair(tmp_path, operations=True,
        target=[(41, 1., .01, ('BusinessPaint',))],
        baseline=[(901, 1., .08, ('BusinessPaint',)), (902, 1.4, .01, ('BusinessPaint',))])
    assert document['rows'] == [] and document['baseline_references'] == []
    assert document['target_jank_frames'] == 0 and document['all_target_janks_attempted'] is True
    audit = document['matching_audit']
    assert audit['empty_correspondence_reason'] == 'no_target_jank_frames'
    assert audit['population']['scope'] == 'admitted_frame_directory'
    assert audit['population']['complete'] is None
    assert inventory(document)['target']['normal_frames'] == 1
    assert inventory(document)['baseline']['anomaly_frames'] == 1
    assert all(row['mechanism_examined'] is None and row['capture_complete'] is None
               for row in audit['population']['sources'])
    assert 'operation_frame_inventory' not in analysis


@pytest.mark.parametrize('window_ms',[None,500])
def test_same_operation_across_sources_is_a_single_ordered_population(tmp_path,window_ms):
    populations = [
        ('target-a', 'target', [(41, 1., .08, ('FirstWork',))]),
        ('target-b', 'target', [(41, 1.3, .08, ('SecondWork',))]),
        ('baseline-a', 'baseline', [(41, 1., .01, ('FirstWork',))]),
        ('baseline-b', 'baseline', [(41, 1.3, .01, ('SecondWork',))])]
    _, _, document = run_raw(tmp_path, populations, operations=True,
        overrides={} if window_ms is None else {'frame_fact_window_ms':window_ms})
    assert document['aligned_groups'] == 1 and document['counts']['baseline_normal'] == 2
    group, = document['matching_audit']['groups']
    assert group['population_model'] == 'exact_operation'
    assert group['operation_identity'] and group['selected_target_count'] == 2
    assert group['target_frame_count'] == 2 and group['baseline_frame_count'] == 2
    assert {entry['source_id'] for entry in document['matching_audit']['population']['sources']
            if entry['side'] == 'target'} == {'target-a', 'target-b'}
    assert len({row['baseline_observation_id'] for row in document['rows']}) == 2
    pairs = {(row['target_frame_ref']['source_id'], row['baseline_frame_ref']['source_id'])
             for row in document['rows']}
    assert pairs == {('target-a', 'baseline-a'), ('target-b', 'baseline-b')}


def test_source_enumeration_order_does_not_change_distinct_behavior_pairs(tmp_path):
    populations = [
        ('target-a', 'target', [(41, 1., .08, ('FirstWork',))]),
        ('target-b', 'target', [(41, 1.3, .08, ('SecondWork',))]),
        ('baseline-a', 'baseline', [(41, 1., .01, ('FirstWork',))]),
        ('baseline-b', 'baseline', [(41, 1.3, .01, ('SecondWork',))])]
    first, second = tmp_path / 'first', tmp_path / 'second'
    first.mkdir()
    second.mkdir()
    _, _, a = run_raw(first, populations, operations=True)
    _, _, b = run_raw(second, populations, operations=True, reverse_sources=True)
    identity = lambda doc: {(row['target_frame_key'], row['baseline_frame_key'], row['score'])
                            for row in doc['rows']}
    assert identity(a) == identity(b)
    assert a['counts'] == b['counts']


def test_wrong_operation_has_distinct_rejection_and_never_forces_a_pair(tmp_path):
    _, _, document = one_pair(tmp_path, operations='wrong')
    row, = document['rows']
    assert row['reason'] == 'frame_matcher_no_reliable_pair'
    assert row['sub_reason'] == 'no_same_operation_baseline'
    assert document['baseline_references'] == [] and document['aligned_groups'] == 0


def test_missing_baseline_is_unknown_instead_of_measured_zero(tmp_path):
    _, _, document = run_raw(tmp_path, [('target', 'target', [(41, 1., .08, ('BusinessPaint',))])],
                             unavailable_baseline=True)
    missing = inventory(document)['unavailable-baseline']
    assert missing['inventory_status'] == 'unknown'
    assert all(missing[field] is None for field in ('frame_count', 'normal_frames', 'anomaly_frames', 'unknown_frames'))
    assert missing['mechanism_examined'] is None
    retained, = document['rows']
    assert retained['comparison_exclusion'] == 'missing_trace'
    assert document['comparison_exclusions'] == {'missing_trace': 1}
    assert document['counts']['excluded'] == document['excluded_frame_count'] == 1
    assert document['comparable_frame_count'] == document['counts']['unmatched'] == 0
    assert not document['baseline_references']


def test_comparison_budget_still_controls_reference_queries(tmp_path):
    outcome, _, document = one_pair(tmp_path, overrides={'max_comparison_candidates': 0})
    assert document['counts']['baseline_normal'] == 1  # correspondence inventory, not executed query
    controls = [f for f in outcome['analysis']['findings'] if f.get('metric_kind') == 'jank_reference']
    assert controls == []
    references = {row['observation_id'] for row in document['baseline_references']}
    assert not [row for row in outcome['receipt']['payload']['query_request_ledger']
                if row['observation_id'] in references]
    assert document['matching_audit']['mechanism_check_complete'] is None


def test_both_input_shapes_preserve_actual_platform_detector_and_inventory(tmp_path):
    direct = tmp_path / 'direct'
    wrapped = tmp_path / 'wrapped'
    direct.mkdir()
    wrapped.mkdir()
    _, _, a = one_pair(direct, operations=True)
    _, _, b = one_pair(wrapped, operations=True, wrapped=True)
    assert a['matching_audit'] == b['matching_audit']
    assert a['matching_audit']['population']['platform'] == 'aosp'
    assert a['matching_audit']['population']['detector'] == 'frame_duration'


def test_audit_is_saved_and_reduced_without_first_unit_wins(tmp_path):
    outcomes, references, sources, manifests = [], [], [], []
    for index, markers in enumerate((('FirstWork',), ('SecondWork',))):
        directory = tmp_path / ('case-%d' % index)
        directory.mkdir()
        result = run_raw(directory, [
            ('target-%d' % index, 'target', [(41, 1., .08, markers)]),
            ('baseline-%d' % index, 'baseline', [(901, 1., .01, markers)])], save=True)
        outcome, _, document, manifest, reference = result
        outcomes.append((outcome, document))
        references.append(reference)
        sources.extend(manifest['sources'])
        manifests.append(manifest)
    manifest = dict(manifests[0], sources=sources)
    reduced = native_unit.reduce(dict(schema='native-analysis-unit-reduce/1', receipts=references,
        frozen_input=dict(manifest=manifest, analysis_fingerprint='m02-fingerprint', kind='trace',
                          implementation=native_unit.implementation_identity())))
    document = reduced['comparison_contract']['frame_matching']
    audit = document['matching_audit']
    assert audit['revision'] == REVISION
    assert audit['scope'] == 'unit_asset_references'
    assert audit['full_unit_audits_inline'] is False
    assert audit['eligible_units'] == 2 and audit['unavailable_units'] == audit['omitted_units'] == 0
    assert len(audit['unit_refs']) == 2 and 'groups' not in audit and 'population' not in audit
    assert {row['asset_ref']['path'] for row in audit['unit_refs']} == {ref['path'] for ref in references}
    assert all('target_frame_ref' not in row and 'anchor_evidence' not in row for row in document['rows'])
    # Unit details are authoritative and genuinely resolvable saved assets.
    for entry in audit['unit_refs']:
        ref = entry['asset_ref']
        assert entry['section'] == '/analysis/comparison_contract/frame_matching'
        assert digest(ref['path']) == ref['sha256']
        saved = json.loads(Path(ref['path']).read_text('utf8'))
        details = saved['analysis']['comparison_contract']['frame_matching']
        assert details['matching_audit']['unit_ref'] == entry['unit_ref'] == ref['unit_identity']
        assert len(details['matching_audit']['groups']) == 1
        assert details['rows'][0]['target_frame_ref']['source_id'].startswith('target-')
    assert document['counts']['baseline_normal'] == 2
    assert audit['mechanism_check_complete'] is None
    # Reduction must consume saved immutable receipts after raw files vanish.
    for source in sources:
        Path(source['path']).unlink()
    replay = native_unit.reduce(dict(schema='native-analysis-unit-reduce/1', receipts=references,
        frozen_input=dict(manifest=manifest, analysis_fingerprint='m02-fingerprint', kind='trace',
                          implementation=native_unit.implementation_identity())))
    assert replay['comparison_contract']['frame_matching'] == document


def test_pre_cancel_does_not_start_native_work(tmp_path):
    config = _config('frame_duration')
    request = _request(dict(run_id='m02-cancel', config=config, sources=[], metrics=[], local_scopes=[]),
                       'm02-cancel', 'm02-fingerprint', native_unit.implementation_identity())
    with pytest.raises(native_unit.NativeUnitCancelled):
        native_unit.execute(request, cancelled=lambda: True)



def test_far_repeated_marker_is_not_an_admitted_near_candidate(tmp_path):
    # Original first-round fixture: correctly medium with only one near candidate.
    _, _, document = one_pair(tmp_path, baseline=[
        (901, 1., .01, ('BusinessPaint',)), (902, 1.5, .01, ('BusinessPaint',))])
    row, = document['rows']
    assert document['counts'] == dict(baseline_jank=0, baseline_normal=1, unmatched=0)
    assert row['quality'] == 'medium' and row['ambiguous'] is False
    assert row['near_candidate_count'] == 1 and len(row['near_candidate_frame_keys']) == 1
    assert row['equivalent_baseline_frame_keys'] == []


def test_uncalibrated_multi_source_rows_cannot_share_one_reference(tmp_path):
    _, _, document = run_raw(tmp_path, [
        ('target-a', 'target', [(41, 1., .08, ('BusinessPaint',))]),
        ('target-b', 'target', [(41, 1., .08, ('BusinessPaint',))]),
        ('baseline', 'baseline', [(901, 1., .01, ('BusinessPaint',))])], operations=True)
    assert document['counts'] == dict(baseline_jank=0, baseline_normal=1, unmatched=1)
    assert len(document['baseline_references']) == 1
    matched=[row for row in document['rows'] if row['status']!='unmatched']
    assert len(matched)==1 and matched[0]['matching_route']=='aligned'
    assert matched[0]['correspondence_use']=='matched'
    assert len(document['matching_audit']['unmatched_evidence'])==1


def test_numeric_suffixes_do_not_fabricate_distinct_anchor_templates(tmp_path):
    markers = tuple('BusinessWork%02d' % index for index in range(20))
    _, _, document = one_pair(tmp_path, target=[(41, 1., .08, markers)], baseline=[(901, 1., .01, markers)])
    anchors = document['rows'][0]['anchor_evidence']['target']
    assert anchors['eligible'] == 2 and len(anchors['rows']) == 2
    assert anchors['omitted'] == 0 and anchors['truncated'] is False


def test_ubiquitous_marker_without_distinctive_control_does_not_confirm_correspondence(tmp_path):
    _, _, document = run_raw(tmp_path, [
        ('target', 'target', [(41, 1., .08, ('BusinessPaint',))]),
        *[('baseline-%d' % index, 'baseline', [(901, 1., .01, ('BusinessPaint',))]) for index in range(7)]],
        operations=True)
    assert document['counts'] == dict(baseline_jank=0, baseline_normal=1, unmatched=0)
    row, = document['rows']
    assert row['matching_route'] == 'aligned'
    assert row['correspondence_use'] == 'matched'
    assert document['matching_audit']['unmatched_evidence'] == []
    assert document['matching_audit']['groups'][0]['baseline_frame_count'] == 7
    assert len(document['matching_audit']['population']['sources']) == 8
    assert document['matching_audit']['mechanism_check_complete'] is None


def test_many_far_ubiquitous_frames_remain_eligible_for_fallback(tmp_path):
    _, _, document = one_pair(tmp_path, baseline=[
        (901 + index, 1. + index * .2, .01, ('BusinessPaint',)) for index in range(9)])
    row, = document['rows']
    assert row['status'] == 'baseline_normal'
    assert row['match_basis'] == 'longest_baseline_fallback'
    assert len(document['baseline_references']) == 1
    assert document['matching_audit']['groups'][0]['baseline_frame_count'] == 9
    assert document['matching_audit']['unmatched_evidence'] == []
