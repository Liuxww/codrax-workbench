"""Storage and retention for immutable Workbench report revisions."""
from collections import Counter
from contextvars import ContextVar
import logging
import os
from pathlib import Path
import re
import shutil
from threading import RLock

from ..runtime_storage import namespace
from .contracts import WorkbenchError
from .deletion_safety import safe_target
from .inputs import _linked


LOG = logging.getLogger(__name__)
read_guard = RLock()
_request_paths = ContextVar('report_snapshot_paths', default=None)
_readers = Counter()
_revision_name = re.compile(r'r-[a-z0-9_]+')


def snapshot_roots(store, project_id, storage):
    legacy = store.root / 'projects' / project_id / 'summary-reports'
    if not storage.get('results'):
        return (legacy,)
    from .worker import execution_workspace
    workspace = execution_workspace(store, {'project_id': project_id})
    return (Path(storage['results']) / namespace(workspace) / 'summary-reports', legacy)


def _revision(path):
    for parent in Path(path).absolute().parents:
        if parent.parent.parent.name == 'summary-reports' and _revision_name.fullmatch(parent.name):
            return parent
    return None


def pin(path):
    paths = _request_paths.get()
    if paths is None:
        return
    revision = _revision(path)
    with read_guard:
        if revision is not None and revision not in paths:
            paths.add(revision)
            _readers[revision] += 1


class SnapshotReads:
    """Keep selected revisions until the ASGI response finishes, including streaming."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        paths = set()
        token = _request_paths.set(paths)
        try:
            await self.app(scope, receive, send)
        finally:
            with read_guard:
                for path in paths:
                    _readers[path] -= 1
                    if not _readers[path]:
                        del _readers[path]
            _request_paths.reset(token)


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
        referenced = {_revision(row[0]) for row in db.execute('SELECT path FROM artifacts')}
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
