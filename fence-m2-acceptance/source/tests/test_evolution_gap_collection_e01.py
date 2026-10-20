"""Saved-result ingestion tests; synthetic native-shaped audits are not a DLL test."""
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from perfsage.evolution import gap_collection as collection, gaps
from perfsage.evolution.store import EvolutionStore, digest
from perfsage.evolution.source_workspace import _initialize
from perfsage.vnext.result_store import write_result


@pytest.fixture
def sample(tmp_path):
    store = EvolutionStore(tmp_path / 'evolution')
    _initialize(store)
    generation = dict(schema='codrax-source-generation/1', root='/synthetic-fixed-source',
                      commits={'ffrt': 'a' * 40}, sources=[], policy='test', mode='initial')
    identity = digest(generation)
    with store.db(write=True) as db:
        db.execute('INSERT INTO source_generations VALUES(?,?,?)',
                   (identity, json.dumps(generation), 'complete'))
    route = dict(producer=collection.PRODUCER, root_cause_id='lock_contention',
        reason='reviewed_solution_knowledge_missing', kind='no_action', topic='RP26',
        implementation_target='native/unit_optimization_advisor.cpp',
        research_question='Which reviewed solution conditions are observable?',
        review_ref='review:synthetic-independent-route',
        version_domain=['oh.ffrt@6.0'], fact_capabilities=['task_gid', 'running'],
        source_evidence_refs=['K01:GAP.RP26.ffrt-ready-terminal'])
    binding = dict(schema=collection.SCHEMA, routing_revision='synthetic-route/1',
        objective='jank', source_snapshot=dict(kind='source_workspace', id=identity), routes=[route])
    path = tmp_path / 'analysis.json'
    gap = dict(reason=route['reason'], root_cause_id=route['root_cause_id'])
    def save(rows):
        write_result(path, dict(run_id='run-test', findings=rows))
    def finding(row=gap):
        return dict(observation_id='obs', result=dict(native_optimization_audit=dict(gaps=[row])))
    save([finding()])
    binding_id = collection.register_binding(store, binding)
    def collect(**kwargs):
        options = dict(binding_id=binding_id, artifact_sha256='b' * 64,
            run_id='run-test', receipt_dir=tmp_path / 'receipts')
        options.update(kwargs)
        return collection.collect_published(store, path, **options)
    return store, binding, binding_id, path, save, finding, collect


def test_saved_real_result_reader_to_existing_observe_is_idempotent(sample):
    store, _, _, _, _, _, collect = sample
    first = collect()
    assert first['status'] == 'collected' and first['matched'] == 1
    assert first['coverage'] == 'finding_native_optimization_audit_only'
    assert first['receipt_persisted']
    assert collect()['cursor'] == 1
    requests = gaps.research_requests(store)
    assert len(requests) == 1
    assert requests[0]['source_evidence_refs'][-1].startswith('review:') or any(
        ref.startswith('artifact:') for ref in requests[0]['source_evidence_refs'])
    assert 'implementation_complete' not in requests[0]


def test_recovery_small_batches_do_not_repeat_research(sample):
    store, _, _, _, save, finding, collect = sample
    save([finding() for _ in range(7)])
    states = [collect(max_findings=2) for _ in range(4)]
    assert [state['cursor'] for state in states] == [2, 4, 6, 7]
    assert [state['status'] for state in states] == ['pending'] * 3 + ['collected']
    assert states[-1]['matched'] == 7
    assert len(gaps.research_requests(EvolutionStore(store.root))) == 1


def test_unknown_reasons_remain_unrouted_and_no_research(sample):
    store, _, _, _, save, finding, collect = sample
    save([finding(dict(reason='unknown_future_reason', root_cause_id='lock_contention'))])
    receipt = collect()
    assert receipt['status'] == 'partial' and receipt['unrouted'] == 1
    assert receipt['references'][0]['reason'] == 'unknown_future_reason'
    assert gaps.research_requests(store) == []


@pytest.mark.parametrize('finding', [dict(observation_id='obs'), dict(result={})])
def test_absent_audit_not_promoted_to_complete(sample, finding):
    _, _, _, _, save, _, collect = sample
    save([finding])
    receipt = collect()
    assert receipt['status'] == 'partial' and receipt['not_recorded'] == 1


def test_no_binding_is_durable_not_configured(sample):
    store, _, _, _, _, _, collect = sample
    receipt = collect(binding_id=None)
    assert receipt['status'] == 'not_configured' and receipt['receipt_persisted']
    assert gaps.research_requests(store) == []


def test_tampered_binding_rejected_without_altering_analysis(sample):
    store, _, identity, path, _, _, collect = sample
    before = path.read_bytes()
    target = store.root / 'gap-collection-bindings' / (identity + '.json')
    value = json.loads(target.read_text(encoding='utf8'))
    value['routing_revision'] = 'corrupted'
    target.write_text(json.dumps(value), encoding='utf8')
    receipt = collect()
    assert receipt['status'] == 'failed' and 'binding changed' in receipt['reason']
    assert path.read_bytes() == before and gaps.research_requests(store) == []


def test_source_snapshot_tamper_rejected_on_recovery(sample):
    store, _, _, _, _, _, collect = sample
    with store.db(write=True) as db:
        db.execute("UPDATE source_generations SET payload='{}'")
    assert collect()['status'] == 'failed'
    assert gaps.research_requests(store) == []


def test_changed_version_creates_related_gap_without_rewriting_previous(sample):
    store, binding, _, _, _, _, collect = sample
    assert collect()['status'] == 'collected'
    first = gaps.research_requests(store)[0]
    newer = json.loads(json.dumps(binding))
    newer['routing_revision'] = 'synthetic-route/2'
    newer['routes'][0]['version_domain'] = ['oh.ffrt@6.1']
    identity = collection.register_binding(store, newer)
    assert collect(binding_id=identity)['status'] == 'collected'
    all_requests = gaps.research_requests(store)
    assert len(all_requests) == 2 and first in all_requests
    assert len({row['gap_ref'] for row in all_requests}) == 2


def test_explicit_route_kind_is_not_inferred_from_reason(sample):
    store, binding, _, _, _, _, collect = sample
    binding['routes'][0]['kind'] = 'missing_fact'
    identity = collection.register_binding(store, binding)
    assert collect(binding_id=identity)['status'] == 'collected'
    with store.db() as db:
        value = json.loads(db.execute('SELECT payload FROM gap_observations').fetchone()[0])
    assert value['kind'] == 'missing_fact'


def test_gap_and_reference_limits_are_visible(sample):
    _, _, _, _, save, finding, collect = sample
    row = finding()
    row['result']['native_optimization_audit']['gaps'] *= 100
    save([row for _ in range(4)])
    receipt = collect()
    assert receipt['status'] == 'partial'
    assert receipt['omitted'] == 4 * (100 - collection.MAX_GAPS_PER_FINDING)
    assert len(receipt['references']) == collection.MAX_REFS
    assert receipt['reference_omitted'] == 64


def test_failed_observation_retries_same_cursor_without_duplicate_research(sample, monkeypatch):
    store, _, _, _, _, _, collect = sample
    original = gaps.observe
    def fail_after_commit(*args):
        original(*args)
        raise OSError('synthetic interruption after durable observe')
    monkeypatch.setattr(gaps, 'observe', fail_after_commit)
    failed = collect()
    assert failed['status'] == 'failed' and failed['cursor'] == 0
    monkeypatch.setattr(gaps, 'observe', original)
    assert collect()['status'] == 'collected'
    assert len(gaps.research_requests(store)) == 1


def test_concurrent_ingestion_uses_existing_observe_transaction(sample):
    store, _, _, path, _, _, collect = sample
    # Separate receipt directories model independent publication retries; research
    # identity is owned by the existing BEGIN IMMEDIATE observe transaction.
    with ThreadPoolExecutor(max_workers=2) as pool:
        receipts = list(pool.map(lambda suffix: collect(receipt_dir=path.parent / suffix), ('one', 'two')))
    assert all(row['status'] == 'collected' for row in receipts)
    assert len(gaps.research_requests(store)) == 1


@pytest.mark.parametrize('field,value', [('producer', 'unknown'), ('kind', 'evaluation_counterexample')])
def test_invalid_routes_not_registered(sample, field, value):
    store, binding, *_ = sample
    binding['routes'][0][field] = value
    with pytest.raises(ValueError):
        collection.register_binding(store, binding)


def test_duplicate_route_rejected(sample):
    store, binding, *_ = sample
    binding['routes'] *= 2
    with pytest.raises(ValueError, match='ambiguous'):
        collection.register_binding(store, binding)


def test_batch_limits_are_not_client_expandable(sample):
    *_, collect = sample
    with pytest.raises(ValueError, match='batch'):
        collect(max_findings=collection.MAX_FINDINGS + 1)


def test_empty_findings_have_no_audit_coverage(sample):
    _, _, _, _, save, _, collect = sample
    save([])
    assert collect()['status'] == 'not_recorded'


def test_sqlite_failure_is_durable_and_does_not_fail_analysis(sample, monkeypatch):
    _, _, _, path, _, _, collect = sample
    before = path.read_bytes()
    def fail(*args):
        raise sqlite3.OperationalError('synthetic store busy')
    monkeypatch.setattr(gaps, 'observe', fail)
    receipt = collect()
    assert receipt['status'] == 'failed' and receipt['error'] == 'OperationalError'
    assert receipt['receipt_persisted'] and path.read_bytes() == before


def test_receipt_failure_is_returned_not_silent_success(sample, monkeypatch):
    from perfsage import report_recovery
    *_, collect = sample
    def fail(*args, **kwargs):
        raise OSError('synthetic receipt volume unavailable')
    monkeypatch.setattr(report_recovery, 'atomic_json', fail)
    receipt = collect()
    assert not receipt['receipt_persisted'] and receipt['receipt_error'] == 'OSError'


@pytest.mark.parametrize('exception', [MemoryError, KeyboardInterrupt])
def test_control_and_resource_exceptions_propagate(sample, monkeypatch, exception):
    *_, collect = sample
    def fail(*args):
        raise exception()
    monkeypatch.setattr(gaps, 'observe', fail)
    with pytest.raises(exception):
        collect()


def test_evidence_ref_matches_actual_saved_nested_container(sample):
    store, _, _, _, _, _, collect = sample
    assert collect()['status'] == 'collected'
    refs = gaps.research_requests(store)[0]['source_evidence_refs']
    assert any(ref.endswith('#findings/0/result/native_optimization_audit/gaps/0') for ref in refs)


def test_repeated_route_is_associated_once_across_saved_batches(sample, monkeypatch):
    _, _, _, _, save, finding, collect = sample
    save([finding() for _ in range(8)])
    calls = []
    original = gaps.observe
    def record(*args):
        calls.append(args[1])
        return original(*args)
    monkeypatch.setattr(gaps, 'observe', record)
    for _ in range(4):
        collect(max_findings=2)
    assert len(calls) == 1


def test_corrupted_resume_cursor_not_trusted(sample):
    store, _, _, _, _, _, collect = sample
    receipt = collect()
    from pathlib import Path
    target = Path(receipt['receipt_path'])
    value = json.loads(target.read_text(encoding='utf8'))
    value['cursor'] = 0
    target.write_text(json.dumps(value), encoding='utf8')
    assert collect()['status'] == 'failed'
    assert len(gaps.research_requests(store)) == 1


# Audit fields captured from A13's real 104r2 native-result.json SHA
# b1fc05bd62f7ec3dd50bdf3910c55d8418335ddb5508e82cbc20c6cb482ab913.
# The base result projection keeps exactly the two relevant real fields: it is
# present but has no audit. These tests replay a saved shape; they do not run CABI.
ACTUAL_AUDIT = dict(additional_budget_consumed=0, additional_queries=0,
    candidate_count=0, gaps=[dict(reason='reviewed_solution_knowledge_missing', root_cause_id='function_load')],
    knowledge_revision='optimization-knowledge/4-resource-solutions', ready_solution_count=0,
    reason='no_supported_solution_candidate', rejected_pattern_count=0, research_level=1,
    solution_status='cause_explanation_only', target_research_level=2)


def test_actual_native_top_level_audit_with_separate_base_result(sample):
    store, binding, _, _, save, _, collect = sample
    binding['routes'][0]['root_cause_id'] = 'function_load'
    identity = collection.register_binding(store, binding)
    save([dict(observation_id='observation-8530cb84d80b8e7c',
        result=dict(analysis_depth='deep', analysis_purpose='frame_root_cause'),
        native_optimization_audit=ACTUAL_AUDIT)])
    receipt = collect(binding_id=identity)
    assert receipt['status'] == 'collected' and receipt['matched'] == 1
    assert receipt['not_recorded'] == receipt['invalid'] == 0
    refs = gaps.research_requests(store)[0]['source_evidence_refs']
    assert any(ref.endswith('#findings/0/native_optimization_audit/gaps/0') for ref in refs)
    assert not any('/result/native_optimization_audit' in ref for ref in refs)


def test_equal_dual_containers_observed_once_with_both_locations(sample):
    store, _, _, _, save, finding, collect = sample
    row = finding()
    row['native_optimization_audit'] = json.loads(json.dumps(row['result']['native_optimization_audit']))
    save([row])
    receipt = collect()
    assert receipt['status'] == 'collected' and receipt['matched'] == 1
    assert len(gaps.research_requests(store)) == 1
    refs = receipt['references'][0]['evidence_refs']
    assert len(refs) == 2
    assert refs[0].endswith('#findings/0/native_optimization_audit/gaps/0')
    assert refs[1].endswith('#findings/0/result/native_optimization_audit/gaps/0')


def test_conflicting_dual_containers_have_no_preferred_research(sample):
    store, _, _, _, save, finding, collect = sample
    row = finding()
    row['native_optimization_audit'] = dict(gaps=[])
    save([row])
    receipt = collect()
    assert receipt['status'] == 'partial' and receipt['invalid'] == 1 and receipt['matched'] == 0
    assert receipt['references'][0]['reason'] == 'conflicting_audit_containers'
    assert len(receipt['references'][0]['evidence_refs']) == 2
    assert gaps.research_requests(store) == []


@pytest.mark.parametrize('bad', [None, [], 'invalid', {}, {'gaps': None}, {'gaps': {}}])
@pytest.mark.parametrize('location', ['top', 'legacy', 'dual'])
def test_invalid_audit_container_never_uses_other_valid_copy(sample, bad, location):
    store, _, _, _, save, finding, collect = sample
    row = finding()
    if location == 'top':
        row = dict(result={}, native_optimization_audit=bad)
    elif location == 'legacy':
        row['result']['native_optimization_audit'] = bad
    else:
        row['native_optimization_audit'] = bad
    save([row])
    receipt = collect()
    assert receipt['status'] == 'partial' and receipt['invalid'] == 1
    assert receipt['matched'] == 0 and gaps.research_requests(store) == []
    assert receipt['references'][0]['status'] == 'invalid_audit'
    expected = 2 if location == 'dual' else 1
    assert len(receipt['references'][0]['evidence_refs']) == expected


def test_valid_top_with_malformed_result_container_is_invalid(sample):
    store, _, _, _, save, finding, collect = sample
    row = finding()
    row['native_optimization_audit'] = row['result']['native_optimization_audit']
    row['result'] = []
    save([row])
    receipt = collect()
    assert receipt['status'] == 'partial' and receipt['invalid'] == 1
    assert receipt['references'][0]['reason'] == 'invalid_legacy_result_container'
    assert receipt['references'][0]['evidence_refs'][1].endswith('#findings/0/result')
    assert gaps.research_requests(store) == []


def test_top_level_mixed_batches_resume_with_invalid_and_bounds_visible(sample):
    store, _, _, _, save, finding, collect = sample
    row = finding()
    audit = row['result'].pop('native_optimization_audit')
    audit['gaps'] *= 35
    row['native_optimization_audit'] = audit
    conflict = json.loads(json.dumps(row))
    conflict['result']['native_optimization_audit'] = dict(gaps=[])
    save([row, conflict, row])
    first = collect(max_findings=1)
    assert first['status'] == 'pending' and first['cursor'] == 1 and first['matched'] == 32
    second = collect(max_findings=1)
    assert second['status'] == 'pending' and second['cursor'] == 2 and second['invalid'] == 1
    final = collect(max_findings=1)
    assert final['status'] == 'partial' and final['cursor'] == 3
    assert final['matched'] == 64 and final['omitted'] == 6 and final['invalid'] == 1
    assert final['reference_omitted'] == 1
    assert len(gaps.research_requests(store)) == 1
