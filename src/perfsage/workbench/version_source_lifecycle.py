"""Version acquisition owner composed into the existing bounded case pipeline."""
from .case_selection import selected_cases
import json
import logging
from contextlib import ExitStack,contextmanager
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from threading import Event,Lock
from .contracts import WorkbenchError,request_digest
from .storage import encode
from .version_provider import create_provider
from .version_trace_budget import TraceBudget, UNKNOWN
from .version_units import execution_identity,capture_name
from .input_inventory import input_kind
from .prepared_metadata import version_contexts,attach_prepared_map
from .version_transfer import source_failure
from . import version_trace_files, version_trace_retention
from ..vnext.contracts import stable_id
from ..vnext.importer import scan


def owns_versions(store,request):
    with store.db() as db:
        return any(json.loads(db.execute('SELECT request FROM datasets WHERE id=?',(key,)).fetchone()[0]).get('version_groups')
                   for key in request['dataset_ids'])


def version_source_identity(dataset_id,frozen,group,item,side):
    key=encode([group['selection_id'],item['id']])
    snapshot=stable_id('version-object-snapshot',[frozen['version_provider'],
        frozen.get('version_download_fingerprint'),group['snapshot_id'],group['version_revision'],
        item['revision'],item.get('file_path'),item['size'],item.get('sha256')])
    return key,snapshot,stable_id('version-source',[dataset_id,key,side,snapshot])


def validate_version_provider(frozen,provider):
    if frozen['version_provider']!=[provider.settings['id'],provider.settings['revision']]:
        raise WorkbenchError('snapshot_expired',409)
    if frozen.get('version_download_fingerprint') and frozen['version_download_fingerprint']!=request_digest(provider.settings.get('download')):
        raise WorkbenchError('snapshot_expired',409)


class VersionSourceLifecycle:
    def __init__(self,store,job,request,cancelled,progress,*,download_admission=None,mapped=False):
        self.store,self.job,self.request=store,job,request
        self.download_admission=download_admission
        self.cancelled,self.progress=cancelled,progress
        self.cases=selected_cases(request)
        self.stop=Event();self.lock=Lock();self.done=0;self.completed=0
        self.prefetcher=None
        projection=json.loads(job['projection'] or '{}')
        allocation=projection.get('allocated_workers',request['configuration'].get('workers',2))
        # Local submission limit. Only active transfers use the shared IO pool.
        self.download_workers=projection.get('allocated_download_workers',max(1,int(allocation)))
        self.prepare_workers=projection.get('runtime_storage',{}).get('unit_prepare_workers',8)
        if type(self.download_workers) is not int or self.download_workers<1:
            raise ValueError('version analysis requires a positive download grant')
        self.pool=ThreadPoolExecutor(max_workers=self.download_workers)
        self.objects={};self.sources=[]
        self.residency_limit=None
        self.budget=None
        self._ownership=ExitStack()
        self.download_bytes=self.released_bytes=0
        try:
            if store is not None:
                self._ownership.enter_context(version_trace_retention.gate(store,job['id']).hold())
                self.budget=TraceBudget(store,job['id'])
                self._ownership.callback(self.budget.close)
            self.mapped=mapped
            self._plan()
            logging.getLogger(__name__).warning(
                'stage=version_case_pipeline trace_workers=%s download_workers=%s resident_limit_bytes=%s sources=%s shared_downloads=%s',
                allocation,self.download_workers,self.budget.limit if self.budget else self.residency_limit,len(self.sources),download_admission is not None)
        except BaseException:self.close();raise

    def close(self):
        self.stop.set()
        try:self.pool.shutdown(wait=True)
        finally:
            ownership=getattr(self,'_ownership',None)
            if ownership is not None:
                self._ownership=None
                ownership.close()
                if self.store is None:return
                logging.getLogger(__name__).info(
                    'stage=trace_downloads job=%s attempt=%s downloaded_bytes=%d released_input_bytes=%d',
                    self.job['id'],self.job['attempt'],self.download_bytes,self.released_bytes)
                version_trace_retention.reconcile(self.store,job=self.job)

    def _cancelled(self):
        return (self.stop.is_set() or self.cancelled() or
                (self.prefetcher is not None and self.prefetcher.stop.is_set()))

    def prefetch(self,jobs,workers,check,needed):
        from contextlib import contextmanager
        from ..vnext.source_prefetch import SourcePrefetch
        @contextmanager
        def session():
            # A checkpoint replay or recovered native assets bypass acquire().
            # Recover ownership from the frozen batch, never from a checkpoint path.
            for pending in jobs:
                if self.budget and not needed(pending):
                    version_trace_retention.remember_existing(
                        self.store,self.job,self.objects,pending['batch']['sources'],self.trace_storage)
            prefetch=SourcePrefetch(jobs,workers,self.residency_limit,self._acquire_batch,check,needed,
                                    download_workers=self.download_workers,prepare_workers=self.prepare_workers,
                                    reserve=self._reserve if self.budget else None,
                                    retained=self._retained if self.budget else None)
            self.prefetcher=prefetch
            try:
                with prefetch:yield prefetch
            finally:self.prefetcher=None
        return session()

    def _scan(self,path,side,identity=None,prepared_format=None,verified_sha256=None):
        config=self.request['configuration'];path=str(Path(path).resolve())
        return scan([path],{path:side},workers=1,
            event_names=(config.get('present_fence',{}).get('adapter') or {}).get('event_names',[]),
            max_bytes=int(config.get('budgets',{}).get('max_trace_bytes',256*1024*1024)),
            trace_conversion=config.get('trace_conversion'),
            immutable_sources={path:identity} if identity else None,
            prepared_formats={path:prepared_format} if identity else None,defer_immutable=True,
            **({'verified_sha256':{path:verified_sha256}} if verified_sha256 is not None else {}))[0].to_dict()

    def _plan(self):
        from .dataset_roles import apply_role
        from .worker import frozen_inputs
        with self.store.db() as db:
            datasets=[]
            legacy={}
            for key in self.request['dataset_ids']:
                data=db.execute('SELECT * FROM datasets WHERE id=? AND project_id=?',(key,self.job['project_id'])).fetchone()
                if data is None:raise WorkbenchError('input_changed',409)
                datasets.append(dict(data))
                legacy[key]={row['object_key']:dict(row) for row in db.execute(
                    'SELECT r.object_key,a.* FROM version_trace_receipts r JOIN assets a ON a.id=r.asset_id '
                    'WHERE r.dataset_id=? AND a.available=1',(key,))}
                frozen=json.loads(data['request'])
                prior=frozen.get('version_completed',{})
                if prior:
                    assets={row['id']:dict(row) for row in db.execute('SELECT * FROM assets WHERE dataset_id=? AND available=1',(key,))}
                    for object_key,asset_id in prior.items():
                        if asset_id in assets:legacy[key].setdefault(object_key,assets[asset_id])
            current_limits=json.loads(self.job['projection'] or '{}').get('input_limits',{})
            self.trace_storage=self.store.runtime_storage(db=db)
        for data in datasets:
            frozen=json.loads(data['request'])
            frozen['limits']=dict(frozen.get('limits',{}),**current_limits)
            from .dataset_deletion import require_available
            with self.store.db() as db:require_available(db,{},data['id'],defer_files=self.mapped)
            if frozen.get('version_abandoned') or frozen.get('version_cleanup',{}).get('status') in ('cleaning','failed','released'):
                raise WorkbenchError('version_data_cleaned',410)
            if not frozen.get('version_groups'):
                # The acknowledged engine request already owns the ordinary
                # side of a mixed comparison. Only download locators are needed.
                if self.mapped:continue
                entries=frozen_inputs(self.store,self.job,dict(self.request,dataset_ids=[data['id']]))
                for entry in entries:
                    if entry['kind']!='trace':continue
                    row=self._scan(entry['path'],entry['side'],entry.get('file_identity'),entry.get('format'))
                    row.update(entry.get('prepared_context') or {},side=entry['side'])
                    self.sources.append(row)
                continue
            manifest=json.loads(data['manifest'] or '{}')
            grouped=version_contexts(manifest.get('entries',[]),frozen['version_groups'],
                self.store.project_dir(data['project_id'])/'metadata'/data['id'])
            prepared_maps={}
            for mapping in (manifest.get('prepared_metadata') or {}).get('maps',[]):
                prepared_maps.setdefault(mapping['data_directory'],[]).append(mapping)
            for group in frozen['version_groups']:
                for item in group['items']:
                    if item['kind']!='trace' or input_kind(item.get('file_path') or item['name'])!='trace':continue
                    identity=execution_identity(item)
                    if self.cases and (identity or {}).get('test_case_name') not in self.cases:continue
                    context=encode([group['selection_id'],item.get('path_prefix','').strip('/')])
                    side=apply_role(dict(side=group['side']),self.request,data['id'])['side']
                    from .case_selection import platform_allows_case
                    if not platform_allows_case(self.request,(identity or {}).get('test_case_name'),side):continue
                    key,acquisition_identity,source_id=version_source_identity(data['id'],frozen,group,item,side)
                    ref=encode([data['id'],key])
                    folder=Path((identity or {}).get('case_directory','unidentified')).name
                    planned=self.store.project_dir(data['project_id'])/'planned-version'/source_id/folder/'hitrace'/capture_name(item)
                    auxiliary=dict(grouped.get(context) or {})
                    auxiliary.update(next((row.get('prepared_context') or {} for row in manifest.get('entries',[]) if row.get('context_key')==context),{}))
                    auxiliary=attach_prepared_map(auxiliary,prepared_maps)
                    row=dict(source_id=source_id,path=str(planned),side=side,status='discovered',
                        size_bytes=item['size'],sha256=item.get('sha256'),format='unverified_trace',
                        max_size_bytes=frozen['limits']['max_project_bytes'],
                        acquisition_ref=ref,business_identity_required=True)
                    row['acquisition_identity']=acquisition_identity
                    row.update(auxiliary,prepared_source_id=item['id'],capture_name=capture_name(item))
                    if identity:row.update(identity)
                    row['acquisition_group']=dict(dataset_id=data['id'],selection_id=group['selection_id'])
                    row['plan_identity']=stable_id('source-plan',row)
                    entry=dict(dataset=data,request=frozen,group=group,item=item,context=context,source=row)
                    asset=legacy[data['id']].get(key)
                    if asset:
                        entry['legacy_file']=asset
                    self.objects[ref]=entry
                    self.sources.append(row)
        if not self.mapped and not any(row['side']=='target' for row in self.sources):raise WorkbenchError('test_case_unavailable',409)

    def _unit_key(self,sources):
        unit=stable_id('version-unit-inputs',[row['source_id'] for row in sources])
        return version_trace_files.unit_name(self.job['id'],unit)

    def _reserve(self,sources,check,*,direct=False):
        key=self._unit_key(sources)
        entries=[self.objects[row['acquisition_ref']] for row in sources if row.get('acquisition_ref')]
        directories={}
        weight=0
        for entry in entries:
            if entry.get('legacy_file'):
                if Path(entry['legacy_file']['storage_path']).is_file():continue
                del entry['legacy_file']
            dataset=entry['dataset']['id']
            if dataset not in directories:
                directories[dataset]=version_trace_files.cache_directory(
                    self.store,self.job['project_id'],dataset,storage=self.trace_storage)/key
            # A resumed unit can contain both completed files and stale partials.
            # Count every existing byte plus the inputs still to be transferred.
            planned=dict(entry,unit_directory=directories[dataset])
            if version_trace_files.completed_file(version_trace_files.object_directory(self.store,planned)):
                continue
            weight+=entry['item']['size'] or UNKNOWN
            if not entry['item']['size']:
                entry['extend_budget']=lambda delta:self.budget.extend(key,delta)
        if not directories:return 0
        return self.budget.reserve(key,directories.values(),weight,check,direct=direct)

    def _retained(self,sources):
        self.budget.settle(self._unit_key(sources),retired=True)

    def _admit_batch(self,sources):
        entries=[self.objects[row['acquisition_ref']] for row in sources if row.get('acquisition_ref')]
        if not entries:return
        unit_id=stable_id('version-unit-inputs',[row['source_id'] for row in sources])
        version_trace_files.admit(self.store,self.job,entries,unit_id=unit_id,storage=self.trace_storage)

    def validate(self,sources):
        with self.store.db() as db:
            settings=db.execute("SELECT value FROM settings WHERE key='version-provider'").fetchone()
            current=db.execute('SELECT attempt,cancel_requested FROM jobs WHERE id=?',(self.job['id'],)).fetchone()
        if not current or current['attempt']!=self.job['attempt'] or current['cancel_requested']:
            raise WorkbenchError('cancelled',409)
        if not settings:raise WorkbenchError('provider_unavailable',503)
        provider=create_provider(json.loads(settings[0]),self.store.root)
        for row in sources:
            if not row.get('acquisition_ref'):continue
            entry=self.objects.get(row['acquisition_ref'])
            if not entry or any(row.get(key)!=entry['source'].get(key) for key in ('source_id','side','path','plan_identity','acquisition_identity','sha256','size_bytes','max_size_bytes')):
                raise WorkbenchError('input_changed',409)
            validate_version_provider(entry['request'],provider)
        return provider

    def _acquire(self,row,provider,check):
        check()
        if self._cancelled():raise WorkbenchError('cancelled',409)
        entry=self.objects[row['acquisition_ref']]
        asset=version_trace_files.acquire(self.store,entry,provider,self._cancelled,
                                          download_admission=self.download_admission)
        if entry.get('fresh_bytes'):
            with self.lock:self.download_bytes=getattr(self,'download_bytes',0)+entry.pop('fresh_bytes')
        check()
        scanned=self._scan(asset['storage_path'],row['side'],verified_sha256=asset['sha256'])
        actual=dict(row,**{key:value for key,value in scanned.items() if key not in ('source_id','side')})
        actual.pop('acquisition_ref',None)
        actual['acquired_ref']=row['acquisition_ref']
        # Only the unit-owned, atomically finished download is private until release.
        if entry.get('unit_directory') and not entry.get('legacy_file'):
            actual['unit_download']=True
        with self.lock:
            self.done+=1
            self.progress('download',downloaded_files=self.done,total_files=len(self.objects))
        return actual

    @contextmanager
    def summary_view(self,sources,stop):
        """Borrow this job's pool and disk budget without touching batch progress or prefetch."""
        from copy import copy
        view=copy(self)
        view.prefetcher=None
        view.cancelled=lambda:stop.is_set() or self.cancelled()
        view.download_bytes=view.released_bytes=0
        view.progress=lambda *args,**kwargs:None
        view.objects={ref:dict(self.objects[ref]) for item in sources if (ref:=item.get('acquisition_ref'))}
        try:
            yield view
        finally:
            with self.lock:
                self.download_bytes+=view.download_bytes
                self.released_bytes+=view.released_bytes
            logging.getLogger(__name__).info(
                'stage=operation_forecast status=downloads job=%s downloaded_bytes=%d released_input_bytes=%d',
                self.job['id'],view.download_bytes,view.released_bytes)

    def acquire(self,sources,check):
        if self.prefetcher is not None and self.prefetcher.contains(sources):
            check();self.validate(sources)
            return self.prefetcher.acquired(sources)
        if getattr(self,'budget',None):
            def check_direct():
                check()
                if self._cancelled():raise WorkbenchError('cancelled',409)
            self._reserve(sources,check_direct,direct=True)
        return self._acquire_batch(sources,check)

    def _acquire_batch(self,sources,check):
        prefetch=self.prefetcher
        provider=self.validate(sources)
        self._admit_batch(sources)
        def acquire_source(row):
            try:return self._acquire(row,provider,check)
            except WorkbenchError as error:
                check()
                if self._cancelled():raise WorkbenchError('cancelled',409) from None
                if not source_failure(error):raise
                failed=dict(row,status='failed',error=error.code,error_code=error.code,
                    retryable=error.retryable,acquisition_status='failed',
                    acquisition_attempts=getattr(error,'acquisition_attempts',1))
                with self.lock:
                    self.done+=1
                    self.progress('download',downloaded_files=self.done,total_files=len(self.objects),
                        source_id=row['source_id'],error_code=error.code)
                return failed
            finally:
                if prefetch is not None:prefetch.source_finished(row)
        futures=[self.pool.submit(acquire_source,row) if row.get('acquisition_ref') else None for row in sources]
        # Completion order never changes input order or the case budget ledger.
        results=[future.result() if future else row for row,future in zip(sources,futures)]
        if getattr(self,'budget',None):self.budget.settle(self._unit_key(sources))
        return results

    def release(self,sources):
        entries=[]
        for source in sources:
            ref=source.get('acquired_ref') or source.get('acquisition_ref')
            if not ref:continue
            entry=self.objects[ref]
            # A resumed unit may reuse the previous attempt's verified raw
            # assets without calling acquire again. Recover only its exact
            # source-owned unit directory, never a path supplied by a caller.
            if not entry.get('unit_directory') and entry.get('source') and source.get('path'):
                from ..stage_cache_vnext import _native_path
                actual_parent=Path(source['path']).parent
                root=version_trace_files.cache_directory(self.store,self.job['project_id'],entry['dataset']['id'])
                candidate=root/actual_parent.parent.name
                recovered=dict(entry,unit_directory=str(candidate))
                if candidate.name.startswith('unit-') and Path(_native_path(version_trace_files.object_directory(self.store,recovered)))==Path(_native_path(actual_parent)):
                    entry=recovered
            entries.append(entry)
        version_trace_files.release(self.store,self.job,entries)
        if getattr(self,'budget',None):self._retained(sources)
        for entry in entries:
            if entry.get('unit_directory'):continue
            from .version_release import release_item
            key=encode([entry['group']['selection_id'],entry['item']['id']])
            release_item(self.store,entry['dataset']['id'],key,self.job)
        with self.lock:
            self.released_bytes=getattr(self,'released_bytes',0)+sum(row.get('size_bytes') or 0 for row in sources if row.get('unit_download'))
            self.completed+=1
            self.progress('analysis',released_case_batches=self.completed,execution_progress=dict(stage='case_release',finished=self.completed,unit='cases'))
