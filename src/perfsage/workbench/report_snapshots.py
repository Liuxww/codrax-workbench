"""Storage and retention for immutable Workbench report revisions."""
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
import json
import logging
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
from threading import RLock

from ..runtime_storage import namespace
from .contracts import WorkbenchError
from .deletion_safety import safe_target
from .identifiers import DATED_JOB_ID
from .inputs import _linked
from .storage import encode


LOG = logging.getLogger(__name__)
read_guard = RLock()
_request_paths = ContextVar('report_snapshot_paths', default=None)
_readers = Counter()
_revision_name = re.compile(r'r-[a-z0-9_]+')
VIEW_MARKER = '.online-view'
VIEW_IDLE_SECONDS = 30 * 60


def snapshot_roots(store, project_id, storage):
    legacy = store.root / 'projects' / project_id / 'summary-reports'
    if not storage.get('results'):
        return (legacy,)
    from .worker import execution_workspace
    workspace = execution_workspace(store, {'project_id': project_id})
    return (Path(storage['results']) / namespace(workspace) / 'summary-reports', legacy)


def create_revision(store, job):
    job_id = job['id']
    root = snapshot_roots(store, job['project_id'], store.runtime_storage())[0] / job_id
    if not re.fullmatch(DATED_JOB_ID, job_id):
        root.mkdir(parents=True, exist_ok=True)
        return Path(tempfile.mkdtemp(prefix='r-', dir=root))
    # Reserve before writing files so concurrent publication or retention never reuses a path.
    with store.db(write=True) as db:
        active = db.execute("SELECT projection FROM jobs WHERE id=? AND attempt=? AND status='running' "
                            'AND cancel_requested=0 AND engine_run_id=?',
                            (job_id, job['attempt'], job['engine_run_id'])).fetchone()
        if active is None:
            return None
        projection = json.loads(active['projection'] or '{}')
        version = projection.get('snapshot_sequence', 0) + 1
        projection['snapshot_sequence'] = version
        db.execute('UPDATE jobs SET projection=? WHERE id=?', (encode(projection), job_id))
    revision = root / f"r-{job_id.removeprefix('job-')}_v{version}"
    revision.mkdir(parents=True)
    return revision


def revision_directory(path):
    for parent in Path(path).absolute().parents:
        if parent.parent.parent.name == 'summary-reports' and _revision_name.fullmatch(parent.name):
            return parent
    return None


def pin(path):
    paths = _request_paths.get()
    if paths is None:
        return
    revision = revision_directory(path)
    with read_guard:
        if revision is not None and revision not in paths:
            paths.add(revision)
            _readers[revision] += 1


@contextmanager
def snapshot_reads():
    paths = set()
    token = _request_paths.set(paths)
    try:
        yield
    finally:
        with read_guard:
            for path in paths:
                _readers[path] -= 1
                if not _readers[path]:
                    del _readers[path]
        _request_paths.reset(token)


class SnapshotReads:
    """Keep selected revisions until the ASGI response finishes, including streaming."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        with snapshot_reads():
            await self.app(scope, receive, send)


def prune_snapshots(store, db, *, stopped=None):
    """Collect detached revisions during the service's existing idle maintenance."""
    projects = [row[0] for row in db.execute('SELECT id FROM projects')]
    storage = store.runtime_storage(db=db)
    results = Path(storage['results']) if storage.get('results') else None
    candidates = []
    for project in projects:
        if stopped and stopped():
            return
        for root in snapshot_roots(store, project, storage):
            if not root.is_dir() or _linked(root):
                continue
            boundary = results if results in root.parents else store.root
            for job in root.iterdir():
                if not job.is_dir() or _linked(job):
                    continue
                for path in job.iterdir():
                    name = path.name[3:] if path.name.startswith('gc-') else path.name
                    if _revision_name.fullmatch(name) and path.is_dir():
                        candidates.append((boundary, path))
    if not candidates:
        return
    # Enumerate first, then take a consistent view of registrations and worker
    # activity. A publication started after this view creates a different path.
    db.execute('BEGIN')
    try:
        if db.execute("SELECT 1 FROM jobs WHERE status IN ('accepted','queued','ready','preparing','running','stopping') LIMIT 1").fetchone():
            return
        referenced = {revision_directory(row[0]) for row in db.execute('SELECT path FROM artifacts')}
    finally:
        db.rollback()
    for boundary, path in candidates:
        if stopped and stopped():
            return
        if path in referenced:
            continue
        try:
            safe_target(path, boundary)
            if not path.name.startswith('gc-'):
                # The Linux dispatcher and Web process do not share a Store.
                marker = path / VIEW_MARKER
                if marker.is_file() and time.time() - marker.stat().st_mtime < VIEW_IDLE_SECONDS:
                    continue
                with read_guard:
                    if path in _readers:
                        continue
                    detached = path.with_name('gc-' + path.name)
                    os.replace(path, detached)
                    path = detached
            shutil.rmtree(path)
        except FileNotFoundError:
            continue
        except (OSError, WorkbenchError):
            LOG.exception('stage=report_snapshot_retention status=cleanup_pending path=%s', path)
