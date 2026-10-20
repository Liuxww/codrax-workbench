"""Admission metadata persistence/query tests, not native or business validation."""
import copy
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path

import pytest

from perfsage.knowledge import coverage_matrix, research_pool
from perfsage.knowledge import reviewed_research as intake

ROOT = Path(__file__).resolve().parents[1]
# These assertions bind the original RG1/RG2 history, not the growing default.
ORIGINAL_SNAPSHOT = '78b4499048686405eadb224ea342d86b6a5b2ef0161493a5c1fd33c389e44b15'


def asset():
    return intake.load(ORIGINAL_SNAPSHOT)


def test_real_loader_and_existing_pool_query_return_fixed_admissions():
    saved = asset()
    all_rows = research_pool.reviewed_decisions(ROOT, latest=False, snapshot=ORIGINAL_SNAPSHOT)
    latest = research_pool.reviewed_decisions(ROOT, snapshot=ORIGINAL_SNAPSHOT)
    assert all_rows['snapshot_id'] == latest['snapshot_id'] == saved['snapshot_id']
    assert all_rows['revision'] == latest['revision'] == 3
    assert all_rows['total'] == 32 and latest['total'] == 30
    assert len({row['proposal_key'] for row in latest['decisions']}) == 30
    assert sum(row['decision'] == 'accepted' for row in latest['decisions']) == 13
    assert sum(row['decision'] == 'needs_evidence' for row in latest['decisions']) == 17
    accepted = research_pool.reviewed_decisions(ROOT, owner='A10', decision='accepted', snapshot=ORIGINAL_SNAPSHOT)
    assert accepted['snapshot_id'] == saved['snapshot_id']
    assert accepted['total'] == 13
    assert all(row['owner'] == 'A10' for row in accepted['decisions'])


def test_latest_does_not_hide_history_or_promote_revision_two():
    latest = intake.query(ORIGINAL_SNAPSHOT)
    history = intake.query(ORIGINAL_SNAPSHOT, latest=False)
    for key in ('RP01.F01', 'RP04.P02'):
        rows = [row for row in history['decisions'] if row['proposal_key'] == key]
        assert [row['decision'] for row in rows] == ['revise', 'needs_evidence']
        assert [row['author_revision'] for row in rows] == [1, 2]
        assert rows[0]['author_bindings'] != rows[1]['author_bindings']
        assert next(row for row in latest['decisions'] if row['proposal_key'] == key)['decision'] == 'needs_evidence'
    queue = next(row for row in latest['decisions'] if row['proposal_key'] == 'RP04.P02')
    assert 'Full uint64 phase2' in ' '.join(queue['missing_evidence'])


def test_research_admission_keeps_engineering_approval_benefit_and_capture_unknown():
    for row in intake.query(ORIGINAL_SNAPSHOT)['decisions']:
        assert row['implementation_state'] == 'not_assessed'
        assert row['native_validation'] == 'not_run'
        assert row['release_approved'] is False
        assert row['benefit'] is None
        assert row['runtime_applicability'] == 'unknown_until_exact_build_and_capture_mapping'
        assert row['acquisition_status'] == 'not_observed_by_this_registration'
        assert row['accepted_scope'] and row['not_admitted'] and row['consumer_refs']
        assert row['missing_evidence'] and row['next_action']


def test_exact_dedup_reuses_shared_action_without_merging_frameworks():
    rows = {row['proposal_key']: row for row in intake.query(ORIGINAL_SNAPSHOT)['decisions']}
    assert rows['RP03.P03.consumer-constrained-work-shift']['dedupe_key'] == rows['RP01.O01']['dedupe_key']
    assert rows['RP03.P03.consumer-constrained-work-shift']['owner'] == rows['RP01.O01']['owner'] == 'A05'
    assert len({rows[key]['dedupe_key'] for key in ('RP08.P02', 'RP08.P03', 'RP08.P04')}) == 3
    axes = copy.deepcopy(rows['RP08.P02']['dedupe_axes'])
    for name in intake.AXES:
        changed = dict(axes, **{name: axes[name] + ':other'})
        assert intake.dedupe_key(changed) != intake.dedupe_key(axes)


def test_immutable_registration_replay_and_restore(tmp_path):
    batches = asset()['batches']
    previous = None
    for batch in batches:
        previous = intake.register_batch(tmp_path, batch, previous)
    restored = intake.load(previous)
    assert restored == asset()
    before = previous.stat().st_mtime_ns
    replay = intake.register_batch(tmp_path, batches[-1], previous)
    assert replay == previous and replay.stat().st_mtime_ns == before
    assert intake.query(replay) == intake.query(ORIGINAL_SNAPSHOT)
    assert len(list(tmp_path.glob('*.json'))) == 3
    assert not list(tmp_path.glob('.review-*'))


def test_conflicting_same_revision_is_atomic_and_preserves_previous(tmp_path):
    first = asset()['batches'][0]
    previous = intake.register_batch(tmp_path, first)
    before = {path.name: path.read_bytes() for path in tmp_path.iterdir()}
    conflict = copy.deepcopy(first)
    conflict['decisions'][0]['accepted_scope'] += ':different'
    with pytest.raises(intake.ReviewIntakeError, match='another digest'):
        intake.register_batch(tmp_path, conflict, previous)
    assert before == {path.name: path.read_bytes() for path in tmp_path.iterdir()}


def test_rejected_review_is_preserved_separately_from_implementation(tmp_path):
    batch = copy.deepcopy(asset()['batches'][0])
    batch['batch_id'] = 'synthetic-independent-rejection'
    batch['decisions'] = batch['decisions'][:1]
    batch['decisions'][0].update(decision='rejected', research_state='rejected')
    path = intake.register_batch(tmp_path, batch)
    result = intake.query(path, decision='rejected')
    assert result['total'] == 1
    assert result['decisions'][0]['research_state'] == 'rejected'
    assert result['decisions'][0]['implementation_state'] == 'not_assessed'
    assert result['decisions'][0]['benefit'] is None


def test_parallel_branches_are_explicit_and_do_not_claim_global_latest(tmp_path):
    batches = asset()['batches']
    previous = intake.register_batch(tmp_path, batches[0])
    with ThreadPoolExecutor(max_workers=2) as workers:
        paths = list(workers.map(lambda batch: intake.register_batch(tmp_path, batch, previous), batches[1:]))
    assert paths[0] != paths[1]
    assert all(intake.load(path)['revision'] == 2 for path in paths)
    assert intake.load(previous)['revision'] == 1
    merged = intake.register_batch(tmp_path, batches[2], paths[0])
    assert intake.load(merged) == asset()


def test_changed_snapshot_and_existing_target_are_rejected(tmp_path):
    state = asset()
    state['batches'][0]['decisions'][0]['accepted_scope'] += 'tampered'
    with pytest.raises(intake.ReviewIntakeError, match='identity mismatch'):
        intake.query(state)
    batch = asset()['batches'][0]
    path = intake.register_batch(tmp_path, batch)
    path.write_text('{}', encoding='utf8')
    with pytest.raises(intake.ReviewIntakeError, match='collision'):
        intake.register_batch(tmp_path, batch)
    assert not list(tmp_path.glob('.review-*'))


@pytest.mark.parametrize('field,value', [('implementation_state', 'implemented'),
                                      ('release_approved', True),
                                      ('benefit', 0), ('native_validation', 'passed')])
def test_cannot_register_research_as_product_acceptance(tmp_path, field, value):
    batch = copy.deepcopy(asset()['batches'][0])
    batch['decisions'][0][field] = value
    with pytest.raises(intake.ReviewIntakeError):
        intake.register_batch(tmp_path / 'never-created', batch)
    assert not (tmp_path / 'never-created').exists()


def test_frozen_first_round_and_existing_receipt_projection_are_unchanged():
    index_path = ROOT / 'src/perfsage/knowledge/research_pool_index.json'
    matrix_path = ROOT / 'src/perfsage/knowledge/knowledge_coverage_matrix.json'
    before = (index_path.read_bytes(), matrix_path.read_bytes())
    index, matrix = research_pool.load(ROOT), coverage_matrix.load(ROOT)
    packages = [research_pool.dispatch_view(index, matrix, 'RP%02d' % i) for i in range(1, 33)]
    fingerprint = hashlib.sha256(json.dumps(packages, sort_keys=True).encode()).hexdigest()
    original = copy.deepcopy(research_pool.receipt_decisions(index))
    intake.query(ORIGINAL_SNAPSHOT)
    research_pool.reviewed_decisions(ROOT, latest=False, snapshot=ORIGINAL_SNAPSHOT)
    assert (index_path.read_bytes(), matrix_path.read_bytes()) == before
    assert research_pool.receipt_decisions(index) == original
    after = [research_pool.dispatch_view(index, matrix, 'RP%02d' % i) for i in range(1, 33)]
    assert hashlib.sha256(json.dumps(after, sort_keys=True).encode()).hexdigest() == fingerprint
    assert len(original) == 15


def test_coverage_asset_supplement_is_explicit_and_does_not_change_raw_matrix():
    raw = coverage_matrix.load(ROOT)
    loaded = json.loads((ROOT / 'src/perfsage/knowledge/knowledge_coverage_matrix.json').read_text(encoding='utf8'))
    assert raw == loaded
    rows = coverage_matrix.artifacts(raw)
    supplement = [row for row in rows if row['kind'] == 'reviewed_research_intake']
    assert len(supplement) == 1
    assert supplement[0]['registration_revision'] == 'reviewed-research-intake/1'
    assert supplement[0]['runtime_status'] == 'offline_tool'
    assert coverage_matrix.validate(ROOT, raw) == []
    duplicate = copy.deepcopy(raw)
    duplicate['artifacts'].append(supplement[0])
    assert any('artifact declared twice' in value for value in coverage_matrix.validate(ROOT, duplicate))
    assert coverage_matrix.summary(raw)['supplement_revision'] == 'reviewed-research-intake/1'


def test_historical_bindings_remain_readable_and_current_bindings_match():
    checked = intake.verify_bindings(asset(), ROOT)
    changed = [row for row in checked['bindings'] if row['state'] != 'matches']
    assert len(changed) == 4  # Original RP01/RP04 revision1 MD/JSON retain their actual old hashes.
    assert all(row['state'] == 'historical_or_changed' for row in changed)
    assert {Path(row['path']).stem for row in changed} == {'RP01', 'RP04'}


def test_malformed_and_unknown_filters_do_not_become_empty_success(tmp_path):
    path = tmp_path / 'invalid.json'
    path.write_text('{broken', encoding='utf8')
    with pytest.raises(intake.ReviewIntakeError):
        intake.load(path)
    with pytest.raises(intake.ReviewIntakeError):
        intake.query(decision='implemented')
    with pytest.raises(intake.ReviewIntakeError):
        intake.query(latest='true')
    with pytest.raises(intake.ReviewIntakeError):
        intake.dedupe_key(dict(mechanism='same-label'))
