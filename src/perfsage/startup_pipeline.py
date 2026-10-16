"""Startup execution, one parse per trace, bounded workers and durable facts."""
from concurrent.futures import ThreadPoolExecutor
from collections import defaultdict
import json
import logging
from pathlib import Path
from time import perf_counter
from contextlib import nullcontext
from .startup_checkpoint import startup_identity, check_cancelled

from .report_recovery import atomic_text
from .stage_cache_vnext import StageCache
from .vnext.engine import load_trace_snapshot, trace_snapshot_cache_version
from .trace_pipeline_vnext import compact_snapshot
from .native_trace import CompactTraceIndex
from .fact_query_index import FactQueryIndex
from .query_runtime import bounded_results,bounded_completed_results
from .vnext.importer import scan
from .startup_analysis import validate_startup, describe_startup, analyze_startups
from .startup_report import render_startup_report
from .startup_result import compact_startup_result
from .analysis_progress import AnalysisProgress
from .diagnostics import PipelineDiagnostics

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
    """Analyze provider-located startup windows using PerfSage Trace facts.

    ``scan_startups()`` returns only startup milestone timestamps, the owning
    thread and a Trace locator.  Provider function/scheduler/dependency facts
    are deliberately ignored: production and synthetic runs share the same
    PerfSage parser and analysis path.
    """
    diagnostics = PipelineDiagnostics()
    with diagnostics.monitor():
        return _run(provider, output, workers, synthetic, diagnostics,preloaded_facts,analysis_config,trace_cache,
                    completed_records,on_record,cancelled,publication_guard,on_progress,skipped_invalid_traces)


def _run(provider, output, workers, synthetic, diagnostics,preloaded_facts=None,analysis_config=None,trace_cache=None,
         completed_records=None,on_record=None,cancelled=lambda:False,publication_guard=None,on_progress=None,
         skipped_invalid_traces=0):
    if isinstance(workers,bool) or not isinstance(workers,int) or workers<1:
        raise ValueError('workers must be a positive integer')
    if isinstance(skipped_invalid_traces,bool) or not isinstance(skipped_invalid_traces,int) or skipped_invalid_traces<0:
        raise ValueError('skipped_invalid_traces must be a nonnegative integer')
    output = Path(output)
    output.mkdir(parents=True,exist_ok=True)
    cache=Path(trace_cache) if trace_cache is not None else output/'trace_cache'
    check_cancelled(cancelled)
    diagnostics.event('startup_scan','running')
    records = provider.scan_startups()
    if hasattr(records,'to_dict'):
        records = records.to_dict(orient='records')
    if not isinstance(records,list):
        raise ValueError('scan_startups: expected list of startup records or DataFrame')
    from .startup_platform import select_startup_platform
    records=select_startup_platform(records,(analysis_config or {}).get('frame_platform','all'))
    errors, valid, identities = [], [], set()
    for index,raw in enumerate(records):
        try:
            row = validate_startup(raw)
            identity = (row['side'],row['trace_id'],row['startup_id'])
            if identity in identities:
                raise ValueError('duplicate side/trace_id/startup_id')
            identities.add(identity)
            valid.append(row)
        except (ValueError,TypeError) as exc:
            errors.append(dict(startup_id=str(raw.get('startup_id',index)) if isinstance(raw,dict) else str(index),error=str(exc)))
            LOG.error('stage=startup_scan index=%d error=%s',index,exc)
    # Parse each Trace once, regardless of how many startup instances it
    # contains.  All per-startup windows below are in-memory projections.
    completed_records=completed_records or {}
    pending=[r for r in valid if startup_identity(r) not in completed_records]
    paths = sorted({str(Path(r['trace_path']).resolve()) for r in pending})
    windows_by_path={path:[] for path in paths}
    for row in pending:
        path=str(Path(row['trace_path']).resolve())
        stop=row.get('complete_us') or row['first_frame_us']+2_000_000
        windows_by_path[path].append((row['start_us'],stop))
    diagnostics.event('startup_trace','running')
    parse_progress = AnalysisProgress('startup_trace_progress',len(paths),on_progress=on_progress)
    facts_by_path, parsed, cache_hits = {},0,0
    def collect(path,facts,hit):
        nonlocal parsed,cache_hits
        if analysis_config is not None:facts['_startup_wait_config']=analysis_config
        facts_by_path[path]=facts
        parsed+=1
        cache_hits+=int(hit)
        parse_progress.advance()
    for path in list(paths):
        if path in (preloaded_facts or {}):
            collect(path,*preloaded_facts[path])
    paths=[path for path in paths if path not in facts_by_path]
    def parse_pending(path):
        identity=(((analysis_config or {}).get('source_contexts') or {}).get(path) or {}).get('file_identity')
        options=(dict(trace_streamer_config=analysis_config['trace_streamer'])
                 if (analysis_config or {}).get('trace_streamer') is not None else {})
        if identity:return _parse_cached(path,cache,windows_by_path[path],immutable_identity=identity,**options)
        return _parse_cached(path,cache,windows_by_path[path],**options)
    if workers==1 or len(paths)<2:
        invalid_paths=set()
        for path in paths:
            check_cancelled(cancelled)
            try:
                collect(path,*parse_pending(path))
            except Exception as exc:
                from .trace_validity import InvalidTraceError
                if isinstance(exc,InvalidTraceError):
                    invalid_paths.add(path);parse_progress.advance();continue
                errors.append(dict(trace_path=path,error=str(exc)))
                LOG.exception('stage=startup_trace path=%s status=failed',path)
                parse_progress.advance(failed=True)
    else:
        invalid_paths=set()
        # Facts stay in this process, rather than serializing a large Trace
        # back from each parser worker. Each task owns a separate source.
        with ThreadPoolExecutor(max_workers=min(workers,len(paths))) as pool:
            def parse_path(path):
                check_cancelled(cancelled)
                try:return path,parse_pending(path),None
                except Exception as exc:return path,None,exc
            for path,value,error in bounded_results(pool,parse_path,paths,workers):
                if error is None:collect(path,*value)
                else:
                    from .trace_validity import InvalidTraceError
                    if isinstance(error,InvalidTraceError):
                        invalid_paths.add(path);parse_progress.advance();continue
                    errors.append(dict(trace_path=path,error=str(error)))
                    LOG.error('stage=startup_trace path=%s status=failed error=%s',path,error)
                    parse_progress.advance(failed=True)
    target_rows=[row for row in valid if row['side']=='target']
    all_targets_invalid=bool(target_rows) and all(str(Path(row['trace_path']).resolve()) in invalid_paths for row in target_rows)
    valid=[row for row in valid if str(Path(row['trace_path']).resolve()) not in invalid_paths]
    from .startup_comparison import investigate_startup_pairs
    LOG.info('stage=startup_comparison status=running startup_count=%s',len(valid))
    pair_decisions=investigate_startup_pairs(valid,facts_by_path,cancelled=cancelled)
    LOG.info('stage=startup_comparison status=completed paired=%s unpaired=%s',
        sum(d['status']=='paired' for d in pair_decisions.values()),
        sum(d['status']!='paired' for d in pair_decisions.values()))
    described=[];errors_by_index={}
    def checkpoint_record(record,item):
        comparison=pair_decisions.get(startup_identity(record))
        if comparison is not None:item['startup_comparison']=comparison
        if on_record:on_record(record,item)
    diagnostics.event('startup_analysis','running')
    analysis_progress = AnalysisProgress('startup_analysis_progress',len(valid),on_progress=on_progress)
    for index,item,error in _describe_records(valid,facts_by_path,workers,
            completed_records=completed_records,on_record=checkpoint_record,cancelled=cancelled):
        check_cancelled(cancelled)
        row=valid[index]
        if item is not None:
            comparison=pair_decisions.get(startup_identity(row))
            if comparison is not None:
                item['startup_comparison']=comparison
            described.append((index,item))
            if not item['has_function_evidence']:
                LOG.warning('stage=startup_analysis startup=%s reason=NO_FUNCTION_EVIDENCE pid=%s trace=%s; timing metrics retained, function differences unavailable',
                            row['startup_id'],row['process_id'],row['trace_id'])
        elif error is not None:
            LOG.error('stage=startup_analysis startup=%s error=%s',row['startup_id'],error)
        analysis_progress.advance(failed=item is None)
        if error is not None:
            # Keep input order in persisted errors, independent of completion.
            errors_by_index[index]=dict(startup_id=row['startup_id'],error=error)
    described=[item for _,item in sorted(described,key=lambda pair:pair[0])]
    errors.extend(errors_by_index[index] for index in sorted(errors_by_index))
    diagnostics.event('startup_aggregation','running')
    result=analyze_startups(described)
    result.update(errors=errors,synthetic=synthetic,status='PARTIAL' if errors else 'PASS',
                  parsed_trace_count=parsed,cache_hits=cache_hits)
    if not any(r['side']=='target' for r in described) and not (not errors and
            (all_targets_invalid or (skipped_invalid_traces and not valid))):
        result['status']='FAIL'
        result['errors'].append(dict(startup_id='target',error='No target startup could be analyzed'))
    saved=compact_startup_result(result,None if preloaded_facts else cache.resolve())
    invalid_count=len(invalid_paths)+skipped_invalid_traces
    saved['invalid_traces']=invalid_count
    payload=json.dumps(saved,ensure_ascii=False,indent=2,allow_nan=False)
    html=render_startup_report(saved)
    from .trace_validity import annotate_report,save_notice
    html=annotate_report(html,invalid_count)
    check_cancelled(cancelled)
    with (publication_guard or nullcontext)():
        atomic_text(output/'analysis.json',payload)
        save_notice(output,invalid_count)
        from .output_branding import write_report
        report=write_report(output/'report.html',html,atomic_text)
    diagnostics.event('startup_report','completed')
    return dict(status=result['status'],report_path=str(report.resolve()),
                result_path=str((output/'analysis.json').resolve()),startup_count=len(described),
                finding_count=len(result['findings']),cache_hits=cache_hits,errors=errors)


def _describe_records(records,facts_by_path,workers,*,completed_records=None,on_record=None,cancelled=lambda:False):
    """Bound independent launches without copying or serializing Trace arrays."""
    from .startup_fact_view import StartupFactView
    pending=[];views={}
    for index,row in enumerate(records):
        check_cancelled(cancelled)
        prior=(completed_records or {}).get(startup_identity(row))
        if prior is not None:
            yield index,prior,None
            continue
        facts=facts_by_path.get(str(Path(row['trace_path']).resolve()))
        if facts is None:
            yield index,None,None
            continue
        # Presentation identifiers are read-only after indexing. Build once per
        # source before workers start; per-launch query caches remain private.
        if facts.get('slices') and '_startup_presentation_index' not in facts:
            from .startup_presentation import HarmonyPresentationIndex
            facts['_startup_presentation_index']=HarmonyPresentationIndex(facts)
        view=views.setdefault(id(facts),None)
        if view is None:view=views[id(facts)]=StartupFactView(facts)
        pending.append((index,row,view))

    def describe_record(record):
        index,row,view=record
        original=view.facts
        facts=view.for_startup(row)
        facts.pop('_startup_wait_query_cache',None)
        raw=original.get('_trace_snapshot')
        if raw is not None:
            private=dict(raw)
            for key in ('_query_hydration','_compact_query_records','_official_supply_columns','_explanation_state_index'):
                private.pop(key,None)
            # Share completed immutable numeric buffers, never a mutable cache
            # map or a SQLite connection between independent investigations.
            supply=raw.get('_official_supply_columns')
            if supply is not None:
                private['_official_supply_columns']=(supply[0],dict(supply[1]))
            private['_fact_query_index']=FactQueryIndex()
            facts['_trace_snapshot']=private
        started=perf_counter()
        check_cancelled(cancelled)
        try:item=describe_startup(row,facts)
        except ValueError as exc:return index,None,str(exc)
        check_cancelled(cancelled)
        if on_record:on_record(row,item)
        LOG.info('stage=startup_instance startup_id=%s elapsed_ms=%.1f queries=%s pruned=%s',
            row.get('startup_id'),(perf_counter()-started)*1000,
            item.get('wait_analysis',{}).get('queries'),
            item.get('wait_analysis',{}).get('pruning',{}).get('skipped_branches'))
        return index,item,None

    if workers==1 or len(pending)<2:
        for record in pending:yield describe_record(record)
    else:
        with ThreadPoolExecutor(max_workers=min(workers,len(pending))) as pool:
            yield from bounded_completed_results(pool,describe_record,pending,workers,
                check=lambda:check_cancelled(cancelled))
