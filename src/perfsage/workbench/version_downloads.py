"""Download frozen selections in the existing prepare worker, then use common preparation."""
import json
from pathlib import Path
from .contracts import WorkbenchError
from .inputs import UploadSink, prepare_dataset, _hash, _fingerprint
from .version_provider import HttpVersionProvider
from .version_source_contract import download_request
from .storage import encode


def prepare_version_dataset(store,job,cancelled,progress):
    with store.db() as db:
        dataset=dict(db.execute('SELECT * FROM datasets WHERE id=?',(job['dataset_id'],)).fetchone())
        provider_row=db.execute("SELECT value FROM settings WHERE key='version-provider'").fetchone()
    request=json.loads(dataset['request'])
    if not provider_row:raise WorkbenchError('provider_unavailable',503)
    provider=HttpVersionProvider(json.loads(provider_row[0]))
    if request['version_provider']!=[provider.settings['id'],provider.settings['revision']]:
        raise WorkbenchError('snapshot_expired',409)
    completed=request.get('version_completed',{})
    total=sum(len(group['items']) for group in request['version_groups'])
    done=0
    for group in request['version_groups']:
        for item in group['items']:
            if cancelled():raise WorkbenchError('cancelled',409)
            key=encode([group['selection_id'],item['id']])
            if key in completed:
                with store.db() as db:asset=db.execute('SELECT * FROM assets WHERE id=? AND dataset_id=?',(completed[key],job['dataset_id'])).fetchone()
                if not asset:raise WorkbenchError('input_changed',409)
                path=Path(asset['storage_path'])
                if path.stat().st_size!=item['size'] or _hash(path,_fingerprint(path.stat()),cancelled)!=item['sha256']:
                    raise WorkbenchError('version_content_changed',409)
            else:
                result=dict(schema='perfsage-version-source/1',status='found',snapshot_id=group['snapshot_id'],
                            version_id=group['version_id'],items=[item],next_cursor=None)
                message=download_request(result,item['id'])
                sink=UploadSink(store,job['project_id'],dataset['creator'],item['name'],group['side'],item['kind'],request['limits'])
                try:
                    provider.transfer(message,sink,cancelled)
                    if cancelled():raise WorkbenchError('cancelled',409)
                    sink.finish(version_context=(job['dataset_id'],job['id'],job['attempt'],key))
                except BaseException:sink.abort();raise
            done+=1;progress('download',downloaded_files=done,total_files=total,selection_id=group['selection_id'])
    manifest=prepare_dataset(store,job['dataset_id'],cancelled)
    # A complete test selection cannot silently degrade to a partial selection.
    if manifest.get('errors'):
        with store.db(write=True) as db:
            db.execute("UPDATE datasets SET status='failed',error_code='version_preparation_failed' WHERE id=?",(job['dataset_id'],))
        raise WorkbenchError('version_preparation_failed')
    return manifest
