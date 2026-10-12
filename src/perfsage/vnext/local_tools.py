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


def collect(run_dir, sources, mode, tool_dir=None, timeout_seconds=120):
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
        root=str(Path(source.get('case_directory') or source.get('data_directory') or Path(source['path']).parent).resolve())
        scope_groups.setdefault((source['side'],root),[]).append(source)
    scope_jobs=[]
    for index,((side,root),group) in enumerate(scope_groups.items()):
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
    with ThreadPoolExecutor(max_workers=min(8,max(1,len(scope_jobs)+(mode=='external')))) as pool:
        scope_futures=[pool.submit(_collect_scope_job,context,directory,scope_request,
            output_dir,timeout_seconds,stem) for context,scope_request,stem in scope_jobs]
        jank_future=(pool.submit(_run_one,'external_jank',directory,request_path,
            output_dir,timeout_seconds) if mode=='external' else None)
        scope_results=[future.result() for future in scope_futures]
        jank_result=jank_future.result() if jank_future else None
    per_source=[]
    for (source,_,_), (rows,status) in zip(scope_jobs,scope_results):
        facts['scopes'].extend(rows)
        per_source.append(dict(data_directory=source['data_directory'],side=source['side'],**status))
    states={item['status'] for item in per_source}
    aggregate=('not_installed' if not per_source or states=={'not_installed'} else
               'succeeded' if states=={'succeeded'} else
               'failed' if states=={'failed'} else 'partial')
    facts['scopes']=_ordered_scopes(facts['scopes'])
    facts['status']['scope_catalog']=dict(status=aggregate,records=len(facts['scopes']),
                                          sources=per_source)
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


def _source_matches(record, source):
    if record.get('_unresolved_source'):
        return False
    identity=from_source(source)
    if identity:
        if record.get('side')!=source.get('side'):return False
        if (str(record.get('test_case_name') or '').strip(),
            str(record.get('test_case_execution_id') or record.get('execution_id') or '').strip()) != (
                identity['test_case_name'],identity['test_case_execution_id']):return False
        return record.get('source_id') is None or record['source_id']==source.get('source_id')
    if record.get('source_id') is not None:
        return record['source_id']==source.get('source_id')
    if record.get('data_directory'):
        root=Path(source.get('case_directory') or source.get('data_directory') or Path(source.get('path','')).parent).resolve()
        return record.get('side')==source.get('side') and Path(record['data_directory']).resolve()==root
    if record.get('side') != source.get('side'):
        return False
    locator = str(record.get('trace_path') or record.get('trace_id') or '')
    return locator in (source.get('path'), source.get('source_id'),
                       Path(source.get('path', '')).name)


def apply_scopes(observations, sources, records, *, include_bounds=False):
    """Attach the narrowest covering operation/case interval to observations."""
    by_id = {row['source_id']: row for row in sources}
    by_source = {identity: [] for identity in by_id}
    for record in records:
        if record.get('source_id') in by_source:
            source=by_id[record['source_id']]
            if _source_matches(record,source):by_source[record['source_id']].append(record)
        elif not record.get('_unresolved_source'):
            for identity, source in by_id.items():
                if _source_matches(record, source):
                    by_source[identity].append(record)
    fields = ('application_name', 'test_case_name', 'test_case_execution_id',
              'operation_name', 'operation_index', 'operation_type')
    for observation in observations:
        source = by_id.get(observation.get('source_id'))
        if source is None:
            continue
        start = observation.get('start_ns')
        if start is None:
            continue
        timestamp_us = float(start) / 1000
        end_us=float(observation.get('end_ns',start))/1000
        candidates = []
        absolute_bounds=None
        alignment=source.get('clock_alignment') or {}
        for row in by_source.get(observation.get('source_id'), ()):
            try:
                domain=row.get('time_domain','unix' if float(row['start_us'])>=UNIX_MIN_US else 'trace')
                if domain not in ('unix','trace'):continue
                left,right=timestamp_us,end_us
                if domain=='unix':
                    absolute_bounds=epoch_bounds(start,observation.get('end_ns',start),alignment)
                    if absolute_bounds is None:
                        observation['scope_alignment']=dict(status=alignment.get('status','wall_clock_anchor_missing'),
                            origin=alignment.get('origin'),capture_start_delay_ns=alignment.get('capture_start_delay_ns'))
                        estimated=epoch_bounds(start,observation.get('end_ns',start),alignment,allow_estimate=True)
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
            except (KeyError, TypeError, ValueError):
                continue
        if not candidates:
            continue
        candidates.sort(key=lambda row: (float(row['end_us']) - float(row['start_us']),
                                         -float(row['start_us'])))
        best=candidates[0]
        ties=[row for row in candidates if (row['start_us'],row['end_us'])==(best['start_us'],best['end_us'])]
        if len({tuple(row.get(field) for field in fields) for row in ties})>1:continue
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
    return observations
