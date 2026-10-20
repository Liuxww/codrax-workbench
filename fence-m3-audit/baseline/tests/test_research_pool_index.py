"""R00 frozen research pool: it must stay consistent with K01, sources and locations.

Static metadata checks only: no analysis, no Trace, no product state. Negative
cases mutate an in-memory copy, so a failing check never edits the pool or the
repository.
"""
from copy import deepcopy

import pytest

from perfsage.knowledge import coverage_matrix as k01
from perfsage.knowledge import research_pool as pool

INDEX = pool.load()
MATRIX = k01.load()
PROBLEMS = pool.validate(index=INDEX)


def test_pool_matches_k01_sources_and_deliverable_locations():
    assert PROBLEMS == []


def test_summary_covers_every_topic_group_and_objective():
    summary = pool.summary(index=INDEX)
    assert summary['revision'] == 'research-pool/1'
    assert summary['topics'] == 32
    assert summary['review_groups'] == 8
    assert summary['sources'] == 17
    assert summary['source_gaps'] == 10
    assert summary['dispatchable_gaps'] >= 60
    assert summary['topics_without_upstream'] == 6
    assert summary['by_objective']['jank'] > 0
    assert summary['by_objective']['startup'] > 0
    assert summary['by_objective']['interaction_latency'] > 0
    assert summary['source_pins']['commit'] >= 9


def test_every_topic_and_group_has_a_unique_deliverable_location():
    paths = []
    for row in INDEX['topics']:
        paths += [row['deliverable']['md'], row['deliverable']['json']]
    for row in INDEX['review_groups']:
        paths += [row['deliverable']['md'], row['deliverable']['json']]
    assert len(paths) == len(set(paths)) == 80
    assert all(path.startswith('docs/agent-tasks/implementation-v2/') for path in paths)


def test_dispatch_view_is_self_contained():
    view = pool.dispatch_view(INDEX, MATRIX, 'RP26')
    assert view['package_id'] == 'R00-RP26'
    assert view['revision'] == 'research-pool/1'
    assert view['objectives'] == ['jank', 'interaction_latency']
    assert view['objective_labels'] == {'jank': '丢帧', 'interaction_latency': '操作响应慢'}
    assert view['reviewer']['id'] == 'RG7'
    assert view['owner'] == 'A10'
    assert len(view['subquestions']) == len(pool.topic(INDEX, 'RP26')['gaps']) == 4
    assert view['boundary']['write'] == [
        'docs/agent-tasks/implementation-v2/research-deliveries/RP26.md',
        'docs/agent-tasks/implementation-v2/research-deliveries/RP26.json',
    ]
    assert view['boundary']['read'] and view['boundary']['forbidden']
    assert all(source['pin'] for source in view['sources'])
    assert any(source['pin_kind'] == 'commit' for source in view['sources'])


def test_subquestions_are_stable_gap_ids_with_required_facts():
    for row in INDEX['topics']:
        for question in pool.subquestions(INDEX, MATRIX, row['id']):
            assert question['gap'].startswith('GAP.%s.' % row['id'])
            assert question['question']
            assert question['disposition_expected']
            if question['kind'] not in ('unobservable_private', 'design_boundary'):
                assert question['required_facts'], question['gap']


def test_studied_boundary_topics_are_dispatched_as_boundary_not_re_read():
    view = pool.dispatch_view(INDEX, MATRIX, 'RP03')
    assert [item['kind'] for item in view['subquestions']] == ['design_boundary']
    assert view['subquestions'][0]['state'] == 'by_design'
    assert '实测' in view['existing']['conclusion']


def test_open_k01_gaps_are_all_dispatched():
    dispatched = {gap for row in INDEX['topics'] for gap in row['gaps']}
    open_gaps = {gap['id'] for gap in MATRIX['gaps']
                 if gap['state'] == 'open' and str(gap['topic']).startswith('RP')}
    assert open_gaps <= dispatched


def _mutated(change):
    data = deepcopy(INDEX)
    change(data)
    return pool.validate(index=data)


def _topic(data, topic_id):
    return next(row for row in data['topics'] if row['id'] == topic_id)


def test_duplicate_topic_is_rejected():
    def change(data):
        data['topics'].append(deepcopy(_topic(data, 'RP01')))

    assert any('topic declared twice: RP01' in problem for problem in _mutated(change))


def test_missing_topic_is_rejected():
    def change(data):
        data['topics'] = [row for row in data['topics'] if row['id'] != 'RP32']

    assert any('research topic missing from pool: RP32' in problem for problem in _mutated(change))


def test_reviewer_must_match_the_group():
    def change(data):
        _topic(data, 'RP01')['reviewer'] = 'RG2'

    assert any('reviewer' in problem and 'RG2' in problem for problem in _mutated(change))


def test_deliverable_paths_must_be_canonical():
    def change(data):
        _topic(data, 'RP01')['deliverable']['md'] = 'docs/agent-tasks/implementation-v2/research-deliveries/RP01-draft.md'

    assert any('deliverable paths are not canonical' in problem for problem in _mutated(change))


def test_unknown_source_is_rejected():
    def change(data):
        _topic(data, 'RP01')['sources'] = ['no-such-source']

    assert any('references unknown source no-such-source' in problem for problem in _mutated(change))


def test_commit_pin_must_be_40_hex():
    def change(data):
        next(row for row in data['source_catalog'] if row['id'] == 'oh-ipc')['pin'] = 'aa4cde3'

    assert any('commit pin is not 40 hex' in problem for problem in _mutated(change))


def test_missing_mirror_is_rejected():
    def change(data):
        next(row for row in data['source_catalog'] if row['id'] == 'aosp-base')['mirror'] = 'outputs/not-a-mirror.git'

    assert any('mirror missing' in problem for problem in _mutated(change))


def test_missing_project_reference_is_rejected():
    def change(data):
        _topic(data, 'RP01')['project_refs'] = ['native/not_a_real_file.h']

    assert any('project_ref missing' in problem for problem in _mutated(change))


def test_unknown_k01_gap_is_rejected():
    def change(data):
        _topic(data, 'RP01')['gaps'] = ['GAP.RP01.invented']

    assert any('references unknown K01 gap' in problem for problem in _mutated(change))


def test_open_gap_left_undispatched_is_rejected():
    def change(data):
        _topic(data, 'RP26')['gaps'] = _topic(data, 'RP26')['gaps'][:-1]

    assert any('leaves open K01 gaps undispatched' in problem for problem in _mutated(change))


def test_group_must_cover_four_topics():
    def change(data):
        next(row for row in data['review_groups'] if row['id'] == 'RG1')['topics'] = ['RP01', 'RP02', 'RP03']

    assert any('must cover 4 topics' in problem for problem in _mutated(change))


def test_topics_must_be_covered_exactly_once():
    def change(data):
        next(row for row in data['review_groups'] if row['id'] == 'RG2')['topics'].append('RP01')

    assert any('cover every topic exactly once' in problem for problem in _mutated(change))


def test_source_gap_must_block_known_topics():
    def change(data):
        data['source_gaps'][0]['blocks'] = ['RP99']

    assert any('blocks unknown topic RP99' in problem for problem in _mutated(change))


def test_frozen_matrix_digest_is_enforced():
    def change(data):
        data['frozen_at']['k01_matrix_sha256'] = '0' * 64

    assert any('frozen K01 matrix digest changed' in problem for problem in _mutated(change))


def test_dispatch_rules_are_required():
    def change(data):
        del data['dispatch_rules']['dedup_rule']

    assert any('dispatch rule missing or empty: dedup_rule' in problem for problem in _mutated(change))


def test_disposition_vocabulary_is_frozen():
    def change(data):
        data['handoff_rules']['disposition_vocabulary'] = ['needs_context']

    assert any('disposition vocabulary' in problem for problem in _mutated(change))


def test_topic_objectives_must_be_in_scope():
    def change(data):
        _topic(data, 'RP01')['objectives'] = ['memory']

    assert any('objectives invalid' in problem for problem in _mutated(change))


def test_existing_refs_must_exist_in_k01():
    def change(data):
        _topic(data, 'RP02')['existing']['k01_refs'] = ['not_a_mechanism']

    assert any('reuses unknown K01 id not_a_mechanism' in problem for problem in _mutated(change))


def test_pool_rejects_unreadable_location():
    with pytest.raises(pool.PoolError):
        pool.load('no-such-root')


# --- review reception (batch scoped) -----------------------------------------

def _author_keys(topic_id):
    import json
    from pathlib import Path
    path = Path(pool.repo_root()) / pool.DELIVERY_DIR / ('%s.json' % topic_id)
    data = json.loads(path.read_text(encoding='utf8'))
    return {proposal.get('proposal_key') or proposal.get('key') for proposal in data['proposals']}


def _batch(batch_id):
    return next(batch for batch in pool.receipts(INDEX) if batch['batch_id'] == batch_id)


def _batch_decisions(batch_id):
    return [dict(row, batch_id=batch_id) for row in _batch(batch_id)['decisions']]


def test_reception_registers_rg1_batch_without_approval():
    assert [batch['batch_id'] for batch in pool.receipts(INDEX)] == ['RG1-1', 'RG8-1']
    batch = _batch('RG1-1')
    assert batch['review_group'] == 'RG1'
    assert batch['reviewed_topics'] == ['RP01', 'RP02', 'RP03', 'RP04']
    assert batch['counts'] == {'total': 15, 'accepted': 3, 'revise': 2, 'needs_evidence': 10}
    decisions = _batch_decisions('RG1-1')
    assert len(decisions) == 15
    assert all(row['product_approved'] is False for row in decisions)
    assert all(row['benefit_validated'] is False for row in decisions)
    assert all(row['engineering_evidence_outstanding'] for row in decisions)
    boundaries = INDEX['review_reception']['boundaries']
    assert boundaries['no_code_change'] and boundaries['no_product_approval'] and boundaries['no_publish']


def test_rg1_decisions_cover_exactly_the_author_proposals():
    author = set()
    for topic_id in ('RP01', 'RP02', 'RP03', 'RP04'):
        author |= _author_keys(topic_id)
    assert len(author) == 15
    assert {row['proposal_key'] for row in _batch_decisions('RG1-1')} == author


def test_rg1_accepted_items_link_existing_knowledge_and_keep_gaps_open():
    matrix = k01.load()
    gaps = {gap['id']: gap for gap in matrix['gaps']}
    accepted = [row for row in _batch_decisions('RG1-1') if row['decision'] == 'accepted']
    assert {row['proposal_key'] for row in accepted} == {
        'RP03.P01.preserve-stage-only', 'RP02.rs2-list-reuse.v1', 'RP04.P01'}
    for row in accepted:
        assert row['duplicate_of'], row['proposal_key']
        assert row['evidence_type'] == 'existing_capability'
        assert row['reception'] not in ('implemented', 'verified')
        for link in row['kb_links']:
            assert link in gaps, link
            assert gaps[link]['state'] in ('open', 'by_design')


def test_rg1_two_revisions_return_to_rp01_and_rp04():
    requests = {row['proposal_key']: row for row in _batch('RG1-1')['revision_requests']}
    assert set(requests) == {'RP01.F01', 'RP04.P02'}
    assert requests['RP01.F01']['topic'] == 'RP01'
    assert requests['RP04.P02']['topic'] == 'RP04'
    for row in requests.values():
        assert row['status'] == 'returned_for_revision'
        assert len(row['requirements']) >= 4
        assert row['close_when'] and row['must_not']


def test_rg1_needs_evidence_is_deduped_with_one_primary_owner():
    needs = [row for row in _batch_decisions('RG1-1') if row['decision'] == 'needs_evidence']
    groups = _batch('RG1-1')['dedupe_groups']
    assert len(needs) == 10 and len(groups) == 9
    grouped = [member for group in groups for member in group['members']]
    assert sorted(grouped) == sorted(row['proposal_key'] for row in needs)
    for group in groups:
        assert group['mechanism'] and group['missing_condition']
        assert group['version_domain'] and group['fact_capability'] and group['primary_owner']
        for member in group['members']:
            row = next(item for item in needs if item['proposal_key'] == member)
            assert row['primary_owner'] == group['primary_owner']
            assert row['evidence_type'] == group['evidence_type']
    kinds = {group['evidence_type'] for group in groups}
    assert {'source_evidence', 'native_behavior', 'action_conditions', 'cross_frame'} <= kinds
    assert {row['primary_owner'] for row in needs} <= {'A10', 'A05', 'A06'}


def test_priority_handoff_sends_rp03_p02_to_drawing_owner():
    handoffs = pool.priority_handoffs(INDEX)
    assert len(handoffs) == 1
    handoff = handoffs[0]
    assert handoff['proposal_key'] == 'RP03.P02.verify-production-stage-context'
    assert handoff['topic'] == 'RP03'
    assert handoff['primary_owner'] == 'A10'
    assert handoff['status'] == 'awaiting_owner_ack'
    steps = ' '.join(handoff['required_verification'])
    assert 'same-source-digest' in steps
    assert '原始合成' in steps and 'native_unit' in steps and '读回' in steps
    assert any('不修改代码' in item for item in handoff['do_not'])
    assert handoff['acceptance']


def _reception(data):
    return data['review_reception']['batches'][0]


def test_reception_counts_mismatch_is_rejected():
    def change(data):
        _reception(data)['counts']['accepted'] = 4

    assert any('counts' in problem and 'differ' in problem for problem in _mutated(change))


def test_unknown_decision_value_is_rejected():
    def change(data):
        _reception(data)['decisions'][0]['decision'] = 'approved'

    assert any('unknown value' in problem for problem in _mutated(change))


def test_accepted_without_duplicate_link_is_rejected():
    def change(data):
        _reception(data)['decisions'][0]['duplicate_of'] = []

    assert any('must record duplicate_of' in problem for problem in _mutated(change))


def test_accepted_must_not_claim_implementation():
    def change(data):
        _reception(data)['decisions'][0]['reception'] = 'implemented'

    assert any('must not claim implementation' in problem for problem in _mutated(change))


def test_needs_evidence_without_group_is_rejected():
    def change(data):
        _reception(data)['dedupe_groups'] = _reception(data)['dedupe_groups'][:-1]

    assert any('do not cover needs_evidence exactly' in problem for problem in _mutated(change))


def test_dedupe_group_owner_must_match_members():
    def change(data):
        _reception(data)['dedupe_groups'][0]['primary_owner'] = 'A10'

    assert any('owner differs' in problem for problem in _mutated(change))


def test_revision_request_must_exist_for_each_revise():
    def change(data):
        _reception(data)['revision_requests'] = _reception(data)['revision_requests'][:-1]

    assert any('revision requests do not match' in problem for problem in _mutated(change))


def test_product_approval_in_reception_is_rejected():
    def change(data):
        _reception(data)['decisions'][1]['product_approved'] = True

    assert any('must not approve the product' in problem for problem in _mutated(change))


def test_priority_handoff_must_target_needs_evidence():
    def change(data):
        _reception(data)['priority_handoff']['proposal_key'] = 'RP03.P01.preserve-stage-only'

    assert any('priority handoff must target a needs_evidence decision' in problem
               for problem in _mutated(change))


def test_candidate_gap_must_bind_its_decision_topic():
    def change(data):
        _reception(data)['candidate_gaps'][0]['topic'] = 'RP02'

    assert any('is not the topic of its decision' in problem for problem in _mutated(change))

    def orphan(data):
        _reception(data)['candidate_gaps'].append(
            {'id': 'GAP.RP09.orphan', 'topic': 'RP09', 'reason': 'x', 'evidence': 'y'})

    assert any('is not referenced by any decision' in problem for problem in _mutated(orphan))


def test_review_artifact_must_exist():
    def change(data):
        _reception(data)['review_artifacts'] = ['docs/agent-tasks/implementation-v2/research-reviews/RG1-missing.md']

    assert any('reception artifact missing' in problem for problem in _mutated(change))


def test_missing_author_proposal_decision_is_rejected():
    def change(data):
        _reception(data)['decisions'] = [row for row in _reception(data)['decisions']
                                         if row['proposal_key'] != 'RP04.P04']

    assert any('keys differ from author proposals' in problem for problem in _mutated(change))


def test_reception_pins_the_reviewed_author_artifacts():
    artifacts = _reception(INDEX)['author_artifacts']
    assert set(artifacts) == {'RP01', 'RP02', 'RP03', 'RP04'}
    for topic_id, entry in artifacts.items():
        assert entry['reviewed_revision'] == 1
        assert len(entry['json_sha256']) == 64 and len(entry['md_sha256']) == 64
    # RP01/RP04 were revised after the review; the reception must keep that visible.
    for topic_id in ('RP01', 'RP04'):
        assert artifacts[topic_id]['observed_revision'] == 2
        assert 'revision 2' in artifacts[topic_id]['drift_note']
        assert '未被 RG1 复核' in artifacts[topic_id]['drift_note']
    for topic_id in ('RP02', 'RP03'):
        assert artifacts[topic_id]['observed_revision'] == 1


def test_changed_author_artifact_invalidates_the_reception():
    def change(data):
        _reception(data)['author_artifacts']['RP02']['json_sha256'] = '0' * 64

    assert any('changed since reception' in problem for problem in _mutated(change))


def test_revised_author_artifact_requires_a_drift_note():
    def change(data):
        _reception(data)['author_artifacts']['RP01'].pop('drift_note')

    assert any('without a drift_note' in problem for problem in _mutated(change))


def test_reception_must_keep_every_reviewed_author_artifact():
    def change(data):
        _reception(data)['author_artifacts'].pop('RP03')

    assert any('lost the reviewed author artifact of RP03' in problem for problem in _mutated(change))


# --- RG8 full-view reception (append_only_rounds, revision 4) ------------------

def _rg8():
    return _batch('RG8-1')


def _rg8_decisions():
    return _batch_decisions('RG8-1')


def test_rg8_registers_the_final_view_not_the_historical_receipt():
    batch = _rg8()
    assert batch['review_group'] == 'RG8'
    assert batch['reviewed_topics'] == ['RP29', 'RP30', 'RP31', 'RP32']
    assert batch['counts'] == {'total': 25, 'accepted': 11, 'revise': 11, 'needs_evidence': 3}
    history = batch['review_history']
    assert history['historical_revision'] == 1
    assert history['historical_scope'] == ['RP31', 'RP32']
    assert history['historical_counts'] == {'total': 12, 'accepted': 4, 'revise': 6, 'needs_evidence': 2}
    assert history['final_revision'] == 6
    assert history['integrity_receipt_revision'] == 5
    assert history['final_counts'] == batch['counts']
    assert 'append_only_rounds' in history['note']
    rounds = {row['revision']: row for row in history['rounds']}
    assert sorted(rounds) == [2, 3, 4, 5, 6]
    assert rounds[4]['counts'] == {'accepted': 10, 'revise': 12, 'needs_evidence': 3}
    assert rounds[6]['kind'] == 'A05_fixed_submission_two_key_rereview'
    assert sorted(rounds[6]['keys']) == ['RP29.F02.decoder-target-trace-crosscheck.v1', 'RP30.R01']


def test_rg8_decisions_cover_the_four_author_bundles():
    author = set()
    for topic_id in ('RP29', 'RP30', 'RP31', 'RP32'):
        author |= _author_keys(topic_id)
    assert len(author) == 25
    assert {row['proposal_key'] for row in _rg8_decisions()} == author
    counts = {name: sum(1 for row in _rg8_decisions() if row['decision'] == name)
              for name in ('accepted', 'revise', 'needs_evidence')}
    assert counts == {'accepted': 11, 'revise': 11, 'needs_evidence': 3}


def test_rg8_accepted_are_limited_scopes_with_five_stage_records():
    accepted = [row for row in _rg8_decisions() if row['decision'] == 'accepted']
    assert len(accepted) == 11
    assert {row['proposal_key'] for row in accepted} == {
        'RP29.E01.existing-image-capability.v1', 'RP29.A01.readback-consumer-gate.v1',
        'RP29.M01.media-codec-coverage-declaration.v1', 'RP29.W01.web-content-producer-only.v1',
        'RP29.X01.rejected-claims.v1', 'RP29.F02.decoder-target-trace-crosscheck.v1',
        'RP30.R04', 'RP31.P01', 'RP31.P02', 'RP32.F04', 'RP32.O01'}
    for row in accepted:
        assert row['acceptance_scope'], row['proposal_key']
        assert row['not_closing'], row['proposal_key']
        assert row['duplicate_of'], row['proposal_key']
        assert row['reception'] not in ('implemented', 'verified')
        assert row['product_approved'] is False and row['benefit_validated'] is False
        stages = dict(_rg8()['default_stages'])
        stages.update(row.get('stages') or {})
        assert stages['research_admission'] == 'limited'
        assert stages['code_implementation'] == 'none'
        assert stages['native_validation'] == 'not_run'
        assert stages['release_approval'] == 'none'
        assert stages['business_benefit'] == 'none'


def test_rg8_revisions_are_returned_for_each_revise_decision():
    revise = {row['proposal_key'] for row in _rg8_decisions() if row['decision'] == 'revise'}
    requests = {row['proposal_key']: row for row in _rg8()['revision_requests']}
    assert len(revise) == 11 and set(requests) == revise
    for row in requests.values():
        assert row['status'] == 'returned_for_revision'
        assert row['requirements'] and row['close_when'] and row['must_not']
        assert row['topic'] in ('RP29', 'RP30', 'RP31', 'RP32')


def test_rg8_revision6_promotes_f02_and_keeps_its_prior_history():
    row = next(item for item in _rg8_decisions()
               if item['proposal_key'] == 'RP29.F02.decoder-target-trace-crosscheck.v1')
    assert row['decision'] == 'accepted'
    assert row['history'] == {'revision': 4, 'decision': 'revise',
                              'reason': '旧版方向/“未设尺寸”/拒绝门被 RG8 退回；revision 6 按 A05 修订 1 再审后有限接收'}
    assert '不新增 trace 交叉核验规则' in row['acceptance_scope']
    assert 'RP29.F01 仍为 revise' in ' '.join(row['not_closing'])
    r01 = next(item for item in _rg8_decisions() if item['proposal_key'] == 'RP30.R01')
    assert r01['decision'] == 'revise'
    assert 'RP29.F02.decoder-target-trace-crosscheck.v1' not in {
        request['proposal_key'] for request in _rg8()['revision_requests']}


def test_rg8_needs_evidence_are_deduped_with_k02_four_axis_keys():
    needs = [row for row in _rg8_decisions() if row['decision'] == 'needs_evidence']
    groups = _rg8()['dedupe_groups']
    assert {row['proposal_key'] for row in needs} == {'RP30.R05', 'RP31.P05', 'RP31.P06'}
    assert len(groups) == 3
    grouped = [member for group in groups for member in group['members']]
    assert sorted(grouped) == sorted(row['proposal_key'] for row in needs)
    for row in needs:
        axes = row['dedupe_axes']
        assert set(axes) == {'mechanism', 'missing_condition', 'version_domain', 'fact_capability'}
        assert len(row['dedupe_key']) == 64
    assert {row['primary_owner'] for row in needs} == {'A10', 'A06'}
    for group in groups:
        assert group['mechanism'] and group['missing_condition']
        assert group['version_domain'] and group['fact_capability'] and group['primary_owner']
        for member in group['members']:
            row = next(item for item in needs if item['proposal_key'] == member)
            assert row['primary_owner'] == group['primary_owner']
            assert row['evidence_type'] == group['evidence_type']


def test_rg8_reuses_prior_k02_intake_for_rp31_rp32_only():
    prior = _rg8()['prior_intake']
    assert prior['batch_id'] == 'RG8-independent-reviewed-intake'
    assert prior['revision'] == 1
    assert prior['topics'] == ['RP31', 'RP32']
    with_prior = [row for row in _rg8_decisions() if row.get('prior_intake')]
    without = [row for row in _rg8_decisions() if not row.get('prior_intake')]
    assert len(with_prior) == 12 and len(without) == 13
    assert all(row['topic'] in ('RP31', 'RP32') for row in with_prior)
    assert {row['topic'] for row in without} == {'RP29', 'RP30'}
    assert all(row['reception'] == 'reconfirmation_of_prior_limited_intake' for row in with_prior)


def test_rg8_web_content_merges_with_rp08_p03():
    row = next(item for item in _rg8_decisions()
               if item['proposal_key'] == 'RP29.W01.web-content-producer-only.v1')
    assert row['merge_with'] == ['RP08.P03']
    assert 'GAP.RP08.framework-revisions' in row['not_closing']


def test_rg8_author_and_review_artifacts_are_pinned():
    import hashlib
    from pathlib import Path
    root = Path(pool.repo_root())
    artifacts = _rg8()['author_artifacts']
    assert set(artifacts) == {'RP29', 'RP30', 'RP31', 'RP32'}
    for topic_id, entry in artifacts.items():
        assert entry['reviewed_revision'] == entry['observed_revision'] == 1
        for kind in ('md', 'json'):
            digest = hashlib.sha256((root / pool.DELIVERY_DIR / ('%s.%s' % (topic_id, kind))).read_bytes()).hexdigest()
            assert digest == entry['%s_sha256' % kind]
    for relative, recorded in _rg8()['review_artifact_sha256'].items():
        assert hashlib.sha256((root / relative).read_bytes()).hexdigest() == recorded


def test_rg8_k01_note_correction_is_recorded_and_gap_stays_open():
    matrix = k01.load()
    topic = next(row for row in matrix['topics'] if row['id'] == 'RP29')
    assert 'ImageDecoder' in topic['note'] and 'RP29.E01' in topic['note']
    gaps = {gap['id']: gap for gap in matrix['gaps']}
    assert gaps['GAP.RP29.decoder-identity']['state'] == 'open'
    assert '已有 L2 证据' in gaps['GAP.RP29.decoder-identity']['missing']


def _rg8_mutated(change):
    data = deepcopy(INDEX)
    change(next(batch for batch in data['review_reception']['batches'] if batch['batch_id'] == 'RG8-1'))
    return pool.validate(index=data)


def test_rg8_missing_decision_is_rejected():
    def change(batch):
        batch['decisions'] = [row for row in batch['decisions'] if row['proposal_key'] != 'RP32.O01']

    problems = _rg8_mutated(change)
    assert any('keys differ from author proposals' in problem for problem in problems)
    assert any('counts' in problem for problem in problems)


def test_rg8_accepted_without_scope_is_rejected():
    def change(batch):
        next(row for row in batch['decisions'] if row['decision'] == 'accepted').pop('acceptance_scope')

    assert any('needs an explicit acceptance_scope' in problem for problem in _rg8_mutated(change))


def test_rg8_stage_record_cannot_claim_validation_or_approval():
    def change(batch):
        row = next(item for item in batch['decisions'] if item['decision'] == 'accepted')
        row['stages'] = {'native_validation': 'passed'}

    assert any('stage native_validation' in problem for problem in _rg8_mutated(change))


def test_rg8_prior_intake_must_reference_a_known_snapshot():
    def change(batch):
        next(row for row in batch['decisions'] if row.get('prior_intake'))['prior_intake']['batch_id'] = 'RG8-unknown'

    assert any('prior_intake is not a known intake batch' in problem for problem in _rg8_mutated(change))


def test_rg8_review_digest_is_enforced():
    def change(batch):
        key = 'docs/agent-tasks/implementation-v2/research-reviews/RG8.md'
        batch['review_artifact_sha256'][key] = '0' * 64

    assert any('no longer matches its pinned digest' in problem for problem in _rg8_mutated(change))


def test_rg8_review_history_must_advance_past_the_historical_receipt():
    def change(batch):
        batch['review_history']['final_revision'] = 1

    assert any('must advance past revision 1' in problem for problem in _rg8_mutated(change))


def test_rg8_historical_counts_are_preserved_not_recomputed():
    def change(batch):
        batch['review_history']['historical_counts']['accepted'] = 99

    # Preserved history is evidence, not a registered count: mutating it must not fail.
    assert _rg8_mutated(change) == []


def test_first_round_projection_stays_frozen_for_historical_consumers():
    # K02 pinned the original reception projection at 15; later rounds are additive.
    assert len(pool.receipt_decisions(INDEX)) == 15
    assert len(pool.all_receipt_decisions(INDEX)) == 40
    assert {row['batch_id'] for row in pool.all_receipt_decisions(INDEX)} == {'RG1-1', 'RG8-1'}
    assert len(pool.receipt_decisions(INDEX, batch_id='RG8-1')) == 25
