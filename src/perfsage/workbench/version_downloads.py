"""Download frozen selections in the existing prepare worker, then use common preparation."""
import json
from pathlib import Path
from .contracts import WorkbenchError,request_digest
from .inputs import UploadSink, prepare_dataset, _hash, _fingerprint
from .version_provider import create_provider
from .version_source_contract import download_request
from .storage import encode
from .version_registration import is_deferred_version
from .input_inventory import input_kind


def acquire_analysis_inputs(store,job,request,cancelled,progress):
    """Materialize registered versions within their owning analysis attempt."""
    for dataset_id in request['dataset_ids']:
        if cancelled():raise WorkbenchError('cancelled',409)
        with store.db() as db:
            data=db.execute('SELECT * FROM datasets WHERE id=? AND project_id=?',
                            (dataset_id,job['project_id'])).fetchone()
        if not data:raise WorkbenchError('resource_not_found',404)
        frozen=json.loads(data['request'])
        if not is_deferred_version(frozen):continue
        if frozen.get('version_abandoned') or frozen.get('version_cleanup',{}).get('status') in ('cleaning','failed','released'):
            raise WorkbenchError('version_data_cleaned',410)
        if data['status']=='ready' and data['manifest'] and json.loads(data['manifest']).get('complete'):continue
        with store.db(write=True) as db:
            current=db.execute('SELECT attempt,cancel_requested FROM jobs WHERE id=?',(job['id'],)).fetchone()
            if not current or current['attempt']!=job['attempt'] or current['cancel_requested']:
                raise WorkbenchError('cancelled',409)
            db.execute("UPDATE datasets SET status='preparing',error_code=NULL WHERE id=?",(dataset_id,))
        context=dict(job);context['dataset_id']=dataset_id
        try:prepare_version_dataset(store,context,cancelled,progress)
        except Exception as error:
            with store.db(write=True) as db:
                current=db.execute('SELECT attempt FROM jobs WHERE id=?',(job['id'],)).fetchone()
                if current and current['attempt']==job['attempt']:
                    db.execute("UPDATE datasets SET status=?,error_code=? WHERE id=? AND status='preparing'",
                               ('cancelled' if cancelled() else 'failed',getattr(error,'code','worker_failed'),dataset_id))
            raise


def prepare_version_dataset(store,job,cancelled,progress):
    with store.db() as db:
        dataset=dict(db.execute('SELECT * FROM datasets WHERE id=?',(job['dataset_id'],)).fetchone())
        provider_row=db.execute("SELECT value FROM settings WHERE key='version-provider'").fetchone()
    request=json.loads(dataset['request'])
    if not provider_row:raise WorkbenchError('provider_unavailable',503)
    provider=create_provider(json.loads(provider_row[0]),store.root)
    if request['version_provider']!=[provider.settings['id'],provider.settings['revision']]:
        raise WorkbenchError('snapshot_expired',409)
    completed=request.get('version_completed',{})
    downloads=[]
    direct=provider.settings.get('download')
    if request.get('version_download_fingerprint') and request['version_download_fingerprint']!=request_digest(direct):
        raise WorkbenchError('snapshot_expired',409)
    for group in request['version_groups']:
        prefixes=set()
        for item in group['items']:
            admitted_kind=item['kind']
            if item['kind']=='trace':
                role=input_kind(item.get('file_path') or item['name'])
                if role is None:continue
                admitted_kind=role
            context=None
            if direct:
                from .version_path_downloads import logical_path
                if not item.get('file_path') or not item.get('path_prefix'):raise WorkbenchError('invalid_version_path')
                prefix=logical_path(item['path_prefix'])
                context=encode([group['selection_id'],prefix])
                if prefix not in prefixes:
                    prefixes.add(prefix)
                    for kind,suffix,name in (('operations',direct['operations_suffix'],'operations.zip'),('io_map',direct['io_map_suffix'],'io-map.json')):
                        auxiliary=dict(id='aux:'+kind+':'+prefix,name=name,kind=kind,size=0,sha256=None,
                            revision=group['version_revision'],file_path=prefix+'/'+suffix)
                        downloads.append((group,auxiliary,context,kind))
            elif item.get('file_path'):raise WorkbenchError('version_download_not_configured')
            downloads.append((group,item,context,admitted_kind))
    total=len(downloads)
    done=0
    progress('download',downloaded_files=0,total_files=total)
    for group,item,context,admitted_kind in downloads:
        if cancelled():raise WorkbenchError('cancelled',409)
        key=encode([group['selection_id'],item['id']])
        if key in completed:
            with store.db() as db:asset=db.execute('SELECT * FROM assets WHERE id=? AND dataset_id=?',(completed[key],job['dataset_id'])).fetchone()
            if not asset:raise WorkbenchError('input_changed',409)
            path=Path(asset['storage_path'])
            if (path.stat().st_size!=asset['size'] or _hash(path,_fingerprint(path.stat()),cancelled)!=asset['sha256']
                or (item['size'] and asset['size']!=item['size']) or (item['sha256'] and asset['sha256']!=item['sha256'])):
                raise WorkbenchError('version_content_changed',409)
        else:
            from .version_lifecycle import temporary_prefix
            sink=UploadSink(store,job['project_id'],dataset['creator'],item['name'],group['side'],admitted_kind,request['limits'],temporary_prefix=temporary_prefix(job['dataset_id']))
            try:
                if direct:
                    from .version_path_downloads import download_path
                    download_path(direct,item['file_path'],sink,cancelled,provider.settings['download_seconds'],item['size'],item['sha256'])
                else:
                    result=dict(schema='perfsage-version-source/1',status='found',snapshot_id=group['snapshot_id'],
                                version_id=group['version_id'],items=[item],next_cursor=None)
                    provider.transfer(download_request(result,item['id']),sink,cancelled)
                if cancelled():raise WorkbenchError('cancelled',409)
                verification=('expected_content_verified' if item['size'] and item['sha256'] else 'download_observed_only')
                sink.finish(version_context=(job['dataset_id'],job['id'],job['attempt'],key,context,verification))
            except BaseException:sink.abort();raise
        done+=1;progress('download',downloaded_files=done,total_files=total,selection_id=group['selection_id'])
    manifest=prepare_dataset(store,job['dataset_id'],cancelled,progress=progress)
    # A complete test selection cannot silently degrade to a partial selection.
    if manifest.get('errors'):
        with store.db(write=True) as db:
            db.execute("UPDATE datasets SET status='failed',error_code='version_preparation_failed' WHERE id=?",(job['dataset_id'],))
        raise WorkbenchError('version_preparation_failed')
    return manifest
