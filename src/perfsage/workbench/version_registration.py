"""Version selection registration without creating acquisition work."""
import json
from .contracts import WorkbenchError


def is_deferred_version(request):
    return bool(request.get('version_groups')) and request.get('version_download_mode')=='on_analysis'


def replay_registration(db,project,creator,key,groups):
    # Preserve acknowledgements from the former eager prepare-job workflow.
    old=db.execute('SELECT * FROM jobs WHERE project_id=? AND creator=? AND request_key=?',
                   (project,creator,key)).fetchone()
    if old:
        if json.loads(old['request']).get('version_selection')!=groups:
            raise WorkbenchError('idempotency_conflict',409)
        return dict(id=old['dataset_id'],job_id=old['id'],status=old['status'])
    for data in db.execute('SELECT id,status,request FROM datasets WHERE project_id=? AND creator=?',
                           (project,creator)):
        frozen=json.loads(data['request'])
        if frozen.get('version_import_key')==key:
            if frozen.get('version_selection')!=groups:raise WorkbenchError('idempotency_conflict',409)
            return dict(id=data['id'],job_id=None,status=data['status'])
    return None
