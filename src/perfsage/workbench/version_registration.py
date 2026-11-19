"""Register frozen version selections and replay auxiliary preparation jobs."""
import json
from .contracts import WorkbenchError
from .dataset_deletion import UNAVAILABLE


def is_deferred_version(request):
    return bool(request.get('version_groups')) and request.get('version_download_mode')=='on_analysis'


def _replayable(status, frozen):
    return (status not in UNAVAILABLE and status not in ('cleaned', 'cleanup_pending') and
            not frozen.get('version_abandoned') and
            frozen.get('version_cleanup', {}).get('status') not in ('cleaning', 'failed', 'released'))


def replay_registration(db,project,creator,key,groups):
    # Preserve acknowledgements from the former eager prepare-job workflow.
    old=db.execute('SELECT * FROM jobs WHERE project_id=? AND creator=? AND request_key=?',
                   (project,creator,key)).fetchone()
    if old:
        if json.loads(old['request']).get('version_selection')!=groups:
            raise WorkbenchError('idempotency_conflict',409)
        data=db.execute('SELECT status,request FROM datasets WHERE id=?',(old['dataset_id'],)).fetchone()
        if data and _replayable(data['status'],json.loads(data['request'])):
            return dict(id=old['dataset_id'],job_id=old['id'],status=old['status'])
    for data in db.execute('SELECT id,status,request FROM datasets WHERE project_id=? AND creator=?',
                           (project,creator)):
        frozen=json.loads(data['request'])
        if frozen.get('version_import_key')==key:
            if frozen.get('version_selection')!=groups:raise WorkbenchError('idempotency_conflict',409)
            if not _replayable(data['status'],frozen):continue
            preparation=db.execute("SELECT id,status FROM jobs WHERE dataset_id=? AND kind='prepare' ORDER BY created DESC LIMIT 1",(data['id'],)).fetchone()
            return dict(id=data['id'],job_id=preparation['id'] if preparation else None,
                        status=preparation['status'] if preparation else data['status'])
    return None
