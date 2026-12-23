"""Acquire and convert task-owned sources; no kernel execution or result publication."""
from pathlib import Path
from uuid import uuid4
import hashlib
import logging
from contextlib import contextmanager, ExitStack
from time import perf_counter
from perfsage import native_unit
from .execution_control import check_cancelled as _check
from .source_snapshot import _source_snapshot_error

LOG=logging.getLogger('perfsage.vnext')


def native_raw_format(source):
    """Parser hint for registered raw inputs; C++ still validates the bytes."""
    value=source.get('format')
    if value=='unverified_trace':
        suffix=Path(source.get('path') or '').suffix.lower()
        if suffix=='.sys':return 'openharmony_sys'
        if suffix in ('.ftrace','.systrace'):return 'text_ftrace'
    return value


@contextmanager
def _step(timings,name):
    started=perf_counter();timings['step']=name
    try:yield
    finally:timings[name]=timings.get(name,0.)+perf_counter()-started


def read_text_container(path, source_format, limit, event_names):
    """Reuse bounded decoding for worker inputs and foreground Trace export."""
    from perfsage.trace_adapters import extract_zip_trace, extract_systrace_html
    if source_format.startswith('zip_'):
        return extract_zip_trace(path, limit, event_names)
    if source_format == 'html_systrace':
        with Path(path).open('rb') as stream:
            return extract_systrace_html(stream.read(limit + 1), limit, event_names), source_format, None
    import gzip
    with gzip.open(path, 'rb') as stream:
        payload = stream.read(limit + 1)
    if len(payload) > limit:
        raise ValueError('extracted trace payload budget exceeded')
    return payload, source_format, None


def prepare_sources(run, unit_id, sources, *, max_trace_bytes, event_names, trace_conversion, trace_streamer, cancelled, lifecycle=None, staged_sources=None, borrow_local=False):
    timings={};started=perf_counter();status='failed'
    try:
        result=_prepare_sources(run,unit_id,sources,max_trace_bytes=max_trace_bytes,event_names=event_names,
            trace_conversion=trace_conversion,trace_streamer=trace_streamer,cancelled=cancelled,
            lifecycle=lifecycle,staged_sources=staged_sources,timings=timings,borrow_local=borrow_local)
        status='completed';return result
    except native_unit.NativeUnitCancelled:
        status='cancelled';raise
    finally:
        LOG.warning('stage=source_prepare_steps unit=%s status=%s step=%s elapsed_s=%.6f '
            'acquire_s=%.6f staging_s=%.6f validation_s=%.6f container_s=%.6f materialize_s=%.6f '
            'conversion_s=%.6f official_export_s=%.6f direct_downloads=%d direct_bytes=%d copied_bytes=%d',
            unit_id,status,timings.get('step','start'),
            perf_counter()-started,*(timings.get(key,0.) for key in ('acquire_s','staging_s','validation_s',
                'container_s','materialize_s','conversion_s','official_export_s')),
            timings.get('direct_downloads',0),timings.get('direct_bytes',0),timings.get('copied_bytes',0))


def _prepare_sources(run, unit_id, sources, *, max_trace_bytes, event_names, trace_conversion, trace_streamer, cancelled, lifecycle, staged_sources, timings, borrow_local):
    from .case_working_set import stage_sources
    _check(cancelled)
    planned=[source if source.get('acquisition_ref') else dict(source) for source in sources]
    if any(source.get('acquisition_ref') for source in planned):
        if lifecycle is None:
            raise ValueError('source acquisition owner is required to restore this native unit')
        # The existing owner admits downloads within its frozen worker lease.
        # Passing singletons here defeated its bounded pool inside one case.
        with _step(timings,'acquire_s'):
            acquired=lifecycle.acquire(planned, lambda: _check(cancelled))
    else:
        acquired=planned
    _check(cancelled)
    def validate(source):
        with _step(timings,'validation_s'):return _source_snapshot_error(source)
    with _step(timings,'staging_s'):
        options={}
        if borrow_local:
            from perfsage.trace_streamer import executable
            formats={native_raw_format(row) for row in acquired}
            if (formats <= {'openharmony_sys','text_ftrace'}
                    and ('openharmony_sys' not in formats or executable(trace_streamer) is None)):
                options['borrow_local']=True
        staged=(stage_sources(run, unit_id, acquired, validate, lambda: _check(cancelled), **options)
                if staged_sources is None else staged_sources)
    assets=[]
    for row in staged:
        if row.get('status') in ('observed','discovered'):
            if row.get('unit_download') and row.get('acquired_ref'):
                timings['direct_downloads']=timings.get('direct_downloads',0)+1
                timings['direct_bytes']=timings.get('direct_bytes',0)+(row.get('size_bytes') or 0)
            elif row.get('local_copy_identity') and row.get('original_path'):
                timings['copied_bytes']=timings.get('copied_bytes',0)+(row.get('size_bytes') or 0)
        asset={key: row[key] for key in ('source_id', 'path', 'format', 'sha256', 'status', 'error',
                                       'error_code', 'retryable', 'acquisition_attempts',
                                       'file_identity', 'local_copy_identity') if key in row}
        # New jobs replay missing work from the source. Only legacy requests
        # that explicitly supply a cache directory persist a native Store.
        if asset.get('format')=='unverified_trace':asset['format']=native_raw_format(asset)
        if row.get('status') in ('observed','discovered') and row.get('format') in (
                'zip_text_ftrace','zip_html_systrace','html_systrace','gzip_text_ftrace'):
            try:
                with _step(timings,'container_s'):
                    payload,container_format,member=read_text_container(
                        row['path'],row['format'],int(max_trace_bytes),event_names)
                _check(cancelled)
                directory=run/'extracted-traces'/row['source_id'];directory.mkdir(parents=True,exist_ok=True)
                target=directory/'payload.ftrace'
                temporary=directory/(uuid4().hex+'.tmp')
                try:
                    with _step(timings,'materialize_s'):
                        temporary.write_bytes(payload)
                        _check(cancelled)
                        temporary.replace(target)
                finally:temporary.unlink(missing_ok=True)
                asset.update(path=str(target),format='text_ftrace',archive_member=member,
                    adapter_caveats=['evidence_line_numbers_reference_extracted_trace_payload'],
                    conversion=dict(adapter='trace-container/1',source_format=container_format,
                        archive_member=member,payload_sha256=hashlib.sha256(payload).hexdigest()))
            except native_unit.NativeUnitCancelled:raise
            except (OSError,ValueError,RuntimeError) as exc:
                _check(cancelled)
                asset.update(status='failed',error=str(exc),error_code=getattr(exc,'code','trace_container_failed'))
            finally:
                # Neither a successful payload nor a failed HTML input belongs
                # to the next source's working set in this batch.
                payload=None
        if row.get('status') in ('observed', 'discovered') and row.get('format')=='external_binary':
            from .trace_converter import convert
            try:
                with _step(timings,'conversion_s'):
                    converted=convert(row['path'], row['sha256'], trace_conversion,
                                      run/'converted-traces', int(max_trace_bytes))
                converted=dict(converted,adapter='trace-converter/1')
                asset.update(path=converted['path'], format=converted['output_format'], conversion=converted)
            except native_unit.NativeUnitCancelled:raise
            except (OSError,ValueError,RuntimeError) as exc:
                _check(cancelled)
                asset.update(status='failed',error=str(exc),error_code='trace_conversion_failed')
        if row.get('status') in ('observed','discovered') and row.get('format')=='openharmony_sys':
            from perfsage.trace_streamer import executable,prepare,identity,TraceStreamerError
            official=trace_streamer
            if executable(official) is not None:
                try:
                    with _step(timings,'official_export_s'):
                        database=prepare(row['path'],row['sha256'],run/'official-traces',official,
                                         int(max_trace_bytes))
                    asset.update(path=str(database),format='openharmony_sys_export',
                                 trace_streamer_identity=identity(official),
                                 source_supplement={key:row[key] for key in
                                     ('source_id','path','format','sha256','file_identity','local_copy_identity') if key in row})
                except TraceStreamerError as exc:
                    # Preserve the existing explicit official-export failure
                    # fallback policy. No Python facts or discovery are used.
                    asset['official_export_failure']=str(exc)
                    asset['official_export_diagnostic']=getattr(exc,'diagnostic',{})
        assets.append(asset)
    return assets, acquired

def release_sources(run, working, lifecycle):
    if working.get('released'): return
    # Never delete inputs required by a failed/cancelled unit's recovery state.
    if working.get('committed') and working.get('release_safe'):
        from .case_working_set import release_batch
        release_batch(run, working['unit_id'], working.get('sources', []), working['manifest'])
        if lifecycle is not None: lifecycle.release(working.get('sources', []))
    working['released']=True


def warm_mapped_inputs(assets, *, max_trace_bytes, cancelled):
    """Read cold file pages in the preparation pool without retaining Trace bytes."""
    from os import fstat
    from perfsage.stage_cache_vnext import _native_path

    block=memoryview(bytearray(1024*1024))
    warmed=set()
    for asset in assets:
        if asset.get('status') not in ('observed','discovered') or asset['path'] in warmed:continue
        _check(cancelled)
        try:
            with open(_native_path(asset['path']), 'rb', buffering=0) as stream:
                remaining=fstat(stream.fileno()).st_size
                if not 0<remaining<=max_trace_bytes:continue
                while remaining:
                    length=stream.readinto(block[:remaining])
                    if not length:raise OSError('short mapped Trace read')
                    remaining-=length
                    _check(cancelled)
                warmed.add(asset['path'])
        except OSError as error:
            asset.update(status='failed',error=str(error),snapshot_validation='copy_failed_or_changed')


def read_window_inputs(sources, assets, *, reservation, max_trace_bytes, cancelled, shared_open=None,
                       stream_lease=None):
    """Prepare private inputs in manifest order, pinning open files for block reads."""
    from ctypes import c_ubyte
    from os import fstat
    from perfsage.stage_cache_vnext import _native_path

    by_source={asset['source_id']:asset for asset in assets}
    inputs=[]
    for source in sources:
        asset=by_source[source['source_id']]
        inputs.append(None)
        if asset.get('status') not in ('observed','discovered'):continue
        _check(cancelled)
        try:
            with ExitStack() as opened:
                stream=opened.enter_context(shared_open(asset) if shared_open else
                                            open(_native_path(asset['path']), 'rb', buffering=0))
                if stream is None:continue
                size=fstat(stream.fileno()).st_size
                if not size or size>min(reservation,max_trace_bytes):continue
                if stream_lease is not None and size>8*1024*1024 and native_raw_format(asset) in ('text_ftrace','openharmony_sys'):
                    stream_lease.enter_context(opened.pop_all())
                    inputs[-1]=native_unit.BlockInput(stream,size)
                    reservation-=size
                    continue
                started=perf_counter()
                if shared_open and stream_lease is None and size>8*1024*1024 and native_raw_format(asset) in ('text_ftrace','openharmony_sys'):
                    inputs[-1]=native_unit.Snapshot(stream,size,lambda:_check(cancelled))
                    LOG.info('stage=window_source_snapshot source=%s bytes=%d elapsed_s=%.6f',
                        source['source_id'],size,perf_counter()-started)
                    reservation-=size
                    continue
                buffer=(c_ubyte*size)()
                allocated=perf_counter()
                view=memoryview(buffer).cast('B')
                offset=0
                while offset<size:
                    _check(cancelled)
                    length=stream.readinto(view[offset:offset+8*1024*1024])
                    if not length:raise OSError('short staged Trace read')
                    offset+=length
                LOG.info('stage=window_source_read source=%s bytes=%d allocate_s=%.6f read_s=%.6f',
                    source['source_id'],size,allocated-started,perf_counter()-allocated)
                inputs[-1]=buffer
                reservation-=size
        except OSError as error:
            asset.update(status='failed',error=f'staged Trace read failed: {error}')
    return inputs
