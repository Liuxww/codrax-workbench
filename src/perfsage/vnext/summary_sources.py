"""Borrow bounded prepared inputs while exporting summary evidence, then release."""
from contextlib import contextmanager, ExitStack
from pathlib import Path
from threading import Lock
from uuid import uuid4

from .case_working_set import release_batch, remove_owned
from .source_preparation import prepare_sources, native_raw_format
from .source_snapshot import _source_snapshot_error


class SummarySourceInputs:
    def __init__(self, run, manifest, lifecycle=None):
        self.run = Path(run)
        self.sources = {row['source_id']: row for row in manifest['sources']}
        self.configuration = manifest['config']
        self.lifecycle = lifecycle
        # The existing acquisition owner releases source directories by identity,
        # not by lease. Share one guard across all operation/frame exporters.
        self.lock = Lock()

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
