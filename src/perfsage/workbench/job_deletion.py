"""Delete stopped tasks and exclusively owned bytes, never external inputs."""
import json
import os
from pathlib import Path
import re
import shutil
import time

from .contracts import WorkbenchError
from .inputs import _linked
from .processes import process_alive
from .storage import audit, encode
from .worker import execution_workspace

STOPPED={'completed','partial','failed','cancelled','recovery_required'}


def deletable(job, archive_state='local'):
    return job['status'] in STOPPED and archive_state not in ('archiving','restoring')


def _ids(job):
    request=json.loads(job['request'])
    return set(request.get('dataset_ids') or []) | ({job['dataset_id']} if job['dataset_id'] else set())


def _safe_target(path, root):
    """Reject workspace roots and every symlink/reparse-point ancestor."""
    path=Path(path).absolute();root=Path(root).absolute()
    if '..' in path.parts or '..' in root.parts:raise WorkbenchError('unsafe_deletion_path',409)
    try:relative=path.relative_to(root)
    except ValueError:raise WorkbenchError('unsafe_deletion_path',409)
    if not relative.parts:raise WorkbenchError('unsafe_deletion_path',409)
    for item in (path,*path.parents):
        if item.exists() or item.is_symlink():
            if _linked(item):raise WorkbenchError('unsafe_deletion_path',409)
        if item==root:break
    if path.is_dir():
        for current,dirs,files in os.walk(path,followlinks=False):
            for name in dirs+files:
                if _linked(Path(current)/name):raise WorkbenchError('unsafe_deletion_path',409)
    return path


def _plan(store,db,job,archives):
    project=store.project_dir(job['project_id']);engine=execution_workspace(store,job)
    other=[dict(row) for row in db.execute('SELECT * FROM jobs WHERE id!=?',(job['id'],))]
    for row in other:
        if row['status'] not in STOPPED and job['id'] in json.loads(row['request']).get('history_ids',[]):
            raise WorkbenchError('task_data_in_use',409)
    used=set()
    for row in other:
        if row['kind']=='analysis' or row['status'] not in STOPPED:used.update(_ids(row))
    datasets=sorted(_ids(job)-used)
    # Evidence may retain an asset independently of the submitted dataset list.
    datasets=[value for value in datasets if not db.execute(
        'SELECT 1 FROM evidence e JOIN assets a ON a.id=e.asset_id '
        'WHERE a.dataset_id=? AND e.job_id!=? LIMIT 1',(value,job['id'])).fetchone()]
    targets=[]
    def add(path,root):
        if store.root in Path(root).parents:_safe_target(root,store.root)
        targets.append(dict(path=str(_safe_target(path,root)),root=str(root)))
    run=job['engine_run_id']
    if run:
        if not re.fullmatch(r'[A-Za-z0-9_-]+',run):raise WorkbenchError('unsafe_deletion_path',409)
        if any(row['engine_run_id']==run and row['project_id']==job['project_id'] for row in other):
            raise WorkbenchError('task_data_in_use',409)
        for directory in (engine/run,engine/'e'/run):add(directory,engine)
    for row in db.execute('SELECT path FROM artifacts WHERE job_id=?',(job['id'],)).fetchall():
        if db.execute('SELECT 1 FROM artifacts WHERE path=? AND job_id!=?',(row['path'],job['id'])).fetchone():
            raise WorkbenchError('task_data_in_use',409)
        path=Path(row['path']).absolute()
        root=next((root for root in (project,engine) if root in path.parents),None)
        if root is None:raise WorkbenchError('unsafe_deletion_path',409)
        add(path,root)
    for dataset in datasets:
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
    remote=archives.deletion_directory(job)
    if remote:add(remote,archives.root)
    # A registered artifact in a run is removed with the run, only once.
    unique={item['path']:item for item in targets}
    targets=[item for path,item in unique.items() if not any(
        Path(parent) in Path(path).parents for parent in unique)]
    # Directory ownership must not swallow another task's registered output.
    for row in db.execute('SELECT path FROM artifacts WHERE job_id!=?',(job['id'],)).fetchall():
        path=Path(row['path']).absolute()
        if any(Path(item['path'])==path or Path(item['path']) in path.parents for item in targets):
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
    roots={store.project_dir(job['project_id']),execution_workspace(store,job),store.root/'logs'}
    if archives.root is not None:roots.add(archives.root)
    for item in plan['targets']:
        root=Path(item['root'])
        if root not in roots:raise WorkbenchError('unsafe_deletion_path',409)
        if store.root in root.parents:_safe_target(root,store.root)
        _safe_target(item['path'],root)


def _require_engine_stopped(store,job):
    if not job['engine_run_id']:return
    from ..vnext.catalog import Catalog
    path=_safe_target(execution_workspace(store,job)/'catalog.sqlite',store.root)
    if not path.exists():return
    with Catalog(path).db(write=False) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='window_task'").fetchone():return
        row=db.execute('SELECT owner,lease_until FROM window_task WHERE run_id=?',(job['engine_run_id'],)).fetchone()
    if row and row[0] and (row[1] or 0)>time.time():raise WorkbenchError('task_must_stop_before_delete',409)


def delete_job(store,job_id,actor,archives):
    """Reserve cleanup under a short SQL transaction; retry failed filesystem work."""
    from ..vnext.task_publication import PublicationGate
    if not re.fullmatch(r'[A-Za-z0-9_-]+',job_id):raise WorkbenchError('not_found',404)
    with PublicationGate(store.root/'task-deletions',job_id).hold():
        with store.db() as db:
            row=db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
            if not row:raise WorkbenchError('not_found',404)
            job=dict(row)
            archive=db.execute('SELECT state FROM result_archives WHERE job_id=?',(job_id,)).fetchone()
            if not deletable(job,archive['state'] if archive else 'local'):
                raise WorkbenchError('task_must_stop_before_delete',409)
            if job['pid'] and (not job['start_identity'] or process_alive(job['pid'],job['start_identity'])):
                raise WorkbenchError('task_must_stop_before_delete',409)
            projection=json.loads(job['projection'] or '{}')
            plan=projection.get('deletion_plan') or _plan(store,db,job,archives)
        _validate_plan(store,job,archives,plan)
        _require_engine_stopped(store,job)
        with store.db(write=True) as db:
            current=db.execute('SELECT status,attempt FROM jobs WHERE id=?',(job_id,)).fetchone()
            archive=db.execute('SELECT state FROM result_archives WHERE job_id=?',(job_id,)).fetchone()
            if (not current or current['status']!=job['status'] or current['attempt']!=job['attempt']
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
            protected={row[0] for row in db.execute('SELECT DISTINCT storage_path FROM assets WHERE available=1 AND dataset_id NOT IN ('+
                ','.join('?' for _ in plan['datasets'])+')',plan['datasets'])} if plan['datasets'] else set()
            plan=dict(plan,targets=[item for item in plan['targets'] if item['path'] not in protected])
            projection['deletion_plan']=plan
            db.execute("UPDATE jobs SET status='cancelled',cancel_requested=1,error_code='task_deletion_pending',projection=?,updated=? WHERE id=?",
                       (encode(projection),time.time(),job_id))
            for dataset in plan['datasets']:
                db.execute("UPDATE datasets SET status='cleaned' WHERE id=?",(dataset,))
                db.execute('UPDATE assets SET available=0 WHERE dataset_id=?',(dataset,))
        try:
            for item in plan['targets']:
                path=_safe_target(item['path'],item['root'])
                if path.is_dir():shutil.rmtree(path)
                elif path.exists():path.unlink()
            _clear_engine(store,job,plan['run_id'])
            with store.db(write=True) as db:
                db.execute('DELETE FROM evidence WHERE job_id=?',(job_id,))
                db.execute('DELETE FROM artifacts WHERE job_id=?',(job_id,))
                db.execute('DELETE FROM attempts WHERE job_id=?',(job_id,))
                db.execute('DELETE FROM result_archives WHERE job_id=?',(job_id,))
                for dataset in plan['datasets']:
                    db.execute('DELETE FROM assets WHERE dataset_id=?',(dataset,))
                    db.execute("UPDATE datasets SET request='{}',manifest=NULL,error_code=NULL WHERE id=?",(dataset,))
                db.execute('DELETE FROM jobs WHERE id=?',(job_id,))
                audit(db,actor['id'],'job.deleted',job_id,job['project_id'],
                      dict(cleaned_datasets=len(plan['datasets']),preserved_external_sources=True))
            return dict(id=job_id,deleted=True)
        except Exception as exc:
            with store.db(write=True) as db:
                db.execute("UPDATE jobs SET error_code='task_deletion_failed',updated=? WHERE id=?",(time.time(),job_id))
            raise WorkbenchError('task_deletion_failed',409) from exc
