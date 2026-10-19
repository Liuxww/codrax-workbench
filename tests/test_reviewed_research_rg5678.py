"""Immutable research registration; no native implementation approval."""
from concurrent.futures import ThreadPoolExecutor
import copy
import hashlib
import json
from pathlib import Path

import pytest

from perfsage.knowledge import reviewed_research as intake, research_pool

ROOT = Path(__file__).resolve().parents[1]
OLD3 = '78b4499048686405eadb224ea342d86b6a5b2ef0161493a5c1fd33c389e44b15'
OLD5 = '26fc1e5be265ee602ac1ebd27d6c6cc7bbc44071f98d8f24bbae2a3615842e25'
SNAPSHOT11 = '150ec762deda3f602a747f054b33436e473b0a57d29b86def5944609171dec20'
REVIEW_DIR = ROOT / 'docs/agent-tasks/implementation-v2/research-reviews'


def read_review(stem):
    return json.loads((REVIEW_DIR / (stem + '.json')).read_text(encoding='utf8'))


def test_new_default_and_old_fixed_snapshots_are_distinct_and_preserved():
    history, latest = intake.query(SNAPSHOT11, latest=False), intake.query(SNAPSHOT11)
    assert history['revision'] == latest['revision'] == 11
    assert history['total'] == 174 and latest['total'] == 170
    assert len({r['proposal_key'] for r in latest['decisions']}) == 170
    assert {state: sum(r['decision'] == state for r in latest['decisions']) for state in intake.DECISIONS} == dict(
        accepted=86, revise=52, needs_evidence=32, rejected=0)
    old3, old5, new = intake.load(OLD3), intake.load(OLD5), intake.load(SNAPSHOT11)
    assert old3['revision'] == 3 and old5['revision'] == 5
    assert new['batches'][:5] == old5['batches']
    assert old5['batches'][:3] == old3['batches']
    assert intake.query(OLD3, latest=False)['total'] == 32
    assert intake.query(OLD5, latest=False)['total'] == 89
    assert intake.query(OLD5)['total'] == 87


@pytest.mark.parametrize('group,revision,stem,key,count', [
    ('RG5', 1, 'revisions/RG5-r1', 'reviews', 25),
    ('RG5', 2, 'revisions/RG5-r2', 'revision2_reviews', 1),
    ('RG5', 3, 'RG5', 'revision3_reviews', 1),
    ('RG6', 1, 'RG6', 'reviews', 19),
    ('RG7', 1, 'RG7', 'reviews', 27),
    ('RG8', 1, 'RG8', 'reviews', 12),
])
def test_each_new_batch_keeps_only_its_own_exact_adjudicated_items(group, revision, stem, key, count):
    original = read_review(stem)
    batch = next(b for b in intake.load()['batches'] if b['review_group'] == group and b['revision'] == revision)
    assert len(batch['decisions']) == len(original[key]) == count
    rows = {r['proposal_key']: r for r in batch['decisions']}
    assert set(rows) == {r['proposal_key'] for r in original[key]}
    for r in original[key]:
        saved = rows[r['proposal_key']]
        for field in ('decision', 'accepted_scope', 'next_action', 'author_revision'):
            assert saved[field] == r[field]
        assert saved['not_admitted'] == r.get('not_admitted', r.get('preserved_invariants'))
        assert saved['review_reason'] == r['reason']
        assert saved['owner'] == r['owner'].split('/')[0]
        assert saved['review_owner'] == r['owner']
        assert saved['dedupe_key'] == intake.dedupe_key(saved['dedupe_axes'])
        assert saved['implementation_state'] == 'not_assessed'
        assert saved['native_validation'] == 'not_run'
        assert saved['release_approved'] is False and saved['benefit'] is None
        assert saved['runtime_applicability'] == 'unknown_until_exact_build_and_capture_mapping'
        assert saved['acquisition_status'] == 'not_observed_by_this_registration'
        assert saved['author_bindings'][0]['sha256'] == r['author_md_sha256']
        assert saved['author_bindings'][1]['sha256'] == r['author_json_sha256']
        for binding in saved['author_bindings'] + batch['review_bindings']:
            assert hashlib.sha256((ROOT / binding['path']).read_bytes()).hexdigest() == binding['sha256']


def test_rg5_revision_lineage_preserves_both_revise_and_limited_acceptance():
    history = [r for r in intake.query(latest=False)['decisions'] if r['proposal_key'] == 'RP18.P02']
    assert [r['author_revision'] for r in history] == [1, 2, 3]
    assert [r['review_revision'] for r in history] == [1, 2, 3]
    assert [r['decision'] for r in history] == ['revise', 'revise', 'accepted']
    latest = next(r for r in intake.query()['decisions'] if r['proposal_key'] == 'RP18.P02')
    assert latest == history[-1]
    assert 'isBatch=false' in latest['accepted_scope']
    assert latest['provenance_requirements'] == read_review('RG5')['revision3_reviews'][0]['provenance_requirements']
    assert len({r['author_bindings'][1]['sha256'] for r in history}) == 3
    assert 'RG5-r1.json' in history[0]['review_bindings'][1]['path']
    assert 'RG5-r2.json' in history[1]['review_bindings'][1]['path']


def test_partial_reviews_do_not_invent_missing_topics_or_failures():
    data = intake.load()
    rg6 = next(b for b in data['batches'] if b['review_group'] == 'RG6')
    rg8 = next(b for b in data['batches'] if b['review_group'] == 'RG8')
    assert rg6['received_topics'] == ['RP21', 'RP22', 'RP23']
    assert rg6['missing_topics'] == ['RP24']
    assert rg8['received_topics'] == ['RP31', 'RP32']
    assert rg8['missing_topics'] == ['RP29', 'RP30']
    assert not {'RP24', 'RP29', 'RP30'} & {r['topic'] for r in intake.query()['decisions']}


def test_author_wrong_source_digests_are_preserved_alongside_reviewed_correct_ones():
    batch = next(b for b in intake.load()['batches'] if b['review_group'] == 'RG5' and b['revision'] == 1)
    mismatches = batch['author_source_digest_mismatches']
    assert len(mismatches) == 8
    assert all(r['author_sha256'] != r['actual_sha256'] for r in mismatches)
    assert all(r['author_sha_matches'] is False for r in mismatches)
    assert batch['source_provenance']
    for entry in mismatches:
        actual = [s for s in batch['source_provenance'] if s.get('path') == entry['path']]
        assert actual and all(s['sha256'] == entry['actual_sha256'] for s in actual)


def test_every_new_saved_batch_queries_and_replays_with_its_exact_identity(tmp_path):
    base = intake.load(OLD5)
    for batch in intake.load(SNAPSHOT11)['batches'][5:]:
        saved = intake.register_batch(tmp_path, batch, base)
        restored = intake.load(saved)
        assert restored['batches'][-1] == batch
        assert research_pool.reviewed_decisions(snapshot=saved)['snapshot_id'] == saved.stem
        before = saved.read_bytes()
        replay = intake.register_batch(tmp_path, batch, saved)
        assert replay == saved and replay.read_bytes() == before
        bad = copy.deepcopy(batch)
        bad['decisions'][0]['next_action'] += ': different body'
        with pytest.raises(intake.ReviewIntakeError, match='another digest'):
            intake.register_batch(tmp_path, bad, saved)
        assert saved.read_bytes() == before
        base = saved
    assert intake.load(base) == intake.load(SNAPSHOT11)
    assert len(list(tmp_path.glob('*.json'))) == 6


def test_parallel_partial_followups_remain_explicit_nonmerged_branches(tmp_path):
    previous = intake.load(OLD5)
    batches = intake.load()['batches'][8:10]  # RG6, RG7, not whole-workspace latest.
    with ThreadPoolExecutor(max_workers=2) as executor:
        paths = list(executor.map(lambda b: intake.register_batch(tmp_path, b, previous), batches))
    assert paths[0] != paths[1]
    assert all(intake.load(p)['revision'] == 6 for p in paths)
    assert {intake.load(p)['batches'][-1]['review_group'] for p in paths} == {'RG6', 'RG7'}
    assert intake.load(OLD5)['revision'] == 5


def test_incomplete_publication_is_not_a_saved_success_or_default_change(tmp_path, monkeypatch):
    before = intake.load()['snapshot_id']
    batch = intake.load()['batches'][-1]

    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt('cancel before atomic publication')

    monkeypatch.setattr(intake.os, 'link', interrupted)
    with pytest.raises(KeyboardInterrupt):
        intake.register_batch(tmp_path, batch, intake.load(OLD5))
    assert not list(tmp_path.iterdir())
    assert intake.load()['snapshot_id'] == before


def test_fixed_unknown_snapshot_and_existing_query_limits_still_fail_closed():
    with pytest.raises(intake.ReviewIntakeError, match='unknown fixed review snapshot id'):
        intake.query('0' * 64)
    data = intake.load()
    assert len(intake._canonical(data)) < intake.MAX_BYTES
    assert sum(len(b['decisions']) for b in data['batches']) < intake.MAX_RECORDS
    assert research_pool.reviewed_decisions(owner='not-an-owner')['decisions'] == []
    with pytest.raises(intake.ReviewIntakeError, match='unknown decision filter'):
        intake.query(decision='implemented')


def test_explicit_secondary_role_mentions_are_retained_separately_from_primary():
    rows = intake.query()['decisions']
    response = next(r for r in rows if r['proposal_key'] == 'RP32.F01')
    assert response['owner'] == 'A11'
    assert 'A13' in response['secondary_owners']
    assert response['secondary_responsibility_basis']
    # Existing owner filter remains primary-only; secondary responsibilities are a separate projection.
    primary = research_pool.reviewed_decisions(owner='A13')
    assert all(r['owner'] == 'A13' for r in primary['decisions'])
    assert 'RP32.F01' not in {r['proposal_key'] for r in primary['decisions']}


def test_saved_query_reads_only_fixed_metadata_not_review_or_author_bodies(monkeypatch):
    original = Path.open
    opened = []

    def bounded(path, *args, **kwargs):
        opened.append(path)
        assert path.name == intake.ASSET
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'open', bounded)
    result = research_pool.reviewed_decisions(snapshot=SNAPSHOT11, decision='accepted')
    assert result['total'] == 86 and opened


def test_read_over_limit_cannot_become_empty_or_a_valid_fixed_id(monkeypatch):
    import io
    monkeypatch.setattr(Path, 'open', lambda *args, **kwargs: io.BytesIO(b' ' * (intake.MAX_BYTES + 1)))
    with pytest.raises(intake.ReviewIntakeError, match='exceeds read bound'):
        intake.query(OLD5)
