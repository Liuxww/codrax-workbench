"""Download frozen selections in the existing prepare worker, then use common preparation."""
from .case_selection import selected_cases
import json
import logging
from .contracts import WorkbenchError,request_digest
from .inputs import prepare_dataset
from .version_provider import create_provider
from .storage import encode
from .version_registration import is_deferred_version
from .input_inventory import input_kind

LOG=logging.getLogger(__name__)


def acquire_analysis_inputs(store,job,request,cancelled,progress,*,download_admission=None):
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
        materialized=frozen.get('version_materialized_cases')
        cases=selected_cases(request)
        case_ready=materialized is None or (bool(cases) and set(cases)<=set(materialized))
        if data['status']=='ready' and data['manifest'] and json.loads(data['manifest']).get('complete') and not frozen.get('version_metadata_only') and case_ready:continue
        with store.db(write=True) as db:
            current=db.execute('SELECT attempt,cancel_requested FROM jobs WHERE id=?',(job['id'],)).fetchone()
            if not current or current['attempt']!=job['attempt'] or current['cancel_requested']:
                raise WorkbenchError('cancelled',409)
            db.execute("UPDATE datasets SET status='preparing',error_code=NULL WHERE id=?",(dataset_id,))
        context=dict(job);context['dataset_id']=dataset_id
        try:prepare_version_dataset(store,context,cancelled,progress,download_admission=download_admission)
        except Exception as error:
            with store.db(write=True) as db:
                current=db.execute('SELECT attempt FROM jobs WHERE id=?',(job['id'],)).fetchone()
                if current and current['attempt']==job['attempt']:
                    db.execute("UPDATE datasets SET status=?,error_code=? WHERE id=? AND status='preparing'",
                               ('cancelled' if cancelled() else 'failed',getattr(error,'code','worker_failed'),dataset_id))
            raise


def prepare_version_dataset(store,job,cancelled,progress,*,download_admission=None):
    with store.db() as db:
        dataset=dict(db.execute('SELECT * FROM datasets WHERE id=?',(job['dataset_id'],)).fetchone())
        provider_row=db.execute("SELECT value FROM settings WHERE key='version-provider'").fetchone()
    request=json.loads(dataset['request'])
    metadata_only=json.loads(job['request']).get('metadata_only',False)
    cases=selected_cases(json.loads(job['request'])) if not metadata_only else ()
    analysis_request=json.loads(job['request'])
    if not provider_row:raise WorkbenchError('provider_unavailable',503)
    provider=create_provider(json.loads(provider_row[0]),store.root)
    if request['version_provider']!=[provider.settings['id'],provider.settings['revision']]:
        raise WorkbenchError('snapshot_expired',409)
    unavailable=request.get('version_unavailable_auxiliary',{})
    downloads=[];platform_filtered=False
    direct=provider.settings.get('download')
    if request.get('version_download_fingerprint') and request['version_download_fingerprint']!=request_digest(direct):
        raise WorkbenchError('snapshot_expired',409)
    for group in request['version_groups']:
        prefixes=set()
        for item in group['items']:
            if cases and item['kind']=='trace':
                from .case_selection import item_case
                if input_kind(item.get('file_path') or item['name'])=='trace' and item_case(item) not in cases:continue
            admitted_kind=item['kind']
            if item['kind']=='trace':
                role=input_kind(item.get('file_path') or item['name'])
                if role is None:continue
                admitted_kind=role
                if not metadata_only and role=='trace':
                    from .case_selection import item_case,platform_allows_case
                    side=analysis_request.get('dataset_roles',{}).get(dataset['id'],group['side'])
                    if not platform_allows_case(analysis_request,item_case(item),side):
                        platform_filtered=True;continue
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
    if metadata_only:downloads=[row for row in downloads if row[3] in ('operations','io_map')]
    if not downloads and metadata_only:
        raise WorkbenchError('version_auxiliary_unavailable',message='版本目录缺少操作和 inode 辅助数据，无法准备，请检查内部工具的返回数据。')
    total=len(downloads)
    done=0
    progress('download',downloaded_files=0,total_files=total)
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event,Lock
    from ..query_runtime import bounded_results
    stop=Event();guard=Lock();failed_traces={};failed_maps={}
    def stopped():return stop.is_set() or cancelled()
    def download_one(value):
        nonlocal done
        group,item,context,admitted_kind=value
        if stopped():raise WorkbenchError('cancelled',409)
        key=encode([group['selection_id'],item['id']])
        from .version_transfer import acquire_item,source_failure
        try:
            if key not in unavailable:
                acquire_item(store,job,dataset,request,provider,group,item,context,admitted_kind,stopped,
                             download_admission=download_admission)
            if admitted_kind=='operations':
                LOG.warning('stage=operation_download selection_id=%s status=%s',group['selection_id'],
                            'unavailable_cached' if key in unavailable else 'acquired')
        except WorkbenchError as exc:
            LOG.warning('stage=version_download selection_id=%s kind=%s status=failed error_code=%s retryable=%s reason=%s',
                        group['selection_id'],admitted_kind,exc.code,exc.retryable,exc.message)
            if stopped():raise WorkbenchError('cancelled',409) from None
            if admitted_kind=='trace' and source_failure(exc):
                with guard:
                    failed_traces[key]=dict(name=item['name'],kind='trace',error_code=exc.code,
                        message=exc.code,retryable=exc.retryable,selection_id=group['selection_id'],
                        item_id=item['id'],acquisition_attempts=getattr(exc,'acquisition_attempts',1))
            elif admitted_kind=='io_map' and exc.code=='provider_unavailable' and getattr(exc,'http_status',None)==500:
                # The optional inode endpoint can return HTTP 500 when it
                # cannot supply a map. Retain the reason, but never cache a
                # transient server error as a permanently missing object.
                with guard:
                    failed_maps[key]=dict(selection_id=group['selection_id'],side=group['side'],
                        error_code=exc.code,http_status=exc.http_status,message=exc.message,retryable=exc.retryable)
            elif admitted_kind in ('operations','io_map') and exc.code=='object_unavailable':
                with store.db(write=True) as db:
                    saved=json.loads(db.execute('SELECT request FROM datasets WHERE id=?',(job['dataset_id'],)).fetchone()[0])
                    saved.setdefault('version_unavailable_auxiliary',{})[key]=exc.code
                    db.execute('UPDATE datasets SET request=? WHERE id=?',(encode(saved),job['dataset_id']))
            else:raise
        with guard:
            done+=1;progress('download',downloaded_files=done,total_files=total,selection_id=group['selection_id'])
    projection=json.loads(job['projection'] or '{}')
    allocation=projection.get('allocated_workers')
    if allocation is None:
        from .contracts import runtime_limits
        allocation=json.loads(job['request']).get('configuration',{}).get('workers') or request['limits'].get('workers') or runtime_limits()['workers']
    width=projection['allocated_download_workers'] if download_admission is not None else allocation
    capacity=min(max(1,int(width)),max(1,len(downloads)))
    with ThreadPoolExecutor(max_workers=capacity) as pool:
        try:
            for _ in bounded_results(pool,download_one,downloads,capacity):pass
        finally:stop.set()
    # Metadata preparation and later Trace materialization use the same
    # auxiliary identity. Re-discover newly acquired entries, never discard
    # the already generated operation catalog/maps.
    with store.db() as db:
        current=db.execute('SELECT manifest,request FROM datasets WHERE id=?',(job['dataset_id'],)).fetchone()
    frozen=json.loads(current['request']);frozen['version_metadata_only']=metadata_only
    if not metadata_only:
        previous=frozen.get('version_materialized_cases')
        was_full=not request.get('version_metadata_only',True) and previous is None
        from .case_selection import item_case
        materialized_cases=({item_case(item) for _,item,_,kind in downloads if kind=='trace'}
                            if platform_filtered else set(cases))
        frozen['version_materialized_cases']=(None if was_full or (not cases and not platform_filtered)
            else sorted(set(previous or [])|{name for name in materialized_cases if name}))
    old=json.loads(current['manifest']) if current['manifest'] else {}
    from .inputs import _discover,_limits
    from .zip_uploads import expand
    limits=_limits(frozen.get('limits'))
    expanded=expand(store,dataset,frozen.get('sources',[]),limits,cancelled)
    # Missing optional auxiliaries may leave metadata-only preparation empty.
    # Trace acquisition still needs usable inputs or an explicit failure ledger.
    proposed=(_discover(store,dataset,dict(frozen,sources=expanded),cancelled,limits)
              if expanded or (not metadata_only and not failed_traces) else
              dict(schema=1,frozen=True,complete=False,entries=[],candidates=[],errors=[]))
    for group,item,_,kind in downloads:
        failure=failed_traces.get(encode([group['selection_id'],item['id']]))
        if failure:proposed['errors'].append(failure)
    if old.get('prepared_metadata'):proposed['prepared_metadata']=old['prepared_metadata']
    from .dataset_views import manifest_summary,save_manifest_summary
    summary=manifest_summary(proposed)
    with store.db(write=True) as db:
        db.execute('UPDATE datasets SET manifest=?,request=? WHERE id=?',
                   (encode(proposed),encode(frozen),job['dataset_id']))
        save_manifest_summary(db,job['dataset_id'],summary)
    manifest=prepare_dataset(store,job['dataset_id'],cancelled,progress=progress,workers=max(1,int(allocation)))
    metadata=manifest.get('prepared_metadata')
    if metadata is not None:
        warnings=[row for row in metadata.get('warnings',[]) if row.get('code')!='inode_download_failed']
        if failed_maps:
            warnings.append(dict(code='inode_download_failed',
                message='inode 辅助文件下载返回 HTTP 500，未获取映射；继续分析并保留原始 dev/inode 身份。',
                errors=[failed_maps[key] for key in sorted(failed_maps)]))
        if warnings!=metadata.get('warnings',[]):
            manifest=dict(manifest,prepared_metadata=dict(metadata,warnings=warnings))
            summary=manifest_summary(manifest)
            if cancelled():raise WorkbenchError('cancelled',409)
            with store.db(write=True) as db:
                db.execute('UPDATE datasets SET manifest=? WHERE id=?',(encode(manifest),job['dataset_id']))
                save_manifest_summary(db,job['dataset_id'],summary)
    # Preserve failed Trace records while allowing valid siblings to publish.
    # Auxiliary preparation and an entirely unusable selection still fail.
    if manifest.get('errors'):
        trace_names={item['name'] for _,item,_,kind in downloads if kind=='trace'}
        trace_errors=all(error.get('kind')=='trace' or error.get('name') in trace_names
                         for error in manifest['errors'])
        partial=not metadata_only and trace_errors and any(entry['kind']=='trace' for entry in manifest['entries'])
        codes={error['error_code'] for error in failed_traces.values()}
        error_code='partial_inputs' if partial else next(iter(codes)) if len(codes)==1 else 'version_preparation_failed'
        with store.db(write=True) as db:
            db.execute('UPDATE datasets SET status=?,error_code=? WHERE id=?',
                       ('ready' if partial else 'failed',error_code,job['dataset_id']))
        if not partial:
            raise WorkbenchError(error_code,retryable=all(error.get('retryable',False) for error in manifest['errors']))
    return manifest
