"""Delete stopped tasks and exclusively owned bytes, never external inputs."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import shutil
import time

from .contracts import WorkbenchError
from .deletion_safety import safe_path, safe_target as _safe_target, require_engine_stopped as _require_engine_stopped
from .processes import process_alive
from .report_snapshots import snapshot_roots
from .storage import audit, encode
from .worker import execution_workspace

STOPPED={'completed','partial','failed','cancelled','recovery_required'}


def deletable(job, archive_state='local'):
    return job['status'] in STOPPED and archive_state not in ('archiving','restoring')


def _ids(job):
    request=json.loads(job['request'])
    return set(request.get('dataset_ids') or []) | ({job['dataset_id']} if job['dataset_id'] else set())




def _plan(store,db,job,archives):
    project=store.project_dir(job['project_id']);engine=execution_workspace(store,job)
    other=[dict(row) for row in db.execute('SELECT * FROM jobs WHERE id!=?',(job['id'],))]
    for row in other:
        if row['status'] not in STOPPED and job['id'] in json.loads(row['request']).get('history_ids',[]):
            raise WorkbenchError('task_data_in_use',409)
    used=set()
    for row in other:
        if row['kind']=='analysis' or row['status'] not in STOPPED:used.update(_ids(row))
    from .dataset_deletion import UNAVAILABLE
    unavailable={row['id'] for row in db.execute('SELECT id,status,creator FROM datasets')
                 if row['status'] in UNAVAILABLE or not job['creator'] or row['creator']!=job['creator']}
    from .storage import cleanup_exempt
    exempt={key for key in _ids(job) if cleanup_exempt(db,'datasets',key)}
    datasets=sorted(_ids(job)-used-unavailable-exempt)
    # Evidence may retain an asset independently of the submitted dataset list.
    datasets=[value for value in datasets if not db.execute(
        'SELECT 1 FROM evidence e JOIN assets a ON a.id=e.asset_id '
        'WHERE a.dataset_id=? AND e.job_id!=? LIMIT 1',(value,job['id'])).fetchone()]
    targets=[]
    from .worker import execution_run
    from ..runtime_storage import artifact_directory,artifact_directories
    external=[]
    if job['engine_run_id']:
        execution=execution_run(store,job)
        external=[execution.parent]
        external.extend(artifact_directory(execution,name).parent for name in ('native-unit-checkpoints','native-planning-results'))
    def add(path,root):
        if store.root in Path(root).parents:safe_path(root,store.root)
        targets.append(dict(path=str(_safe_target(path,root)),root=str(root)))
    summary_roots=snapshot_roots(store,job['project_id'],store.runtime_storage())
    for root in summary_roots:
        revisions=root/job['id']
        if revisions.exists():add(revisions,root)
    run=job['engine_run_id']
    if run:
        if not re.fullmatch(r'[A-Za-z0-9_-]+',run):raise WorkbenchError('unsafe_deletion_path',409)
        if any(row['engine_run_id']==run and row['project_id']==job['project_id'] for row in other):
            raise WorkbenchError('task_data_in_use',409)
        for directory in (engine/run,engine/'e'/run):add(directory,engine)
        if execution not in (engine/run,engine/'e'/run):add(execution,execution.parent)
        storage=json.loads(job['projection'] or '{}').get('runtime_storage')
        for name in ('native-unit-checkpoints','native-planning-results','case-inputs','completed-frames'):
            for directory in artifact_directories(execution,name,storage=storage if name in ('case-inputs','completed-frames') else None):
                if execution not in directory.parents and directory.exists():add(directory,directory.parent)
    for row in db.execute('SELECT path FROM artifacts WHERE job_id=?',(job['id'],)).fetchall():
        if db.execute('SELECT 1 FROM artifacts WHERE path=? AND job_id!=?',(row['path'],job['id'])).fetchone():
            raise WorkbenchError('task_data_in_use',409)
        path=Path(row['path']).absolute()
        root=next((root for root in (project,engine,*external,*summary_roots) if root in path.parents),None)
        if root is None:raise WorkbenchError('unsafe_deletion_path',409)
        add(path,root)
    from .version_trace_files import cache_directories,trace_project_directory
    from .version_trace_retention import owned_downloads
    for directory in owned_downloads(store,job,_ids(job)-set(datasets)-exempt):
        add(directory,project if project in directory.parents else trace_project_directory(store,job['project_id']))
    for dataset in datasets:
        for directory in cache_directories(store,job['project_id'],dataset):
            if directory.exists():add(directory,project if project in directory.parents else trace_project_directory(store,job['project_id']))
        prepared=db.execute('SELECT manifest FROM datasets WHERE id=?',(dataset,)).fetchone()
        metadata=(json.loads(prepared[0]).get('prepared_metadata') or {}) if prepared and prepared[0] else {}
        for directory in metadata.get('directories',[]):
            path=Path(directory)
            if path.parent!=project/'metadata' or not re.fullmatch(r'[0-9a-f]{32}',path.name):
                raise WorkbenchError('unsafe_deletion_path',409)
            add(path,project)
        for row in db.execute('SELECT * FROM assets WHERE dataset_id=?',(dataset,)).fetchall():
            if row['root_id']:continue  # Operator-mounted/shared source: metadata only.
            if db.execute('SELECT 1 FROM assets WHERE storage_path=? AND available=1 AND dataset_id NOT IN ('+
                    ','.join('?' for _ in datasets)+') LIMIT 1',[row['storage_path']]+datasets).fetchone():continue
            add(row['storage_path'],project)
    logs=store.root/'logs'
    if logs.exists():
        for path in logs.iterdir():
            if re.fullmatch(re.escape(job['id'])+r'-\d+\.log',path.name):add(path,logs)
    from .version_trace_retention import receipt_directory
    # Use the same workspace path spelling as the deletion allowlist on Windows.
    receipts=store.root/'version-trace-recovery'/receipt_directory(store,job['id']).name
    if receipts.exists():add(receipts,receipts.parent)
    from .job_progress import progress_directory
    for (number,) in db.execute('SELECT number FROM attempts WHERE job_id=?',(job['id'],)):
        progress=progress_directory(store.root,job['id'],number)
        if progress.exists():add(progress,store.root/'progress')
    remote=archives.deletion_directory(job) if archives else None
    if remote:add(remote,archives.root)
    # A registered artifact in a run is removed with the run, only once.
    unique={Path(item['path']):item for item in targets}
    targets=[item for path,item in unique.items() if not any(
        parent in unique for parent in path.parents)]
    # Directory ownership must not swallow another task's registered output.
    owned={Path(item['path']) for item in targets}
    for row in db.execute('SELECT path FROM artifacts WHERE job_id!=?',(job['id'],)):
        path=Path(row['path']).absolute()
        if path in owned or any(parent in owned for parent in path.parents):
            raise WorkbenchError('task_data_in_use',409)
    return dict(targets=targets,datasets=datasets,run_id=run)


def _clear_engine(store,job,run):
    if not run:return
    from ..vnext.catalog import Catalog
    path=_safe_target(execution_workspace(store,job)/'catalog.sqlite',store.root)
    if not path.exists():return
    with Catalog(path).db() as db:
        # Per-run rows only; shared parser caches and other runs are not purged.
        for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall():
            quoted='"'+name.replace('"','""')+'"'
            if 'run_id' in {row[1] for row in db.execute('PRAGMA table_info('+quoted+')')}:
                db.execute('DELETE FROM '+quoted+' WHERE run_id=?',(run,))


def _validate_plan(store,job,archives,plan):
    """A restored retry plan may not delete paths in the old workspace."""
    project=store.project_dir(job['project_id'])
    roots={project,execution_workspace(store,job),store.root/'logs',store.root/'progress',
           store.root/'version-trace-recovery',
           *snapshot_roots(store,job['project_id'],store.runtime_storage())}
    if job['engine_run_id']:
        from .worker import execution_run
        from ..runtime_storage import artifact_directory,artifact_directories
        run=execution_run(store,job)
        roots.add(run.parent)
        roots.update(artifact_directory(run,name).parent for name in ('native-unit-checkpoints','native-planning-results'))
        storage=json.loads(job['projection'] or '{}').get('runtime_storage')
        for name in ('case-inputs','completed-frames'):
            roots.update(p.parent for p in artifact_directories(run,name,storage=storage))
    if archives and archives.root is not None:roots.add(archives.root)
    from .version_trace_files import trace_project_directory
    roots.add(trace_project_directory(store,job['project_id']))
    for item in plan['targets']:
        root=Path(item['root'])
        if root not in roots:raise WorkbenchError('unsafe_deletion_path',409)
        if store.root in root.parents:safe_path(root,store.root)
        _safe_target(item['path'],root)




def delete_job(store,job_id,actor,archives,*,maintenance=None,expected=None):
    """Reserve cleanup under a short SQL transaction; retry failed filesystem work."""
    from ..vnext.task_publication import PublicationGate
    if not re.fullmatch(r'[A-Za-z0-9_-]+',job_id):raise WorkbenchError('not_found',404)
    with ExitStack() as gates:
        lock=PublicationGate(store.root/'task-deletions',job_id)
        gates.enter_context(lock.hold(timeout_seconds=0) if maintenance else lock.hold())
        if maintenance:
            from .version_trace_retention import gate
            gates.enter_context(gate(store,job_id).hold(timeout_seconds=0))
        with store.db() as db:
            row=db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
            if not row:raise WorkbenchError('not_found',404)
            job=dict(row)
            if maintenance and (job['status']!='cancelled' or job['updated']!=expected['updated']
                                or job['attempt']!=expected['attempt']):
                raise WorkbenchError('state_conflict',409)
            archive=db.execute('SELECT state,object_key FROM result_archives WHERE job_id=?',(job_id,)).fetchone()
            if not archives and archive and archive['object_key']:
                raise WorkbenchError('archive_unavailable',409)
            if not deletable(job,archive['state'] if archive else 'local'):
                raise WorkbenchError('task_must_stop_before_delete',409)
            if job['pid'] and (not job['start_identity'] or process_alive(job['pid'],job['start_identity'])):
                raise WorkbenchError('task_must_stop_before_delete',409)
            # Share dataset filesystem ownership with explicit deletion,
            # automatic cleanup and version case release. Wait outside writers.
            for dataset_id in sorted(_ids(job)):
                if not re.fullmatch('[A-Za-z0-9_-]+',dataset_id):
                    raise WorkbenchError('unsafe_deletion_path',409)
                dataset_gate=PublicationGate(store.root/'dataset-deletions',dataset_id)
                gates.enter_context(dataset_gate.hold(timeout_seconds=0) if maintenance else dataset_gate.hold())
            projection=json.loads(job['projection'] or '{}')
            plan=projection.get('deletion_plan') or _plan(store,db,job,archives)
        _validate_plan(store,job,archives,plan)
        _require_engine_stopped(store,job)
        if maintenance:
            files=[]
            for item in plan['targets']:
                path=Path(item['path'])
                if path.is_file():files.append(path)
                elif path.is_dir():files.extend(p for p in path.rglob('*') if p.is_file())
            stats=maintenance.items['cancelled_jobs']
            before=stats['candidate_bytes']
            if not maintenance.plan('cancelled_jobs',files):return
        with store.db(write=True) as db:
            current=db.execute('SELECT status,attempt,updated FROM jobs WHERE id=?',(job_id,)).fetchone()
            archive=db.execute('SELECT state FROM result_archives WHERE job_id=?',(job_id,)).fetchone()
            if (not current or current['status']!=job['status'] or current['attempt']!=job['attempt']
                    or maintenance and current['updated']!=job['updated']
                    or archive and archive['state'] in ('archiving','restoring')):
                raise WorkbenchError('state_conflict',409)
            if db.execute("SELECT 1 FROM jobs WHERE id!=? AND status NOT IN "
                "('completed','partial','failed','cancelled','recovery_required') AND "
                "EXISTS(SELECT 1 FROM json_each(jobs.request,'$.history_ids') WHERE value=?) LIMIT 1",
                (job_id,job_id)).fetchone():raise WorkbenchError('task_data_in_use',409)
            if plan['run_id'] and db.execute('SELECT 1 FROM jobs WHERE id!=? AND project_id=? AND engine_run_id=? LIMIT 1',
                (job_id,job['project_id'],plan['run_id'])).fetchone():raise WorkbenchError('task_data_in_use',409)
            for dataset in plan['datasets']:
                if db.execute("SELECT 1 FROM jobs WHERE id!=? AND (kind='analysis' OR status NOT IN "
                    "('completed','partial','failed','cancelled','recovery_required')) AND "
                    "(dataset_id=? OR EXISTS(SELECT 1 FROM json_each(jobs.request,'$.dataset_ids') WHERE value=?)) LIMIT 1",
                    (job_id,dataset,dataset)).fetchone():raise WorkbenchError('task_data_in_use',409)
                if db.execute('SELECT 1 FROM evidence e JOIN assets a ON a.id=e.asset_id '
                    'WHERE e.job_id!=? AND a.dataset_id=? LIMIT 1',(job_id,dataset)).fetchone():
                    raise WorkbenchError('task_data_in_use',409)
            # A concurrent upload reuse may have acquired the same physical file.
            from ..result_retention import protected_index
            protected=protected_index(row[0] for row in db.execute(
                'SELECT storage_path FROM assets WHERE root_id IS NOT NULL OR (available=1 AND dataset_id NOT IN ('+
                ','.join('?' for _ in plan['datasets'])+')) UNION ALL SELECT path FROM artifacts WHERE job_id!=?',
                [*plan['datasets'],job_id]))
            if any(protected.blocks(Path(item['path'])) for item in plan['targets']):
                raise WorkbenchError('task_data_in_use',409)
            projection['deletion_plan']=plan
            db.execute("UPDATE jobs SET status='cancelled',cancel_requested=1,error_code='task_deletion_pending',projection=?,updated=? WHERE id=?",
                       (encode(projection),job['updated'] if maintenance else time.time(),job_id))
            for dataset in plan['datasets']:
                db.execute("UPDATE datasets SET status='deleting' WHERE id=?",(dataset,))
                db.execute('UPDATE assets SET available=0 WHERE dataset_id=?',(dataset,))
        try:
            for item in plan['targets']:
                path=_safe_target(item['path'],item['root'])
                if path.is_dir():shutil.rmtree(path)
                elif path.exists():path.unlink()
                from .input_capacity import forget_removed
                forget_removed(store,[path])
            _clear_engine(store,job,plan['run_id'])
            with store.db(write=True) as db:
                db.execute('DELETE FROM evidence WHERE job_id=?',(job_id,))
                db.execute('DELETE FROM artifacts WHERE job_id=?',(job_id,))
                db.execute('DELETE FROM attempts WHERE job_id=?',(job_id,))
                db.execute('DELETE FROM result_archives WHERE job_id=?',(job_id,))
                from .artifacts import ONLINE_CACHE_KEY, ONLINE_REPORT_KEY
                db.execute('DELETE FROM settings WHERE key IN (?,?)',(ONLINE_REPORT_KEY+job_id,ONLINE_CACHE_KEY+job_id))
                for dataset in plan['datasets']:
                    db.execute("UPDATE datasets SET status='cleaned' WHERE id=?",(dataset,))
                    db.execute('DELETE FROM assets WHERE dataset_id=?',(dataset,))
                    db.execute("UPDATE datasets SET request='{}',manifest=NULL,error_code=NULL WHERE id=?",(dataset,))
                    db.execute('DELETE FROM dataset_manifest_summaries WHERE dataset_id=?',(dataset,))
                db.execute('DELETE FROM jobs WHERE id=?',(job_id,))
                db.execute('DELETE FROM settings WHERE key=?',('cleanup-exempt:jobs:'+job_id,))
                audit(db,actor['id'] if actor else None,'job.deleted',job_id,job['project_id'],
                      dict(cleaned_datasets=len(plan['datasets']),preserved_external_sources=True))
            if maintenance:
                stats['removed_jobs']+=1
                maintenance.done('cancelled_jobs',len(files),stats['candidate_bytes']-before)
            return dict(id=job_id,deleted=True)
        except Exception as exc:
            with store.db(write=True) as db:
                db.execute("UPDATE jobs SET error_code='task_deletion_failed',updated=? WHERE id=?",
                           (job['updated'] if maintenance else time.time(),job_id))
            raise WorkbenchError('task_deletion_failed',409) from exc
