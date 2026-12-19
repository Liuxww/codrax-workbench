"""Public request boundaries, errors and small response projections."""
import hashlib
from .storage import encode

API_PREFIX='/api/workbench/v1'
TASK_KINDS=('trace','fence-gap','startup')
MODES=('frame_duration','present_fence','trace_marker','jank_event_sync','external','frame_interval')

def duration_threshold(value):
    """Validate a narrow, frozen task override, not arbitrary configuration."""
    import math
    if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<33.3:
        raise WorkbenchError('invalid_duration_threshold',message='帧耗时阈值须至少为 33.3ms。')
    return float(value)
def analysis_threshold(value):
    """Validate a per-detector millisecond threshold.

    The dropped-frame floor cannot apply here: two refresh periods are 16.7ms at
    120Hz, so these thresholds only require a finite value of at least 1ms.
    """
    import math
    if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<1:
        raise WorkbenchError('invalid_analysis_threshold',message='阈值须为不小于 1ms 的正数。')
    return float(value)
def radar_frames_threshold(value):
    """A task-local strict frame-count override, safe across JSON and the UI."""
    if type(value) is not int or not 0<=value<=2**53-1:
        raise WorkbenchError('invalid_radar_threshold',message='雷达丢帧阈值须为非负整数。')
    return value


def radar_frames_default(configuration):
    """Project only the saved profile's threshold, never its private config."""
    detection=(configuration or {}).get('jank_detection') or {}
    value=detection.get('radar_frames_gt')
    if value is None:value=detection.get('jank_frames_gt',6)
    return value if type(value) is int and 0<=value<=2**53-1 else None


def public_profile(row):
    import json
    result={key:row[key] for key in ('id','project_id','name','revision') if key in row.keys()}
    result['radar_frames_gt_default']=radar_frames_default(json.loads(row['config']))
    return result


LIMITS=dict(max_upload_bytes=1024*1024*1024,max_project_bytes=2*1024*1024*1024,
            max_files=100000,max_http_bytes=1024*1024,max_tasks=None,workers=None,prepare_workers=8,stop_grace_seconds=15,
            max_tree_rss_bytes=None,max_parse_workers=None,task_timeout_seconds=None,max_output_bytes=None,
            download_workers=None,unit_prepare_workers=16)


def runtime_limits(overrides=None):
    result=dict(LIMITS,**(overrides or {}))
    if result['workers'] is None:
        import os
        result['workers']=min(16,max(1,(os.cpu_count() or 4)//4))
    if isinstance(result['workers'],bool) or not isinstance(result['workers'],int) or result['workers']<1:
        raise ValueError('workers must be positive')
    if type(result['prepare_workers']) is not int or result['prepare_workers']<1:
        raise ValueError('prepare_workers must be positive')
    if type(result['unit_prepare_workers']) is not int or not 1<=result['unit_prepare_workers']<=64:
        raise ValueError('unit_prepare_workers must be between 1 and 64')
    if result['download_workers'] is None:result['download_workers']=max(8,result['workers'])
    if type(result['download_workers']) is not int or result['download_workers']<1:
        raise ValueError('download_workers must be positive')
    if result['max_tree_rss_bytes'] is None:
        from .memory_budget import default_memory_budget
        result['max_tree_rss_bytes']=default_memory_budget()
    # Legacy input remains accepted; it cannot impose a second worker ceiling.
    result['max_parse_workers']=result['workers']
    if 'max_task_processes' in result and (isinstance(result['max_task_processes'],bool) or
            not isinstance(result['max_task_processes'],int) or result['max_task_processes']<0):
        raise ValueError('max_task_processes must be nonnegative')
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


def public_job_status(status):
    return 'completed' if status=='partial' else status


def public_job(row,allowed_actions=()):
    import json
    projection=json.loads(row['projection'] or '{}')
    progress={key:projection[key] for key in ('application_checks','phase','execution_progress','downloaded_files','total_files','current_file','downloaded_bytes','prepared_files','prepare_total','resource_limit_kind','resource_limit_value','resource_observed_value','memory_budget_bytes','memory_observed_bytes','time_budget_seconds','time_observed_seconds') if key in projection}
    return dict(id=row['id'],project_id=row['project_id'],creator=row['creator'],kind=row['kind'],
                status=public_job_status(row['status']),cancel_requested=bool(row['cancel_requested']),
                error_code=row['error_code'],created=row['created'],updated=row['updated'],
                allowed_actions=list(allowed_actions),progress=progress,display_name=projection.get('display_name'),
                scheduled_at=row['scheduled_at'] if 'scheduled_at' in row.keys() else None)
