"""Expire only recognizable, unregistered downloads in inactive version datasets."""
from contextlib import ExitStack
import json
import logging
import os
from pathlib import Path
import re
import stat
import time

from ..result_retention import _owned_files
from ..stage_cache_vnext import _native_path
from ..vnext.task_publication import PublicationGate
from .deletion_safety import require_engine_stopped
from .processes import process_alive
from .result_cleanup_plan import ProtectedPathSnapshot
from .version_lifecycle import _RETAINED_VERSION_DATASETS, _related_jobs
from .version_trace_files import cache_directory
from .version_trace_retention import _eligible, _key, _root, gate

LOG = logging.getLogger(__name__)
DAY = 86400
UNIT = re.compile(r'(?:unit-|\.expired-unit-)[0-9a-f]{24}')
TRACE = re.compile(r'[0-9a-f]{64}\.(?:sys|trace|txt|ftrace|html|hitrace|atrace)')
PART = re.compile(r'[a-zA-Z0-9_-]+\.part')


def _inspect(root, unit, cutoff, protected):
    """Reject an entire unit on any unexpected entry, alias or recent write."""
    files = []
    for path in _owned_files(root, unit):
        info = path.lstat()
        if stat.S_ISDIR(info.st_mode):
            if path != unit and (path.parent != unit or not re.fullmatch('[0-9a-f]{24}', path.name)):
                return
            continue
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or path.parent.parent != unit
                or not (TRACE.fullmatch(path.name) or PART.fullmatch(path.name))):
            return
        files.append((path, info))
    if not files or unit in protected:
        return
    age = cutoff - max(info.st_mtime for _, info in files)
    if age < DAY:
        return
    partials = [(p, s) for p, s in files if PART.fullmatch(p.name)]
    if age >= 7 * DAY or len(partials) == len(files):
        return files, True
    if partials:
        return partials, False


def _unchanged(path, previous):
    current = path.lstat()
    return (os.path.samestat(current, previous) and current.st_nlink == 1
            and current.st_mtime_ns == previous.st_mtime_ns
            and current.st_size == previous.st_size and stat.S_ISREG(current.st_mode))


def _remove_detached(detached, files):
    # A late addition must never be swept up by a recursive directory remove.
    parents = set()
    for path, info in files:
        target = detached / path.parent.name / path.name
        if target.parent.is_symlink() or not _unchanged(target, info):
            raise ValueError('detached Trace changed')
        target.unlink()
        parents.add(target.parent)
    for parent in parents:
        parent.rmdir()
    for child in detached.iterdir():
        if re.fullmatch('[0-9a-f]{24}', child.name) and not child.is_symlink():
            child.rmdir()
    detached.rmdir()


def _open_units():
    # Protect observable external readers too. Job gates and catalog checks
    # remain authoritative for workers, including those using memory maps.
    import psutil
    paths = set()
    for process in psutil.process_iter():
        try:
            for opened in process.open_files():
                if 'version-files-' in opened.path:
                    paths.update(Path(_native_path(opened.path)).parents)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return paths


def _protected(registered, opened):
    paths = set(opened)
    for item in registered:
        path = Path(_native_path(item.resolve()))
        paths.update((path, *path.parents))
    return paths


def _version(db):
    return db.execute('PRAGMA data_version').fetchone()[0]


def _sweep_dataset(store, row, root, tracked, cutoff, stopped, snapshot, protected, report):
    dataset = row['id']
    prefix = _key(dataset) + '-'
    units = [p for p in root.iterdir() if UNIT.fullmatch(p.name) and
             prefix + p.name.replace('.expired-', '', 1) not in tracked]
    if not units:
        return
    LOG.info('stage=trace_inventory dataset=%s untracked_units=%d', dataset, len(units))
    with ExitStack() as locks:
        db = snapshot.db
        version = snapshot.version
        if version != _version(db):
            return
        jobs = _related_jobs(db, dataset)
        if not jobs or any(not _eligible(j) or j['explicit_resume'] or
                           (j['pid'] and (not j['start_identity'] or process_alive(j['pid'], j['start_identity'])))
                           for j in jobs):
            if report:report.skip('traces','active_or_unverified_dataset')
            return
        # Same order as a worker. Never block an active owner or a dataset release.
        for job in jobs:
            locks.enter_context(gate(store, job['id']).hold(timeout_seconds=0))
            require_engine_stopped(store, job)
        locks.enter_context(PublicationGate(store.root/'dataset-deletions', dataset).hold(timeout_seconds=0))
        current = db.execute('SELECT project_id,status,request FROM datasets WHERE id=?', (dataset,)).fetchone()
        if (not current or current['project_id'] != row['project_id'] or current['status'] != 'ready'
                or json.loads(current['request']).get('deletion')
                or Path(_native_path(cache_directory(store, row['project_id'], dataset))) != root):
            return
        # A download may have started and finished since the nightly snapshot.
        tracked.update(path.stem for path in _root(store).glob('*/' + prefix + '*.json'))
        for unit in units:
            if stopped and stopped():
                return
            if prefix + unit.name.replace('.expired-', '', 1) in tracked:
                continue
            if not unit.is_dir() or unit.is_symlink():
                continue
            try:
                plan = _inspect(root, unit, cutoff, protected)
                if not plan:
                    if report:report.skip('traces','protected_or_recent')
                    continue
                files, whole = plan
                if not all(_unchanged(path, info) for path, info in files):
                    continue
                if report and not report.plan('traces', [p for p, _ in files]):
                    continue
                detached = root / ('.expired-' + unit.name) if unit.name.startswith('unit-') else unit
                # Reject concurrent submissions, resume requests and new aliases.
                # Keep directory traversal and recursive deletion outside the writer.
                with store.db(write=True, write_wait_seconds=.2):
                    if _version(db) != version or (stopped and stopped()):
                        return
                    if whole:
                        if unit != detached:
                            if detached.exists() or detached.is_symlink():
                                continue
                            os.rename(unit, detached)
                    else:
                        for path, _ in files:
                            path.unlink()
                if whole:
                    _remove_detached(detached, files)
                if report:report.done('traces',len(files),sum(s.st_size for _,s in files))
                LOG.info('stage=trace_history dataset=%s unit=%s removed_files=%d removed_bytes=%d',
                         dataset, unit.name, len(files), sum(s.st_size for _, s in files))
            except (OSError, ValueError):
                if report:report.errors['traces']+=1
                LOG.warning('stage=trace_history unit=%s status=preserved', unit.name, exc_info=True)


def sweep_history(store, *, stopped=None, report=None):
    with store.db() as db:
        rows = list(db.execute('SELECT id,project_id ' + _RETAINED_VERSION_DATASETS))
    storage = store.runtime_storage()
    tracked = {path.stem for path in _root(store).glob('*/*.json')}
    cutoff = time.time()
    opened = _open_units() if rows else set()
    with store.db() as db:
        snapshot = ProtectedPathSnapshot(db)
        previous = protected = None
        for row in rows:
            if stopped and stopped():
                return
            if report and report.protected('traces','datasets',row['id']):continue
            try:
                directory = cache_directory(store, row['project_id'], row['id'], storage=storage)
                root = Path(_native_path(directory))
                if root.is_dir() and not root.is_symlink():
                    registered = snapshot.read()
                    if previous is not registered:
                        protected = _protected(registered, opened)
                        previous = registered
                    _sweep_dataset(store, row, root, tracked, cutoff, stopped, snapshot, protected, report)
            except TimeoutError:
                if report:report.skip('traces','busy')
                LOG.info('stage=trace_history dataset=%s status=busy', row['id'])
            except Exception:
                if report:report.errors['traces']+=1
                LOG.exception('stage=trace_history dataset=%s status=preserved', row['id'])
