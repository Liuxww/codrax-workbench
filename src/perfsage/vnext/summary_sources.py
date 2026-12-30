"""Borrow bounded prepared inputs while exporting summary evidence, then release."""
from contextlib import contextmanager, ExitStack, nullcontext
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import logging
from time import perf_counter
from os import environ
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from uuid import uuid4
from perfsage import native_unit
from perfsage.native_trace_text import export_frame_window, export_window

from .case_working_set import release_batch, remove_owned
from .platform_scope import source_platform
from .run_pipeline import summary_worker
from .source_preparation import prepare_sources, native_raw_format
from .source_snapshot import _source_location_error, _source_snapshot_error


_RECEIPT_CACHE_BYTES = 8 * 1024 * 1024
LOG = logging.getLogger(__name__)


def execute_summary_native(request, *, cancelled, admission=None):
    from .execution_control import check_cancelled
    permit = admission.acquire(1,lambda:check_cancelled(cancelled)) if admission is not None else nullcontext()
    with permit:
        return native_unit.execute(request,cancelled=cancelled)


def uncached_summary_executor(inputs):
    return getattr(inputs,'execute_uncached',native_unit.execute)


def map_summary_queries(inputs, query, items):
    pool = getattr(inputs, 'query_pool', None)
    query = summary_worker(query, getattr(inputs, 'query_slots', None))
    started=perf_counter()
    count=0
    for count,result in enumerate(map(query, items) if pool is None else pool.map(query, items),1):
        yield result
    LOG.info('stage=summary_query_batch query=%s items=%d parallel=%s elapsed_s=%.6f',
             getattr(query,'__qualname__',type(query).__name__),count,pool is not None,perf_counter()-started)


def load_frame_catalogues(inputs, application, ranges, catalogues, check):
    """Fill the caller's per-application cache in first-request order."""

    def scan(bounds):
        sid, lo, hi = bounds
        check()
        with inputs.borrow([sid], check) as sources:
            source = sources[sid]
            if source_platform(inputs.configuration, source) == 'guest':
                source = dict(source, platform='guest')
            catalogue = inputs.execute_catalogue(dict(schema='native-summary-frame-scan-request/1',
                source=source, configuration=inputs.configuration, catalogue_application=application,
                start_ns=lo, end_ns=hi, thread_id=0), cancelled=lambda: (check() or False))
        return bounds, catalogue

    missing = dict.fromkeys(bounds for bounds in ranges if bounds not in catalogues)
    if missing:
        catalogues.update(map_summary_queries(inputs, scan, missing))


class SummarySourceInputs:
    @classmethod
    def for_context(cls, context):
        resources = getattr(context, 'summary_resources', None)
        forecast = getattr(context, 'operation_forecast', None)
        return cls(context.run, context.manifest, getattr(context, 'source_lifecycle', None),
                   compute_admission=getattr(context, 'compute_admission', None),
                   source_locks=resources.source_locks if resources else getattr(forecast, 'source_locks', None),
                   query_slots=resources.query_slots if resources else None)

    def __init__(self, run, manifest, lifecycle=None, *, compute_admission=None, source_locks=None, query_slots=None):
        self.run = Path(run)
        self.sources = {row['source_id']: row for row in manifest['sources']}
        self.configuration = manifest['config']
        self.lifecycle = lifecycle
        self.compute_admission = compute_admission
        # Acquisition releases by identity. Hold the corresponding guard until
        # the query returns, including when a second capture shares that identity.
        self._source_keys = {sid: row.get('acquisition_ref') or row.get('acquired_ref') or row.get('path') or sid
                             for sid, row in self.sources.items()}
        self._source_locks = source_locks if source_locks is not None else {key: Lock() for key in self._source_keys.values()}
        self._receipt_lock = Lock()
        self.query_pool = None
        self.query_slots = query_slots
        self._query = None
        self._receipts = {'frame_profile': {}, 'targeted_resource': {}, 'workbench_frame': {}}
        self._receipt_bytes = dict.fromkeys(self._receipts, 0)

    def bind_report_platform(self, platform, summaries):
        """Keep standalone Android scans on their native runtime in both comparison directions."""
        if self.configuration.get('frame_platform_by_side'):
            return
        selected = self.configuration.get('frame_platform')
        if selected == 'guest':
            platform = 'guest'
        elif selected != 'auto' or platform not in ('guest','aosp','harmony'):
            return
        android = {s['source_id'] for s in summaries if s.get('analysis_platform') == 'aosp'
                   or (s.get('application_platform_detection') or {}).get('android_application_environment') == 'aosp'}
        if not android:
            self.configuration = dict(self.configuration, frame_platform=platform)
            return
        for sid, source in self.sources.items():
            self.sources[sid] = (dict(source, platform='aosp', analysis_platform='aosp', frame_platform='aosp')
                                 if sid in android else dict(source, frame_platform=platform))

    def _scan_request(self, request):
        if request.get('schema') != 'native-summary-frame-scan-request/1':
            return request
        config = request['configuration']
        if config.get('frame_platform') in ('auto','guest') and not config.get('frame_platform_by_side'):
            source = self.sources.get(request['source']['source_id'], request['source'])
            platform = source_platform(config, source)
            if platform != config['frame_platform']:
                return dict(request, configuration=dict(config, frame_platform=platform))
        return request

    @contextmanager
    def cached(self, *, workers=None, reuse_facts=True):
        from ..runtime_storage import run_storage
        with ExitStack() as stack:
            if reuse_facts and environ.get('PERFSAGE_SUMMARY_FACT_REUSE') != '0':
                directory = stack.enter_context(TemporaryDirectory(prefix='summary-facts-', dir=self.run))
                self._query = stack.enter_context(native_unit.summary_fact_cache(directory))
            # Each native query obtains its own permit from the shared pool.
            limit=run_storage(self.run).get('summary_source_workers')
            if workers is None:
                workers = self.compute_admission.capacity if self.compute_admission is not None else (limit or 2)
            if limit is not None:workers=min(workers,limit)
            LOG.info('stage=summary_query_pool workers=%d',workers)
            self.query_pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix='summary-trace')
            try:
                yield self
            finally:
                self.query_pool.shutdown(wait=True, cancel_futures=True)
                self.query_pool = self._query = None
                for kind, receipts in self._receipts.items():
                    receipts.clear()
                    self._receipt_bytes[kind] = 0

    @property
    def shared_store(self):
        return self._query is not None

    def execute(self, request, *, cancelled):
        if self._query is None:
            return self.execute_uncached(request,cancelled=cancelled)
        from .execution_control import check_cancelled
        permit = (self.compute_admission.acquire(1,lambda:check_cancelled(cancelled))
                  if self.compute_admission is not None else nullcontext())
        assets = request.get('input_assets') or ()
        frame_profile = request.get('operation_match_thread',0)>0
        windows = request.get('operation_resource_windows') or ()
        receipt_kind = ('frame_profile' if frame_profile else 'targeted_resource'
                        if windows and all(window.get('evidence_only') == 1 for window in windows) else
                        'workbench_frame' if request.get('workbench_frame') else None)
        source = assets[0] if len(assets)==1 else request.get('source')
        if receipt_kind:
            receipts = self._receipts[receipt_kind]
            # The receipt store belongs to this one frozen manifest. A caller
            # supplying a different configuration keeps its full cache key.
            key_request=request
            if (request.get('schema')=='native-summary-frame-scan-request/1'
                    and request.get('configuration') is self.configuration):
                key_request=dict(request,configuration=native_unit.bound_source_config(self.configuration))
            token = hashlib.sha256(json.dumps(key_request,sort_keys=True,ensure_ascii=False,
                allow_nan=False,separators=(',',':')).encode('utf8')).digest()
            with self._receipt_lock:
                previous = receipts.get(token)
            if previous:
                if cancelled():
                    raise native_unit.NativeUnitCancelled('operation summary query cancelled')
                LOG.info('stage=summary_query_receipt status=reused kind=%s',receipt_kind)
                return json.loads(previous)
        if source is not None:
            prepared=dict(source)
            if self.shared_store:
                prepared['_summary_shared_store']=1
            if frame_profile or assets or self.shared_store:
                facts = self.run/'native-facts'/source['source_id']/'facts.psfacts'
                if facts.is_file():
                    prepared['_summary_full_fact_path']=str(facts)
            request=dict(request,input_assets=[prepared]) if assets else dict(request,source=prepared)
        waiting=perf_counter()
        with permit:
            acquired=perf_counter()
            receipt = self._query(self._scan_request(request), cancelled=cancelled)
        LOG.info('stage=summary_native_query source=%s permit_wait_s=%.6f execute_s=%.6f',
                 (source or {}).get('source_id'),acquired-waiting,perf_counter()-acquired)
        cacheable = receipt_kind and (frame_profile or receipt.get('status') != 'unavailable')
        if receipt_kind == 'workbench_frame':
            cacheable = receipt.get('schema') == 'native-workbench-frame/1' and not receipt.get('reason')
        with self._receipt_lock:
            cache_receipt = cacheable and self._receipt_bytes[receipt_kind] < _RECEIPT_CACHE_BYTES
        if cache_receipt:
            packet=json.dumps(receipt,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode('utf8')
            with self._receipt_lock:
                if token not in receipts and len(packet) <= _RECEIPT_CACHE_BYTES-self._receipt_bytes[receipt_kind]:
                    receipts[token]=packet
                    self._receipt_bytes[receipt_kind]+=len(packet)
        return receipt

    def execute_uncached(self, request, *, cancelled):
        return execute_summary_native(self._scan_request(request),cancelled=cancelled,admission=self.compute_admission)

    def execute_catalogue(self, request, *, cancelled):
        return self.execute(dict(request,operation_scoped_facts=True),cancelled=cancelled)

    def operation_behavior_batch(self, source_id, windows, check):
        """Use the query pool's shared native Store for every window of a source."""
        with self.borrow([source_id], check) as sources:
            receipt = self.execute(dict(schema='native-summary-frame-scan-request/1',
                source=sources[source_id], configuration=self.configuration,
                start_ns=min(window['start_ns'] for window in windows),
                end_ns=max(window['end_ns'] for window in windows), thread_id=0,
                operation_behavior_only=True, operation_behavior_windows=windows),
                cancelled=lambda: (check() or False))
        if receipt['schema'] == 'native-operation-trace-gap/1':
            return {window['id']: receipt for window in windows}
        if receipt['schema'] != 'native-operation-behavior-batch/1':
            raise RuntimeError('native operation behavior batch returned an incompatible receipt')
        return {window['id']: window['result'] for window in receipt['windows']}

    def export(self, source, output, start, end, *, bounded, cancelled):
        export=export_window if bounded else export_frame_window
        options=dict(compute_admission=self.compute_admission) if self.compute_admission is not None else {}
        return export(source,output,start,end,cancelled=cancelled,
                      native_export=self._query.export_source if self._query is not None else None,**options)

    @contextmanager
    def borrow(self, source_ids, check):
        identities = list(dict.fromkeys(source_ids))
        if not identities or len(identities) > 2:
            raise ValueError('summary export requires one target and at most one baseline source')
        if any(identity not in self.sources for identity in identities):
            raise ValueError('summary export source is outside the frozen manifest')
        planned = [self.sources[identity] for identity in identities]
        with ExitStack() as guards:
            locks = [self._source_locks[key] for key in sorted({self._source_keys[identity] for identity in identities})]
            waiting=perf_counter()
            for lock in locks:
                while True:
                    check()
                    if lock.acquire(timeout=.1):
                        guards.callback(lock.release)
                        break
            check()
            LOG.info('stage=summary_source_lock sources=%d wait_s=%.6f',len(identities),perf_counter()-waiting)
            working = self.run / 'summary-inputs' / uuid4().hex
            unit = 'summary-export'
            configuration = self.configuration

            def cancelled():
                check()
                return False

            # Cleanup callbacks also run when preparation/export fails. Their
            # reverse order releases copies before their acquisition owner.
            with ExitStack() as cleanup:
                cleanup.callback(remove_owned, self.run, working)
                if self.lifecycle is not None:
                    cleanup.callback(self.lifecycle.release, planned)
                cleanup.callback(release_batch, working, unit, planned, {})
                if any(row.get('acquisition_ref') for row in planned):
                    if self.lifecycle is None:
                        raise ValueError('summary source acquisition owner is required')
                    actual = self.lifecycle.acquire(planned, check)
                else:
                    actual = planned
                assets=[];adapting=[]
                for row in actual:
                    check()
                    source=dict(row)
                    source['format']=native_raw_format(source)
                    if (self._query is not None and source['format'] in ('text_ftrace','openharmony_sys') and
                            source.get('status') in ('observed','discovered') and
                            not (source.get('acquisition_ref') or source.get('acquired_ref'))):
                        identity=source.get('local_copy_identity') or source.get('file_identity') or {}
                        # The shared native open owns the readability check.
                        error=_source_location_error(Path(source['path']),identity)
                    else:
                        error=_source_snapshot_error(source)
                    if error:
                        raise ValueError('summary source unavailable: source_id=' + source['source_id'] + ' reason=' + error)
                    if source['format'] in ('text_ftrace','openharmony_sys'):
                        # Native window export can read these inputs directly.
                        # Never copy a full raw Trace for each bounded frame.
                        assets.append(source)
                    else:
                        adapting.append(source)
                if adapting:
                    prepared, _ = prepare_sources(working, unit, adapting,
                        max_trace_bytes=configuration['budgets']['max_trace_bytes'],
                        event_names=(configuration.get('present_fence', {}).get('adapter') or {}).get('event_names', []),
                        trace_conversion=configuration.get('trace_conversion'),
                        trace_streamer=configuration.get('trace_streamer'),
                        cancelled=cancelled)
                    # Container conversion returns file identities only. Restore
                    # the source's side and callback layer before dispatch.
                    for asset in prepared:
                        bound = self.sources[asset['source_id']]
                        asset.update({key:bound[key] for key in ('side','platform','frame_platform','analysis_platform')
                                      if key in bound})
                        assets.append(asset)
                check()
                for source in assets:
                    if source.get('status') not in ('observed', 'discovered'):
                        raise ValueError('summary source preparation failed: source_id=' + source['source_id'] +
                            ' reason=' + str(source.get('error') or source.get('status')))
                prepared_by_id = {row['source_id']: row for row in assets}
                yield {identity: prepared_by_id[identity] for identity in identities}
