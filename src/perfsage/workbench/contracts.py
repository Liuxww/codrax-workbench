"""Public request boundaries, errors and small response projections."""
import hashlib
from .storage import encode

API_PREFIX='/api/workbench/v1'
TASK_KINDS=('trace','fence-gap','startup')
MODES=('frame_duration','present_fence','trace_marker','jank_event_sync','external','frame_interval')
LIMITS=dict(max_upload_bytes=1024*1024*1024,max_project_bytes=2*1024*1024*1024,
            max_files=10000,max_http_bytes=1024*1024,max_tasks=1,workers=2,stop_grace_seconds=15,
            max_tree_rss_bytes=None,task_timeout_seconds=None)


def runtime_limits(overrides=None):
    result=dict(LIMITS,**(overrides or {}))
    if result['max_tree_rss_bytes'] is None:
        from .memory_budget import default_memory_budget
        result['max_tree_rss_bytes']=default_memory_budget()
    return result


class WorkbenchError(Exception):
    def __init__(self,code,status=422,message=None,retryable=False):
        self.code,self.status,self.message,self.retryable=code,status,message or code,retryable
        super().__init__(self.message)


def request_digest(value):return hashlib.sha256(encode(value).encode('utf-8')).hexdigest()


def fields(body,allowed,required=()):
    if not isinstance(body,dict) or set(body)-set(allowed):
        raise WorkbenchError('invalid_fields',message='请求包含不支持的字段')
    if any(key not in body for key in required):raise WorkbenchError('missing_fields')
    return body


def public_job(row,allowed_actions=()):
    import json
    projection=json.loads(row['projection'] or '{}')
    progress={key:projection[key] for key in ('phase','execution_progress','downloaded_files','total_files','prepared_files','prepare_total') if key in projection}
    return dict(id=row['id'],project_id=row['project_id'],creator=row['creator'],kind=row['kind'],
                status=row['status'],cancel_requested=bool(row['cancel_requested']),
                error_code=row['error_code'],created=row['created'],updated=row['updated'],
                allowed_actions=list(allowed_actions),progress=progress)
