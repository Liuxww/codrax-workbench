"""Real publisher/settings/gap SQLite lifecycle; synthetic audits, not C ABI."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
from threading import Event
import time

import pytest

from perfsage.evolution import gap_collection as collector, gaps
from perfsage.evolution.source_workspace import _initialize
from perfsage.evolution.store import EvolutionStore, digest
from perfsage.vnext.result_store import write_result
from perfsage.workbench import evolution_collection as delivery, artifacts
from perfsage.workbench.storage import Store, encode


@pytest.fixture
def sample(tmp_path):
    workbench = Store(tmp_path / 'service').initialize()
    evolution = EvolutionStore(tmp_path / 'evolution')
    _initialize(evolution)
    generation = dict(schema='codrax-source-generation/1', root='/synthetic-fixed-source',
                      commits={'ffrt': 'a' * 40}, sources=[], policy='test', mode='initial')
    source_id = digest(generation)
    with evolution.db(write=True) as db:
        db.execute('INSERT INTO source_generations VALUES(?,?,?)', (source_id, json.dumps(generation), 'complete'))
    route = dict(producer=collector.PRODUCER, root_cause_id='lock_contention',
        reason='reviewed_solution_knowledge_missing', kind='no_action', topic='RP26',
        implementation_target='native/unit_optimization_advisor.cpp', research_question='Which conditions are observable?',
        review_ref='review:synthetic-public-boundary', version_domain=['oh.ffrt@6.0'],
        fact_capabilities=['task_gid', 'running'], source_evidence_refs=['K01:GAP.RP26.ffrt-ready-terminal'])
    binding = dict(schema=collector.SCHEMA, routing_revision='public-test/1', objective='jank',
                   source_snapshot=dict(kind='source_workspace', id=source_id), routes=[route])
    binding_id = collector.register_binding(evolution, binding)
    config = dict(workspace=str(evolution.root), binding_id=binding_id)
    delivery.configure(workbench, config, project_root=tmp_path)
    with workbench.db(write=True) as db:
        db.execute("INSERT INTO users(id,username,password_hash) VALUES('u','user','not-a-password')")
        db.execute("INSERT INTO projects(id,name,created) VALUES('p','public-test',0)")
        db.execute("INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,engine_run_id,attempt,created,updated) "
                   "VALUES('j','p','u','analysis','key','request-digest',?,'running','r',1,0,0)",
                   (encode(dict(kind='trace', dataset_ids=[])),))
        db.execute("INSERT INTO attempts(id,job_id,number,status,started) VALUES('a','j',1,'running',0)")
        delivery.freeze_job(db, 'j', 'analysis', dict(kind='trace'))
    root = workbench.project_dir('p')
    path, report = root / 'analysis.json', root / 'report.html'
    report.write_text('<html>synthetic report</html>', encoding='utf8')
    gap = dict(reason=route['reason'], root_cause_id=route['root_cause_id'])
    def save(count=1, audit=True):
        finding = dict(result=dict(native_optimization_audit=dict(gaps=[gap]))) if audit else dict(result={})
        write_result(path, dict(run_id='r', findings=[finding] * count))
    save()
    def publish():
        return artifacts.publish_job(workbench, 'j', dict(status='completed', run_id='r',
            artifacts={'analysis.json': str(path), 'report.html': str(report)}), attempt=1, outcome_status='completed')
    def pending():
        with workbench.db() as db:
            rows = db.execute('SELECT key,value FROM settings WHERE key>=? AND key<? ORDER BY key',
                              (delivery.PENDING, 'e01:pending;')).fetchall()
        return [(row['key'][len(delivery.PENDING):], json.loads(row['value'])) for row in rows]
    return workbench, evolution, config, binding, path, save, publish, pending


def test_publication_transaction_enqueues_and_real_gap_store_reads_back(sample):
    store, evolution, _, _, _, _, publish, pending = sample
    assert publish() is True
    identity, frozen = pending()[0]
    with store.db() as db:
        assert db.execute("SELECT status FROM jobs WHERE id='j'").fetchone()[0] == 'completed'
        assert db.execute("SELECT status FROM attempts WHERE id='a'").fetchone()[0] == 'completed'
    receipt = delivery.consume(store, identity)
    assert receipt['status'] == 'collected'
    assert receipt['last_receipt']['matched'] == 1
    assert receipt['reference'] == frozen['reference']
    assert len(gaps.research_requests(evolution)) == 1
    assert pending() == []
    assert delivery.consume(store, identity)['status'] == 'deferred'
    assert len(gaps.research_requests(evolution)) == 1


def test_publication_failure_rolls_back_job_artifacts_and_pending(sample, monkeypatch):
    store, _, _, _, _, _, publish, pending = sample
    original = delivery.enqueue_publication
    def fail(db, *args):
        original(db, *args)
        raise RuntimeError('synthetic after pending, before commit')
    monkeypatch.setattr(delivery, 'enqueue_publication', fail)
    with pytest.raises(RuntimeError):
        publish()
    with store.db() as db:
        assert db.execute("SELECT status FROM jobs WHERE id='j'").fetchone()[0] == 'running'
        assert db.execute('SELECT COUNT(*) FROM artifacts').fetchone()[0] == 0
    assert pending() == []


def test_artifact_registration_without_final_outcome_does_not_enqueue(sample):
    store, _, _, _, path, _, _, pending = sample
    assert artifacts.publish_job(store, 'j', dict(status='completed', run_id='r',
        artifacts={'analysis.json': str(path), 'report.html': str(path.parent / 'report.html')}), attempt=1)
    with store.db() as db:
        assert db.execute("SELECT status FROM jobs WHERE id='j'").fetchone()[0] == 'running'
        assert db.execute('SELECT COUNT(*) FROM artifacts').fetchone()[0] == 2
    assert pending() == []


def test_commit_then_new_instance_recovers_without_following_new_config(sample):
    store, evolution, _, _, _, _, publish, pending = sample
    assert publish()
    identity, saved = pending()[0]
    delivery.configure(store, None)
    recovered = Store(store.root)
    receipt = delivery.consume(recovered, identity)
    assert receipt['status'] == 'collected'
    assert receipt['frozen'] == saved['frozen']
    assert len(gaps.research_requests(evolution)) == 1


@pytest.mark.parametrize('kind,explicit', [('startup', None), ('trace', 'interaction_latency'), ('startup', 'jank')])
def test_wrong_objective_is_not_reinterpreted(sample, kind, explicit):
    store, evolution, _, _, _, _, publish, pending = sample
    request = dict(kind=kind)
    if explicit is not None:
        request['analysis_objective'] = explicit
    with store.db(write=True) as db:
        db.execute('DELETE FROM settings WHERE key=?', (delivery.JOB + 'j',))
        delivery.freeze_job(db, 'j', 'analysis', request)
    assert publish()
    assert pending() == []
    with store.db() as db:
        assert delivery.read_job_status(db, 'j')['status'] == 'not_applicable'
    assert gaps.research_requests(evolution) == []


@pytest.mark.parametrize('legacy', [False, True])
def test_no_config_and_legacy_have_durable_unknown(sample, legacy):
    store, evolution, _, _, _, _, publish, pending = sample
    delivery.configure(store, None)
    with store.db(write=True) as db:
        db.execute('DELETE FROM settings WHERE key=?', (delivery.JOB + 'j',))
        if not legacy:
            delivery.freeze_job(db, 'j', 'analysis', dict(kind='trace'))
    assert publish()
    assert pending() == []
    with store.db() as db:
        result = delivery.read_job_status(db, 'j')
    assert result['status'] == 'not_configured' and result['coverage'] == 'unknown'
    assert gaps.research_requests(evolution) == []


def test_cancelled_publication_never_enqueues(sample):
    store, _, _, _, _, _, publish, pending = sample
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET cancel_requested=1 WHERE id='j'")
    assert publish() is None and pending() == []


def test_attempt_changed_after_publish_is_a_separate_failure(sample):
    store, evolution, _, _, _, _, publish, pending = sample
    assert publish()
    identity = pending()[0][0]
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET attempt=2 WHERE id='j'")
    result = delivery.consume(store, identity, now=100)
    assert result['status'] == 'pending' and result['attempts'] == 1
    assert 'authority changed' in result['reason']
    assert gaps.research_requests(evolution) == []
    with store.db() as db:
        assert db.execute("SELECT status FROM jobs WHERE id='j'").fetchone()[0] == 'completed'


def test_concurrent_consumer_serializes_actual_cursor(sample, monkeypatch):
    store, evolution, _, _, _, save, publish, pending = sample
    save(129)
    assert publish()
    identity = pending()[0][0]
    entered, resume = Event(), Event()
    original = collector.collect_published
    def slow(*args, **kwargs):
        entered.set()
        assert resume.wait(10)
        return original(*args, **kwargs)
    monkeypatch.setattr(collector, 'collect_published', slow)
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(delivery.consume, store, identity)
        assert entered.wait(5)
        assert pool.submit(delivery.consume, store, identity).result(3)['status'] == 'busy'
        # Long saved-result IO does not hold the workbench writer.
        with store.db(write=True) as db:
            db.execute("INSERT INTO settings VALUES('concurrent-proof','true')")
        resume.set()
        result = first.result(10)
    assert result['last_receipt']['cursor'] == 128 and result['status'] == 'pending'
    assert delivery.consume(store, identity)['last_receipt']['cursor'] == 129
    assert len(gaps.research_requests(evolution)) == 1


def test_later_batches_do_not_rehash_entire_saved_result(sample, monkeypatch):
    store, _, _, _, _, save, publish, pending = sample
    save(257)
    assert publish()
    identity = pending()[0][0]
    original, calls = artifacts._digest, []
    def count(path):
        calls.append(path)
        return original(path)
    monkeypatch.setattr(artifacts, '_digest', count)
    assert delivery.consume(store, identity)['last_receipt']['cursor'] == 128
    assert delivery.consume(store, identity)['last_receipt']['cursor'] == 256
    assert delivery.consume(store, identity)['last_receipt']['cursor'] == 257
    assert len(calls) == 1


def test_changed_artifact_is_not_collected(sample):
    store, evolution, _, _, path, _, publish, pending = sample
    assert publish()
    identity = pending()[0][0]
    path.write_text('{}', encoding='utf8')
    result = delivery.consume(store, identity, now=10)
    assert result['status'] == 'pending' and 'digest changed' in result['reason']
    assert gaps.research_requests(evolution) == []


def test_missing_audit_is_partial_not_successful_coverage(sample):
    store, evolution, _, _, _, save, publish, pending = sample
    save(audit=False)
    assert publish()
    receipt = delivery.consume(store, pending()[0][0])
    assert receipt['status'] == 'partial' and receipt['last_receipt']['not_recorded'] == 1
    assert gaps.research_requests(evolution) == []


def test_failed_collection_has_bounded_retries_and_visible_receipt(sample, monkeypatch):
    store, _, _, _, _, _, publish, pending = sample
    assert publish()
    identity = pending()[0][0]
    def fail(*args, **kwargs):
        raise OSError('synthetic unavailable store')
    monkeypatch.setattr(collector, 'collect_published', fail)
    for attempt in range(1, 6):
        result = delivery.consume(store, identity, now=attempt * 100)
        assert result['attempts'] == attempt
    assert result['status'] == 'failed' and pending() == []
    with store.db() as db:
        assert delivery.read_job_status(db, 'j')['status'] == 'failed'
        assert db.execute("SELECT status FROM jobs WHERE id='j'").fetchone()[0] == 'completed'


def test_invalid_workspace_never_creates_catalog(tmp_path):
    with pytest.raises(ValueError, match='existing evolution catalog'):
        delivery.validate_configuration(dict(workspace=str(tmp_path / 'absent'), binding_id='a' * 64))
    assert not (tmp_path / 'absent').exists()


def test_background_pump_kick_does_not_wait_on_collection(sample, monkeypatch):
    store, _, _, _, _, _, publish, pending = sample
    assert publish()
    entered, release = Event(), Event()
    def slow(*args, **kwargs):
        entered.set()
        assert release.wait(10)
    monkeypatch.setattr(delivery, 'consume', slow)
    pump = delivery.GapCollectionPump(store)
    try:
        start = time.monotonic()
        pump.kick()
        assert time.monotonic() - start < 1
        assert entered.wait(5)
        pump.kick()
        assert not pump.future.done()
    finally:
        release.set()
        pump.close()


@pytest.mark.parametrize('separate_workspace', [False, True])
def test_shared_engine_receipt_is_serial_and_store_namespaces_are_distinct(sample, separate_workspace, monkeypatch):
    store, evolution, config, binding, path, save, publish, pending = sample
    save(129)
    assert publish()
    first_id = pending()[0][0]
    other = evolution
    if separate_workspace:
        other = EvolutionStore(evolution.root.parent / 'other-evolution')
        _initialize(other)
        with evolution.db() as db:
            source = db.execute('SELECT * FROM source_generations').fetchone()
        with other.db(write=True) as db:
            db.execute('INSERT INTO source_generations VALUES(?,?,?)', tuple(source))
        assert collector.register_binding(other, binding) == config['binding_id']
        delivery.configure(store, dict(config, workspace=str(other.root)))
    with store.db(write=True) as db:
        db.execute("INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,engine_run_id,attempt,created,updated) "
                   "VALUES('j2','p','u','analysis','key2','request-digest',?,'running','r',1,0,0)",
                   (encode(dict(kind='trace', dataset_ids=[])),))
        db.execute("INSERT INTO attempts(id,job_id,number,status,started) VALUES('a2','j2',1,'running',0)")
        delivery.freeze_job(db, 'j2', 'analysis', dict(kind='trace'))
    assert artifacts.publish_job(store, 'j2', dict(status='completed', run_id='r',
        artifacts={'analysis.json': str(path), 'report.html': str(path.parent / 'report.html')}),
        attempt=1, outcome_status='completed')
    second_id = next(identity for identity, _ in pending() if identity != first_id)
    first = delivery.consume(store, first_id)
    assert first['last_receipt']['cursor'] == 128
    second = delivery.consume(store, second_id)
    assert second['last_receipt']['cursor'] == (128 if separate_workspace else 129)
    assert len(gaps.research_requests(evolution)) == len(gaps.research_requests(other)) == 1
    with store.db() as db:
        namespaces = db.execute("SELECT value FROM settings WHERE key>='e01:namespace:' AND key<'e01:namespace;' ").fetchall()
    assert len(namespaces) == (2 if separate_workspace else 1)


def test_short_directory_collision_refuses_instead_of_sharing_cursor(sample):
    store, evolution, _, _, _, _, publish, pending = sample
    assert publish()
    identity, queued = pending()[0]
    selection, ref = queued['frozen']['selection'], queued['reference']
    namespace = dict(workspace=selection['workspace'], run_id=ref['engine_run_id'],
                     artifact_sha256=ref['artifact_sha256'], binding_id=selection['binding_id'])
    short = delivery._digest(namespace)[:16]
    with store.db(write=True) as db:
        delivery._write(db, 'e01:namespace:' + short, dict(identity='a' * 64, reference={'different': True}))
    receipt = delivery.consume(store, identity)
    assert receipt['status'] == 'pending' and 'identity collision' in receipt['reason']
    assert gaps.research_requests(evolution) == []


def test_task_summary_does_not_leak_server_paths_or_internal_identity(sample):
    store, _, _, _, _, _, publish, pending = sample
    assert publish()
    with store.db() as db:
        result = delivery.read_job_status(db, 'j')
    assert set(result) <= {'status', 'coverage', 'reason', 'cursor', 'matched', 'unrouted',
                           'invalid', 'omitted', 'not_recorded', 'error'}
    assert 'identity' not in result and 'workspace' not in result


@pytest.mark.skipif(not os.environ.get('A13_E01_NATIVE_SHA'), reason='requires coordinator-bound native candidate')
def test_fresh_native_cabi_to_actual_publisher_and_gap_store(sample):
    """Only enabled by the coordinator after candidate integration/freeze."""
    from perfsage import native_unit
    from perfsage.vnext.configuration import load_configuration
    from perfsage.vnext.native_execution import _request
    store, evolution, _, binding, path, _, publish, pending = sample
    implementation = native_unit.implementation_identity()
    assert implementation['artifact_sha256'] == os.environ['A13_E01_NATIVE_SHA']
    trace = path.parent / 'input.ftrace'
    trace.write_text(''.join([
        'com.example-100 (100) [000] .... 0.900000000: sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example next_pid=100 next_prio=120\n',
        'com.example-100 (100) [000] .... 1.000000000: print: B|100|Choreographer#doFrame 41\n',
        'com.example-100 (100) [000] .... 1.001000000: print: B|100|BusinessPaint\n',
        'com.example-100 (100) [000] .... 1.079000000: print: E\n',
        'com.example-100 (100) [000] .... 1.080000000: print: E\n',
        'com.example-100 (100) [000] .... 1.100000000: sched_switch: prev_comm=com.example prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120\n',
    ]), encoding='utf8')
    source = dict(source_id='target', path=str(trace), format='text_ftrace', platform='aosp',
                  side='target', status='observed', sha256=hashlib.sha256(trace.read_bytes()).hexdigest())
    config = load_configuration()
    config['jank_detection']['mode'] = 'frame_duration'
    for key in ('llm', 'codrax', 'trace_streamer'):
        config[key] = dict(enabled=False)
    manifest = dict(run_id='r', config=config, sources=[source], metrics=[], local_scopes=[], comparison_context={})
    request = _request(manifest, 'e01-native-unit', 'e01-fixed-fingerprint', implementation)
    request['input_assets'] = [dict(source, cache_directory=str(store.root / 'facts'))]
    result = native_unit.execute(request)
    (store.root / 'native-request.json').write_text(encode(request), encoding='utf8')
    (store.root / 'native-result.json').write_text(encode(result), encoding='utf8')
    analysis = result['analysis']
    audit_rows = [gap for finding in analysis['findings']
                  for gap in finding.get('native_optimization_audit', {}).get('gaps', [])]
    assert audit_rows, 'actual native fixture must produce an audit, never fabricate one'
    routes = []
    for mechanism, reason in sorted({(gap['root_cause_id'], gap['reason']) for gap in audit_rows}):
        routes.append(dict(binding['routes'][0], root_cause_id=mechanism, reason=reason))
    pinned = dict(binding, routes=routes)
    binding_id = collector.register_binding(evolution, pinned)
    delivery.configure(store, dict(workspace=str(evolution.root), binding_id=binding_id))
    with store.db(write=True) as db:
        db.execute('DELETE FROM settings WHERE key=?', (delivery.JOB + 'j',))
        delivery.freeze_job(db, 'j', 'analysis', dict(kind='trace'))
    write_result(path, analysis)
    assert publish()
    identity = pending()[0][0]
    recovered = Store(store.root)
    receipt = delivery.consume(recovered, identity)
    assert receipt['status'] == 'collected'
    assert receipt['last_receipt']['matched'] == len(audit_rows)
    assert gaps.research_requests(evolution)
    assert delivery.consume(recovered, identity)['status'] == 'deferred'


def _r1_five_failures(sample):
    store, evolution, _, _, _, _, publish, pending = sample
    assert publish()
    identity = pending()[0][0]
    for attempt in range(1, 6):
        result = delivery.consume(store, identity, now=attempt * 100)
        assert result['attempts'] == attempt
        assert result['status'] == ('failed' if attempt == 5 else 'pending')
    assert pending() == []
    with store.db() as db:
        assert db.execute("SELECT status FROM jobs WHERE id='j'").fetchone()[0] == 'completed'
        assert delivery.read_job_status(db, 'j')['status'] == 'failed'
        saved = delivery._read(db, delivery.RECEIPT + identity)
    assert saved['attempts'] == 5 and saved['status'] == 'failed'
    assert gaps.research_requests(evolution) == []
    return result


def test_r1_directory_is_file_reaches_five_durable_failures(sample):
    (sample[0].root / 'gaps').write_text('real conflicting file', encoding='utf8')
    result = _r1_five_failures(sample)
    assert result['error'] == 'FileExistsError'


def test_r1_real_directory_symlink_reaches_five_durable_failures(sample):
    store = sample[0]
    target = store.root / 'link-target'
    target.mkdir()
    try:
        (store.root / 'gaps').symlink_to(target, target_is_directory=True)
    except (NotImplementedError, PermissionError) as exc:
        pytest.skip('actual symlink unavailable on this host: ' + type(exc).__name__)
    except OSError as exc:
        if getattr(exc, 'winerror', None) == 1314:
            pytest.skip('actual Windows symlink requires a privilege absent on this host (1314)')
        raise
    result = _r1_five_failures(sample)
    assert result['error'] == 'ValueError' and 'links forbidden' in result['reason']
    assert list(target.iterdir()) == []


def test_r1_directory_link_rejection_branch_is_durably_accounted(sample, monkeypatch):
    """Portable branch check; does not claim an OS link was created."""
    plain, original = sample[0].root / 'gaps', Path.is_symlink
    monkeypatch.setattr(Path, 'is_symlink', lambda path: True if path == plain else original(path))
    result = _r1_five_failures(sample)
    assert result['error'] == 'ValueError' and 'links forbidden' in result['reason']


def test_r1_lock_constructor_io_failure_is_accounted(sample, monkeypatch):
    from perfsage.workbench import processes
    calls = []
    def fail(path):
        calls.append(path)
        raise PermissionError('synthetic constructor IO failure')
    monkeypatch.setattr(processes, 'DispatcherLock', fail)
    assert _r1_five_failures(sample)['error'] == 'PermissionError'
    assert len(calls) == 5


@pytest.mark.parametrize('wrapped', [False, True])
def test_r1_lock_permission_failure_is_accounted_and_unheld_not_closed(sample, monkeypatch, wrapped):
    import errno
    from perfsage.workbench import processes
    closed = []
    class DeniedLock:
        def __init__(self, path):
            pass
        def acquire(self):
            error = PermissionError(errno.EACCES, 'synthetic explicit access denial')
            error.winerror = 5
            if not wrapped:
                raise error
            try:
                raise error
            except OSError:
                raise RuntimeError('workbench scheduler already owns this workspace')
        def close(self):
            closed.append(True)
            raise AssertionError('never close an unacquired lock')
    monkeypatch.setattr(processes, 'DispatcherLock', DeniedLock)
    result = _r1_five_failures(sample)
    assert result['error'] == 'PermissionError'
    assert closed == []


def test_r1_actual_busy_lock_keeps_budget_and_is_released_only_by_owner(sample):
    from perfsage.workbench.processes import DispatcherLock
    store, _, _, _, _, _, publish, pending = sample
    assert publish()
    identity, queued = pending()[0]
    selection, ref = queued['frozen']['selection'], queued['reference']
    namespace = dict(workspace=selection['workspace'], run_id=ref['engine_run_id'],
                     artifact_sha256=ref['artifact_sha256'], binding_id=selection['binding_id'])
    directory = store.root / 'gaps'
    directory.mkdir()
    owner = DispatcherLock(directory / (delivery._digest(namespace)[:16] + '.lock'))
    owner.acquire()
    try:
        assert delivery.consume(store, identity, now=100)['status'] == 'busy'
        assert pending()[0][1] == queued
        assert owner.file is not None
    finally:
        owner.close()
    assert delivery.consume(store, identity, now=100)['status'] == 'collected'


@pytest.mark.parametrize('stage', ['constructor', 'acquire', 'collect'])
@pytest.mark.parametrize('exception', [MemoryError, KeyboardInterrupt, __import__('asyncio').CancelledError])
def test_r1_control_resource_exceptions_propagate_without_charge(sample, monkeypatch, stage, exception):
    from perfsage.workbench import processes
    store, _, _, _, _, _, publish, pending = sample
    assert publish()
    identity, queued = pending()[0]
    closed = []
    class ControlLock:
        def __init__(self, path):
            if stage == 'constructor':
                raise exception('synthetic control/resource failure')
        def acquire(self):
            if stage == 'acquire':
                raise exception('synthetic control/resource failure')
        def close(self):
            closed.append(True)
    def fail(*args, **kwargs):
        raise exception('synthetic control/resource failure')
    monkeypatch.setattr(processes, 'DispatcherLock', ControlLock)
    if stage == 'collect':
        monkeypatch.setattr(collector, 'collect_published', fail)
    with pytest.raises(exception):
        delivery.consume(store, identity, now=100)
    assert pending()[0][1] == queued
    assert closed == ([True] if stage == 'collect' else [])


def test_r1_stop_and_retry_due_do_not_touch_preparation_or_charge(sample):
    store, _, _, _, _, _, publish, pending = sample
    (store.root / 'gaps').write_text('conflict', encoding='utf8')
    assert publish()
    identity = pending()[0][0]
    stop = Event()
    stop.set()
    assert delivery.consume(store, identity, stop=stop, now=100)['status'] == 'deferred'
    assert pending()[0][1]['attempts'] == 0
    stop.clear()
    assert delivery.consume(store, identity, stop=stop, now=100)['attempts'] == 1
    assert delivery.consume(store, identity, now=100)['status'] == 'deferred'
    assert pending()[0][1]['attempts'] == 1


def test_r1_concurrent_preparation_failures_charge_current_attempt_once(sample, monkeypatch):
    from threading import Barrier
    store, _, _, _, _, _, publish, pending = sample
    (store.root / 'gaps').write_text('conflict', encoding='utf8')
    assert publish()
    identity = pending()[0][0]
    original, reached = Path.mkdir, Barrier(2)
    def fail_together(path, *args, **kwargs):
        if path.name == 'gaps':
            reached.wait(5)
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, 'mkdir', fail_together)
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(delivery.consume, store, identity, now=100)
        second = pool.submit(delivery.consume, store, identity, now=100)
        results = [first.result(10), second.result(10)]
    assert sorted(result['status'] for result in results) == ['deferred', 'pending']
    assert pending()[0][1]['attempts'] == 1


def test_r1_slow_directory_failure_keeps_catalog_writer_free(sample, monkeypatch):
    store, _, _, _, _, _, publish, pending = sample
    (store.root / 'gaps').write_text('conflict', encoding='utf8')
    assert publish()
    identity = pending()[0][0]
    original, entered, resume = Path.mkdir, Event(), Event()
    def slow(path, *args, **kwargs):
        if path.name == 'gaps':
            entered.set()
            assert resume.wait(10)
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, 'mkdir', slow)
    with ThreadPoolExecutor(2) as pool:
        work = pool.submit(delivery.consume, store, identity, now=100)
        try:
            assert entered.wait(5)
            with store.db(write=True) as db:
                db.execute("INSERT INTO settings VALUES('writer-during-preparation','true')")
        finally:
            resume.set()
        assert work.result(10)['attempts'] == 1
