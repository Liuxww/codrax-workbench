"""One workspace-wide comparison set: at most one dataset per side."""
import json
import time
import hashlib
import logging
from pathlib import Path

from .contracts import WorkbenchError
from .storage import encode, audit

LEASE = 'version-dataset-lease'
TERMINAL = ('completed', 'partial', 'failed', 'cancelled')


def temporary_prefix(dataset_id):
    return 'version-' + hashlib.sha256(dataset_id.encode('utf-8')).hexdigest()[:24] + '-'


def owner(db):
    row = db.execute('SELECT value FROM settings WHERE key=?', (LEASE,)).fetchone()
    if row:
        value = json.loads(row['value'])
        if value['dataset_id'] is None:
            return None
        data = db.execute('SELECT request FROM datasets WHERE id=?', (value['dataset_id'],)).fetchone()
        if data and json.loads(data['request']).get('version_cleanup', {}).get('status') != 'released':
            return value['dataset_id']
    # Compatibility: old imported data must not be ignored just because it has no lease.
    return retained_owner(db)


def retained_owner(db):
    for data in db.execute("SELECT id,request FROM datasets WHERE request LIKE '%\"version_groups\"%' ORDER BY created,id"):
        request = json.loads(data['request'])
        if request.get('version_groups') and request.get('version_cleanup', {}).get('status') != 'released':
            return data['id']
    return None


def retained_datasets(db):
    return [(dict(data),json.loads(data['request'])) for data in db.execute(
        "SELECT id,project_id,request FROM datasets WHERE request LIKE '%\"version_groups\"%' ORDER BY created,id")
        if json.loads(data['request']).get('version_groups') and
        json.loads(data['request']).get('version_cleanup',{}).get('status')!='released']


def require_import_capacity(db,project,groups):
    """A separately acquired complementary side may join the current set."""
    retained=retained_datasets(db)
    if not retained:return
    incoming={group['side'] for group in groups}
    occupied=set().union(*[_sides(request) for _,request in retained])
    if len(retained)!=1 or len(incoming)!=1 or incoming & occupied or any(
            data['project_id']!=project or request.get('version_abandoned') or
            request.get('version_cleanup',{}).get('status') in ('cleaning','failed')
            for data,request in retained):
        raise WorkbenchError('version_capacity_busy',409)


def _sides(request):
    groups=request['version_groups']
    if any(group.get('side') not in ('target','baseline') for group in groups):
        return {'target','baseline'}  # Old incomplete metadata cannot prove a free side.
    return {group['side'] for group in groups}


def initialize(db):
    if not db.execute('SELECT 1 FROM settings WHERE key=?', (LEASE,)).fetchone():
        db.execute('INSERT INTO settings(key,value) VALUES(?,?)', (LEASE, encode({'dataset_id': retained_owner(db)})))


def claim(db, dataset_id):
    current = owner(db)
    if current and current != dataset_id:
        retained=retained_datasets(db)
        sides=[_sides(request) for _,request in retained]
        if (len(retained)!=2 or dataset_id not in {data['id'] for data,_ in retained} or
                sides[0] & sides[1] or any(len(side)!=1 for side in sides) or
                len({data['project_id'] for data,_ in retained})!=1):
            raise WorkbenchError('version_capacity_busy', 409)
    db.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)',
               (LEASE, encode({'dataset_id': dataset_id})))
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
    for value in ids:claim(db,value)
    for job in db.execute("SELECT * FROM jobs WHERE status NOT IN ('completed','partial','failed','cancelled')"):
        if job['id'] == ignore_job:
            continue
        if set(ids).intersection(version_datasets(db, job['kind'], json.loads(job['request']), job['dataset_id'])):
            raise WorkbenchError('version_capacity_busy', 409)


def snapshot(db):
    dataset_id = owner(db)
    if not dataset_id:
        return {'dataset_id': None, 'status': 'idle'}
    data = db.execute('SELECT status,request FROM datasets WHERE id=?', (dataset_id,)).fetchone()
    cleanup = json.loads(data['request']).get('version_cleanup', {})
    active = False
    for job in db.execute("SELECT * FROM jobs WHERE status NOT IN ('completed','partial','failed','cancelled')"):
        if job['dataset_id'] == dataset_id or dataset_id in json.loads(job['request']).get('dataset_ids', []):
            active = True
    occupied=sorted(set().union(*[_sides(request) for _,request in retained_datasets(db)]))
    return {'dataset_id': dataset_id, 'blocked_sides': occupied, 'active': active,
            'status': 'cleanup_failed' if cleanup.get('status') == 'failed' else
            'cleanup_pending' if json.loads(data['request']).get('version_abandoned') else data['status'],
            'can_release': not active}


def cleanup_finished(store):
    with store.db() as db:ids=[data['id'] for data,_ in retained_datasets(db)]
    for dataset_id in ids:_cleanup_finished_dataset(store,dataset_id)


def _cleanup_finished_dataset(store,dataset_id):
    from ..vnext.task_publication import PublicationGate
    # Dataset deletion and automatic reclamation share the same filesystem owner.
    with PublicationGate(store.root/'dataset-deletions',dataset_id).hold():
        _cleanup_dataset(store,dataset_id)


def _related_jobs(db,dataset_id):
    return [dict(row) for row in db.execute(
        "SELECT * FROM jobs WHERE dataset_id=? OR (kind='analysis' AND request LIKE ?) ORDER BY created,id",
        (dataset_id,'%'+encode(dataset_id)+'%'))
        if row['dataset_id']==dataset_id or dataset_id in json.loads(row['request']).get('dataset_ids',[])]


def _cleanup_dataset(store,dataset_id):
    """Dispatcher only: reclaim after a confirmed successful analysis or cancellation."""
    from .processes import process_alive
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
            return  # Legacy retained inputs require an explicit release request.
        if last['status'] == 'cancelled' and not abandoned:
            resumed = db.execute("SELECT COALESCE(MAX(id),0) FROM audit WHERE object_id=? AND action='job.resume'", (last['id'],)).fetchone()[0]
            started = db.execute('SELECT COALESCE(MAX(started),0) FROM attempts WHERE job_id=?', (last['id'],)).fetchone()[0]
            if not db.execute("SELECT 1 FROM audit WHERE object_id=? AND action IN ('job.cancel','admin.task_stop') AND id>? AND created>=?",
                              (last['id'], resumed, started)).fetchone():
                return  # An old cancellation before a later resume is not a new discard request.
        if last['status'] not in ('completed', 'cancelled') and not abandoned:
            return  # Failure, partial coverage and recovery keep original inputs.
        if last['kind'] == 'prepare' and last['status'] != 'cancelled' and not abandoned:
            return  # Ready inputs waiting for user submission still occupy the lease.
        # Commit the tombstone before filesystem changes: a crash must not make
        # partially removed inputs eligible for a new analysis or raw download.
        request['version_cleanup'] = {'status': 'cleaning', 'job_id': last['id'], 'at': time.time(),
                                      'error_logged': request.get('version_cleanup', {}).get('error_logged', False)}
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
            db.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)', (LEASE, encode({'dataset_id': retained_owner(db)})))
            audit(db, None, 'version.inputs_cleaned', dataset_id, data['project_id'], {'job_id': last['id']})
    except (OSError, ValueError) as exc:
        # Partial deletion is recorded; the next tick retries, keeping the lease occupied.
        if not request.get('version_cleanup', {}).get('error_logged'):
            logging.getLogger(__name__).warning('stage=version_cleanup dataset=%s status=failed error_type=%s', dataset_id, type(exc).__name__)
        request['version_cleanup'] = {'status': 'failed', 'job_id': last['id'], 'at': time.time(), 'error_type': type(exc).__name__, 'error_logged': True}
        with store.db(write=True) as db:
            db.execute('UPDATE datasets SET request=? WHERE id=?', (encode(request), dataset_id))
