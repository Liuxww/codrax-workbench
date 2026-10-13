"""Remove input registrations and owned bytes while retaining task history."""
import json
from pathlib import Path
import re
import shutil
import time
from .contracts import WorkbenchError
from .deletion_safety import safe_target,require_engine_stopped
from .processes import process_alive
from .storage import audit,encode

UNAVAILABLE={'deleting','deletion_failed','deleted'}
STOPPED={'completed','partial','failed','cancelled','recovery_required'}


def require_available(db,request,dataset_id=None):
    ids=set(request.get('dataset_ids') or [])|({dataset_id} if dataset_id else set())
    for value in ids:
        row=db.execute('SELECT status FROM datasets WHERE id=?',(value,)).fetchone()
        if row and row['status'] in UNAVAILABLE:raise WorkbenchError('dataset_deleted',409)


def _check_users(store,db,dataset_id):
    rows=db.execute("SELECT * FROM jobs WHERE dataset_id=? OR EXISTS "
        "(SELECT 1 FROM json_each(jobs.request,'$.dataset_ids') WHERE value=?) OR EXISTS "
        "(SELECT 1 FROM evidence e JOIN assets a ON a.id=e.asset_id WHERE e.job_id=jobs.id AND a.dataset_id=?)",
        (dataset_id,dataset_id,dataset_id)).fetchall()
    for row in rows:
        if row['status'] not in STOPPED or row['pid'] and (not row['start_identity'] or process_alive(row['pid'],row['start_identity'])):
            raise WorkbenchError('dataset_in_use',409)
        require_engine_stopped(store,dict(row))


def _plan(store,db,data):
    project=safe_target(store.project_dir(data['project_id']),store.root)
    request=json.loads(data['request']);manifest=json.loads(data['manifest'] or '{}');targets=[]
    def add(path):targets.append(safe_target(path,project))
    for row in db.execute('SELECT storage_path,root_id FROM assets WHERE dataset_id=?',(data['id'],)):
        if row['root_id']:continue
        path=Path(row['storage_path']).absolute()
        if project not in path.parents and any(source.get('root_id') for source in request.get('sources',[])):
            continue  # Legacy shared registrations may predate asset root_id.
        add(path)
    for path in (manifest.get('prepared_metadata') or {}).get('directories',[]):
        candidate=Path(path).absolute()
        if candidate.parent!=project/'metadata' or not re.fullmatch('[0-9a-f]{32}',candidate.name):
            raise WorkbenchError('unsafe_deletion_path',409)
        add(candidate)
    if request.get('version_groups') or request.get('download_links'):
        from .version_lifecycle import temporary_prefix
        for path in (project/'uploads').glob(temporary_prefix(data['id'])+'*.part'):add(path)
    protected=[Path(row[0]).absolute() for row in db.execute(
        'SELECT storage_path FROM assets WHERE dataset_id!=? AND available=1',(data['id'],))]
    protected.extend(Path(row[0]).absolute() for row in db.execute('SELECT path FROM artifacts') if row[0])
    retained=sum(any(path==value or path in value.parents for value in protected) for path in targets)
    targets=set(path for path in targets if not any(path==value or path in value.parents for value in protected))
    targets=[path for path in targets if not any(parent in targets for parent in path.parents)]
    return dict(workspace=str(store.root),root=str(project),targets=sorted(str(path) for path in targets),retained=retained)


def delete_dataset(store,dataset_id,actor):
    from ..vnext.task_publication import PublicationGate
    if not re.fullmatch('[A-Za-z0-9_-]+',dataset_id):raise WorkbenchError('not_found',404)
    with PublicationGate(store.root/'dataset-deletions',dataset_id).hold():
        with store.db(write=True) as db:
            data=db.execute('SELECT * FROM datasets WHERE id=?',(dataset_id,)).fetchone()
            if not data:raise WorkbenchError('not_found',404)
            if data['status']=='deleted':return dict(id=dataset_id,deleted=True)
            _check_users(store,db,dataset_id)
            request=json.loads(data['request'])
            plan=(request.get('deletion') or {}).get('plan')
            if not plan or plan.get('workspace')!=str(store.root):plan=_plan(store,db,data)
            root=safe_target(store.project_dir(data['project_id']),store.root)
            if Path(plan['root'])!=root:raise WorkbenchError('unsafe_deletion_path',409)
            for target in plan['targets']:safe_target(target,root)
            request['deletion']=dict(plan=plan,actor=actor['id'],at=time.time())
            if request.get('version_groups'):request['version_abandoned']=True
            db.execute("UPDATE datasets SET status='deleting',request=?,revision=revision+1 WHERE id=?",(encode(request),dataset_id))
            db.execute('UPDATE assets SET available=0 WHERE dataset_id=?',(dataset_id,))
            audit(db,actor['id'],'dataset.delete_requested',dataset_id,data['project_id'])
        try:
            # Recheck physical aliases while holding the write transaction so a
            # simultaneous upload reuse cannot claim an input being removed.
            with store.db(write=True) as db:
                _check_users(store,db,dataset_id)
                protected={row[0] for row in db.execute('SELECT storage_path FROM assets WHERE dataset_id!=? AND available=1',(dataset_id,))}
                protected.update(row[0] for row in db.execute('SELECT path FROM artifacts') if row[0])
                for target in plan['targets']:
                    path=safe_target(target,root)
                    if any(path==Path(value).absolute() or path in Path(value).absolute().parents for value in protected):continue
                    if path.is_dir():shutil.rmtree(path)
                    else:path.unlink(missing_ok=True)
                request['deletion']=dict(status='completed',at=time.time(),actor=actor['id'])
                if request.get('version_groups'):
                    from .version_lifecycle import LEASE,retained_owner
                    request['version_cleanup']=dict(status='released',at=time.time())
                db.execute("UPDATE datasets SET status='deleted',request=?,error_code=NULL,revision=revision+1 WHERE id=?",(encode(request),dataset_id))
                if request.get('version_groups'):
                    db.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)',(LEASE,encode(dict(dataset_id=retained_owner(db)))))
                audit(db,actor['id'],'dataset.deleted',dataset_id,data['project_id'],dict(retained_files=plan['retained']))
            return dict(id=dataset_id,deleted=True,retained_files=plan['retained'])
        except (OSError,WorkbenchError) as exc:
            with store.db(write=True) as db:
                db.execute("UPDATE datasets SET status='deletion_failed',error_code='dataset_deletion_failed' WHERE id=?",(dataset_id,))
                audit(db,actor['id'],'dataset.delete_failed',dataset_id,data['project_id'],dict(error_type=type(exc).__name__))
            raise WorkbenchError('dataset_deletion_failed',409,retryable=True) from exc
