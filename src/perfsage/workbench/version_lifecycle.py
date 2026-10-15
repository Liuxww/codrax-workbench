"""Per-dataset version inputs: bounded cleanup, no workspace-wide occupancy.

Version datasets no longer share a global lease. Each dataset owns its own
cleanup lifecycle, and the scheduler only inspects datasets that were marked
when a referencing job was created, so the per-tick cost never multiplies by
the job table.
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


def temporary_prefix(dataset_id):
    return 'version-' + hashlib.sha256(dataset_id.encode('utf-8')).hexdigest()[:24] + '-'


def retained_datasets(db):
    """Version datasets whose original inputs were not released yet."""
    return [(dict(data), json.loads(data['request'])) for data in db.execute(
        "SELECT id,project_id,status,created,request FROM datasets WHERE request LIKE '%\"version_groups\"%' ORDER BY created,id")
        if json.loads(data['request']).get('version_groups') and
        json.loads(data['request']).get('version_cleanup', {}).get('status') != 'released']


def mark_cleanup_due(db, job_id, dataset_ids):
    """Remember, before the job runs, which datasets its outcome concerns.

    Written inside the job-creation transaction, so a crash between completion
    and cleanup cannot lose the work: the mark is already durable.
    """
    for dataset_id in dict.fromkeys(dataset_ids or []):
        row = db.execute('SELECT request FROM datasets WHERE id=?', (dataset_id,)).fetchone()
        if not row:
            continue
        request = json.loads(row['request'])
        if not request.get('version_groups') or request.get('deletion'):
            continue
        request['version_cleanup'] = dict(request.get('version_cleanup', {}), awaiting_job=job_id)
        db.execute('UPDATE datasets SET request=? WHERE id=?', (encode(request), dataset_id))


def adopt_for_cleanup(db, dataset_id):
    """Reclaim original inputs once the submission that used them finishes."""
    data = db.execute('SELECT request FROM datasets WHERE id=?', (dataset_id,)).fetchone()
    request = json.loads(data['request'])
    request['version_cleanup_policy'] = 'after_completed_analysis'
    db.execute('UPDATE datasets SET request=? WHERE id=?', (encode(request), dataset_id))


def version_datasets(db, kind, request, dataset_id=None):
    ids = [dataset_id] if kind == 'prepare' else request.get('dataset_ids', [])
    result = []
    for value in ids:
        data = db.execute('SELECT request FROM datasets WHERE id=?', (value,)).fetchone()
        if data and json.loads(data['request']).get('version_groups'):
            if json.loads(data['request']).get('version_abandoned') or json.loads(data['request']).get('version_cleanup', {}).get('status') in ('cleaning', 'failed', 'released'):
                raise WorkbenchError('version_data_cleaned', 410)
            result.append(value)
    return result


def check_job(db, kind, request, dataset_id=None, ignore_job=None):
    from .dataset_deletion import require_available
    require_available(db,request,dataset_id)
    ids = version_datasets(db, kind, request, dataset_id)
    if not ids:
        return
    if len(ids)>2 or len(ids)!=len(set(ids)):
        raise WorkbenchError('version_capacity_busy', 409)
    for value in ids:adopt_for_cleanup(db,value)
    for job in db.execute("SELECT * FROM jobs WHERE status NOT IN ('completed','partial','failed','cancelled')"):
        if job['id'] == ignore_job:
            continue
        if set(ids).intersection(version_datasets(db, job['kind'], json.loads(job['request']), job['dataset_id'])):
            raise WorkbenchError('version_capacity_busy', 409)


def listing(db):
    """Registered version datasets, newest first, for the console list."""
    rows=sorted(retained_datasets(db),key=lambda item:(item[0]['created'],item[0]['id']),reverse=True)
    result=[]
    for data,request in rows:
        groups=request.get('version_groups',[])
        name='；'.join('%s / %s'%(group.get('product_id','未记录'),group.get('version_id','未记录')) for group in groups)
        result.append(dict(dataset_id=data['id'],name=name or data['id'],status=data['status'],
                           created=data['created'],cleanup=request.get('version_cleanup',{}).get('status','')))
    return {'datasets':result}


def legacy_capacity(db):
    """Compatibility projection for the superseded single-dataset endpoint.

    Registration is no longer capacity-gated, so ``blocked_sides`` is always
    empty and the representative dataset is only reported for old clients.
    """
    rows=[row for row,_ in retained_datasets(db)]
    if not rows:
        return {'dataset_id': None, 'status': 'idle', 'active': False, 'can_release': False, 'blocked_sides': []}
    row=min(rows,key=lambda item:(item['created'],item['id']))
    request=json.loads(db.execute('SELECT request FROM datasets WHERE id=?',(row['id'],)).fetchone()['request'])
    cleanup=request.get('version_cleanup',{})
    active=any(job['dataset_id']==row['id'] or row['id'] in json.loads(job['request']).get('dataset_ids',[])
               for job in db.execute("SELECT * FROM jobs WHERE status NOT IN ('completed','partial','failed','cancelled')"))
    return {'dataset_id': row['id'], 'blocked_sides': [], 'active': active,
            'status': ('cleanup_failed' if cleanup.get('status')=='failed' else
                       'cleanup_pending' if request.get('version_abandoned') else row['status']),
            'can_release': not active}


def cleanup_finished(store):
    with store.db() as db:ids=_cleanup_candidates(db)
    for dataset_id in ids:_cleanup_finished_dataset(store,dataset_id)


def _cleanup_candidates(db, limit=CLEANUP_BATCH):
    """One pass over version datasets; only job-marked ones are eligible.

    A decided dataset is never cleared from the candidate set, because a later
    audit (an explicit cancel, say) can change the answer; instead the least
    recently examined candidates go first, so every dataset keeps its turn and
    the job table is never scanned per dataset.
    """
    ready=[]
    for data,request in retained_datasets(db):
        cleanup=request.get('version_cleanup',{})
        if not cleanup.get('awaiting_job') and not request.get('version_abandoned') and cleanup.get('status') not in ('cleaning','failed'):
            continue
        ready.append((cleanup.get('examined_at',0.0),data['created'],data['id'],cleanup.get('awaiting_job')))
    if not ready:
        return []
    job_ids=[job for _,_,_,job in ready if job]
    finished=set()
    if job_ids:
        finished={row['id'] for row in db.execute(
            "SELECT id FROM jobs WHERE id IN (%s) AND status IN (%s)"%(','.join('?'*len(job_ids)),','.join('?'*len(TERMINAL))),
            [*job_ids,*TERMINAL])}
    ready.sort()
    return [dataset for _,_,dataset,job in ready if job is None or job in finished][:limit]


def mark_unmarked(store):
    """One startup pass: adopt datasets whose jobs predate the job marks.

    Runs once per process start, so the per-tick scan never falls back to
    scanning the job table for every dataset.
    """
    with store.db() as db:
        ids=[data['id'] for data,request in retained_datasets(db)
             if not request.get('version_cleanup',{}).get('awaiting_job')
             and request.get('version_cleanup',{}).get('status') not in ('cleaning','failed')]
    for dataset_id in ids:
        with store.db(write=True) as db:_mark_from_related_jobs(db,dataset_id)


def _mark_from_related_jobs(db,dataset_id):
    jobs=[job for job in _related_jobs(db,dataset_id) if job['status'] in TERMINAL]
    if not jobs:
        return
    row=db.execute('SELECT request FROM datasets WHERE id=?',(dataset_id,)).fetchone()
    request=json.loads(row['request'])
    request['version_cleanup']=dict(request.get('version_cleanup',{}),awaiting_job=jobs[-1]['id'])
    db.execute('UPDATE datasets SET request=? WHERE id=?',(encode(request),dataset_id))


def _cleanup_finished_dataset(store,dataset_id):
    from ..vnext.task_publication import PublicationGate
    # Dataset deletion and automatic reclamation share the same filesystem owner.
    with PublicationGate(store.root/'dataset-deletions',dataset_id).hold():
        _cleanup_dataset(store,dataset_id)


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


def _cleanup_dataset(store,dataset_id):
    """Dispatcher only: reclaim after a confirmed successful analysis or cancellation."""
    from .processes import process_alive
    keep=False
    with store.db() as db:
        data = db.execute('SELECT * FROM datasets WHERE id=?', (dataset_id,)).fetchone()
        request = json.loads(data['request'])
        abandoned = request.get('version_abandoned') is True
        if request.get('deletion'):return
        related = _related_jobs(db,dataset_id)
        if (not related and not abandoned) or any(job['status'] not in TERMINAL or
                              (job['pid'] and (not job['start_identity'] or process_alive(job['pid'], job['start_identity']))) for job in related):
            return
        analyses = [job for job in related if job['kind'] == 'analysis']
        last = analyses[-1] if analyses else related[-1] if related else dict(id=None,status='cancelled',kind='prepare')
        if request.get('version_cleanup_policy') != 'after_completed_analysis' and not abandoned:
            keep=True  # Legacy retained inputs require an explicit release request.
        elif last['status'] == 'cancelled' and not abandoned:
            resumed = db.execute("SELECT COALESCE(MAX(id),0) FROM audit WHERE object_id=? AND action='job.resume'", (last['id'],)).fetchone()[0]
            started = db.execute('SELECT COALESCE(MAX(started),0) FROM attempts WHERE job_id=?', (last['id'],)).fetchone()[0]
            if not db.execute("SELECT 1 FROM audit WHERE object_id=? AND action IN ('job.cancel','admin.task_stop') AND id>? AND created>=?",
                              (last['id'], resumed, started)).fetchone():
                keep=True  # An old cancellation before a later resume is not a new discard request.
        elif last['status'] not in ('completed', 'cancelled') and not abandoned:
            keep=True  # Failure, partial coverage and recovery keep original inputs.
        elif last['kind'] == 'prepare' and last['status'] != 'cancelled' and not abandoned:
            keep=True  # Ready inputs waiting for user submission must survive until submission.
        if not keep:
            # Commit the tombstone before filesystem changes: a crash must not make
            # partially removed inputs eligible for a new analysis or raw download.
            request['version_cleanup'] = {'status': 'cleaning', 'job_id': last['id'], 'at': time.time(),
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
        protected={row[0] for row in db.execute('SELECT storage_path FROM assets WHERE dataset_id!=? AND available=1',(dataset_id,))}
    paths = []
    try:
        root = (store.root / 'projects' / data['project_id'] / 'uploads').resolve()
        # Verify every absolute target before deleting any file. Never traverse external roots.
        expected_root = store.root / 'projects' / data['project_id'] / 'uploads'
        if root != expected_root.absolute():
            raise ValueError('managed root changed')
        for asset in assets:
            path = Path(asset['storage_path'])
            target = path.resolve()
            target.relative_to(root)
            if asset['root_id'] or target != path.absolute() or path.is_symlink() or (path.exists() and not path.is_file()):
                raise ValueError('unmanaged input')
            if asset['storage_path'] in protected:
                raise ValueError('shared input')
            paths.append((asset, target))
        for asset, path in paths:
            if path.exists():
                path.unlink()
        for path in root.glob(temporary_prefix(dataset_id) + '*.part'):
            if path.is_symlink() or path.resolve() != path.absolute() or not path.is_file():
                raise ValueError('unmanaged temporary input')
            path.unlink()
        with store.db(write=True) as db:
            request['version_cleanup'] = {'status': 'released', 'job_id': last['id'], 'at': time.time()}
            db.execute('UPDATE datasets SET status=?,request=?,revision=revision+1 WHERE id=?',
                       ('cleaned', encode(request), dataset_id))
            audit(db, None, 'version.inputs_cleaned', dataset_id, data['project_id'], {'job_id': last['id']})
    except (OSError, ValueError) as exc:
        # Partial deletion is recorded; the next tick retries, keeping the inputs occupied.
        if not request.get('version_cleanup', {}).get('error_logged'):
            logging.getLogger(__name__).warning('stage=version_cleanup dataset=%s status=failed error_type=%s', dataset_id, type(exc).__name__)
        request['version_cleanup'] = {'status': 'failed', 'job_id': last['id'], 'at': time.time(), 'error_type': type(exc).__name__, 'error_logged': True}
        with store.db(write=True) as db:
            db.execute('UPDATE datasets SET request=? WHERE id=?', (encode(request), dataset_id))
