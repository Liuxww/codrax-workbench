"""One version-object transfer with existing ownership, integrity and attempt fencing."""
from pathlib import Path
import json
import logging
import time
from .contracts import WorkbenchError
from .storage import encode
from .inputs import UploadSink,_hash,_fingerprint
from .version_source_contract import download_request

TRANSFER_ATTEMPTS=3
SOURCE_FAILURE_CODES=frozenset(('version_content_changed','object_unavailable','provider_unavailable','timeout','rate_limited',
                                'upload_too_large','empty_upload'))
LOG=logging.getLogger(__name__)


def source_failure(error):
    return isinstance(error,WorkbenchError) and error.code in SOURCE_FAILURE_CODES


def _retry_pause(cancelled,attempt):
    deadline=time.monotonic()+0.25*attempt
    while True:
        if cancelled():raise WorkbenchError('cancelled',409)
        remaining=deadline-time.monotonic()
        if remaining<=0:return
        time.sleep(min(0.1,remaining))


def transfer_into(provider,group,item,sink,cancelled):
    """Shared transport selection for registered attachments and Trace files."""
    direct=provider.settings.get('download')
    if direct:
        from .version_path_downloads import download_path
        return download_path(direct,item['file_path'],sink,cancelled,provider.settings['download_seconds'],item['size'],item['sha256'])
    result=dict(schema='perfsage-version-source/1',status='found',snapshot_id=group['snapshot_id'],
                version_id=group['version_id'],items=[item],next_cursor=None)
    return provider.transfer(download_request(result,item['id']),sink,cancelled)


def acquire_item(store,job,dataset,request,provider,group,item,context,kind,cancelled,*,version_trace=False):
    key=encode([group['selection_id'],item['id']])
    if version_trace and kind!='trace':raise ValueError('analysis acquisition receipt requires a trace')
    # Analysis already froze the selection once. Read only the indexed completion
    # on its hot path; legacy pending deletion still uses its explicit protocol.
    from .version_trace_receipts import find
    with store.db() as db:receipt=find(db,dataset['id'],key)
    if version_trace:
        frozen=request
    else:
        with store.db() as db:
            frozen=json.loads(db.execute('SELECT request FROM datasets WHERE id=?',(dataset['id'],)).fetchone()[0])
    if key in frozen.get('version_release_pending',{}):
        from .version_release import retain_pending_item
        retain_pending_item(store,dataset['id'],key,job,cancelled)
        with store.db() as db:
            frozen=json.loads(db.execute('SELECT request FROM datasets WHERE id=?',(dataset['id'],)).fetchone()[0])
    with store.db() as db:
        if not version_trace:
            frozen=json.loads(db.execute('SELECT request FROM datasets WHERE id=?',(dataset['id'],)).fetchone()[0])
        asset_id=receipt['id'] if receipt else frozen.get('version_completed',{}).get(key)
        asset=db.execute('SELECT * FROM assets WHERE id=? AND dataset_id=? AND available=1',(asset_id,dataset['id'])).fetchone() if asset_id else None
    if asset_id and not asset:raise WorkbenchError('input_changed',409)
    if asset:
        if ((item['size'] and asset['size']!=item['size']) or (item['sha256'] and asset['sha256']!=item['sha256'])):
            raise WorkbenchError('version_content_changed',409)
        if not version_trace:
            path=Path(asset['storage_path']);info=path.stat()
            if info.st_size!=asset['size'] or _hash(path,_fingerprint(info),cancelled)!=asset['sha256']:
                raise WorkbenchError('version_content_changed',409)
        return dict(asset)
    from .version_lifecycle import temporary_prefix
    for attempt in range(1,TRANSFER_ATTEMPTS+1):
        if cancelled():raise WorkbenchError('cancelled',409)
        sink=UploadSink(store,job['project_id'],dataset['creator'],item['name'],group['side'],kind,request['limits'],
                        temporary_prefix=temporary_prefix(dataset['id']),serialize_stream_writes=False)
        sink.capacity_cancelled=cancelled
        try:
            if item.get('size'):sink.reserve(item['size'])
            transfer_into(provider,group,item,sink,cancelled)
            if cancelled():raise WorkbenchError('cancelled',409)
            observed=frozen.get('version_observed_content',{}).get(key)
            if observed and observed!=[sink.size,sink.digest.hexdigest()]:raise WorkbenchError('version_content_changed',409)
            verification='expected_content_verified' if item['size'] and item['sha256'] else 'download_observed_only'
            accepted=sink.finish(version_context=(dataset['id'],job['id'],job['attempt'],key,context,verification),
                                 cancelled=cancelled,version_trace=version_trace)
        except BaseException as error:
            from ..failure_diagnostics import preserve_failure
            with preserve_failure(error,'version_download_cleanup'):sink.abort()
            if isinstance(error,WorkbenchError):error.acquisition_attempts=attempt
            if not source_failure(error) or not error.retryable or attempt==TRANSFER_ATTEMPTS:raise
            LOG.warning('stage=version_download status=retrying selection_id=%s item_id=%s attempt=%s max_attempts=%s error_code=%s',
                        group['selection_id'],item['id'],attempt,TRANSFER_ATTEMPTS,error.code)
            _retry_pause(cancelled,attempt)
            continue
        with store.db() as db:return dict(db.execute('SELECT * FROM assets WHERE id=?',(accepted['asset_id'],)).fetchone())
