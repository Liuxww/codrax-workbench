"""K01 knowledge coverage matrix: it must stay consistent with the real inventory.

The matrix is metadata. These checks are static: they never run analysis, query
a Trace or touch frozen output. Each negative case mutates an in-memory copy, so
the packaged matrix and the repository are never modified by a failing check.
"""
from copy import deepcopy

import pytest

from perfsage.knowledge import coverage_matrix as matrix_module

MATRIX = matrix_module.load()
PROBLEMS = matrix_module.validate(matrix=MATRIX)


def test_matrix_matches_packaged_knowledge_and_code_axes():
    assert PROBLEMS == []


def test_summary_exposes_every_axis():
    summary = matrix_module.summary(matrix=MATRIX)
    assert summary['revision'] == 'knowledge-coverage/1'
    assert summary['research_topics'] == 32
    assert summary['topics'] == summary['research_topics'] + summary['cross_topics']
    assert summary['recipes'] == 20
    assert summary['artifacts'] >= 25
    assert summary['stage_mechanisms'] == 9
    # every produced mechanism has exactly one owner: recipe / stage / declared uncovered
    assert summary['uncovered_mechanisms'] >= 1
    assert set(summary['by_state']['action']) <= {
        'wired_solution', 'wired_proposal', 'missing', 'by_design_stage_only'}
    assert set(summary['by_state']['verification']) <= {'verified_by_recorded_check', 'unverified'}


def test_six_verified_solution_owners_are_recorded():
    """L1->L2 solution owners: list, IO, image, buffer, capture, forced sync."""
    verified = [topic['id'] for topic in MATRIX['topics']
                if topic['status']['verification']['state'] == 'verified_by_recorded_check']
    assert len(verified) >= 6
    adapters = {row['id'] for row in MATRIX['axes']['recipes'] if row['l2_adapter']}
    assert adapters == {'rv_incremental', 'io_access', 'image_target_size',
                        'buffer_release', 'capture_disable', 'forced_sync_disable'}


def _mutated(change):
    data = deepcopy(MATRIX)
    change(data)
    return matrix_module.validate(matrix=data)


def _topic(data, topic_id):
    return next(topic for topic in data['topics'] if topic['id'] == topic_id)


def test_unknown_status_is_rejected():
    def change(data):
        _topic(data, 'RP32')['status']['research'] = 'done'

    assert any('unknown research state' in problem for problem in _mutated(change))


def test_duplicate_topic_is_rejected():
    def change(data):
        data['topics'].append(deepcopy(_topic(data, 'RP01')))

    assert any('topic declared twice: RP01' in problem for problem in _mutated(change))


def test_missing_research_topic_is_rejected():
    def change(data):
        data['topics'] = [topic for topic in data['topics'] if topic['id'] != 'RP32']

    assert any('research topic missing from matrix: RP32' in problem for problem in _mutated(change))


def test_recipe_removed_from_matrix_is_rejected():
    def change(data):
        data['axes']['recipes'] = [row for row in data['axes']['recipes'] if row['id'] != 'io_access']

    assert any('recipe in code but not in matrix: io_access' in problem for problem in _mutated(change))


def test_recipe_mechanism_drift_is_rejected():
    def change(data):
        next(row for row in data['axes']['recipes'] if row['id'] == 'lock_scope')['mechanisms'] = ['lock_contention']

    assert any('recipe lock_scope mechanisms differ from source' in problem for problem in _mutated(change))


def test_recipe_pattern_drift_is_rejected():
    def change(data):
        next(row for row in data['axes']['recipes'] if row['id'] == 'io_access')['patterns'] = ['P11.01', 'P99.99']

    assert any('recipe io_access patterns differ from source' in problem for problem in _mutated(change))
    assert any('uses unknown pattern P99.99' in problem for problem in _mutated(change))


def test_unowned_produced_mechanism_is_rejected():
    def change(data):
        data['axes']['uncovered_mechanisms'] = [row for row in data['axes']['uncovered_mechanisms']
                                                if row['id'] != 'gc_completion_wait']

    assert any('produced mechanism has no owner in matrix: gc_completion_wait' in problem
               for problem in _mutated(change))


def test_invented_mechanism_is_rejected():
    def change(data):
        data['axes']['uncovered_mechanisms'].append({'id': 'invented_mechanism', 'kind': 'no_action_recipe', 'reason': 'x'})

    assert any('declares an id no producer emits: invented_mechanism' in problem
               for problem in _mutated(change))


def test_stage_mechanism_with_recipe_is_rejected():
    def change(data):
        next(row for row in data['axes']['recipes'] if row['id'] == 'input_critical_path')['mechanisms'].append(
            'aosp_render_sync_wait')

    assert any('conflicting owner' in problem for problem in _mutated(change))


def test_artifact_without_consumer_is_rejected():
    def change(data):
        artifact = next(row for row in data['artifacts'] if row['path'].endswith('public_mechanism_baseline.json'))
        artifact['consumers'] = []

    assert any('claims production without a consumer' in problem for problem in _mutated(change))


def test_missing_artifact_file_is_rejected():
    def change(data):
        data['artifacts'].append({'path': 'src/perfsage/knowledge/not_a_real_file.json', 'kind': 'x',
                                  'runtime_status': 'none', 'consumers': []})

    assert any('artifact path does not exist' in problem for problem in _mutated(change))


def test_consumer_symbol_must_exist():
    def change(data):
        artifact = next(row for row in data['artifacts'] if row['path'].endswith('solution_patterns.json'))
        artifact['consumers'] = [{'path': 'src/perfsage/knowledge_registry.py', 'symbol': 'no_such_symbol_here'}]

    assert any('consumer symbol' in problem for problem in _mutated(change))


def test_baseline_digest_change_is_rejected():
    def change(data):
        data['baselines']['public_mechanism_baseline']['canonical_json_sha256'] = '0' * 64

    assert any('canonical digest changed' in problem for problem in _mutated(change))


def test_recipe_knowledge_revision_change_is_rejected():
    def change(data):
        data['baselines']['recipe_knowledge']['revision'] = 'optimization-knowledge/99'

    assert any('recipe knowledge revision differs' in problem for problem in _mutated(change))


def test_gap_kind_vocabulary_is_enforced():
    def change(data):
        next(gap for gap in data['gaps'] if gap['id'] == 'GAP.RP01.input-occurrence-identity')['kind'] = 'missing'

    assert any('unknown kind' in problem for problem in _mutated(change))


def test_gap_topic_mismatch_is_rejected():
    def change(data):
        next(gap for gap in data['gaps'] if gap['id'] == 'GAP.RP02.compose-no-recipe')['topic'] = 'RP01'

    assert any('belongs to RP01 but is referenced by RP02' in problem for problem in _mutated(change))


def test_wired_action_must_point_at_a_recipe_or_reference():
    def change(data):
        topic = _topic(data, 'RP02')
        topic['recipes'] = []
        topic['status']['action']['refs'] = []

    assert any('claims wired action without a recipe or code reference' in problem
               for problem in _mutated(change))


def test_missing_document_reference_is_rejected():
    def change(data):
        _topic(data, 'RP01')['docs'] = ['docs/architecture-v1/not-a-document.md']

    assert any('references missing document' in problem for problem in _mutated(change))


def test_matrix_rejects_unreadable_location():
    # No fixture directory involved: the loader must fail closed, not fall back.
    with pytest.raises(matrix_module.CoverageError):
        matrix_module.load('no-such-root')
