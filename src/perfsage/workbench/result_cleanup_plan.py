"""Read-only ownership and completion proof for derived working files."""
from contextlib import closing
import json
import logging
from pathlib import Path
import sqlite3

from ..output_branding import report_path
from ..result_retention import WORK_FILES,working_targets,_confirmed_completed
from .deletion_safety import safe_target
from .processes import process_alive
from .worker import execution_workspace
from .contracts import WorkbenchError


def _live(job):
    return job['pid'] and (not job['start_identity'] or process_alive(job['pid'],job['start_identity']))


def _shared_targets(parent,protected):
    targets=[parent/name for name in ('stage-cache','trace_cache','trace-parse-cache','compact-indices','official-traces')+WORK_FILES]
    targets.extend(parent/(name+suffix) for name in WORK_FILES if name.endswith('.sqlite')
                   for suffix in ('-wal','-shm','-journal','.artifacts','.leases'))
    return [path for path in targets if (path.exists() or path.is_symlink()) and
            not any(path==item or path in item.parents for item in protected)]


def completed_run_plans(store,job_id=None):
    with store.db() as db:
        if job_id is None:
            jobs=[dict(row) for row in db.execute("SELECT * FROM jobs WHERE kind='analysis'")]
            artifacts=[dict(row) for row in db.execute("SELECT * FROM artifacts WHERE media_type='text/html' AND state='published'")]
        else:
            owner=db.execute('SELECT project_id,engine_run_id FROM jobs WHERE id=?',(job_id,)).fetchone()
            if not owner:return []
            jobs=[dict(row) for row in db.execute("SELECT * FROM jobs WHERE kind='analysis' AND project_id=? AND engine_run_id=?",tuple(owner))]
            artifacts=[dict(row) for row in db.execute("SELECT * FROM artifacts WHERE media_type='text/html' AND state='published' AND job_id=?",(job_id,))]
        protected=[Path(row[0]).absolute() for row in db.execute('SELECT storage_path FROM assets')]
        protected.extend(Path(row[0]).absolute() for row in db.execute('SELECT path FROM artifacts') if row[0])
    indexed={job['id']:job for job in jobs};plans={};roots={}
    for artifact in artifacts:
        job=indexed.get(artifact['job_id'])
        if not job or job['status']!='completed' or not job['engine_run_id'] or _live(job):continue
        if any(other['project_id']==job['project_id'] and other['engine_run_id']==job['engine_run_id'] and
               (other['status']!='completed' or _live(other)) for other in jobs):continue
        if job['project_id'] not in roots:roots[job['project_id']]=execution_workspace(store,job)
        root=roots[job['project_id']];run=Path(artifact['path']).parent.absolute()
        if run not in (root/job['engine_run_id'],root/'e'/job['engine_run_id']):continue
        try:
            # No side effects are planned until the original full proof below.
            # Clean runs need no recursive traversal of retained checkpoints.
            present=[path for path in working_targets(run) if path.exists() or path.is_symlink()]
            if not present and not _shared_targets(run.parent,protected):continue
            safe_target(run,store.root)
            if not _confirmed_completed(run) or not report_path(run).is_file() or not any((run/name).is_file() for name in ('analysis.json','result.json')):continue
            targets=[path for path in present if
                     not any(path==item or path in item.parents for item in protected)]
        except (OSError,ValueError,sqlite3.Error,WorkbenchError):
            logging.getLogger(__name__).warning('stage=result_retention status=ownership_unconfirmed job=%s',job['id'])
            continue
        plans[str(run)]=dict(job_id=job['id'],project_id=job['project_id'],run_id=job['engine_run_id'],
                             run=run,targets=targets,protected=protected)
    return list(plans.values())


def shared_cache_plan(store,plan):
    """Legacy shared bytes are eligible only after all consumers are complete."""
    parent=plan['run'].parent
    targets=_shared_targets(parent,plan['protected'])
    if not targets:return None
    manifest=plan['run']/'import.json'
    if not manifest.is_file():return None
    value=json.loads(manifest.read_text(encoding='utf-8'))
    if value.get('schema')!='perfsage-vnext-import/1' or value.get('cache_scope')=='run':return None
    with store.db() as db:jobs=db.execute("SELECT * FROM jobs WHERE kind='analysis' AND project_id=?",(plan['project_id'],)).fetchall()
    if any(job['status']!='completed' or _live(job) for job in jobs):return None
    protected=list(plan['protected']);catalogued=set()
    for directory in (parent,parent.parent):
        path=directory/'catalog.sqlite'
        if not path.is_file():
            if directory==parent:return None
            continue
        safe_target(path,store.root)
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
            tables={row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if 'window_task' in tables and db.execute("SELECT 1 FROM window_task WHERE status!='completed' OR cancel_requested=1 OR lease_until>0 LIMIT 1").fetchone():return None
            if 'run' in tables:
                for run_id,status in db.execute('SELECT run_id,status FROM run'):
                    if directory==parent:catalogued.add(run_id)
                    if str(status).lower() not in ('completed','succeeded','pass'):return None
                    sibling=directory/run_id
                    safe_target(sibling,store.root)
                    if not report_path(sibling).is_file() or not any((sibling/name).is_file() for name in ('analysis.json','result.json')):return None
                    source=sibling/'import.json'
                    if not source.is_file():return None
                    manifest=json.loads(source.read_text(encoding='utf-8'))
                    if manifest.get('schema')!='perfsage-vnext-import/1':return None
                    protected.extend(Path(row.get('original_path') or row['path']).absolute()
                                     for row in manifest.get('sources',[]) if isinstance(row,dict) and row.get('path'))
    if not catalogued:return None
    for child in parent.iterdir():
        if child.is_dir() and (child/'import.json').is_file() and child.name not in catalogued:return None
    targets=[path for path in targets if not any(path==item or path in item.parents for item in protected)]
    if not targets:return None
    for target in targets:safe_target(target,store.root)
    return dict(parent=parent,targets=targets,project_id=plan['project_id'],job_id=plan['job_id'])
