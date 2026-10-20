"""Research metadata integration, not analysis/native or business validation."""
import copy
import hashlib
import json
from pathlib import Path

import pytest

from perfsage.knowledge import research_pool
from perfsage.knowledge import reviewed_research as intake

ROOT = Path(__file__).resolve().parents[1]
OLD = '78b4499048686405eadb224ea342d86b6a5b2ef0161493a5c1fd33c389e44b15'
CURRENT = '26fc1e5be265ee602ac1ebd27d6c6cc7bbc44071f98d8f24bbae2a3615842e25'


def review(group):
    return json.loads((ROOT / ('docs/agent-tasks/implementation-v2/research-reviews/%s.json' % group)).read_text(encoding='utf8'))


def test_default_query_consumes_both_new_batches_without_changing_prior_receipts():
    current = research_pool.reviewed_decisions(snapshot=CURRENT)
    history = research_pool.reviewed_decisions(snapshot=CURRENT, latest=False)
    old = research_pool.reviewed_decisions(snapshot=OLD, latest=False)
    assert current['snapshot_id'] == history['snapshot_id'] == CURRENT
    assert current['revision'] == 5 and current['total'] == 87
    assert history['total'] == 89
    assert old['revision'] == 3 and old['total'] == 32
    assert history['decisions'][:32] == old['decisions']
    assert {state: sum(row['decision'] == state for row in current['decisions'])
            for state in intake.DECISIONS} == dict(accepted=45, revise=18, needs_evidence=24, rejected=0)
    assert {row['review_group'] for row in current['decisions']} == {'RG1', 'RG2', 'RG3', 'RG4'}


@pytest.mark.parametrize('group,count', [('RG3', 24), ('RG4', 33)])
def test_every_review_decision_scope_and_author_binding_is_exact(group, count):
    original = review(group)
    rows = {row['proposal_key']: row for row in intake.query(CURRENT)['decisions'] if row['review_group'] == group}
    assert len(rows) == count
    assert set(rows) == {row['proposal_key'] for row in original['reviews']}
    for verdict in original['reviews']:
        row = rows[verdict['proposal_key']]
        for field in ('decision', 'accepted_scope', 'not_admitted', 'next_action'):
            assert row[field] == verdict[field]
        assert row['review_owner'] == verdict['owner']
        assert row['owner'] == verdict['owner'].split('/')[0]
        assert row['secondary_owners'] == verdict['owner'].split('/')[1:]
        assert row['dedupe_key'] == intake.dedupe_key(row['dedupe_axes'])
        assert row['implementation_state'] == 'not_assessed'
        assert row['native_validation'] == 'not_run'
        assert row['release_approved'] is False and row['benefit'] is None
        assert row['runtime_applicability'] == 'unknown_until_exact_build_and_capture_mapping'
        assert row['acquisition_status'] == 'not_observed_by_this_registration'
        for binding in row['author_bindings'] + row['review_bindings']:
            assert hashlib.sha256((ROOT / binding['path']).read_bytes()).hexdigest() == binding['sha256']


def test_research_accepted_subset_does_not_admit_the_whole_author_proposal():
    rows = {row['proposal_key']: row for row in intake.query(CURRENT)['decisions']}
    assert rows['RP11.P01']['dedupe_key'] == rows['RP12.P01']['dedupe_key']
    assert rows['RP15.P05.history-population-wiring']['owner'] == 'A04'
    assert rows['RP15.P05.history-population-wiring']['secondary_owners'] == ['A01', 'A02']
    assert rows['RP15.P01.cross-capture-equivalent-rejection']['decision'] == 'needs_evidence'
    assert rows['RP15.P01.cross-capture-equivalent-rejection']['accepted_scope'] in (None, '')
    assert rows['RP10.F03']['decision'] == 'revise'
    assert rows['RP10.F03']['accepted_scope'] is None
    assert '10%' in rows['RP10.F03']['next_action']
    # Original RG2 HiTrace limitation remains a historical decision, not auto-revised.
    old = {row['proposal_key']: row for row in intake.query(OLD)['decisions']}
    assert rows['RP05.F02']['not_admitted'] == old['RP05.F02']['not_admitted']


@pytest.mark.parametrize('snapshot,revision', [(OLD, 3), (CURRENT, 5)])
def test_content_id_load_only_clones_the_matching_prefix(monkeypatch, snapshot, revision):
    # The prefix IDs remain fixed; only the enclosing validated default grows.
    enclosing_revision = intake.load()['revision']
    original = copy.deepcopy
    clones = []

    def track(value, *args, **kwargs):
        if isinstance(value, dict) and value.get('schema') == intake.SCHEMA:
            clones.append(value.get('revision'))
        return original(value, *args, **kwargs)

    monkeypatch.setattr(intake.copy, 'deepcopy', track)
    data = intake.load(snapshot)
    assert data['revision'] == revision and data['snapshot_id'] == snapshot
    # One validation seal and one matched result, not a clone for each tested prefix.
    assert clones == [enclosing_revision, revision]
    data['batches'][0]['decisions'][0]['next_action'] = 'caller mutation'
    assert intake.load(snapshot)['batches'][0]['decisions'][0]['next_action'] != 'caller mutation'


def test_unknown_id_is_a_failed_fixed_lookup_and_does_not_open_a_filename(monkeypatch):
    actual = Path.open
    opened = []

    def track(path, *args, **kwargs):
        opened.append(path)
        return actual(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'open', track)
    with pytest.raises(intake.ReviewIntakeError, match='unknown fixed review snapshot id'):
        intake.query('0' * 64)
    assert opened and all(path.name == intake.ASSET for path in opened)


def test_explicit_path_retains_path_semantics_even_if_name_is_a_digest(tmp_path):
    original = intake.load(OLD)
    path = tmp_path / ('1' * 64)
    path.write_text(json.dumps(original), encoding='utf8')
    assert intake.load(path) == original
    assert intake.query(path)['snapshot_id'] == OLD


def test_non_prefix_branch_requires_its_explicit_saved_path(tmp_path):
    base = intake.load(OLD)
    current = intake.load(CURRENT)
    branch = intake.register_batch(tmp_path, current['batches'][4], base)
    branch_data = intake.load(branch)
    assert branch_data['revision'] == 4
    assert intake.query(branch)['total'] == 63
    with pytest.raises(intake.ReviewIntakeError, match='unknown fixed review snapshot id'):
        intake.query(branch_data['snapshot_id'])


def test_new_batches_are_saved_immutable_replayed_and_conflicts_refused(tmp_path):
    previous = intake.load(OLD)
    current = intake.load(CURRENT)
    for batch in current['batches'][3:]:
        previous = intake.register_batch(tmp_path, batch, previous)
    assert intake.load(previous) == current
    saved = {path.name: path.read_bytes() for path in tmp_path.iterdir()}
    replay = intake.register_batch(tmp_path, current['batches'][-1], previous)
    assert replay == previous
    assert saved == {path.name: path.read_bytes() for path in tmp_path.iterdir()}
    conflict = copy.deepcopy(current['batches'][-1])
    conflict['decisions'][0]['not_admitted'] += ': changed'
    with pytest.raises(intake.ReviewIntakeError, match='another digest'):
        intake.register_batch(tmp_path, conflict, previous)
    assert saved == {path.name: path.read_bytes() for path in tmp_path.iterdir()}


@pytest.mark.parametrize('scope', [None, ''])
def test_accepted_still_requires_an_explicit_nonempty_scope(tmp_path, scope):
    batch = copy.deepcopy(intake.load(CURRENT)['batches'][-1])
    row = next(row for row in batch['decisions'] if row['decision'] == 'accepted')
    row['accepted_scope'] = scope
    with pytest.raises(intake.ReviewIntakeError, match='explicit admitted scope'):
        intake.register_batch(tmp_path / 'not-created', batch)
    assert not (tmp_path / 'not-created').exists()


@pytest.mark.parametrize('decision,scope', [('revise', None), ('needs_evidence', ''), ('rejected', None)])
def test_nonaccepted_keeps_no_admitted_scope_and_other_requirements(tmp_path, decision, scope):
    batch = copy.deepcopy(intake.load(CURRENT)['batches'][-1])
    batch['decisions'] = batch['decisions'][:1]
    row = batch['decisions'][0]
    row.update(decision=decision, research_state=decision, accepted_scope=scope)
    saved = intake.register_batch(tmp_path, batch)
    assert intake.query(saved)['decisions'][0]['accepted_scope'] == scope
    row['not_admitted'] = ''
    with pytest.raises(intake.ReviewIntakeError, match='not_admitted'):
        intake.register_batch(tmp_path / 'not-created', batch)
    row['not_admitted'] = 'explicit rejection'
    del row['accepted_scope']
    with pytest.raises(intake.ReviewIntakeError, match='explicit admitted scope'):
        intake.register_batch(tmp_path / 'not-created', batch)


def test_current_bounds_and_identity_validation_also_guard_fixed_id_lookup(monkeypatch):
    raw = (ROOT / 'src/perfsage/knowledge/reviewed_research_intake.json').read_bytes()
    assert len(raw) < intake.MAX_BYTES
    assert sum(len(batch['decisions']) for batch in intake.load(CURRENT)['batches']) < intake.MAX_RECORDS
    tampered = json.loads(raw)
    tampered['batches'][0]['decisions'][0]['next_action'] = 'tampered'
    monkeypatch.setattr(Path, 'open', lambda *args, **kwargs: __import__('io').BytesIO(json.dumps(tampered).encode()))
    with pytest.raises(intake.ReviewIntakeError, match='identity mismatch'):
        intake.load(OLD)


def test_dispatch_view_uses_real_saved_query_with_owner_filters():
    for owner in ('A03', 'A04', 'A05', 'A10', 'A11', 'A16'):
        query = research_pool.reviewed_decisions(snapshot=CURRENT, owner=owner, decision='accepted')
        assert query['snapshot_id'] == CURRENT
        assert query['filters'] == dict(owner=owner, decision='accepted', latest=True)
        assert query['total'] == len(query['decisions'])
        assert all(row['owner'] == owner and row['decision'] == 'accepted' for row in query['decisions'])
