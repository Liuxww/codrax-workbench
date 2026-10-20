"""RP25-R2 admission persistence only: no native span or causal claim."""
import copy
import hashlib
from pathlib import Path

import pytest

from perfsage.knowledge import research_pool, reviewed_research as intake

ROOT = Path(__file__).resolve().parents[1]
OLD11 = '150ec762deda3f602a747f054b33436e473b0a57d29b86def5944609171dec20'
BINDINGS = {
    'docs/agent-tasks/implementation-v2/research-deliveries/RP25-R2.md':
        'f6df7ac0712dd7297e8f53873d15b1170840020aa1e1186d04812b3fcc197aed',
    'docs/agent-tasks/implementation-v2/research-deliveries/RP25-R2.json':
        '4c5c248fc1f5ecd11e15cdc7639fa93ea03019128ea29dc6d0756894b2168013',
    'docs/agent-tasks/implementation-v2/research-reviews/RG7-RP25-R2.md':
        'b9603faec7dec7df4ff37f7957f0901cdac9e45f33d16c85c025b7ab179f2f79',
    'docs/agent-tasks/implementation-v2/research-reviews/RG7-RP25-R2.json':
        '49b8c3b0d06562ea98dc88461004fcfbbc6e3958158d7dae21726b495332e554',
}


def current_row():
    return next(row for row in intake.query()['decisions'] if row['proposal_key'] == 'RP25.P2')


def test_new_snapshot_appends_one_review_and_preserves_all_previous_batches():
    old, new = intake.load(OLD11), intake.load()
    assert (old['revision'], new['revision']) == (11, 12)
    assert new['batches'][:-1] == old['batches']
    assert intake.query(OLD11, latest=False)['total'] == 174
    assert intake.query(latest=False)['total'] == 175
    assert intake.query(OLD11)['total'] == intake.query()['total'] == 170
    batch = new['batches'][-1]
    assert (batch['batch_id'], batch['revision'], batch['review_group']) == ('RG7-RP25-R2', 2, 'RG7')
    assert [row['proposal_key'] for row in batch['decisions']] == ['RP25.P2']


def test_research_revision_does_not_overwrite_original_revise_or_its_bindings():
    history = [row for row in intake.query(latest=False)['decisions'] if row['proposal_key'] == 'RP25.P2']
    assert [row['decision'] for row in history] == ['revise', 'accepted']
    assert [row['author_revision'] for row in history] == [1, 2]
    old = next(row for row in intake.query(OLD11)['decisions'] if row['proposal_key'] == 'RP25.P2')
    assert history[0] == old and history[1] == current_row()
    assert old['author_bindings'] != current_row()['author_bindings']
    assert current_row()['prior_review']['decision'] == 'revise'
    assert current_row()['prior_review']['preserved'] is True


def test_exact_review_author_bindings_and_limited_raw_point_defaults():
    row = current_row()
    observed = {binding['path']: binding['sha256'] for binding in row['author_bindings'] + row['review_bindings']}
    assert observed == BINDINGS
    for path, sha in observed.items():
        assert hashlib.sha256((ROOT/path).read_bytes()).hexdigest() == sha
    assert row['admitted_fact_defaults'] == dict(accounting_span=None, comparison_status='not_comparable', window_wait_ns=None)
    assert 'accounting_span=null' in row['accepted_scope']
    assert 'window_wait_ns=null' in row['accepted_scope']
    assert len(row['not_admitted']) == 7
    assert len(row['source_evidence']) == 26
    assert all(source['body_verified'] and source['commit_path_verified'] for source in row['source_evidence'])
    assert {i['id'] for i in row['contract_gaps']} == {'I1', 'I2', 'I3', 'E1', 'I4', 'V1', 'B1'}


def test_no_native_implementation_or_production_benefit_is_implied():
    row = current_row()
    assert row['research_state'] == 'research_accepted'
    assert row['implementation_state'] == 'not_assessed'
    assert row['native_validation'] == 'not_run'
    assert row['release_approved'] is False and row['benefit'] is None
    assert row['runtime_applicability'] == 'unknown_until_exact_build_and_capture_mapping'
    assert row['acquisition_status'] == 'not_observed_by_this_registration'
    assert row['owner'] == 'A10'
    assert set(row['secondary_owners']) == {'A00', 'A01', 'A02'}
    assert intake.query(OLD11)['decisions'] != intake.query()['decisions']


def test_saved_replay_conflict_and_restore_are_exact_and_atomic(tmp_path):
    old, batch = intake.load(OLD11), intake.load()['batches'][-1]
    path = intake.register_batch(tmp_path, batch, old)
    assert intake.load(path) == intake.load()
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    assert intake.register_batch(tmp_path, batch, path) == path
    assert intake.query(path) == intake.query()
    changed = copy.deepcopy(batch)
    changed['decisions'][0]['accepted_scope'] += 'conflicting body'
    with pytest.raises(intake.ReviewIntakeError, match='another digest'):
        intake.register_batch(tmp_path, changed, path)
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before


def test_query_consumers_keep_fixed_id_and_filtered_count():
    q = research_pool.reviewed_decisions(owner='A10', decision='accepted')
    row = next(r for r in q['decisions'] if r['proposal_key'] == 'RP25.P2')
    assert q['snapshot_id'] == intake.load()['snapshot_id']
    assert q['revision'] == 12 and row == current_row()
    old = research_pool.reviewed_decisions(snapshot=OLD11, owner='A10', decision='accepted')
    assert old['revision'] == 11 and old['snapshot_id'] == OLD11
    assert all(r['proposal_key'] != 'RP25.P2' for r in old['decisions'])
    assert q['total'] == old['total'] + 1


def test_existing_hard_limits_and_historical_snapshot_ids_still_apply():
    assert intake.MAX_BYTES == 1048576 and intake.MAX_RECORDS == 256
    assert len(intake._canonical(intake.load())) < intake.MAX_BYTES
    assert sum(len(b['decisions']) for b in intake.load()['batches']) == 175 < intake.MAX_RECORDS
    assert intake.query('78b4499048686405eadb224ea342d86b6a5b2ef0161493a5c1fd33c389e44b15')['total'] == 30
    assert intake.query('26fc1e5be265ee602ac1ebd27d6c6cc7bbc44071f98d8f24bbae2a3615842e25')['total'] == 87
    with pytest.raises(intake.ReviewIntakeError, match='unknown fixed'):
        intake.query('0' * 64)
