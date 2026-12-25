"""Recovery receipts for private downloads. Never accept a deletion path from a receipt."""
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import time

from ..report_recovery import atomic_json
from ..stage_cache_vnext import _native_path
from ..vnext.task_publication import PublicationGate
from .version_trace_files import cache_directory, unit_name

LOG = logging.getLogger(__name__)


def _key(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _root(store):
    return Path(_native_path(store.root / 'version-trace-recovery'))


def gate(store, job_id):
    return PublicationGate(store.root / 'version-trace-locks', _key(job_id))


def receipt_directory(store, job_id):
    return _root(store) / _key(job_id)


def _receipt(store, job_id, dataset, name):
    return receipt_directory(store, job_id) / (_key(dataset) + '-' + name + '.json')


def _verified_target(store, job, path, data):
    dataset=data['dataset']
    name=unit_name(job['id'],data['unit'])
    target=cache_directory(store,job['project_id'],dataset)/name
    if (data['job']!=job['id'] or data['attempt']>job['attempt']
            or path!=_receipt(store,job['id'],dataset,name)
            or data['location']!=_key(str(target.absolute()))):
        raise ValueError('unverified version unit receipt')
    return target


def owned_downloads(store, job, shared_datasets):
    """Reconstruct only this job's private units inside retained datasets."""
    if not shared_datasets:return
    for path in receipt_directory(store,job['id']).glob('*.json'):
        data=json.loads(path.read_text(encoding='utf-8'))
        dataset=data['dataset']
        if dataset not in shared_datasets:continue
        target=_verified_target(store,job,path,data)
        if target.exists():yield target


def remember(store, job, dataset, unit, directory):
    """Record intent before transfer, once per dataset/unit, without service SQL."""
    name = unit_name(job['id'], unit)
    if directory.name != name:
        raise ValueError('version unit identity changed')
    path = _receipt(store, job['id'], dataset, name)
    atomic_json(path, dict(job=job['id'], attempt=job['attempt'], dataset=dataset,
                           unit=unit, location=_key(str(directory.absolute()))))


def remember_existing(store, job, objects, sources, storage):
    """Adopt pre-upgrade downloads only from a matching, frozen batch."""
    from ..vnext.contracts import stable_id
    unit = stable_id('version-unit-inputs', [row['source_id'] for row in sources])
    name = unit_name(job['id'], unit)
    datasets = {objects[row['acquisition_ref']]['dataset']['id']
                for row in sources if row.get('acquisition_ref')}
    for dataset in datasets:
        root = cache_directory(store, job['project_id'], dataset, storage=storage)
        if Path(_native_path(root / name)).is_dir():
            remember(store, job, dataset, unit, root / name)


def forget(store, job_id, dataset, name):
    _receipt(store, job_id, dataset, name).unlink(missing_ok=True)


def _eligible(row):
    if row['status'] == 'completed':
        return True
    if row['status'] not in ('partial', 'failed', 'cancelled'):
        return False
    # Reacquire missing units from the frozen plan. Keep explicit operator
    # overrides for installations that still require a recovery grace period.
    hours = int(os.environ.get('CODRAX_TRACE_RECOVERY_HOURS', '0'))
    return hours >= 0 and time.time() - row['updated'] >= hours * 3600


def _collect(store, folder, stopped, expected=None, report=None):
    from ..vnext.case_working_set import remove_owned
    from ..result_retention import _owned_files
    if folder.is_symlink() or not folder.is_dir():
        return
    job_id = None
    for first in folder.glob('*.json'):
        try:
            candidate = json.loads(first.read_text(encoding='utf-8'))['job']
            if folder.name == _key(candidate):
                job_id = candidate
                break
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            LOG.warning('stage=trace_retention status=invalid_receipt receipt=%s', first.name)
    if job_id is None:
        # An active downloader may be about to atomically publish its first receipt.
        if expected and report is None:
            try:
                with gate(store, expected['id']).hold(timeout_seconds=0):
                    folder.rmdir()
            except OSError:
                pass
        return
    if expected and expected['id'] != job_id:
        return
    # A resuming worker crosses this same gate before planning or opening inputs.
    with gate(store, job_id).hold(timeout_seconds=0):
        with store.db() as db:
            row = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
        if not row or (expected and row['attempt'] != expected['attempt']):
            return
        if expected is None:
            from .deletion_safety import require_engine_stopped
            from .processes import process_alive
            if row['explicit_resume'] or (row['pid'] and (not row['start_identity']
                    or process_alive(row['pid'], row['start_identity']))):
                return
            require_engine_stopped(store, dict(row))
        records = list(folder.glob('*.json'))
        if not _eligible(row):
            if report:report.skip('traces','active_or_retained')
            if expected:
                LOG.info('stage=trace_retention job=%s status=%s pending_units=%d',
                         job_id, row['status'], len(records))
            return
        datasets = set(json.loads(row['request']).get('dataset_ids', []))
        removed = size = 0
        for path in records:
            if stopped and stopped():
                break
            try:
                data = json.loads(path.read_text(encoding='utf-8'))
                dataset = data['dataset']
                if dataset not in datasets:
                    raise ValueError('unverified version unit receipt')
                if report and report.protected('traces','datasets',dataset):continue
                with PublicationGate(store.root / 'dataset-deletions', dataset).hold(timeout_seconds=0):
                    target = _verified_target(store,row,path,data)
                    root = target.parent
                    native = Path(_native_path(target))
                    if native.exists():
                        files = _owned_files(Path(_native_path(root)), native)
                        files = [p for p in files if p.is_file()]
                        total = sum(p.stat().st_size for p in files)
                        if report and not report.plan('traces', files):
                            continue
                        remove_owned(root, target)
                        if report:report.done('traces', len(files), total)
                        size += total
                        removed += 1
                    if not report or not report.dry_run:
                        path.unlink(missing_ok=True)
            except Exception:
                if report:report.errors['traces']+=1
                LOG.exception('stage=trace_retention job=%s receipt=%s status=deferred', job_id, path.name)
        pending = sum(1 for _ in folder.glob('*.json'))
        LOG.info('stage=trace_retention job=%s removed_units=%d removed_bytes=%d pending_units=%d',
                 job_id, removed, size, pending)
        if not pending and (not report or not report.dry_run):
            try:
                folder.rmdir()
            except OSError:
                pass


def reconcile(store, *, job=None, stopped=None, report=None):
    """Best effort after worker shutdown and during existing idle maintenance."""
    root = _root(store)
    try:
        if not root.is_dir() or root.is_symlink():
            return
        folders = [root / _key(job['id'])] if job else root.iterdir()
        for folder in folders:
            if stopped and stopped():
                break
            if not re.fullmatch('[0-9a-f]{64}', folder.name):
                continue
            try:
                _collect(store, folder, stopped, job, report)
            except TimeoutError:
                LOG.debug('stage=trace_retention owner=%s status=busy', folder.name)
            except Exception:
                if report:report.errors['traces']+=1
                LOG.exception('stage=trace_retention owner=%s status=deferred', folder.name)
    except Exception:
        if report:report.errors['traces']+=1
        LOG.exception('stage=trace_retention status=sweep_pending')


def midnight_date():
    """Use the service host's local calendar, including timezone transitions."""
    now = time.localtime()
    if now.tm_hour == 0 and now.tm_min == 0:
        return time.strftime('%Y-%m-%d', now)


def nightly_cleanup(store, day, *, stopped=None, archives=None):
    from .maintenance import run_cleanup
    if not day or day != midnight_date() or (stopped and stopped()):
        return
    root = _root(store)
    if root.is_symlink():
        return
    try:
        with PublicationGate(root, 'nightly').hold(timeout_seconds=0):
            stamp = root / 'nightly' / 'last-run.json'
            if stamp.is_symlink() or (stamp.exists() and json.loads(stamp.read_text()) >= day):
                return
            atomic_json(stamp, day)
            LOG.info('stage=trace_retention date=%s status=started', day)
            result = run_cleanup(store, archives, dry_run=False, stopped=stopped)
            LOG.info('stage=storage_cleanup date=%s result=%s', day, result)
    except TimeoutError:
        LOG.info('stage=trace_retention date=%s status=busy', day)
