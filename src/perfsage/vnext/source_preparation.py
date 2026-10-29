"""Acquire and convert task-owned sources; no kernel execution or result publication."""
from pathlib import Path
from uuid import uuid4
import hashlib
from perfsage import native_unit
from .execution_control import check_cancelled as _check
from .source_snapshot import _source_snapshot_error

def prepare_sources(run, unit_id, sources, *, max_trace_bytes, event_names, trace_conversion, trace_streamer, cancelled, lifecycle=None, staged_sources=None):
    from .case_working_set import stage_sources
    _check(cancelled)
    planned=[source if source.get('acquisition_ref') else dict(source) for source in sources]
    if any(source.get('acquisition_ref') for source in planned):
        if lifecycle is None:
            raise ValueError('source acquisition owner is required to restore this native unit')
        # The existing owner admits downloads within its frozen worker lease.
        # Passing singletons here defeated its bounded pool inside one case.
        acquired=lifecycle.acquire(planned, lambda: _check(cancelled))
    else:
        acquired=planned
    _check(cancelled)
    staged=(stage_sources(run, unit_id, acquired, _source_snapshot_error, lambda: _check(cancelled))
            if staged_sources is None else staged_sources)
    assets=[]
    for row in staged:
        asset={key: row[key] for key in ('source_id', 'path', 'format', 'sha256', 'status', 'error',
                                       'error_code', 'retryable', 'acquisition_attempts',
                                       'file_identity', 'local_copy_identity') if key in row}
        asset['cache_directory']=str(run/'native-facts'/row['source_id'])
        if row.get('status') in ('observed','discovered') and row.get('format') in (
                'zip_text_ftrace','zip_html_systrace','html_systrace','gzip_text_ftrace'):
            from perfsage.trace_adapters import extract_zip_trace,extract_systrace_html
            try:
                limit=int(max_trace_bytes)
                names=event_names
                if row['format'].startswith('zip_'):
                    payload,container_format,member=extract_zip_trace(row['path'],limit,names)
                elif row['format']=='html_systrace':
                    with Path(row['path']).open('rb') as stream: data=stream.read(limit+1)
                    payload=extract_systrace_html(data,limit,names)
                    data=None
                    container_format,member='html_systrace',None
                else:
                    import gzip
                    with gzip.open(row['path'],'rb') as stream:payload=stream.read(limit+1)
                    if len(payload)>limit:raise ValueError('extracted trace payload budget exceeded')
                    container_format,member='gzip_text_ftrace',None
                _check(cancelled)
                directory=run/'extracted-traces'/row['source_id'];directory.mkdir(parents=True,exist_ok=True)
                target=directory/'payload.ftrace'
                temporary=directory/(uuid4().hex+'.tmp')
                try:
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
                payload=data=None
        if row.get('status') in ('observed', 'discovered') and row.get('format')=='external_binary':
            from .trace_converter import convert
            try:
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
