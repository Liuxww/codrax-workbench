"""Best-effort local data tools for provider-free Trace analysis.

Tools are deliberately separate processes.  They receive only a request file
and return a result file; a missing, timed-out or malformed tool never changes
the selected jank detection mode or aborts Trace analysis.
"""
import json
import logging
from pathlib import Path
import subprocess
import sys
import hashlib
import math
from bisect import bisect_right
from collections import Counter
from time import perf_counter
from concurrent.futures import ThreadPoolExecutor

from .provider_jank import metrics as jank_metrics
from ..trace_clock import UNIX_MIN_US, epoch_bounds
from .case_identity import from_source


LOG = logging.getLogger(__name__)
SCHEMA = 'perfsage-local-tool/1'


def _records(payload, name):
    if name=='scope_catalog' and isinstance(payload,list):
        if any(not isinstance(row,dict) for row in payload):
            raise ValueError('scope_catalog: execution sequence must contain objects')
        return payload
    if not isinstance(payload, dict) or payload.get('schema') != SCHEMA:
        raise ValueError('%s: result.schema must be %s' % (name, SCHEMA))
    records = payload.get('records')
    if not isinstance(records, list) or any(not isinstance(row, dict) for row in records):
        raise ValueError('%s: result.records must be an array of objects' % name)
    return records


def _run_one(name, directory, request_path, output_dir, timeout_seconds, output_stem=None):
    script = directory / (name + '.py')
    if not script.is_file():
        return [], dict(status='not_installed', records=0)
    output_path = output_dir / ((output_stem or name) + '.json')
    if output_path.exists():
        output_path.unlink()
    try:
        process = subprocess.run(
            [sys.executable, str(script), '--request-json', str(request_path),
             '--result-json', str(output_path)],
            cwd=str(directory), capture_output=True, text=True,
            timeout=timeout_seconds, check=False)
        if process.returncode:
            raise RuntimeError('exit %d: %s' % (process.returncode, process.stderr[-1000:]))
        if not output_path.is_file():
            raise RuntimeError('result file was not created')
        records = _records(json.loads(output_path.read_text(encoding='utf-8-sig')), name)
        return records, dict(status='succeeded', records=len(records))
    except Exception as exc:
        LOG.warning('stage=local_tool tool=%s status=failed error=%s', name, exc)
        return [], dict(status='failed', records=0, error_type=type(exc).__name__, error=str(exc))


def _scope_rows(rows, source):
    output=[]
    for index,row in enumerate(rows):
        values={name:row.get(name) for name in ('test_case_name','execution_id','operation_name')}
        if any(value is None or str(value).strip()=='' for value in values.values()):
            raise ValueError('scope_catalog.records[%d]: case, execution and operation are required' % index)
        try:
            start=float(row['start_us']);end=float(row['end_us'])
        except (KeyError,TypeError,ValueError) as exc:
            raise ValueError('scope_catalog.records[%d]: start_us/end_us required' % index) from exc
        if not math.isfinite(start) or not math.isfinite(end) or end<=start:
            raise ValueError('scope_catalog.records[%d]: invalid time interval' % index)
        output.append(dict(side=source['side'],data_directory=source['data_directory'],
            start_us=start,end_us=end,
            test_case_name=str(values['test_case_name']).strip(),
            test_case_execution_id=str(values['execution_id']).strip(),
            operation_name=str(values['operation_name']).strip()))
        source_id=row.get('source_id') or source.get('source_id')
        if source_id is not None:output[-1]['source_id']=source_id
        domain=row.get('time_domain', 'unix' if start>=UNIX_MIN_US else 'trace')
        if domain not in ('trace','unix'):
            raise ValueError('scope_catalog.records[%d]: time_domain must be trace or unix' % index)
        output[-1]['time_domain']=domain
    return output


def _ordered_scopes(rows):
    ordinal={}
    for row in sorted(rows,key=lambda item:(item['side'],item['test_case_name'],
                                              item['test_case_execution_id'],item['start_us'])):
        group=(row['side'],row.get('data_directory'),row['test_case_name'],row['test_case_execution_id'])
        occurrences=ordinal.setdefault(group,{})
        # Repeated human actions (e.g. three scrolls) are distinct operations.
        # Duplicate catalog rows for the same interval retain the same index.
        identity=(row['start_us'],row['end_us'],row['operation_name'])
        row['operation_index']=occurrences.setdefault(identity,len(occurrences)+1)
    return rows


def directory_scopes(rows,sources):
    """Only exact locator identities may authorize official test scopes."""
    by_case={}
    for source in sources:
        identity=from_source(source)
        if identity:
            key=(source['side'],identity['test_case_name'],identity['test_case_execution_id'])
            by_case.setdefault(key,[]).append(source)
    return [row for row in rows if any(_source_matches(row,source) for source in
        by_case.get((row['side'],row.get('test_case_name'),row.get('test_case_execution_id')),[]))]


def _collect_scope_job(context,directory,request,output_dir,timeout_seconds,stem):
    """Validate one optional stepinfo adapter result; progress is aggregate."""
    rows,status=_run_one('scope_catalog',directory,request,output_dir,timeout_seconds,stem)
    if rows:
        try:rows=_scope_rows(rows,context)
        except Exception as exc:
            LOG.warning('stage=local_tool tool=scope_catalog status=failed data_directory=%s error=%s',
                        context['data_directory'],exc)
            rows=[]
            status=dict(status='failed',records=0,error_type=type(exc).__name__,error=str(exc))
    return rows,status


def collect(run_dir, sources, mode, tool_dir=None, timeout_seconds=120, *, prepared=None,workers=None):
    """Run installed import tools; return validated optional facts and status."""
    directory = (Path(tool_dir) if tool_dir else
                 Path(__file__).resolve().parents[3] / 'local_tools').resolve()
    output_dir = Path(run_dir) / 'local-tools'
    output_dir.mkdir(parents=True, exist_ok=True)
    request_path = output_dir / 'request.json'
    request_path.write_text(json.dumps(dict(schema=SCHEMA, jank_mode=mode,
        sources=[dict(source_id=row['source_id'], side=row['side'], trace_path=row['path'],
                      trace_id=Path(row['path']).name, sha256=row.get('sha256'))
                 for row in sources]), ensure_ascii=False, indent=2), encoding='utf-8')
    facts = dict(scopes=[], jank=[], status={})
    scope_sources=[source for source in sources if source.get('status','observed') in ('observed','discovered')]
    scope_groups={}
    for source in scope_sources:
        root=str(Path((source.get('data_directory') if source.get('prepared_source_id') or source.get('business_identity_required') else None) or
                      source.get('case_directory') or source.get('data_directory') or Path(source['path']).parent).resolve())
        scope_groups.setdefault((source['side'],root),[]).append(source)
    scope_jobs=[]
    reused=[]
    ready={(row['side'],str(Path(row['data_directory']).resolve())) for row in
           (prepared or {}).get('coverage',[]) if row.get('status','succeeded')=='succeeded'}
    selected={(side,root) for side,root in scope_groups if (side,root) in ready}
    facts['scopes']=[dict(row) for row in (prepared or {}).get('scopes',[])
                     if (row['side'],str(Path(row['data_directory']).resolve())) in selected]
    aliases={(source['side'],str(Path(source.get('data_directory') or Path(source['path']).parent).resolve()),
              source.get('prepared_source_id')):source['source_id'] for source in scope_sources
             if source.get('prepared_source_id')}
    current={(source['side'],str(Path(source.get('data_directory') or Path(source['path']).parent).resolve()),
              source['source_id']) for source in scope_sources}
    for row in facts['scopes']:
        if row.get('source_id'):
            key=(row['side'],str(Path(row['data_directory']).resolve()),row['source_id'])
            if key in aliases:row['source_id']=aliases[key]
            elif key in current:row.pop('_unresolved_source',None)
            else:row['_unresolved_source']=True
    for index,((side,root),group) in enumerate(scope_groups.items()):
        if (side,root) in ready:
            reused.append(dict(data_directory=root,side=side,status='succeeded',prepared=True))
            continue
        if all('operation_files' in source and not source['operation_files'] for source in group):continue
        context=dict(side=side,data_directory=root)
        scope_request=output_dir/('scope-request-%d.json' % index)
        scope_request.write_text(json.dumps(dict(schema=SCHEMA,jank_mode=mode,
            data_directory=root,side=side,
            **({'operation_files':list(dict.fromkeys(path for source in group for path in source.get('operation_files',[])))} if any('operation_files' in source for source in group) else {}),
            sources=[dict(source_id=source['source_id'],side=source['side'],
                          trace_path=source['path'],trace_id=Path(source['path']).name,
                          sha256=source.get('sha256')) for source in group]),ensure_ascii=False,indent=2),encoding='utf-8')
        scope_jobs.append((context,scope_request,'scope_catalog-%d' % index))
    sequence_started=perf_counter()
    LOG.warning('stage=operation_sequence tool=scope_catalog status=running jobs=%d sources=%d message=从stepinfo生成操作序列',
                len(scope_jobs),len(scope_sources))
    capacity=min(max(1,int(workers)) if workers is not None else max(1,len(scope_jobs)+(mode=='external')),
                 max(1,len(scope_jobs)+(mode=='external')))
    with ThreadPoolExecutor(max_workers=capacity) as pool:
        scope_futures=[pool.submit(_collect_scope_job,context,directory,scope_request,
            output_dir,timeout_seconds,stem) for context,scope_request,stem in scope_jobs]
        jank_future=(pool.submit(_run_one,'external_jank',directory,request_path,
            output_dir,timeout_seconds) if mode=='external' else None)
        scope_results=[future.result() for future in scope_futures]
        jank_result=jank_future.result() if jank_future else None
    per_source=list(reused)
    for (source,_,_), (rows,status) in zip(scope_jobs,scope_results):
        facts['scopes'].extend(rows)
        per_source.append(dict(data_directory=source['data_directory'],side=source['side'],**status))
    states={item['status'] for item in per_source}
    aggregate=('not_installed' if not per_source or states=={'not_installed'} else
               'succeeded' if states=={'succeeded'} else
               'failed' if states=={'failed'} else 'partial')
    facts['scopes']=_ordered_scopes(facts['scopes'])
    raw_count=len(facts['scopes'])
    if scope_sources and all(source.get('business_identity_required') for source in scope_sources):
        facts['scopes']=directory_scopes(facts['scopes'],scope_sources)
    facts['status']['scope_catalog']=dict(status=aggregate,records=len(facts['scopes']),
        sources=per_source,raw_records=raw_count,filtered_records=raw_count-len(facts['scopes']),
        operation_files=len({path for source in scope_sources for path in source.get('operation_files',[])}),
        reused_directories=len(reused),time_domains=dict(Counter(row.get('time_domain','trace') for row in facts['scopes'])))
    LOG.warning('stage=operation_catalog raw_records=%d retained_records=%d filtered_records=%d operation_files=%d '
                'reused_directories=%d queried_directories=%d time_domains=%s',raw_count,len(facts['scopes']),
                raw_count-len(facts['scopes']),facts['status']['scope_catalog']['operation_files'],len(reused),
                len(scope_jobs),json.dumps(facts['status']['scope_catalog']['time_domains'],sort_keys=True))
    LOG.warning('stage=operation_sequence tool=scope_catalog status=%s jobs=%d succeeded=%d failed=%d not_installed=%d operations=%d target_operations=%d baseline_operations=%d elapsed_ms=%.3f',
                aggregate,len(scope_jobs),sum(item['status']=='succeeded' for item in per_source),
                sum(item['status']=='failed' for item in per_source),
                sum(item['status']=='not_installed' for item in per_source),len(facts['scopes']),
                sum(row['side']=='target' for row in facts['scopes']),
                sum(row['side']=='baseline' for row in facts['scopes']),
                (perf_counter()-sequence_started)*1000)
    if jank_result is None:
        facts['status']['external_jank']=dict(status='not_applicable',records=0)
    else:
        rows,status=jank_result
        facts['status']['external_jank']=status
        if rows:
            try:
                facts['jank']=jank_metrics(rows)
            except Exception as exc:
                LOG.warning('stage=local_tool tool=external_jank status=failed error=%s',exc)
                facts['status']['external_jank']=dict(status='failed',records=0,
                    error_type=type(exc).__name__,error=str(exc))
    return facts


def io_converter_config(tool_dir=None):
    """Auto-discover the optional file-map tool using the existing IO protocol."""
    directory = (Path(tool_dir) if tool_dir else
                 Path(__file__).resolve().parents[3] / 'local_tools').resolve()
    script = directory / 'io_file_map.py'
    if not script.is_file():
        return None
    digest = hashlib.sha256(script.read_bytes()).hexdigest()[:16]
    return dict(enabled=True, executable=sys.executable, cwd=str(directory),
                mode='directory_map',
                semantic_version='local-io-file-map/' + digest,
                timeout_seconds=120, cache=False,
                args=[str(script), '--request-json', '{request_json}',
                      '--result-json', '{output_json}'])


_UNSET_IDENTITY = object()


def _source_matches(record, source, *, identity=_UNSET_IDENTITY, root=None):
    if record.get('_unresolved_source'):
        return False
    if identity is _UNSET_IDENTITY:identity=from_source(source)
    if source.get('business_identity_required') and not identity:return False
    if identity:
        if record.get('side')!=source.get('side'):return False
        if record.get('data_directory') and source.get('data_directory'):
            if Path(record['data_directory']).resolve()!=Path(source['data_directory']).resolve():return False
        if (str(record.get('test_case_name') or '').strip(),
            str(record.get('test_case_execution_id') or record.get('execution_id') or '').strip()) != (
                identity['test_case_name'],identity['test_case_execution_id']):return False
        return record.get('source_id') is None or record['source_id']==source.get('source_id')
    if record.get('source_id') is not None:
        return record['source_id']==source.get('source_id')
    if record.get('data_directory'):
        if root is None:
            root=Path(source.get('case_directory') or source.get('data_directory') or Path(source.get('path','')).parent).resolve()
        return record.get('side')==source.get('side') and Path(record['data_directory']).resolve()==root
    if record.get('side') != source.get('side'):
        return False
    locator = str(record.get('trace_path') or record.get('trace_id') or '')
    return locator in (source.get('path'), source.get('source_id'),
                       Path(source.get('path', '')).name)


def _index_scope_records(by_id, records):
    """Narrow source candidates once; retain the shared identity decision/order."""
    identities={key:from_source(source) for key,source in by_id.items()}
    by_case={};by_directory={};by_locator={};roots={}
    ordinal={key:index for index,key in enumerate(by_id)}
    for key,source in by_id.items():
        identity=identities[key]
        if identity:
            group=(source.get('side'),identity['test_case_name'],identity['test_case_execution_id'])
            by_case.setdefault(group,[]).append(key)
        elif not source.get('business_identity_required'):
            root=Path(source.get('case_directory') or source.get('data_directory') or Path(source.get('path','')).parent).resolve()
            roots[key]=root
            by_directory.setdefault((source.get('side'),root),[]).append(key)
            for locator in set((source.get('path'),source.get('source_id'),Path(source.get('path','')).name)):
                by_locator.setdefault((source.get('side'),locator),[]).append(key)
    output={key:[] for key in by_id}
    for record in records:
        if record.get('_unresolved_source'):continue
        explicit=record.get('source_id')
        if explicit in by_id:
            candidates=[explicit]
        elif explicit is not None:
            candidates=[]
        else:
            group=(record.get('side'),str(record.get('test_case_name') or '').strip(),
                   str(record.get('test_case_execution_id') or record.get('execution_id') or '').strip())
            candidates=list(by_case.get(group,()))
            if record.get('data_directory'):
                candidates.extend(by_directory.get((record.get('side'),Path(record['data_directory']).resolve()),()))
            else:
                locator=str(record.get('trace_path') or record.get('trace_id') or '')
                candidates.extend(by_locator.get((record.get('side'),locator),()))
            candidates.sort(key=ordinal.__getitem__)
        for key in candidates:
            if _source_matches(record,by_id[key],identity=identities[key],root=roots.get(key)):
                output[key].append(record)
    return output,identities


def _disjoint_scope_index(rows):
    """Fast path for validated, single-clock, non-overlapping operations only."""
    if len(rows)<8:return None
    entries=[];domains=set()
    for row in rows:
        try:
            start,end=float(row['start_us']),float(row['end_us'])
            domain=row.get('time_domain','unix' if start>=UNIX_MIN_US else 'trace')
        except (KeyError,TypeError,ValueError):return None
        if domain not in ('trace','unix') or not math.isfinite(start) or not math.isfinite(end) or end<=start:
            return None
        entries.append((start,end,row));domains.add(domain)
    if len(domains)!=1:return None
    entries.sort(key=lambda item:item[0])
    if any(left[1]>right[0] for left,right in zip(entries,entries[1:])):return None
    return domains.pop(),[item[0] for item in entries],entries


def _scope_rows_near(index,rows,left,right):
    if not math.isfinite(left) or not math.isfinite(right):return rows
    domain,starts,entries=index
    position=bisect_right(starts,left)-1
    candidate=entries[position][2] if position>=0 and left<entries[position][1] else None
    # Even an unmatched Unix catalog must retain clock/estimate diagnostics.
    if domain=='unix':
        return [rows[0]] if candidate is None or candidate is rows[0] else [rows[0],candidate]
    return [candidate] if candidate is not None else []


def apply_scopes(observations, sources, records, *, include_bounds=False):
    """Attach the narrowest covering operation/case interval to observations."""
    by_id = {row['source_id']: row for row in sources}
    by_source,identities = _index_scope_records(by_id,records)
    interval_indexes={key:_disjoint_scope_index(rows) for key,rows in by_source.items()}
    fields = ('application_name', 'test_case_name', 'test_case_execution_id',
              'operation_name', 'operation_index', 'operation_type')
    counts=Counter();source_counts={};source_times={};source_wall_times={}
    diagnose=any(row.get('business_identity_required') or row.get('operation_files') for row in sources)
    def diagnostic(observation,reason,**detail):
        counts[reason]+=1
        key=observation.get('source_id')
        source_counts.setdefault(key,Counter())[reason]+=1
        if observation.get('start_ns') is not None:
            source_times.setdefault(key,(observation['start_ns'],observation.get('end_ns',observation['start_ns'])))
        if diagnose:
            observation['operation_alignment']=dict(status='matched' if reason=='matched' else 'unmatched',
                                                    reason=reason,**detail)
    for observation in observations:
        source = by_id.get(observation.get('source_id'))
        if source is None:
            diagnostic(observation,'source_unavailable')
            continue
        if source.get('business_identity_required'):
            identity=identities[source['source_id']]
            scope=observation.setdefault('scope',{})
            for field in ('test_case_name','test_case_execution_id','operation_name','operation_index','operation_type',
                          'operation_start_us','operation_end_us'):
                scope.pop(field,None)
            if identity:
                scope.update({key:identity[key] for key in ('test_case_name','test_case_execution_id')})
            else:
                diagnostic(observation,'case_identity_unavailable')
                continue
        start = observation.get('start_ns')
        if start is None:
            diagnostic(observation,'frame_time_unavailable')
            continue
        timestamp_us = float(start) / 1000
        end_us=float(observation.get('end_ns',start))/1000
        candidates = []
        absolute_bounds=None
        clock_checked=False
        estimated=None
        alignment=source.get('clock_alignment') or {}
        scope_rows=by_source.get(observation.get('source_id'), ())
        if not scope_rows:
            diagnostic(observation,'operation_catalog_empty' if not records else 'operation_source_mismatch')
            continue
        missing_reason='frame_outside_operation_intervals'
        interval_index=interval_indexes.get(observation.get('source_id'))
        if interval_index:
            left,right=timestamp_us,end_us
            if interval_index[0]=='unix':
                try:
                    absolute_bounds=epoch_bounds(start,observation.get('end_ns',start),alignment)
                    if absolute_bounds is None:
                        missing_reason='clock_anchor_unavailable'
                        estimated=epoch_bounds(start,observation.get('end_ns',start),alignment,allow_estimate=True)
                    clock_checked=True
                    bounds=absolute_bounds if absolute_bounds is not None else estimated
                    if bounds is not None:left,right=bounds[0]//1000,(bounds[1]+999)//1000
                    else:left=right=float('nan')
                except (KeyError,TypeError,ValueError):
                    interval_index=None
            if interval_index:scope_rows=_scope_rows_near(interval_index,scope_rows,left,right)
        for row in scope_rows:
            try:
                domain=row.get('time_domain','unix' if float(row['start_us'])>=UNIX_MIN_US else 'trace')
                if domain not in ('unix','trace'):continue
                left,right=timestamp_us,end_us
                if domain=='unix':
                    if not clock_checked:
                        absolute_bounds=epoch_bounds(start,observation.get('end_ns',start),alignment)
                        if absolute_bounds is None:
                            estimated=epoch_bounds(start,observation.get('end_ns',start),alignment,allow_estimate=True)
                        clock_checked=True
                    if absolute_bounds is None:
                        missing_reason='clock_anchor_unavailable'
                        observation['scope_alignment']=dict(status=alignment.get('status','wall_clock_anchor_missing'),
                            origin=alignment.get('origin'),capture_start_delay_ns=alignment.get('capture_start_delay_ns'))
                        if estimated is not None:
                            left_ns,right_ns=estimated
                            observation['estimated_unix_start_us']=left_ns//1000
                            observation['estimated_unix_end_us']=(right_ns+999)//1000
                            if (float(row['start_us'])<=left_ns//1000<float(row['end_us']) and
                                    (right_ns+999)//1000<=float(row['end_us'])):
                                candidate={field:row[field] for field in fields if row.get(field) not in (None,'')}
                                candidate['status']='estimated_first_event'
                                if candidate not in observation.setdefault('scope_candidates',[]):
                                    observation['scope_candidates'].append(candidate)
                        continue
                    left,right=absolute_bounds[0]//1000,(absolute_bounds[1]+999)//1000
                    observation['scope_alignment']=dict(status='aligned',origin=alignment.get('origin'),
                        uncertainty_us=alignment.get('uncertainty_ns',0)/1000)
                if float(row['start_us']) <= left < float(row['end_us']) and right<=float(row['end_us']):
                    candidates.append(row)
                elif float(row['start_us'])<=left<float(row['end_us']) and right>float(row['end_us']):
                    missing_reason='frame_crosses_operation_boundary'
                    if domain=='unix' and alignment.get('uncertainty_ns',0)>0:
                        exact_end=(int(observation.get('end_ns',start))+int(alignment['offset_ns']))/1000
                        if exact_end<=float(row['end_us']):missing_reason='clock_uncertainty_exceeds_operation'
            except (KeyError, TypeError, ValueError):
                missing_reason='invalid_clock_or_operation'
                continue
        if absolute_bounds is not None:source_wall_times.setdefault(source['source_id'],absolute_bounds)
        if not candidates:
            diagnostic(observation,missing_reason,clock_status=alignment.get('status','wall_clock_anchor_missing'))
            continue
        candidates.sort(key=lambda row: (float(row['end_us']) - float(row['start_us']),
                                         -float(row['start_us'])))
        best=candidates[0]
        ties=[row for row in candidates if (row['start_us'],row['end_us'])==(best['start_us'],best['end_us'])]
        if len({tuple(row.get(field) for field in fields) for row in ties})>1:
            diagnostic(observation,'ambiguous_operation',candidates=len(ties))
            continue
        scope = observation.setdefault('scope', {})
        if include_bounds:
            # Keep the chart in Trace coordinates even for wall-clock catalogs.
            domain=best.get('time_domain','unix' if float(best['start_us'])>=UNIX_MIN_US else 'trace')
            offset=timestamp_us-absolute_bounds[0]/1000 if domain=='unix' and absolute_bounds else 0
            scope['operation_start_us']=float(best['start_us'])+offset
            scope['operation_end_us']=float(best['end_us'])+offset
        for field in fields:
            value = candidates[0].get(field)
            if value not in (None, ''):
                scope[field] = value
        if scope.get('application_name') and not scope.get('application'):
            scope['application'] = scope['application_name']
        diagnostic(observation,'matched' if scope.get('operation_name') else 'operation_name_unavailable',
                   time_domain=best.get('time_domain','unix' if float(best['start_us'])>=UNIX_MIN_US else 'trace'))
    LOG.warning('stage=operation_alignment observations=%d sources=%d catalog_records=%d sources_with_scopes=%d '
                'matched=%d unmatched=%d reasons=%s',len(observations),len(sources),len(records),
                sum(bool(rows) for rows in by_source.values()),counts['matched'],
                len(observations)-counts['matched'],json.dumps(dict(counts),sort_keys=True))
    for key,reasons in source_counts.items():
        source=by_id.get(key) or {};identity=identities.get(key) or {}
        alignment=source.get('clock_alignment') or {};rows=by_source.get(key,[])
        preview=source_wall_times.get(key)
        ranges={}
        for row in rows:
            try:
                left,right=float(row['start_us']),float(row['end_us'])
                if not math.isfinite(left) or not math.isfinite(right) or right<=left:continue
                domain=row.get('time_domain','unix' if left>=UNIX_MIN_US else 'trace')
                old=ranges.get(domain,[left,right]);ranges[domain]=[min(left,old[0]),max(right,old[1])]
            except (KeyError,TypeError,ValueError):continue
        LOG.warning('stage=operation_alignment_execution source_id=%s side=%s case=%s execution=%s '
            'observations=%d matched=%d catalog_records=%d reasons=%s clock_status=%s clock_origin=%s '
            'first_observation_trace_ns=%s first_observation_unix_ns=%s operation_ranges=%s',
            key,source.get('side'),identity.get('test_case_name'),identity.get('test_case_execution_id'),
            sum(reasons.values()),reasons['matched'],len(rows),json.dumps(dict(reasons),sort_keys=True),
            alignment.get('status'),alignment.get('origin'),source_times.get(key),preview,
            json.dumps(ranges,sort_keys=True))
    return observations
