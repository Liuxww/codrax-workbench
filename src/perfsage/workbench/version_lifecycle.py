"""Retained version inputs with explicit, bounded per-dataset deletion.

Analysis jobs may queue while the dataset is in use. Original prepared assets stay
reusable until an explicit release or dataset deletion request; old automatic
cleanup marks are not authority to remove bytes.
"""
import json
import time
import hashlib
import logging
from pathlib import Path

from .contracts import WorkbenchError
from .storage import encode, audit

TERMINAL = ('completed', 'partial', 'failed', 'cancelled')
CLEANUP_BATCH = 8
_RETAINED_VERSION_DATASETS = """FROM datasets WHERE request LIKE '%"version_groups"%'
    AND json_array_length(request,'$.version_groups')>0
    AND COALESCE(json_extract(request,'$.version_cleanup.status'),'')!='released'"""


def temporary_prefix(dataset_id):
    return 'version-' + hashlib.sha256(dataset_id.encode('utf-8')).hexdigest()[:24] + '-'


def retained_datasets(db):
    """Version datasets whose original inputs were not released yet."""
    return [(dict(data), json.loads(data['request'])) for data in db.execute(
        f"SELECT id,project_id,status,created,creator,request {_RETAINED_VERSION_DATASETS} ORDER BY created,id")]


def retained_dataset_ids(db):
    """Return the scope for explicit input reconciliation without building list entries."""
    return [row['id'] for row in db.execute(f'SELECT id {_RETAINED_VERSION_DATASETS}')]


def mark_cleanup_due(db, job_id, dataset_ids):
    """Keep the registration reusable; job terminal status releases occupancy."""
    for dataset_id in dict.fromkeys(dataset_ids or []):
        row=db.execute('SELECT request FROM datasets WHERE id=?',(dataset_id,)).fetchone()
        if row and json.loads(row['request']).get('version_groups'):
            adopt_for_cleanup(db,dataset_id)


def adopt_for_cleanup(db, dataset_id):
    """Retain prepared inputs until explicit release, including legacy policy."""
    data=db.execute('SELECT request FROM datasets WHERE id=?',(dataset_id,)).fetchone()
    request=json.loads(data['request'])
    if request.get('deletion') or request.get('version_abandoned'):return
    request['version_cleanup_policy']='explicit_release'
    cleanup=request.get('version_cleanup',{})
    # A historical partial deletion stays unavailable: never silently bless
    # files whose integrity has not been verified. Explicit release can finish it.
    if cleanup.get('status') not in ('cleaning','failed','released'):
        request.pop('version_cleanup',None)
    replacement=encode(request)
    if replacement!=data['request']:
        db.execute('UPDATE datasets SET request=? WHERE id=?',(replacement,dataset_id))


def job_input_dataset_ids(kind, request, dataset_id=None):
    return (dataset_id,) if kind == 'prepare' else request.get('dataset_ids', ())


def version_datasets(db, kind, request, dataset_id=None):
    result = []
    for value in job_input_dataset_ids(kind, request, dataset_id):
        data = db.execute('SELECT request FROM datasets WHERE id=?', (value,)).fetchone()
        if data and json.loads(data['request']).get('version_groups'):
            if json.loads(data['request']).get('version_abandoned') or json.loads(data['request']).get('version_cleanup', {}).get('status') in ('cleaning', 'failed', 'released'):
                raise WorkbenchError('version_data_cleaned', 410)
            result.append(value)
    return result


def check_job(db, kind, request, dataset_id=None, ignore_job=None, *, allow_missing_inputs=False,defer_files=False):
    from .dataset_deletion import require_available
    require_available(db,request,dataset_id,allow_missing_inputs=allow_missing_inputs,defer_files=defer_files)
    ids = version_datasets(db, kind, request, dataset_id)
    if not ids:
        return
    if len(ids)>2 or len(ids)!=len(set(ids)):
        raise WorkbenchError('version_capacity_busy', 409)
    for value in ids:adopt_for_cleanup(db,value)
    # Analysis can queue immediately. The scheduler serializes execution on
    # shared version inputs, including their download and release.
    if kind == 'analysis':
        return
    version_ids = set(ids)
    for job in db.execute("SELECT * FROM jobs WHERE status NOT IN ('completed','partial','failed','cancelled')"):
        if job['id'] == ignore_job:
            continue
        if not version_ids.isdisjoint(job_input_dataset_ids(job['kind'], json.loads(job['request']), job['dataset_id'])):
            raise WorkbenchError('version_capacity_busy', 409)


def listing(db):
    """Registered version datasets, newest first, for the console list."""
    rows=sorted(retained_datasets(db),key=lambda item:(item[0]['created'],item[0]['id']),reverse=True)
    result=[]
    for data,request in rows:
        groups=request.get('version_groups',[])
        name='；'.join('%s / %s'%(group.get('product_id','未记录'),group.get('version_id','未记录')) for group in groups)
        result.append(dict(dataset_id=data['id'],creator=data['creator'],name=name or data['id'],status=data['status'],
                           created=data['created'],cleanup=request.get('version_cleanup',{}).get('status',''),
                           input_availability='missing' if request.get('input_reconciliation',{}).get('missing_asset_ids') else 'registered'))
    return {'datasets':result}


def legacy_capacity(db):
    """Compatibility projection for the superseded single-dataset endpoint.

    Registration is no longer capacity-gated, so ``blocked_sides`` is always
    empty and the representative dataset is only reported for old clients.
    """
    rows=retained_datasets(db)
    if not rows:
        return {'dataset_id': None, 'status': 'idle', 'active': False, 'can_release': False, 'blocked_sides': []}
    row,request=rows[0]
    cleanup=request.get('version_cleanup',{})
    active=any(job['dataset_id']==row['id'] or row['id'] in json.loads(job['request']).get('dataset_ids',[])
               for job in db.execute("SELECT * FROM jobs WHERE status NOT IN ('completed','partial','failed','cancelled')"))
    return {'dataset_id': row['id'], 'blocked_sides': [], 'active': active,
            'status': ('cleanup_failed' if cleanup.get('status')=='failed' else
                       'cleanup_pending' if request.get('version_abandoned') else row['status']),
            'can_release': not active}


def cleanup_finished(store,*,stopped=None):
    if stopped and stopped():return
    with store.db() as db:ids=_cleanup_candidates(db)
    for dataset_id in ids:
        if stopped and stopped():break
        started=time.monotonic()
        try:
            # Persist fairness before gate admission: busy locks and permanent
            # unlink failures must not monopolize the next bounded batch.
            _defer_cleanup(store,dataset_id)
            _cleanup_finished_dataset(store,dataset_id,stopped=stopped)
        except Exception:
            logging.getLogger(__name__).exception(
                'stage=version_cleanup dataset=%s status=deferred elapsed_seconds=%.3f',
                dataset_id,time.monotonic()-started)
        else:
            logging.getLogger(__name__).info(
                'stage=version_cleanup dataset=%s status=examined elapsed_seconds=%.3f',
                dataset_id,time.monotonic()-started)


def _cleanup_candidates(db, limit=CLEANUP_BATCH):
    """Only explicit release requests may schedule physical deletion.

    Legacy awaiting_job/after_completed_analysis marks are not authorization.
    This also stops retrying historical automatic partial deletions on upgrade.
    """
    ready=[]
    # A key prefilter avoids repeatedly materializing every retained inventory.
    # LIKE is only a candidate filter, never deletion authorization.
    for data in db.execute('SELECT id,created,request FROM datasets WHERE request LIKE ?',
                           ('%"version_abandoned"%',)):
        request=json.loads(data['request'])
        cleanup=request.get('version_cleanup',{})
        if (request.get('version_abandoned') is not True or not request.get('version_groups') or
                cleanup.get('status')=='released' or cleanup.get('blocked')):
            continue
        ready.append((cleanup.get('examined_at',0.0),data['created'],data['id']))
    ready.sort()
    return [item[2] for item in ready[:limit]]


def mark_unmarked(store):
    """Compatibility startup hook; retained inputs need no terminal-job scan."""
    return


def _cleanup_finished_dataset(store,dataset_id,*,stopped=None):
    from ..vnext.task_publication import PublicationGate
    # Dataset deletion and automatic reclamation share the same filesystem owner.
    with PublicationGate(store.root/'dataset-deletions',dataset_id).hold():
        if stopped and stopped():return
        _cleanup_dataset(store,dataset_id,stopped=stopped)


def _related_jobs(db,dataset_id):
    return [dict(row) for row in db.execute(
        "SELECT * FROM jobs WHERE dataset_id=? OR (kind='analysis' AND request LIKE ?) ORDER BY created,id",
        (dataset_id,'%'+dataset_id+'%'))
        if row['dataset_id']==dataset_id or dataset_id in json.loads(row['request']).get('dataset_ids',[])]


def _defer_cleanup(store,dataset_id):
    """Keep the inputs and note the review, so the next turn comes round to it."""
    with store.db(write=True) as db:
        row=db.execute('SELECT request FROM datasets WHERE id=?',(dataset_id,)).fetchone()
        if not row:return
        request=json.loads(row['request'])
        request['version_cleanup']=dict(request.get('version_cleanup',{}),examined_at=time.time())
        db.execute('UPDATE datasets SET request=? WHERE id=?',(encode(request),dataset_id))


def _cleanup_dataset(store,dataset_id,*,stopped=None):
    """Delete only explicitly released datasets after all users have stopped."""
    from .processes import process_alive
    keep=False
    with store.db() as db:
        data = db.execute('SELECT * FROM datasets WHERE id=?', (dataset_id,)).fetchone()
        if not data:return
        request = json.loads(data['request'])
        abandoned = request.get('version_abandoned') is True
        if request.get('deletion'):return
        related = _related_jobs(db,dataset_id)
        if (not related and not abandoned) or any(job['status'] not in TERMINAL or
                              (job['pid'] and (not job['start_identity'] or process_alive(job['pid'], job['start_identity']))) for job in related):
            return
        analyses = [job for job in related if job['kind'] == 'analysis']
        last = analyses[-1] if analyses else related[-1] if related else dict(id=None,status='cancelled',kind='prepare')
        keep=not abandoned  # Cancellation/completion never implies input deletion.
        if not keep:
            # Commit the tombstone before filesystem changes: a crash must not make
            # partially removed inputs eligible for a new analysis or raw download.
            request['version_cleanup'] = {'status': 'cleaning', 'job_id': last['id'], 'at': time.time(),
                                          'examined_at': request.get('version_cleanup', {}).get('examined_at', 0),
                                          'error_logged': request.get('version_cleanup', {}).get('error_logged', False)}
    if keep:
        _defer_cleanup(store,dataset_id)
        return
    with store.db(write=True) as db:
        current=db.execute('SELECT * FROM datasets WHERE id=?',(dataset_id,)).fetchone()
        if not current or dict(current)!=dict(data) or _related_jobs(db,dataset_id)!=related:return
        db.execute('UPDATE datasets SET status=?,request=? WHERE id=?', ('cleanup_pending', encode(request), dataset_id))
        db.execute('UPDATE assets SET available=0 WHERE dataset_id=?', (dataset_id,))
    with store.db() as db:
        data = db.execute('SELECT * FROM datasets WHERE id=?', (dataset_id,)).fetchone()
        request = json.loads(data['request'])
        assets = db.execute('SELECT * FROM assets WHERE dataset_id=?', (dataset_id,)).fetchall()
        if request.get('deletion'):return
        protected={Path(row[0]).absolute() for row in db.execute(
            'SELECT storage_path FROM assets WHERE dataset_id!=? AND available=1',(dataset_id,))}
    paths = []
    try:
        root = (store.root / 'projects' / data['project_id'] / 'uploads').resolve()
        # Verify every absolute target before deleting any file. Never traverse external roots.
        expected_root = store.root / 'projects' / data['project_id'] / 'uploads'
        if root != expected_root.absolute():
            raise WorkbenchError('unsafe_deletion_path',409,'managed upload root changed')
        from .version_trace_files import cache_directories, trace_project_directory
        from .deletion_safety import safe_target
        import shutil
        project_id=data['project_id']
        trace_root=(trace_project_directory(store,project_id)/'uploads').absolute()
        if trace_root.resolve()!=trace_root:
            raise WorkbenchError('unsafe_deletion_path',409,'managed Trace root changed')
        directories=[safe_target(directory,root if directory.parent.absolute()==root else trace_root)
                     for directory in cache_directories(store,project_id,dataset_id)]
        if any(directory in path.parents for directory in directories for path in protected):
            raise ValueError('shared version cache input')
        for asset in assets:
            if stopped and stopped():return
            path = Path(asset['storage_path'])
            target = path.resolve()
            if (asset['root_id'] or target!=path.absolute() or path.is_symlink()
                    or (path.exists() and not path.is_file())
                    or (root not in target.parents and not any(directory in target.parents for directory in directories))):
                raise WorkbenchError('unsafe_deletion_path',409,'unmanaged version input')
            if target in protected:
                raise ValueError('shared input')
            paths.append((asset, target))
        from .input_capacity import forget_removed
        for asset, path in paths:
            if stopped and stopped():return
            if path.exists():
                path.unlink()
            forget_removed(store,[path])
        for path in root.glob(temporary_prefix(dataset_id) + '*.part'):
            if stopped and stopped():return
            if path.is_symlink() or path.resolve() != path.absolute() or not path.is_file():
                raise WorkbenchError('unsafe_deletion_path',409,'unmanaged version temporary input')
            path.unlink()
            forget_removed(store,[path])
        for directory in directories:
            if stopped and stopped():return
            if directory.exists():shutil.rmtree(directory)
            forget_removed(store,[directory])
        with store.db(write=True) as db:
            request['version_cleanup'] = {'status': 'released', 'job_id': last['id'], 'at': time.time(),
                                          'examined_at': request.get('version_cleanup', {}).get('examined_at', 0)}
            db.execute('UPDATE datasets SET status=?,request=?,revision=revision+1 WHERE id=?',
                       ('cleaned', encode(request), dataset_id))
            audit(db, None, 'version.inputs_cleaned', dataset_id, data['project_id'], {'job_id': last['id']})
    except (OSError, ValueError, WorkbenchError) as exc:
        if isinstance(exc,WorkbenchError) and exc.code!='unsafe_deletion_path':raise
        # An unsafe path requires an operator to fix it and request release again.
        # Transient file errors keep the existing automatic retry behavior.
        if not request.get('version_cleanup', {}).get('error_logged'):
            logging.getLogger(__name__).warning('stage=version_cleanup dataset=%s status=failed error_type=%s reason=%s', dataset_id, type(exc).__name__, exc)
        request['version_cleanup'] = {'status': 'failed', 'job_id': last['id'], 'at': time.time(),
                                      'examined_at': request.get('version_cleanup', {}).get('examined_at', 0),
                                      'error_type': type(exc).__name__, 'error_message': str(exc), 'error_logged': True}
        if isinstance(exc,WorkbenchError):request['version_cleanup']['blocked']=True
        with store.db(write=True) as db:
            db.execute('UPDATE datasets SET request=? WHERE id=?', (encode(request), dataset_id))
