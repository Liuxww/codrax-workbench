import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from perfsage.evolution import gaps
from perfsage.evolution.store import EvolutionStore, digest
from perfsage.evolution.pipeline import _write_owned
from perfsage.evolution.source_workspace import _initialize
from perfsage.knowledge import research_pool


@pytest.fixture
def case(tmp_path):
    store = EvolutionStore(tmp_path / 'evolution')
    _initialize(store)
    generation = dict(schema='codrax-source-generation/1', root='/fixed-source',
                      commits={'ffrt': 'a' * 40}, sources=[], policy='test', mode='initial')
    generation_id = digest(generation)
    with store.db(write=True) as db:
        db.execute('INSERT INTO source_generations VALUES(?,?,?)',
                   (generation_id, json.dumps(generation), 'complete'))
    topic = research_pool.topic(research_pool.load(), 'RP26')
    observation = dict(objective=topic['objectives'][0], topic='RP26',
                       mechanism_id='oh.ffrt.context', missing_condition='ready_terminal_identity',
                       version_domain=['oh.ffrt@6.0'], fact_capabilities=['task_gid', 'running'],
                       source_snapshot=dict(kind='source_workspace', id=generation_id),
                       kind='missing_fact', research_question='Which emission proves ready and terminal?',
                       implementation_target='native/public_lifecycle.cpp',
                       source_evidence_refs=['U01:GAP.RP26.ffrt-ready-terminal'])
    return store, observation


def test_repeated_occurrences_and_recovery_do_not_repeat_research(case):
    store, item = case
    first = gaps.observe(store, item)
    second = gaps.observe(store, dict(item, source_evidence_refs=['another-observation'],
                                      research_question='Same condition, different wording',
                                      fact_capabilities=['running', 'task_gid', 'running']))
    assert first['created'] and not second['created']
    assert first['request_id'] == second['request_id']
    recovered = EvolutionStore(store.root)
    assert not gaps.observe(recovered, item)['created']
    requests = gaps.research_requests(recovered)
    assert len(requests) == 1
    assert len(requests[0]['package']['subquestions']) == 1
    assert requests[0]['source_inventory']['commits'] == {'ffrt': 'a' * 40}
    assert requests[0]['package']['topic'] == 'RP26'
    assert requests[0]['package']['boundary']['forbidden']


def test_counterexample_reopens_only_related_topic_and_is_monotonic(case):
    store, item = case
    initial = gaps.observe(store, item)
    newer = dict(item, kind='evaluation_counterexample', counterexample_refs=['eval:wrong-owner'])
    reopened = gaps.observe(store, newer)
    assert reopened['created'] and reopened['gap_ref'] == initial['gap_ref']
    assert not gaps.observe(store, newer)['created']
    assert not gaps.observe(store, item)['created']
    assert len(gaps.research_requests(store)) == 2
    assert gaps.research_requests(store)[1]['parent_request_id'] == initial['request_id']
    with pytest.raises(ValueError, match='old baseline review is insufficient'):
        gaps.link(store, reopened['request_id'], dict(disposition='implemented', reason='reuse old evaluation'))


def test_evaluation_counterexample_resolves_existing_failed_asset(case):
    from perfsage.evolution import packages
    store, item = case
    failed_id = packages.put(store, 'capability_evaluations', dict(package_id='f' * 64, status='failed'))
    observed = gaps.observe(store, dict(item, kind='evaluation_counterexample',
                                      counterexample_refs=['case:unexpected-promotion'], evaluation_id=failed_id))
    request = gaps.research_requests(store)[0]
    assert 'evaluation:' + failed_id in request['counterexample_refs']
    passed_id = packages.put(store, 'capability_evaluations', dict(package_id='f' * 64, status='passed'))
    with pytest.raises(ValueError, match='failed evaluation'):
        gaps.observe(store, dict(item, kind='evaluation_counterexample', counterexample_refs=['case:x'], evaluation_id=passed_id))


@pytest.mark.parametrize('kind', gaps.KINDS)
def test_gap_categories_share_structural_identity(case, kind):
    store, item = case
    first = gaps.observe(store, dict(item, counterexample_refs=['case:x']))
    repeated = gaps.observe(store, dict(item, kind=kind, counterexample_refs=['case:x']))
    assert repeated['gap_ref'] == first['gap_ref']
    assert not repeated['created']


def test_implementation_references_require_snapshot_code_and_consumer(tmp_path):
    store = EvolutionStore(tmp_path / 'store')
    root = store.root / 'code-snapshots' / ('a' * 64)
    (root / 'native').mkdir(parents=True)
    (root / 'native/rule.cpp').write_text('void mechanism() {}', encoding='utf8')
    (root / 'native/consumer.cpp').write_text('void consume() { mechanism(); }', encoding='utf8')
    package = dict(candidate_root=str(root.relative_to(store.root)), core_snapshot='fixed', artifacts=[])
    target = 'native/rule.cpp'
    consumers = [dict(path='native/consumer.cpp', symbol='mechanism();')]
    proof = gaps._code_references(store, package, target, consumers)
    assert proof['consumer_refs'][0]['sha256']
    for invalid in ([], [dict(path='native/consumer.cpp', symbol='nonexistent();')],
                    [dict(path='../escape.cpp', symbol='anything')]):
        with pytest.raises(ValueError):
            gaps._code_references(store, package, target, invalid)


def test_new_version_and_source_revision_reopen(case):
    store, item = case
    first = gaps.observe(store, item)
    assert gaps.observe(store, dict(item, version_domain=['oh.ffrt@6.1']))['gap_ref'] != first['gap_ref']
    with store.db() as db:
        value = json.loads(db.execute('SELECT payload FROM source_generations').fetchone()[0])
    value['commits']['ffrt'] = 'b' * 40
    with store.db(write=True) as db:
        db.execute('INSERT INTO source_generations VALUES(?,?,?)', (digest(value), json.dumps(value), 'inventory'))
    revised = gaps.observe(store, dict(item, source_snapshot=dict(kind='source_workspace', id=digest(value))))
    assert revised['created'] and revised['gap_ref'] == first['gap_ref']


def test_concurrent_occurrences_create_one_request(case):
    store, item = case
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: gaps.observe(store, item), range(4)))
    assert sum(row['created'] for row in results) == 1
    assert len(gaps.research_requests(store)) == 1


@pytest.mark.parametrize('change', [dict(objective='memory'), dict(kind='unknown'),
    dict(version_domain=[]), dict(fact_capabilities='x'), dict(source_evidence_refs=[]),
    dict(kind='evaluation_counterexample'), dict(source_snapshot=dict(kind='HEAD', id='a' * 64)),
    dict(gap_ref='GAP.unrelated')])
def test_invalid_observation_is_rejected(case, change):
    store, item = case
    with pytest.raises(ValueError):
        gaps.observe(store, dict(item, **change))


def test_completed_source_research_is_not_implemented_or_approved(case):
    store, item = case
    observed = gaps.observe(store, item)
    candidate_id = store.save_candidate(dict(mechanism_id=item['mechanism_id']),
                                        dict(status='source_verified_pending_behavior_review'))
    with store.db(write=True) as db:
        db.execute('INSERT INTO source_chunks VALUES(?,?,?,?,?,?)',
                   (item['source_snapshot']['id'], 'chunk', '{}', 'complete', candidate_id, 'private-task'))
    delivery = dict(candidate_id=candidate_id, disposition='needs_context', reason='owner fact absent',
                    unresolved_gaps=[observed['gap_ref']])
    linked = gaps.link(store, observed['request_id'], delivery)
    assert linked['source_verified'] and linked['research_complete']
    assert not linked['implementation_complete'] and not linked['evaluation_passed']
    assert len(gaps.links(store, observed['gap_ref'])) == 1
    assert gaps.link(store, observed['request_id'], delivery)['link_id'] == linked['link_id']
    with pytest.raises(ValueError, match='implemented requires'):
        gaps.link(store, observed['request_id'], dict(delivery, disposition='implemented'))


def test_unrelated_candidate_and_changed_source_rejected(case):
    store, item = case
    observed = gaps.observe(store, item)
    candidate_id = store.save_candidate(dict(mechanism_id=item['mechanism_id']), dict(status='source_verified_pending_behavior_review'))
    with pytest.raises(ValueError, match='not in source generation'):
        gaps.link(store, observed['request_id'], dict(candidate_id=candidate_id, disposition='needs_context', reason='unknown'))
    with store.db(write=True) as db:
        db.execute("UPDATE source_generations SET payload='{}'")
    with pytest.raises(ValueError, match='snapshot changed'):
        gaps.link(store, observed['request_id'], dict(disposition='needs_context', reason='unknown'))


def test_baseline_review_is_reused_without_promoting_needs_context(case):
    from perfsage.evolution.baseline import record_agent_review
    store, item = case
    source_ref = dict(repository='fixed', commit='a' * 40, blob='b' * 40)
    packet = dict(source_ref=source_ref)
    store.enqueue(packet)
    manifest = dict(packets=[dict(packet_id=digest(packet))])
    baseline_id = digest(manifest)
    _write_owned(store, 'source-baselines', baseline_id, manifest)
    item = dict(item, source_snapshot=dict(kind='baseline', id=baseline_id))
    observed = gaps.observe(store, item)
    candidate_id = store.save_candidate(dict(mechanism_id=item['mechanism_id'], source_refs=[source_ref]),
                                        dict(status='source_verified_pending_behavior_review'))
    review = record_agent_review(store, baseline_id, candidate_id,
                                dict(agent='external_codex', disposition='needs_context', reason='no owner emission'))
    linked = gaps.link(store, observed['request_id'], dict(candidate_id=candidate_id,
                       baseline_review_id=review['review_id'], disposition='needs_context', reason='missing identity'))
    assert linked['delivery_ref'] == review['review_id']
    assert linked['research_complete'] and not linked['implementation_complete']
    with pytest.raises(ValueError, match='disposition differs'):
        gaps.link(store, observed['request_id'], dict(candidate_id=candidate_id,
                  baseline_review_id=review['review_id'], disposition='implemented', reason='false claim'))


def test_cli_is_real_consumer(case, tmp_path, capsys):
    from perfsage.evolution.cli import main
    store, item = case
    config = tmp_path / 'config.json'
    config.write_text(json.dumps(dict(schema='codrax-capability-evolution/1', workspace=str(store.root),
                      repositories=[dict(id='fixed', access_domain='public')])), encoding='utf8')
    input_file = tmp_path / 'gap.json'
    input_file.write_text(json.dumps(item), encoding='utf8')
    main(['gap-observe', '--config', str(config), '--gap-file', str(input_file)])
    result = json.loads(capsys.readouterr().out)
    main(['gap-research', '--config', str(config), '--gap-ref', result['gap_ref']])
    assert json.loads(capsys.readouterr().out)[0]['request_id'] == result['request_id']
    delivery = tmp_path / 'delivery.json'
    delivery.write_text(json.dumps(dict(disposition='no_observable_rule', reason='no emission')), encoding='utf8')
    main(['gap-link', '--config', str(config), '--request-id', result['request_id'], '--review-file', str(delivery)])
    assert json.loads(capsys.readouterr().out)['implementation_complete'] is False
    main(['gap-status', '--config', str(config), '--gap-ref', result['gap_ref']])
    assert len(json.loads(capsys.readouterr().out)) == 1
