"""Remove input registrations and owned bytes while retaining task history."""
import json
from pathlib import Path
import re
import shutil
import time
from .contracts import WorkbenchError
from .deletion_safety import safe_path,safe_target,require_engine_stopped
from .processes import process_alive
from .storage import audit,encode

UNAVAILABLE={'deleting','deletion_failed','deleted'}
STOPPED={'completed','partial','failed','cancelled','recovery_required'}


def require_available_state(status,missing_inputs=False):
    """Check a scalar state projection from an unchanged request snapshot."""
    if status in UNAVAILABLE:raise WorkbenchError('dataset_deleted',409)
    if missing_inputs:
        raise WorkbenchError('input_missing',409,message='原始输入文件已缺失，请重新接入数据；历史报告仍保留。')


def require_available(db,request,dataset_id=None,*,allow_missing_inputs=False,defer_files=False):
    from .shared_directories import require_dataset_roots
    ids=set(request.get('dataset_ids') or [])|({dataset_id} if dataset_id else set())
    missing=False
    for value in ids:
        row=db.execute("SELECT status,project_id,request,json_extract(summary,'$.root_revisions') AS roots FROM datasets d LEFT JOIN "
                       'dataset_manifest_summaries s ON s.dataset_id=d.id WHERE d.id=?',(value,)).fetchone()
        if row:
            data=json.loads(row['request']) if not allow_missing_inputs and row['status'] not in UNAVAILABLE else {}
            missing=missing or bool(data.get('input_reconciliation',{}).get('missing_asset_ids'))
            require_available_state(row['status'],not defer_files and missing)
            if not allow_missing_inputs:
                summary={'root_revisions':json.loads(row['roots'])} if row['roots'] else {}
                require_dataset_roots(db,value,row['project_id'],data,summary)
    return missing


def _users(db,dataset_id):
    return [dict(row) for row in db.execute("SELECT * FROM jobs WHERE dataset_id=? OR EXISTS "
        "(SELECT 1 FROM json_each(jobs.request,'$.dataset_ids') WHERE value=?) OR EXISTS "
        "(SELECT 1 FROM evidence e JOIN assets a ON a.id=e.asset_id WHERE e.job_id=jobs.id AND a.dataset_id=?)",
        (dataset_id,dataset_id,dataset_id)).fetchall()]


def dataset_users(db,dataset_id,actor):
    rows=_users(db,dataset_id)
    if not actor['admin'] and any(row['creator']!=actor['id'] for row in rows):
        raise WorkbenchError('dataset_in_use',409,message='其他用户的任务或报告仍引用这份数据，请联系管理员处理。')
    return rows


def _check_users(store,db,dataset_id,actor):
    rows=dataset_users(db,dataset_id,actor)
    for row in rows:
        if row['status'] not in STOPPED or row['pid'] and (not row['start_identity'] or process_alive(row['pid'],row['start_identity'])):
            raise WorkbenchError('dataset_in_use',409)
        require_engine_stopped(store,dict(row))
    return rows


def _protected_targets(paths):
    # A registered file protects itself and every containing directory.
    # Index ancestors once instead of comparing every deletion to every asset.
    protected=set()
    for value in paths:
        path=Path(value).absolute()
        protected.update((path,*path.parents))
    return protected


def _plan(store,db,data):
    project=safe_path(store.project_dir(data['project_id']),store.root)
    from .version_trace_files import trace_project_directory
    trace_root=trace_project_directory(store,data['project_id'])
    request=json.loads(data['request']);manifest=json.loads(data['manifest'] or '{}');targets=[]
    def add(path):
        path=Path(path).absolute()
        targets.append(safe_target(path,project if project in path.parents else trace_root))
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
        from .version_trace_files import cache_directories
        for directory in cache_directories(store,data['project_id'],data['id']):
            if directory.exists():add(directory)
    protected=[Path(row[0]).absolute() for row in db.execute(
        'SELECT storage_path FROM assets WHERE dataset_id!=? AND available=1',(data['id'],))]
    protected.extend(Path(row[0]).absolute() for row in db.execute('SELECT path FROM artifacts') if row[0])
    protected=_protected_targets(protected)
    retained=sum(path in protected for path in targets)
    targets=set(path for path in targets if path not in protected)
    targets=[path for path in targets if not any(parent in targets for parent in path.parents)]
    return dict(workspace=str(store.root),root=str(project),targets=sorted(str(path) for path in targets),retained=retained)


def delete_dataset(store,dataset_id,actor,*,maintenance=None,expected=None):
    from ..vnext.task_publication import PublicationGate
    if not re.fullmatch('[A-Za-z0-9_-]+',dataset_id):raise WorkbenchError('not_found',404)
    gate=PublicationGate(store.root/'dataset-deletions',dataset_id)
    with gate.hold(timeout_seconds=0) if maintenance else gate.hold():
        with store.db() as db:
            data=db.execute('SELECT * FROM datasets WHERE id=?',(dataset_id,)).fetchone()
            if not data:raise WorkbenchError('not_found',404)
            if maintenance and any(data[key]!=expected[key] for key in expected.keys()):
                raise WorkbenchError('state_conflict',409)
            if data['status']=='deleted':return dict(id=dataset_id,deleted=True)
            users=_check_users(store,db,dataset_id,actor)
            request=json.loads(data['request'])
            plan=(request.get('deletion') or {}).get('plan')
            if not plan or plan.get('workspace')!=str(store.root):plan=_plan(store,db,data)
            root=safe_path(store.project_dir(data['project_id']),store.root)
            from .version_trace_files import trace_project_directory
            trace_root=trace_project_directory(store,data['project_id'])
            def owned(target):
                target=Path(target).absolute()
                return safe_target(target,root if root in target.parents else trace_root)
            if Path(plan['root'])!=root:raise WorkbenchError('unsafe_deletion_path',409)
            for target in plan['targets']:owned(target)
            assets=[dict(row) for row in db.execute('SELECT * FROM assets WHERE dataset_id=?',(dataset_id,))]
        if maintenance:
            files=[]
            for target in plan['targets']:
                path=Path(target)
                if path.is_file():files.append(path)
                elif path.is_dir():files.extend(p for p in path.rglob('*') if p.is_file())
            stats=maintenance.items['prepared_datasets']
            before=stats['candidate_bytes']
            if not maintenance.plan('prepared_datasets',files):return
        with store.db(write=True) as db:
            current=db.execute('SELECT * FROM datasets WHERE id=?',(dataset_id,)).fetchone()
            if (not current or dict(current)!=dict(data) or _users(db,dataset_id)!=users or
                    [dict(row) for row in db.execute('SELECT * FROM assets WHERE dataset_id=?',(dataset_id,))]!=assets):
                raise WorkbenchError('dataset_in_use',409)
            # Once unavailable, reuse/publication cannot acquire a new alias.
            protected=[Path(row[0]).absolute() for row in db.execute(
                'SELECT storage_path FROM assets WHERE dataset_id!=? AND available=1',(dataset_id,))]
            protected.extend(Path(row[0]).absolute() for row in db.execute('SELECT path FROM artifacts') if row[0])
            protected=_protected_targets(protected)
            targets=[target for target in plan['targets'] if Path(target) not in protected]
            if maintenance and len(targets)!=len(plan['targets']):
                raise WorkbenchError('dataset_in_use',409)
            plan=dict(plan,targets=targets,retained=plan['retained']+len(plan['targets'])-len(targets))
            request['deletion']=dict(plan=plan,actor=actor['id'],at=time.time())
            if request.get('version_groups'):request['version_abandoned']=True
            db.execute("UPDATE datasets SET status='deleting',request=?,revision=revision+1 WHERE id=?",(encode(request),dataset_id))
            db.execute('UPDATE assets SET available=0 WHERE dataset_id=?',(dataset_id,))
            audit(db,actor['id'],'dataset.delete_requested',dataset_id,data['project_id'])
        try:
            # The committed tombstone fences submissions and upload reuse.
            # Slow directory deletion must not own the service catalog writer.
            for target in plan['targets']:
                path=owned(target)
                if path.is_dir():shutil.rmtree(path)
                else:path.unlink(missing_ok=True)
                from .input_capacity import forget_removed
                forget_removed(store,[path])
            with store.db(write=True) as db:
                request['deletion']=dict(status='completed',at=time.time(),actor=actor['id'])
                if request.get('version_groups'):
                    request['version_cleanup']=dict(status='released',at=time.time())
                db.execute("UPDATE datasets SET status='deleted',request=?,error_code=NULL,revision=revision+1 WHERE id=?",(encode(request),dataset_id))
                db.execute('DELETE FROM settings WHERE key=?',('cleanup-exempt:datasets:'+dataset_id,))
                audit(db,actor['id'],'dataset.deleted',dataset_id,data['project_id'],dict(retained_files=plan['retained']))
            if maintenance:
                stats['removed_datasets']+=1
                maintenance.done('prepared_datasets',len(files),stats['candidate_bytes']-before)
            return dict(id=dataset_id,deleted=True,retained_files=plan['retained'])
        except (OSError,WorkbenchError) as exc:
            with store.db(write=True) as db:
                db.execute("UPDATE datasets SET status='deletion_failed',error_code='dataset_deletion_failed' WHERE id=?",(dataset_id,))
                audit(db,actor['id'],'dataset.delete_failed',dataset_id,data['project_id'],dict(error_type=type(exc).__name__))
            raise WorkbenchError('dataset_deletion_failed',409,retryable=True) from exc
