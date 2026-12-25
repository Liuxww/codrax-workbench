"""Read-only ownership and completion proof for derived working files."""
from contextlib import closing
import json
import logging
from pathlib import Path
import sqlite3

from ..result_retention import (WORK_FILES,completed_result_available,existing_working_targets,
                               _confirmed_completed,protected_index)
from .deletion_safety import safe_target
from .processes import process_alive
from .worker import execution_workspace
from .contracts import WorkbenchError


def _live(job):
    return job['pid'] and (not job['start_identity'] or process_alive(job['pid'],job['start_identity']))


def _registered_paths(db):
    paths=[row[0] for row in db.execute('SELECT storage_path FROM assets')]
    paths.extend(row[0] for row in db.execute('SELECT path FROM artifacts') if row[0])
    return protected_index(paths)


class ProtectedPathSnapshot:
    """Sweep-local cache on one read-only, autocommit connection only.

    data_version is compared only on this connection. Any service commit causes
    a fresh full alias index. No SQL cursor or transaction spans filesystem work.
    """
    def __init__(self,db):self.db=db;self.version=None;self.paths=None
    def read(self):
        if self.db.in_transaction:raise WorkbenchError('cleanup_read_snapshot_active',409)
        for _ in range(3):
            before=self.db.execute('PRAGMA data_version').fetchone()[0]
            if before==self.version:return self.paths
            paths=_registered_paths(self.db)
            after=self.db.execute('PRAGMA data_version').fetchone()[0]
            if before==after:
                self.version=after;self.paths=paths;return paths
        raise WorkbenchError('cleanup_catalog_changed',409)


def _shared_targets(parent,protected):
    targets=[parent/name for name in ('stage-cache','trace_cache','trace-parse-cache','compact-indices','official-traces')+WORK_FILES]
    targets.extend(parent/(name+suffix) for name in WORK_FILES if name.endswith('.sqlite')
                   for suffix in ('-wal','-shm','-journal','.artifacts','.leases'))
    protected=protected_index(protected)
    return [path for path in targets if (path.exists() or path.is_symlink()) and not protected.blocks(path)]


_ANALYSIS_OWNERS="""SELECT jobs.*, EXISTS(
    SELECT 1 FROM settings WHERE key='cleanup-exempt:jobs:' || jobs.id
) AS cleanup_exempt FROM jobs WHERE kind='analysis'"""


def completed_run_plans(store,job_id=None,*,protected_snapshot=None):
    with store.db() as db:
        if job_id is None:
            jobs=[dict(row) for row in db.execute(_ANALYSIS_OWNERS)]
            artifacts=[dict(row) for row in db.execute("SELECT * FROM artifacts WHERE media_type='text/html' AND state='published'")]
        else:
            owner=db.execute('SELECT project_id,engine_run_id FROM jobs WHERE id=?',(job_id,)).fetchone()
            if not owner:return []
            jobs=[dict(row) for row in db.execute(_ANALYSIS_OWNERS+" AND project_id=? AND engine_run_id=?",tuple(owner))]
            artifacts=[dict(row) for row in db.execute("SELECT * FROM artifacts WHERE media_type='text/html' AND state='published' AND job_id=?",(job_id,))]
        protected=protected_snapshot.read() if protected_snapshot is not None else _registered_paths(db)
    indexed={job['id']:job for job in jobs};plans={};roots={};shared={}
    live={job['id']:bool(_live(job)) for job in jobs}
    blocked={(job['project_id'],job['engine_run_id']) for job in jobs
             if job['cleanup_exempt'] or job['status']!='completed' or live[job['id']]}
    for artifact in artifacts:
        job=indexed.get(artifact['job_id'])
        if not job or job['status']!='completed' or not job['engine_run_id'] or live[job['id']]:continue
        if (job['project_id'],job['engine_run_id']) in blocked:continue
        if job['project_id'] not in roots:roots[job['project_id']]=execution_workspace(store,job)
        root=roots[job['project_id']];run=Path(artifact['path']).parent.absolute()
        from .worker import execution_run
        expected=execution_run(store,job)
        if run not in (root/job['engine_run_id'],root/'e'/job['engine_run_id'],expected):continue
        try:
            # No side effects are planned until the original full proof below.
            # Clean runs need no recursive traversal of retained checkpoints.
            present=existing_working_targets(run)
            if not present:
                if run.parent not in shared:shared[run.parent]=_shared_targets(run.parent,protected)
                if not shared[run.parent]:continue
            safe_target(run,store.root if store.root in run.parents else expected.parent)
            if not _confirmed_completed(run) or not completed_result_available(run):continue
            targets=[path for path in present if not protected.blocks(path)]
        except (OSError,ValueError,sqlite3.Error,WorkbenchError):
            logging.getLogger(__name__).warning('stage=result_retention status=ownership_unconfirmed job=%s',job['id'])
            continue
        plans[str(run)]=dict(job_id=job['id'],project_id=job['project_id'],run_id=job['engine_run_id'],
                             run=run,targets=targets,protected=protected)
    return list(plans.values())


def shared_cache_plan(store,plan):
    """Legacy shared bytes are eligible only after all consumers are complete."""
    from ..vnext.window_tasks import read_task_database,task_database_path
    parent=plan['run'].parent
    if store.root not in parent.parents and parent!=store.root:return None
    targets=_shared_targets(parent,plan['protected'])
    if not targets:return None
    manifest=plan['run']/'import.json'
    if not manifest.is_file():return None
    value=json.loads(manifest.read_text(encoding='utf-8'))
    if value.get('schema')!='perfsage-vnext-import/1' or value.get('cache_scope')=='run':return None
    with store.db() as db:jobs=db.execute(_ANALYSIS_OWNERS+" AND project_id=?",(plan['project_id'],)).fetchall()
    if any(job['cleanup_exempt'] or job['status']!='completed' or _live(job) for job in jobs):return None
    protected=protected_index(plan['protected']);additional=[];catalogued=set()
    for directory in (parent,parent.parent):
        task_path=safe_target(task_database_path(directory),store.root)
        with read_task_database(task_path) as db:
            if db is not None and db.execute("SELECT 1 FROM window_task WHERE status!='completed' OR cancel_requested=1 OR lease_until>0 LIMIT 1").fetchone():return None
        path=directory/'catalog.sqlite'
        if not path.is_file():
            if directory==parent:return None
            continue
        safe_target(path,store.root)
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
            tables={row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if 'run' in tables:
                for run_id,status in db.execute('SELECT run_id,status FROM run'):
                    if directory==parent:catalogued.add(run_id)
                    if str(status).lower() not in ('completed','succeeded','pass'):return None
                    sibling=directory/run_id
                    safe_target(sibling,store.root)
                    if not completed_result_available(sibling):return None
                    source=sibling/'import.json'
                    if not source.is_file():return None
                    manifest=json.loads(source.read_text(encoding='utf-8'))
                    if manifest.get('schema')!='perfsage-vnext-import/1':return None
                    additional.extend(Path(row.get('original_path') or row['path']).absolute()
                                     for row in manifest.get('sources',[]) if isinstance(row,dict) and row.get('path'))
    if not catalogued:return None
    for child in parent.iterdir():
        if child.is_dir() and (child/'import.json').is_file() and child.name not in catalogued:return None
    extra=protected_index(additional)
    targets=[path for path in targets if not protected.blocks(path) and not extra.blocks(path)]
    if not targets:return None
    for target in targets:safe_target(target,store.root)
    return dict(parent=parent,targets=targets,project_id=plan['project_id'],job_id=plan['job_id'])
