"""Publication-side delivery of saved native audits to the existing gap ledger.

This module owns only trusted configuration, durable delivery and lifecycle.
The evolution collector decodes saved audits; the native engine owns decisions.
"""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import errno
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
from threading import Event
import time

from .storage import encode

LOG = logging.getLogger(__name__)
CONFIG = 'e01:configuration'
JOB = 'e01:job:'
PENDING = 'e01:pending:'
RECEIPT = 'e01:receipt:'
SCHEMA = 'workbench-gap-delivery/1'
MAX_ATTEMPTS = 5
MAX_VALUE_BYTES = 128 * 1024


def _io_path(path):
    # Preserve the complete collision-free identity on Windows as well. The
    # collector's atomic writer adds another digest and a temporary suffix.
    path = Path(path).resolve()
    if os.name == 'nt':
        text = str(path)
        if not text.startswith('\\\\?\\'):
            return Path('\\\\?\\UNC\\' + text[2:] if text.startswith('\\\\') else '\\\\?\\' + text)
    return path


def _digest(value):
    return hashlib.sha256(encode(value).encode('utf8')).hexdigest()


def _read(db, key):
    row = db.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
    if row is None:
        return None
    if len(row[0].encode('utf8')) > MAX_VALUE_BYTES:
        raise ValueError('gap delivery metadata exceeds bound')
    return json.loads(row[0])


def _write(db, key, value):
    body = encode(value)
    if len(body.encode('utf8')) > MAX_VALUE_BYTES:
        raise ValueError('gap delivery metadata exceeds bound')
    db.execute('INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
               (key, body))


def validate_configuration(value, project_root=None):
    """Operator input only. Never create an EvolutionStore for a mistyped path."""
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {'workspace', 'binding_id'}:
        raise ValueError('gap collection requires workspace and binding_id')
    raw, identity = value['workspace'], value['binding_id']
    if not isinstance(raw, str) or not Path(raw).is_absolute():
        raise ValueError('gap workspace must be an absolute existing path')
    if not isinstance(identity, str) or not re.fullmatch('[0-9a-f]{64}', identity):
        raise ValueError('gap binding must be an immutable SHA256 ID')
    root = Path(raw)
    if any(part.is_symlink() for part in (root, *root.parents)):
        raise ValueError('gap workspace links forbidden')
    root = root.resolve()
    if project_root is not None:
        root.relative_to(Path(project_root).resolve())
    database = root / 'evolution.sqlite'
    if not database.is_file() or database.is_symlink():
        raise ValueError('existing evolution catalog required')
    binding_path = root / 'gap-collection-bindings' / (identity + '.json')
    if binding_path.parent.is_symlink() or binding_path.is_symlink():
        raise ValueError('gap binding links forbidden')
    with binding_path.open('rb') as stream:
        body = stream.read(256 * 1024 + 1)
    if len(body) > 256 * 1024:
        raise ValueError('gap binding exceeds metadata bound')
    binding = json.loads(body)
    from ..evolution.store import EvolutionStore, digest
    from ..evolution import gaps
    if digest(binding) != identity or binding.get('schema') != 'analysis-gap-collection-binding/1':
        raise ValueError('gap binding identity changed')
    if binding.get('objective') not in ('jank', 'startup', 'interaction_latency'):
        raise ValueError('unsupported gap objective')
    revision = binding.get('routing_revision')
    if not isinstance(revision, str) or not revision or len(revision.encode('utf8')) > 512:
        raise ValueError('gap routing revision required')
    gaps._source(EvolutionStore(root, readonly=True), binding.get('source_snapshot'))
    return dict(value, workspace=str(root))


def configure(store, configuration, *, project_root=None):
    """Called during service composition, outside a workbench write transaction."""
    config = validate_configuration(configuration, project_root)
    selection = dict(status='not_configured', reason='operator_binding_missing')
    if config is not None:
        root = Path(config['workspace'])
        binding = json.loads((root / 'gap-collection-bindings' / (config['binding_id'] + '.json')).read_text('utf8'))
        # The second read may race an operator replacement; it cannot change pins.
        if _digest(binding) != config['binding_id']:
            raise ValueError('gap binding changed during configuration')
        selection = dict(status='configured', **config, routing_revision=binding['routing_revision'],
                         objective=binding['objective'], source_snapshot=binding['source_snapshot'])
    selection['schema'] = 'workbench-gap-selection/1'
    with store.db(write=True) as db:
        _write(db, CONFIG, selection)


def _objective(kind, request):
    if kind != 'analysis':
        return None
    explicit, task = request.get('analysis_objective'), request.get('kind', 'trace')
    if task == 'startup':
        return 'startup' if explicit in (None, 'startup') else 'unknown'
    if task == 'trace' and explicit == 'interaction_latency':
        return 'interaction_latency'
    return 'jank' if task in ('trace', 'fence-gap') and explicit in (None, 'jank') else 'unknown'


def freeze_job(db, job_id, kind, request):
    """Same transaction as first job admission. Resume and replay do not replace it."""
    if kind != 'analysis':
        return
    if _read(db, JOB + job_id) is not None:
        return
    selection = _read(db, CONFIG) or dict(schema='workbench-gap-selection/1', status='not_configured',
                                        reason='operator_binding_missing')
    objective = _objective(kind, request)
    if selection['status'] == 'configured' and selection.get('objective') != objective:
        selection = dict(selection, status='not_applicable', reason='binding_objective_mismatch')
    frozen = dict(schema='workbench-gap-job/1', job_id=job_id, analysis_objective=objective, selection=selection)
    frozen['digest'] = _digest(frozen)
    _write(db, JOB + job_id, frozen)


def enqueue_publication(db, job, prepared):
    """Only called after publish_job revalidates its original jobs authority."""
    request = json.loads(job['request'])
    name = 'analysis.json' if request.get('kind', 'trace') == 'trace' else 'result.json'
    artifact = next((row for row in prepared if row[0] == name), None)
    if artifact is None:
        return
    frozen = _read(db, JOB + job['id'])
    if frozen is None:
        # No backfill from current config: old jobs retain an explicit unknown.
        frozen = dict(schema='workbench-gap-job/1', job_id=job['id'], analysis_objective=_objective(job['kind'], request),
                      selection=dict(status='not_configured', reason='legacy_job_without_frozen_binding'))
        frozen['digest'] = _digest(frozen)
        _write(db, JOB + job['id'], frozen)
    reference = dict(job_id=job['id'], project_id=job['project_id'], attempt=job['attempt'],
                     engine_run_id=job['engine_run_id'], request_digest=job['request_digest'],
                     artifact_name=name, artifact_path=artifact[1], artifact_sha256=artifact[3],
                     frozen_digest=frozen['digest'])
    identity = _digest(reference)
    if _read(db, PENDING + identity) is not None or _read(db, RECEIPT + identity) is not None:
        return identity
    value = dict(schema=SCHEMA, identity=identity, reference=reference, frozen=frozen,
                 attempts=0, next_retry=0, status='pending')
    status = frozen['selection']['status']
    if status != 'configured':
        value.update(status=status, reason=frozen['selection'].get('reason'), coverage='unknown')
    _write(db, (PENDING if status == 'configured' else RECEIPT) + identity, value)
    _write(db, 'e01:job-status:' + job['id'], dict(identity=identity, status=value['status'],
           coverage=value.get('coverage', 'finding_native_optimization_audit_only'), reason=value.get('reason')))
    return identity


def _file_identity(path):
    stat = path.stat()
    return dict(path=str(path), size=stat.st_size, mtime_ns=stat.st_mtime_ns,
                ctime_ns=stat.st_ctime_ns, device=stat.st_dev, inode=stat.st_ino)


def _validate_delivery(store, value):
    from .artifacts import _controlled, _digest as file_digest
    ref, frozen = value['reference'], value['frozen']
    if value.get('schema') != SCHEMA or _digest(ref) != value['identity']:
        raise ValueError('gap publication identity changed')
    body = {key: item for key, item in frozen.items() if key != 'digest'}
    if _digest(body) != ref['frozen_digest'] or frozen.get('digest') != ref['frozen_digest']:
        raise ValueError('frozen gap selection changed')
    with store.db() as db:
        job = db.execute('SELECT * FROM jobs WHERE id=?', (ref['job_id'],)).fetchone()
        artifact = db.execute('SELECT * FROM artifacts WHERE job_id=? AND name=?',
                              (ref['job_id'], ref['artifact_name'])).fetchone()
        saved = _read(db, JOB + ref['job_id'])
    if (not job or job['attempt'] != ref['attempt'] or job['engine_run_id'] != ref['engine_run_id']
            or job['request_digest'] != ref['request_digest'] or job['status'] not in ('completed', 'partial')
            or job['cancel_requested'] or not artifact or artifact['state'] != 'published'
            or artifact['path'] != ref['artifact_path'] or artifact['sha256'] != ref['artifact_sha256'] or saved != frozen):
        raise ValueError('published gap authority changed')
    path = _controlled(store, ref['project_id'], ref['artifact_path'])
    observed = _file_identity(path)
    previous = value.get('verified_file_identity')
    if previous is not None and observed != previous:
        raise ValueError('published gap artifact changed')
    if previous is None:
        if file_digest(path) != ref['artifact_sha256'] or _file_identity(path) != observed:
            raise ValueError('published gap artifact digest changed')
        value['verified_file_identity'] = observed
    selection = frozen['selection']
    validate_configuration({key: selection[key] for key in ('workspace', 'binding_id')})
    if selection['objective'] != frozen['analysis_objective']:
        raise ValueError('frozen gap objective mismatch')
    return path


def _lock_busy(error):
    """Recognize only the existing primitive's nonblocking contention result.

    The primitive wraps OS lock errors in RuntimeError. Explicit permission
    denial (Windows access-denied 5) is an IO failure, not contention. Windows
    msvcrt's unadorned errno EACCES and POSIX EACCES/EAGAIN are its busy signal.
    """
    cause = error.__cause__ or error.__context__
    if str(error) != 'workbench scheduler already owns this workspace' or not isinstance(cause, OSError):
        return False
    code = getattr(cause, 'winerror', None)
    return code in (32, 33) or (code is None and cause.errno in (errno.EACCES, errno.EAGAIN))


def _persist_outcome(store, identity, value, *, failure=None, timestamp=None):
    """SQL-only fenced commit, including failures before an OS lock is held."""
    with store.db(write=True) as db:
        current = _read(db, PENDING + identity)
        if current is None or current['reference'] != value['reference']:
            return dict(status='stale')
        if failure is not None:
            # No OS lock is available for directory/open failures. Re-read the
            # latest attempts and due time under the writer instead of charging
            # concurrent failures from their stale initial copies.
            if current.get('next_retry', 0) > timestamp:
                return dict(status='deferred')
            local = value
            value = current
            for key in ('verified_file_identity', 'last_receipt'):
                if key in local:
                    value[key] = local[key]
            value['attempts'] += 1
            value.update(status='failed' if value['attempts'] >= MAX_ATTEMPTS else 'pending',
                         error=type(failure).__name__, reason=str(failure)[:512],
                         next_retry=timestamp + min(60, 2 ** value['attempts']))
        pending = value['status'] == 'pending'
        _write(db, (PENDING if pending else RECEIPT) + identity, value)
        status_key = 'e01:job-status:' + value['reference']['job_id']
        status = _read(db, status_key)
        if status and status['identity'] == identity:
            report = value.get('last_receipt', {})
            summary = {key: report[key] for key in ('cursor', 'matched', 'unrouted', 'invalid', 'omitted', 'not_recorded') if key in report}
            summary.update(identity=identity, status=value['status'], coverage=report.get('coverage', 'unknown'),
                           reason='gap_delivery_failed' if 'error' in value else report.get('reason'))
            if 'error' in value:
                summary['error'] = value['error']
            _write(db, status_key, summary)
        if not pending:
            db.execute('DELETE FROM settings WHERE key=?', (PENDING + identity,))
    if failure is not None:
        LOG.warning('stage=evolution_gap_delivery identity=%s status=%s error=%s', identity, value['status'], type(failure).__name__)
    return value


def consume(store, identity, *, stop=None, now=None):
    """One bounded batch; ordinary preparation failures have the same budget."""
    from .processes import DispatcherLock
    if not re.fullmatch('[0-9a-f]{64}', identity):
        raise ValueError('invalid gap delivery identity')
    with store.db() as db:
        initial = _read(db, PENDING + identity)
    timestamp = time.time() if now is None else now
    if initial is None or initial.get('next_retry', 0) > timestamp or (stop and stop.is_set()):
        return dict(status='deferred')
    value, lock, acquired = initial, None, False
    try:
        ref, selected = value['reference'], value['frozen']['selection']
        namespace = dict(workspace=selected['workspace'], run_id=ref['engine_run_id'],
                         artifact_sha256=ref['artifact_sha256'], binding_id=selected['binding_id'])
        namespace_id = _digest(namespace)
        short_id = namespace_id[:16]
        plain_directory = store.root / 'gaps'
        if plain_directory.is_symlink():
            raise ValueError('gap delivery directory links forbidden')
        directory = _io_path(plain_directory)
        directory.mkdir(exist_ok=True)
        lock = DispatcherLock(directory / (short_id + '.lock'))
        try:
            lock.acquire()
        except RuntimeError as exc:
            if _lock_busy(exc):
                return dict(status='busy')
            cause = exc.__cause__ or exc.__context__
            if isinstance(cause, OSError):
                raise cause from exc
            raise
        acquired = True
        with store.db() as db:
            value = _read(db, PENDING + identity)
        if value is None or value.get('next_retry', 0) > timestamp or (stop and stop.is_set()):
            return dict(status='deferred')
        path = _validate_delivery(store, value)
        # A short directory avoids multiplying digest-length path segments.
        # Its complete identity is still checked, and a collision rejects.
        with store.db(write=True) as db:
            key = 'e01:namespace:' + short_id
            expected = dict(identity=namespace_id, reference=namespace)
            previous = _read(db, key)
            if previous is not None and previous != expected:
                raise ValueError('gap collection directory identity collision')
            _write(db, key, expected)
        selection, ref = value['frozen']['selection'], value['reference']
        from ..evolution.store import EvolutionStore
        from ..evolution.gap_collection import collect_published
        receipt = collect_published(EvolutionStore(selection['workspace']), path,
            binding_id=selection['binding_id'], artifact_sha256=ref['artifact_sha256'],
            run_id=ref['engine_run_id'], receipt_dir=directory / short_id,
            max_findings=128)
        if receipt.get('receipt_persisted') is not True:
            raise OSError('gap collection receipt was not persisted')
        value['last_receipt'] = receipt
        if receipt['status'] == 'failed':
            raise ValueError('saved gap collection failed: ' + receipt.get('reason', 'unknown'))
        value['status'] = receipt['status']
        value.pop('error', None)
        value.pop('reason', None)
        return _persist_outcome(store, identity, value)
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error) as exc:
        return _persist_outcome(store, identity, value, failure=exc, timestamp=timestamp)
    finally:
        if acquired:
            lock.close()


def read_job_status(db, job_id):
    """Bounded saved adjunct for authorized task details, never analysis status."""
    status = _read(db, 'e01:job-status:' + job_id)
    if status is None:
        frozen = _read(db, JOB + job_id)
        if frozen is None:
            return None
        selection = frozen['selection']
        status = dict(status='pending' if selection['status'] == 'configured' else selection['status'],
                      coverage='unknown', reason='awaiting_publication' if selection['status'] == 'configured' else selection.get('reason'))
    # Internal identity, workspace and evidence locations are never HTTP fields.
    return {key: status[key] for key in ('status', 'coverage', 'reason', 'cursor', 'matched',
            'unrouted', 'invalid', 'omitted', 'not_recorded', 'error') if key in status}


class GapCollectionPump:
    """Scheduler-owned asynchronous observer, independent of analysis workers."""
    def __init__(self, store):
        self.store = store
        self.stop_event = Event()
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='gap-delivery')
        self.future = None
        self.after = PENDING

    def _batch(self):
        with self.store.db() as db:
            rows = db.execute('SELECT key,value FROM settings WHERE key>? AND key<? ORDER BY key LIMIT 32',
                              (self.after, 'e01:pending;')).fetchall()
        if not rows:
            self.after = PENDING
            return
        for row in rows:
            self.after = row['key']
            if self.stop_event.is_set():
                return
            if json.loads(row['value']).get('next_retry', 0) <= time.time():
                consume(self.store, row['key'][len(PENDING):], stop=self.stop_event)
                return

    def kick(self):
        if self.stop_event.is_set():
            return
        if self.future is not None:
            if not self.future.done():
                return
            try:
                self.future.result()
            except Exception:
                LOG.exception('stage=evolution_gap_delivery status=background_failed')
        self.future = self.pool.submit(self._batch)

    def close(self):
        self.stop_event.set()
        # kick() retains the only submitted batch; cancel it explicitly so
        # Python 3.8 keeps the same queued-work semantics as newer runtimes.
        if self.future is not None:
            self.future.cancel()
        self.pool.shutdown(wait=False)
