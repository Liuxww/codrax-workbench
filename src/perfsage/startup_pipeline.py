"""Saved-startup fact readers; provider-only Python execution is retired."""
import logging
from pathlib import Path

from .stage_cache_vnext import StageCache
from .vnext.engine import load_trace_snapshot, trace_snapshot_cache_version
from .trace_pipeline_vnext import compact_snapshot
from .fact_query_index import FactQueryIndex
from .vnext.importer import scan

LOG = logging.getLogger('perfsage.pipeline')


def _parse_cached(path, cache, windows_us=None, *, immutable_identity=None, trace_streamer_config=None, prepared_source=None,
                  retain_resource_context=False):
    source = Path(path).resolve()
    source_row=prepared_source if prepared_source is not None else scan([source],max_bytes=1024*1024*1024,workers=1,
                    immutable_sources={str(source):immutable_identity} if immutable_identity else None)[0].to_dict()
    if source_row.get('status')!='observed':
        if source_row.get('format')=='missing':
            raise FileNotFoundError("No such file or directory: '%s'" % source)
        raise ValueError('UNSUPPORTED_TRACE: %s (%s)' %
                         (source_row.get('format'),source_row.get('error') or 'not supported'))
    digest=source_row['sha256']
    limits=dict(max_bytes=1024*1024*1024,max_events=20_000_000,max_line_bytes=65536,
                lexer_backend='auto',compact_index=True,compact_direct_max_bytes=64*1024*1024,
                compact_windowed_large=True,function_candidate_policy=None)
    if trace_streamer_config is not None and source_row['format']=='openharmony_sys':
        limits['trace_streamer']=trace_streamer_config
    cache=Path(cache);cache.mkdir(parents=True,exist_ok=True)
    from .trace_streamer import cached_snapshot_valid
    validation=dict(value_validator=cached_snapshot_valid) if source_row['format']=='openharmony_sys' else {}
    stage=StageCache(cache/(digest+'.sqlite3'),**validation)
    result=stage.run('parse',trace_snapshot_cache_version(limits,source_row['format']),
        dict(sha256=digest,format=source_row['format'],limits=limits),
        lambda:load_trace_snapshot(source_row,cache/(digest+'.sqlite3'),limits))
    raw=result.value
    if raw.get('_compact_index_path') and not raw.get('_compact_hydrated'):
        windows=[(int(start*1000),int(end*1000)) for start,end in (windows_us or ()) if end>start]
        from .trace_streamer import open_fact_index
        with open_fact_index(raw, windows or None) as index:
            metadata=raw
            raw=compact_snapshot(index,raw.get('source_format','text_ftrace'),windows=windows or None,
                                 retain_resource_context=retain_resource_context)
            if metadata.get('_fact_index_kind')=='trace_streamer':
                raw.update(extractor_backend='official_trace_streamer',scheduler_backend='official_sqlite_windowed',
                           marker_backend='official_sqlite_windowed',adapter_caveats=metadata['adapter_caveats'],
                           fact_capabilities=metadata['fact_capabilities'])
                raw['cpu_frequencies'],raw['cpu_frequency_limits']=index.supply_context()
        raw['_compact_hydrated']=True
    # This materialization belongs to the startup runtime. Retain query indexes
    # across calls; mutable, externally supplied query inputs remain unchanged.
    raw['_query_index_owned']=True
    raw['_evolution_source_key']=source_row['sha256']
    if '_fact_query_index' not in raw:
        raw['_fact_query_index']=FactQueryIndex()
    return _startup_facts(raw),result.cache_hit


def _startup_facts(raw):
    """Project the shared vNext fact model into the startup analysis view."""
    names={int(tid):name for tid,name in (raw.get('thread_names') or {}).items()}
    slices=[]
    for raw_tid,rows in (raw.get('functions') or {}).items():
        tid=int(raw_tid)
        from .analysis.function_tree_kernel import build
        paths=build(rows)
        by_id={row.get('id'):row for row in rows} if paths is None else None
        def path_for(item):
            path=[];seen=set();current=item
            while current is not None and current.get('id') not in seen:
                seen.add(current.get('id'));path.append(str(current.get('name') or ''))
                current=by_id.get(current.get('parent_id'))
            return list(reversed(path))
        for position,row in enumerate(rows):
            start,end=int(row['start_ns'])/1000,int(row['end_ns'])/1000
            if end<=start:continue
            path=paths.names(position,rows) if paths is not None else path_for(row)
            slices.append(dict(id='%s:%s' % (tid,row.get('id')),thread_id=tid,
                thread_name=names.get(tid,str(tid)),process_id=tid,
                thread_role='render' if names.get(tid)=='RenderThread' else 'other',
                name=str(row.get('name') or ''),path=path,start_us=start,end_us=end,
                parent_id=('%s:%s'%(tid,row['parent_id'])) if row.get('parent_id') is not None else None,
                marker_type=row.get('marker_type'),async_marker=bool(row.get('async_marker')),
                depth=max(0,len(path)-1),incomplete=not bool(row.get('marker_complete',True))))
    state_names={'running':'Running','runnable':'Runnable','sleep':'Sleep','d':'Uninterruptible','io':'IO'}
    states=[]
    for raw_tid,rows in (raw.get('states') or {}).items():
        for item in rows:
            if item[1]>item[0]:states.append(dict(thread_id=int(raw_tid),start_us=item[0]/1000,
                end_us=item[1]/1000,state=state_names.get(item[2],str(item[2]))))
    binder=[]
    for item in raw.get('binder_events') or []:
        row=dict(item);row['time_us']=row.pop('timestamp_ns')/1000
        row['thread_id']=row.pop('emitter_tid')
        if row.get('flags') is None:row['flags']=1
        binder.append(row)
    return dict(parser_version='vnext-trace-facts',start_us=raw.get('first_ns')/1000,
        _trace_snapshot=raw,
        end_us=raw.get('last_ns')/1000,slices=slices,states=states,
        diagnostics=dict(quality_issue_count=raw.get('quality_issue_count',0),
                         quality=raw.get('quality') or []),binder_events=binder,
        thread_names=names,wakeup_source={key:raw.get(key,{}) for key in ('wakes','states','thread_names')},
        thread_process_ids={int(tid):int(pid) for tid,pid in
                            (raw.get('thread_process_ids') or {}).items()},
        capabilities=['vnext_trace_snapshot','scheduler_intervals',
                                        'function_intervals','wakeup_sources'],
        vnext_backends=dict(extractor=raw.get('extractor_backend'),
                            scheduler=raw.get('scheduler_backend'),marker=raw.get('marker_backend')))


def run_startup_analysis(provider, output, *, workers=4, synthetic=False, preloaded_facts=None, analysis_config=None, trace_cache=None,
                           completed_records=None,on_record=None,cancelled=lambda:False,publication_guard=None,on_progress=None,
                           skipped_invalid_traces=0):
    """The provider-only solver has been retired; use the public task facade."""
    raise ValueError("provider-only Python startup analysis is retired; use perfsage.vnext.tasks.submit_startup_task or submit_window_task")
