"""Borrow bounded prepared inputs while exporting summary evidence, then release."""
from contextlib import contextmanager, ExitStack
import hashlib
import json
from os import environ
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from uuid import uuid4
from perfsage import native_unit
from perfsage.native_trace_text import export_frame_window, export_window

from .case_working_set import release_batch, remove_owned
from .source_preparation import prepare_sources, native_raw_format
from .source_snapshot import _source_location_error, _source_snapshot_error


class SummarySourceInputs:
    def __init__(self, run, manifest, lifecycle=None):
        self.run = Path(run)
        self.sources = {row['source_id']: row for row in manifest['sources']}
        self.configuration = manifest['config']
        self.lifecycle = lifecycle
        # The existing acquisition owner releases source directories by identity,
        # not by lease. Share one guard across all operation/frame exporters.
        self.lock = Lock()
        self._query = None
        self._profiles = {}
        self._profile_bytes = 0

    @contextmanager
    def cached(self):
        if environ.get('PERFSAGE_SUMMARY_FACT_REUSE') == '0':
            yield self
            return
        with TemporaryDirectory(prefix='summary-facts-', dir=self.run) as directory:
            with native_unit.summary_fact_cache(directory) as query:
                self._query = query
                try:
                    yield self
                finally:
                    self._query = None
                    self._profiles.clear()
                    self._profile_bytes = 0

    def execute(self, request, *, cancelled):
        # Source queries are called inside borrow(), which also owns access
        # to the native summary cache throughout the call.
        if self._query is None:
            return native_unit.execute(request, cancelled=cancelled)
        assets = request.get('input_assets') or ()
        frame_profile = request.get('operation_match_thread',0)>0
        source = request['source'] if frame_profile else (
            assets[0] if len(assets)==1 else None)
        if frame_profile:
            token = hashlib.sha256(json.dumps(request,sort_keys=True,ensure_ascii=False,
                allow_nan=False,separators=(',',':')).encode('utf8')).digest()
            if previous := self._profiles.get(token):
                if cancelled():
                    raise native_unit.NativeUnitCancelled('operation frame profile query cancelled')
                return json.loads(previous)
        if source is not None:
            facts = self.run/'native-facts'/source['source_id']/'facts.psfacts'
            if facts.is_file():
                prepared=dict(source,_summary_full_fact_path=str(facts))
                request=dict(request,input_assets=[prepared]) if assets else dict(request,source=prepared)
        receipt = self._query(request, cancelled=cancelled)
        if frame_profile and self._profile_bytes < 8*1024*1024:
            packet=json.dumps(receipt,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode('utf8')
            if len(packet) <= 8*1024*1024-self._profile_bytes:
                self._profiles[token]=packet
                self._profile_bytes+=len(packet)
        return receipt

    def export(self, source, output, start, end, *, bounded, cancelled):
        export=export_window if bounded else export_frame_window
        return export(source,output,start,end,cancelled=cancelled,
                      native_export=self._query.export_source if self._query is not None else None)

    @contextmanager
    def borrow(self, source_ids, check):
        identities = list(dict.fromkeys(source_ids))
        if not identities or len(identities) > 2:
            raise ValueError('summary export requires one target and at most one baseline source')
        if any(identity not in self.sources for identity in identities):
            raise ValueError('summary export source is outside the frozen manifest')
        planned = [self.sources[identity] for identity in identities]
        while True:
            check()
            if self.lock.acquire(timeout=.1):
                break
        try:
            check()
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
                    assets.extend(prepared)
                check()
                for source in assets:
                    if source.get('status') not in ('observed', 'discovered'):
                        raise ValueError('summary source preparation failed: source_id=' + source['source_id'] +
                            ' reason=' + str(source.get('error') or source.get('status')))
                prepared_by_id = {row['source_id']: row for row in assets}
                yield {identity: prepared_by_id[identity] for identity in identities}
        finally:
            self.lock.release()
