"""One version-object transfer with existing ownership, integrity and attempt fencing."""
from pathlib import Path
import json
from .contracts import WorkbenchError
from .storage import encode
from .inputs import UploadSink,_hash,_fingerprint
from .version_source_contract import download_request


def acquire_item(store,job,dataset,request,provider,group,item,context,kind,cancelled):
    key=encode([group['selection_id'],item['id']])
    with store.db() as db:
        frozen=json.loads(db.execute('SELECT request FROM datasets WHERE id=?',(dataset['id'],)).fetchone()[0])
    if key in frozen.get('version_release_pending',{}):
        from .version_release import release_item
        release_item(store,dataset['id'],key,job)
    with store.db() as db:
        frozen=json.loads(db.execute('SELECT request FROM datasets WHERE id=?',(dataset['id'],)).fetchone()[0])
        asset_id=frozen.get('version_completed',{}).get(key)
        asset=db.execute('SELECT * FROM assets WHERE id=? AND dataset_id=? AND available=1',(asset_id,dataset['id'])).fetchone() if asset_id else None
    if asset_id and not asset:raise WorkbenchError('input_changed',409)
    if asset:
        path=Path(asset['storage_path']);info=path.stat()
        if (info.st_size!=asset['size'] or _hash(path,_fingerprint(info),cancelled)!=asset['sha256']
            or (item['size'] and asset['size']!=item['size']) or (item['sha256'] and asset['sha256']!=item['sha256'])):
            raise WorkbenchError('version_content_changed',409)
        return dict(asset)
    from .version_lifecycle import temporary_prefix
    sink=UploadSink(store,job['project_id'],dataset['creator'],item['name'],group['side'],kind,request['limits'],
                    temporary_prefix=temporary_prefix(dataset['id']),serialize_stream_writes=False)
    try:
        if item.get('size'):sink.reserve(item['size'])
        direct=provider.settings.get('download')
        if direct:
            from .version_path_downloads import download_path
            download_path(direct,item['file_path'],sink,cancelled,provider.settings['download_seconds'],item['size'],item['sha256'])
        else:
            result=dict(schema='perfsage-version-source/1',status='found',snapshot_id=group['snapshot_id'],
                version_id=group['version_id'],items=[item],next_cursor=None)
            provider.transfer(download_request(result,item['id']),sink,cancelled)
        if cancelled():raise WorkbenchError('cancelled',409)
        observed=frozen.get('version_observed_content',{}).get(key)
        if observed and observed!=[sink.size,sink.digest.hexdigest()]:raise WorkbenchError('version_content_changed',409)
        verification='expected_content_verified' if item['size'] and item['sha256'] else 'download_observed_only'
        accepted=sink.finish(version_context=(dataset['id'],job['id'],job['attempt'],key,context,verification))
    except BaseException:sink.abort();raise
    with store.db() as db:return dict(db.execute('SELECT * FROM assets WHERE id=?',(accepted['asset_id'],)).fetchone())
