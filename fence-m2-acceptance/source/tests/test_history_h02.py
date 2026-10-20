"""H02 contract checks: real C ABI global reduction, no Python delta solver.

Requires A01's explicitly built H02 candidate; never an old/default DLL. These
tests stay staged until the public hook/shared reservation contract is agreed.
"""
import copy
import hashlib
import json
import os
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext.configuration import load_configuration
from perfsage.vnext.contracts import stable_id
from perfsage.vnext.native_execution import _reduce
from perfsage.vnext.result_store import ResultReader, write_result
from test_history_h01 import saved_result


@pytest.fixture(scope='module', autouse=True)
def candidate():
    path = Path(os.environ['PERFSAGE_NATIVE_LIBRARY']).resolve()
    build = json.loads(path.with_suffix(path.suffix + '.build.json').read_text())
    sha = lambda name: hashlib.sha256(Path(name).read_bytes()).hexdigest()
    assert sha(path) == build['artifact_sha256']
    assert all(sha(name) == digest for name, digest in build['sources'].items())
    identity = native_unit.implementation_identity()
    assert identity == dict(abi=1, artifact_sha256=sha(path))
    yield
    assert sha(path) == build['artifact_sha256']
    assert all(sha(name) == digest for name, digest in build['sources'].items())


def envelope(baseline=10, target=20, modify=None, *, pairs=True):
    results = []
    for run, count in [('baseline-run', baseline), ('target-run', target)]:
        summary = saved_result(run)
        summary['metrics'][0]['count'] = count
        summary['metrics'][0]['rule_version'] = 'rule-1'
        summary['implementation'] = dict(abi=1, artifact_sha256='a' * 64)
        summary['versions'] = dict(knowledge='knowledge-1', component='component-1')
        if modify:
            modify(run, summary)
        results.append(dict(run_id=run, status='saved', summary=summary,
                            result_revision=stable_id('history-result-summary', summary)))
    value = dict(schema='history-summary-input/1', selected_runs=[row['run_id'] for row in results],
                 selected_revisions=[], results=results, status='frozen',
                 snapshot_identity=stable_id('history-summary-input', results))
    if pairs:
        references = [dict(run_id=row['run_id'], result_revision=row['result_revision'],
                           metric_id=row['summary']['metrics'][0]['metric_id']) for row in results]
        value['comparison_pairs'] = [dict(comparison_id='comparison-1', baseline=references[0], target=references[1])]
        value['comparison_pairs_identity'] = stable_id('history-comparison-pairs', value['comparison_pairs'])
    return value


def reduce(value):
    config = load_configuration()
    for name in ('llm', 'codrax', 'trace_streamer', 'io_conversion'):
        config[name]['enabled'] = False
    manifest = dict(run_id='h02-current', config=config, sources=[], metrics=[], local_scopes=[])
    return _reduce(manifest, [], 'h02-fingerprint', native_unit.implementation_identity(),
                   cancelled=lambda: False, history_summary=value)


def row(value):
    result = reduce(value)
    detail = result['comparison_contract']['history_comparison_differences']
    assert detail['schema'] == 'history-comparison-differences/1'
    assert detail['omitted_comparisons'] == 0
    assert len(detail['measurements']) == 1
    assert detail['causal_claim'] is False
    measured = detail['measurements'][0]
    assert measured['statistic'] == 'exact_saved_metric_observation'
    assert measured['performance_cause'] == 'not_established'
    assert measured['causal_claim'] is False
    return measured


@pytest.mark.parametrize('baseline,target,absolute,relative,status', [
    (10, 20, 10, 1, 'measured'), (20, 10, -10, -0.5, 'measured'),
    (0, 20, 20, None, 'zero_baseline'), (0, 0, 0, None, 'zero_baseline'),
    (None, 20, None, None, 'measurement_unavailable'),
    (20, None, None, None, 'measurement_unavailable'),
])
def test_exact_measurement_differences(baseline, target, absolute, relative, status):
    measured = row(envelope(baseline, target))
    assert measured['absolute_difference'] == absolute
    assert measured['relative_difference'] == relative
    assert measured['status'] == status
    assert measured['unit'] == 'source_count'


def test_knowledge_change_is_not_a_performance_change():
    def change(run, result):
        if run == 'target-run':
            result['versions']['knowledge'] = 'knowledge-2'
            result['metrics'][0]['rule_version'] = 'rule-2'
    measured = row(envelope(20, 20, change))
    assert measured['absolute_difference'] == measured['relative_difference'] == 0
    assert measured['measurement_change'] == 'unchanged'
    assert measured['explanation_change'] == dict(implementation='unchanged', versions='changed',
                                                 rule_version='changed', performance_evidence=False)


@pytest.mark.parametrize('baseline,target,absolute,relative', [(0, 30, 30, None), (20, 30, 10, .5)])
def test_startup_uses_saved_duration_unit_and_not_jank_count(baseline, target, absolute, relative):
    def change(run, result):
        metric = result['metrics'][0]
        metric['metric_kind'] = 'startup'
        metric['metric_definition_id'] = 'startup_duration'
        metric['measurement'] = dict(value=baseline if run == 'baseline-run' else target, unit='ms')
        metric['count'] = 999  # Not the measured startup duration.
    measured = row(envelope(10, 20, change))
    assert measured['absolute_difference'] == absolute
    assert measured['relative_difference'] == relative
    assert measured['unit'] == 'ms'


@pytest.mark.parametrize('field,value', [('hardware', None), ('hardware', 'other'), ('hardware', 'unknown'),
    ('collection_signature', None), ('collection_signature', 'other'), ('scenario', None),
    ('platform', 'aosp'), ('refresh_policy', 'variable')])
def test_missing_or_conflicting_coordinates_are_not_normal(field, value):
    def change(run, result):
        if run == 'target-run':
            result['metrics'][0]['comparison_scope'][field] = value
    measured = row(envelope(10, 20, change))
    assert measured['absolute_difference'] is measured['relative_difference'] is None
    assert measured['measurement_change'] == 'unknown'
    assert measured['status'] in ('comparison_coordinates_differ', 'incomplete_comparison_coordinates')


def test_explicit_pair_roles_can_cross_existing_side_cohorts():
    def change(run, result):
        if run == 'baseline-run':
            result['metrics'][0]['side'] = 'baseline'
            result['comparison_contract']['exposure'] = dict(baseline=dict(coverage_status='complete', execution_count=1))
    measured = row(envelope(10, 20, change))
    assert measured['status'] == 'measured'
    assert measured['absolute_difference'] == 10
    assert measured['relative_difference'] == 1


@pytest.mark.parametrize('field,value', [('definition_revision', '2'), ('count_unit', 'percent')])
def test_definition_and_unit_differences_do_not_compare(field, value):
    def change(run, result):
        if run == 'target-run':
            result['metrics'][0][field] = value
    measured = row(envelope(10, 20, change))
    assert measured['status'] == 'comparison_coordinates_differ'
    assert measured['absolute_difference'] is measured['relative_difference'] is None


def test_missing_version_metadata_is_unknown():
    def change(run, result):
        result.pop('implementation')
        result.pop('versions')
        result['metrics'][0].pop('rule_version')
    measured = row(envelope(10, 20, change))
    assert measured['absolute_difference'] == 10
    assert all(measured['explanation_change'][key] == 'unknown' for key in ('implementation', 'versions', 'rule_version'))


def test_legacy_interaction_count_is_not_a_latency_measurement():
    def change(run, result):
        result['metrics'][0]['metric_kind'] = 'interaction_latency'
        result['metrics'][0]['measurement'] = dict(value=50, unit='ms')
    measured = row(envelope(0, 0, change))
    assert measured['status'] == 'unsupported_saved_measurement_semantics'
    assert measured['absolute_difference'] is measured['relative_difference'] is None
    assert measured['measurement_change'] == 'unknown'


def test_different_execution_denominators_do_not_become_performance_change():
    def change(run, result):
        if run == 'target-run':
            result['comparison_contract']['exposure']['target']['execution_count'] = 2
    measured = row(envelope(10, 20, change))
    assert measured['status'] == 'execution_denominator_differs'
    assert measured['absolute_difference'] is measured['relative_difference'] is None
    assert measured['measurement_change'] == 'unknown'


@pytest.mark.parametrize('problem', ['unauthorized_run', 'wrong_revision', 'missing_revision',
    'absent_metric', 'duplicate_metric', 'duplicate_comparison', 'invalid_extra_field', 'oversized_pairs'])
def test_invalid_explicit_references_are_rejected(problem):
    value = envelope()
    pair = value['comparison_pairs'][0]
    if problem == 'unauthorized_run': pair['target']['run_id'] = 'unselected'
    elif problem == 'wrong_revision': pair['target']['result_revision'] = 'later-revision'
    elif problem == 'missing_revision': pair['target'].pop('result_revision')
    elif problem == 'absent_metric': pair['target']['metric_id'] = 'unrecorded'
    elif problem == 'duplicate_metric': value['results'][1]['summary']['metrics'] *= 2
    elif problem == 'duplicate_comparison': value['comparison_pairs'].append(copy.deepcopy(pair))
    elif problem == 'invalid_extra_field': pair['target']['path'] = '/must-not-be-read'
    elif problem == 'oversized_pairs': value['comparison_pairs'] *= 33
    value['comparison_pairs_identity'] = stable_id('history-comparison-pairs', value['comparison_pairs'])
    with pytest.raises(native_unit.NativeUnitRejected):
        reduce(value)


def test_no_pairs_keeps_existing_population_and_old_schema():
    result = reduce(envelope(pairs=False))
    assert 'history_comparison_differences' not in result['comparison_contract']
    detail = result['comparison_contract']['history_comparison_detail']
    assert detail['schema'] == 'history-comparison-detail/1'
    assert detail['measurements'] == []
    assert sum(cohort['sample_count'] for cohort in detail['cohorts']) == 2


def test_pairs_payload_tampering_is_rejected():
    value = envelope()
    value['comparison_pairs'][0]['comparison_id'] = 'changed-after-freeze'
    with pytest.raises(native_unit.NativeUnitRejected, match='pairs integrity'):
        reduce(value)


def test_bounded_projection_saves_explicit_omissions_and_shared_reservations():
    value = envelope()
    pairs = []
    for result in value['results']:
        template = result['summary']['metrics'][0]
        result['summary']['metrics'] = [dict(template, metric_id='metric-%d' % index,
            record_id='metric-%d' % index) for index in range(32)]
        result['result_revision'] = stable_id('history-result-summary', result['summary'])
    baseline, target = value['results']
    for index in range(32):
        def reference(result):
            return dict(run_id=result['run_id'], result_revision=result['result_revision'], metric_id='metric-%d' % index)
        pairs.append(dict(comparison_id='pair-%d' % index, baseline=reference(baseline), target=reference(target)))
    value['comparison_pairs'] = pairs
    value['comparison_pairs_identity'] = stable_id('history-comparison-pairs', pairs)
    result = reduce(value)
    differences = result['comparison_contract']['history_comparison_differences']
    assert differences['status'] == 'partial'
    assert differences['reason'] == 'shared_optional_evidence_capacity'
    assert differences['requested_comparisons'] == 32
    assert 0 < len(differences['measurements']) < 32
    assert differences['omitted_comparisons'] + len(differences['measurements']) == 32
    assert all(row['absolute_difference'] == 10 for row in differences['measurements'])
    reservation = differences['reservation']
    assert reservation['shared_total_derived_bytes'] <= 8 * 1024 * 1024
    assert reservation['shared_total_string_bytes'] <= 256 * 1024
    assert reservation['header_derived_bytes'] > 0 and reservation['header_string_bytes'] > 0
    assert sum(row['sample_count'] for row in result['comparison_contract']['history_comparison_detail']['cohorts']) == 64


def test_summary_only_save_reload_does_not_read_deleted_trace(tmp_path, monkeypatch):
    from perfsage.vnext.history_snapshots import _saved_summaries
    def forbidden(*args, **kwargs):
        raise AssertionError('summary comparison consulted live history or parsed trace')
    # No Trace/input_assets are present in this real global C ABI request.
    monkeypatch.setattr('perfsage.vnext.history_snapshots._saved_summaries', forbidden)
    value = envelope(10, 20)
    result = reduce(value)
    path = tmp_path / 'analysis.json'
    write_result(path, result)
    saved = ResultReader(path).read(('comparison_contract',))
    assert saved['comparison_contract'] == result['comparison_contract']
    assert reduce(value)['comparison_contract'] == saved['comparison_contract']
    assert result['findings'] == []


@pytest.mark.parametrize('kind', ['jank', 'startup'])
@pytest.mark.parametrize('baseline,target,absolute,status,change,basis', [
    (9007199254740992, 9007199254740993, 1, 'measured', 'increased', 'int64_delta_exact_relative_binary64'),
    (9223372036854775806, 9223372036854775807, 1, 'measured', 'increased', 'int64_delta_exact_relative_binary64'),
    (9223372036854775807, 0, -9223372036854775807, 'measured', 'decreased', 'int64_delta_exact_relative_binary64'),
    (0, 9223372036854775807, 9223372036854775807, 'zero_baseline', 'increased', 'int64_delta_exact_relative_binary64'),
    (9007199254740993, 9007199254740992.0, None, 'numeric_precision_unavailable', 'unknown', 'unsafe_integer_float_precision'),
    (9007199254740992.0, 9007199254740993, None, 'numeric_precision_unavailable', 'unknown', 'unsafe_integer_float_precision'),
    (9007199254740992, 9007199254740994.0, 2, 'measured', 'increased', 'mixed_exact_integer_saved_binary64'),
    (4.5, 6.0, 1.5, 'measured', 'increased', 'saved_binary64'),
    (-1, 10, None, 'measurement_unavailable', 'unknown', 'unavailable'),
    (1e-300, 1e300, 1e300, 'relative_overflow', 'increased', 'saved_binary64'),
])
def test_r2_authoritative_typed_numeric_boundaries(kind, baseline, target, absolute, status, change, basis):
    def measurement(run, result):
        if kind == 'startup':
            metric = result['metrics'][0]
            metric['metric_kind'] = 'startup'
            metric['metric_definition_id'] = 'startup_duration'
            metric['count'] = 999
            metric['measurement'] = dict(value=baseline if run == 'baseline-run' else target, unit='ms')
    result = reduce(envelope(baseline, target, measurement))
    differences = result['comparison_contract']['history_comparison_differences']
    assert differences['omitted_comparisons'] == 0
    assert len(differences['measurements']) == 1
    measured = differences['measurements'][0]
    assert measured['status'] == status
    assert measured['absolute_difference'] == absolute
    assert measured['measurement_change'] == change
    assert measured['numeric_basis'] == basis
    assert measured['performance_cause'] == 'not_established'
    assert measured['causal_claim'] is False
    if status in ('zero_baseline', 'numeric_precision_unavailable', 'measurement_unavailable', 'relative_overflow'):
        assert measured['relative_difference'] is None
    if status == 'measured' and absolute != 0:
        assert measured['relative_difference'] != 0
    if status != 'measurement_unavailable':
        if isinstance(baseline, int):
            assert type(measured['baseline_value']) is int
            assert measured['baseline_value'] == baseline
        if isinstance(target, int):
            assert type(measured['target_value']) is int
            assert measured['target_value'] == target
    if absolute in (-9223372036854775807, 9223372036854775807):
        assert type(measured['absolute_difference']) is int
    if isinstance(baseline, int) and baseline == 9007199254740992 and target == 9007199254740993 and isinstance(target, int):
        members = result['comparison_contract']['history_comparison_detail']['cohorts'][0]['members']
        # This unchanged H01 display is the exact R2 trigger: H02 must recover
        # the typed saved metric, never reinterpret these rounded values.
        assert {member['value'] for member in members} == {9007199254740992.0}
        assert measured['absolute_difference'] == 1
        assert measured['measurement_change'] == 'increased'
