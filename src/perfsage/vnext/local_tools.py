"""Shared input or saved-result helpers; native units own analysis decisions."""

import json

import logging

from pathlib import Path

import subprocess

import sys

import hashlib

import math

from collections import Counter, defaultdict
from functools import cache
from typing import NamedTuple

from time import perf_counter

from concurrent.futures import ThreadPoolExecutor, TimeoutError

from .provider_jank import metrics as jank_metrics

from ..trace_clock import UNIX_MIN_US

from .case_identity import from_source

LOG = logging.getLogger(__name__)


SCHEMA = 'perfsage-local-tool/1'


def _directory(path):
    return Path(path).resolve()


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
            operation_name=str(values['operation_name']).rstrip()))
        ordinal=row.get('operation_index')
        if ordinal is not None:
            if not str(ordinal).isdecimal():
                raise ValueError('scope_catalog.records[%d]: invalid operation_index' % index)
            output[-1]['operation_index']=int(ordinal)
        source_id=row.get('source_id') or source.get('source_id')
        if source_id is not None:output[-1]['source_id']=source_id
        domain=row.get('time_domain', 'unix' if start>=UNIX_MIN_US else 'trace')
        if domain not in ('trace','unix'):
            raise ValueError('scope_catalog.records[%d]: time_domain must be trace or unix' % index)
        output[-1]['time_domain']=domain
    return output


def _ordered_scopes(rows):
    ordinal={}
    last={}
    for row in sorted(rows,key=lambda item:(item['side'],item['test_case_name'],
                                              item['test_case_execution_id'],item['start_us'])):
        group=(row['side'],row.get('data_directory'),row['test_case_name'],row['test_case_execution_id'])
        occurrences=ordinal.setdefault(group,{})
        # Repeated human actions (e.g. three scrolls) are distinct operations.
        # Duplicate catalog rows for the same interval retain the same index.
        identity=(row['start_us'],row['end_us'],row['operation_name'])
        if 'operation_index' not in row:
            row['operation_index']=occurrences.get(identity,last.get(group,0)+1)
        occurrences[identity]=row['operation_index']
        last[group]=max(last.get(group,0),row['operation_index'])
    return rows


def directory_scopes(rows,sources,*,resolve=None):
    """Only exact locator identities may authorize official test scopes."""
    if resolve is None:resolve=cache(_directory)
    by_case={}
    for source in sources:
        identity=from_source(source)
        if identity:
            key=(source['side'],identity['test_case_name'],identity['test_case_execution_id'])
            by_case.setdefault(key,[]).append(source)
    return [row for row in rows if any(_source_matches(row,source,resolve=resolve) for source in
        by_case.get((row['side'],row.get('test_case_name'),row.get('test_case_execution_id')),[]))]


class _DeclaredSteps(NamedTuple):
    groups: dict
    original: list | dict


def _declared_steps(path, digest):
    """Read a registered self-describing StepInfo file once, without running input code."""
    data = Path(path).read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError('registered StepInfo content changed')
    try:
        payload = json.loads(data.decode('utf-8-sig'))
    except (UnicodeError, json.JSONDecodeError):
        return None
    original = payload
    if isinstance(payload, dict) and 'execution_id' in payload:
        payload = [payload]
    if isinstance(payload, dict) and payload.get('schema') != SCHEMA:
        return None
    if not isinstance(payload, (dict, list)):
        return None
    records = _records(payload, 'scope_catalog')
    groups = defaultdict(list)
    for row in records:
        # No clock inference or case/execution substitution for standalone data.
        if 'time_domain' not in row or not all(isinstance(row.get(k), str) and row[k].strip()
                                               for k in ('test_case_name','execution_id','operation_name')):
            return None
        groups[row['test_case_name'],row['execution_id']].append(row)
    # Keep the original row order for the copied-timeline check. Grouping
    # alone loses interleaved executions with whitespace-normalized IDs.
    return _DeclaredSteps(groups, original) if groups else None


def _declared_scopes(group, context, files, locators, catalogs):
    """Only admit records for this exact selection, with optional capture binding."""
    rows = []
    for path in files:
        catalog = catalogs.get(path)
        if catalog is None:
            return [], dict(status='not_installed', records=0, reason='external_adapter_required')
        if isinstance(catalog, str):
            return [], dict(status='failed', records=0, reason='stepinfo_read_failed',
                            error_type=catalog)
        owners = defaultdict(list)
        for source in group:
            locator = locators.get(source['source_id'])
            if locator and path in source.get('operation_files', ()):
                owners[locator['test_case_name'],locator['execution_id']].append(source)
        for key, sources in owners.items():
            for row in catalog.groups.get(key, ()):
                if row.get('side', context['side']) != context['side']:
                    continue
                if 'name' in row or 'source_id' in row:
                    captures = [s['source_id'] for s in sources
                        if ('name' not in row or row['name'] == Path(s['path']).name)
                        and ('source_id' not in row or row['source_id'] == s['source_id'])]
                    if len(captures) != 1:
                        continue
                    row = dict(row, source_id=captures[0])
                rows.append(row)
    if not rows:
        return [], dict(status='failed', records=0, reason='stepinfo_identity_mismatch')
    try:
        scopes = _scope_rows(rows, context)
    except ValueError as error:
        return [], dict(status='failed', records=0, reason='invalid_stepinfo_record', error=str(error))
    for scope in scopes:
        scope['catalog_origin'] = 'declared_stepinfo/1'
    return scopes, dict(status='succeeded', records=len(scopes), origin='declared_stepinfo/1')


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


def _copied_catalogs(rows, operation_files):
    """Detect a shared file's absolute timeline returned verbatim for multiple executions."""
    timelines = defaultdict(set)
    for row in rows:
        key = row['side'], row['data_directory'], row['test_case_name'], row['test_case_execution_id']
        if operation_files.get(key):
            timelines[key].add((row.get('time_domain', 'trace'), row['start_us'], row['end_us'], row['operation_name']))
    claims = defaultdict(set)
    for key, timeline in timelines.items():
        if len(timeline) > 1 and all(row[0] == 'unix' for row in timeline):
            for path in operation_files[key]:
                claims[(key[0], key[2], path, frozenset(timeline))].add(key)
    copied = defaultdict(set)
    for (_, _, path, _), copies in claims.items():
        if len({key[3] for key in copies}) > 1:
            for key in copies:
                copied[key].add(path)
    return copied


def _recover_copied_catalogs(copied, catalogs):
    """Recover only original JSON records that carry their own execution ID."""
    by_file = defaultdict(list)
    for key, paths in copied.items():
        if len(paths) == 1:
            by_file[next(iter(paths))].append(key)
    recovered = {}
    for path, keys in by_file.items():
        try:
            catalog = catalogs.get(path)
            original = (catalog.original if isinstance(catalog, _DeclaredSteps) else
                        json.loads(Path(path).read_text(encoding='utf-8-sig')))
            records = _records(original, 'scope_catalog')
            for side, directory, case, execution in keys:
                owned = [row for row in records if str(row.get('test_case_name', '')).strip() == case
                         and str(row.get('execution_id', '')).strip() == execution]
                if owned:
                    recovered[side, directory, case, execution] = _scope_rows(owned,
                        dict(side=side, data_directory=directory))
        except (OSError, ValueError) as error:
            LOG.info('stage=operation_catalog status=original_execution_records_unavailable error_type=%s', type(error).__name__)
    return recovered


def collect(run_dir, sources, mode, tool_dir=None, timeout_seconds=120, *, prepared=None,workers=None,on_progress=None,
            stepinfo_digests=None):
    """Run installed import tools; return validated optional facts and status."""
    directory = (Path(tool_dir) if tool_dir else
                 Path(__file__).resolve().parents[3] / 'local_tools').resolve()
    if prepared and not stepinfo_digests and not (directory/'scope_catalog.py').is_file():
        stepinfo_digests=prepared.get('stepinfo_digests')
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
    operation_files = defaultdict(set)
    scope_locators = {}
    # One catalogue pass can bind thousands of captures to the same share.
    # Scope this lookup to the pass, never to input validation or a later run.
    resolve = cache(_directory)
    for source in scope_sources:
        root=str(resolve((source.get('data_directory') if source.get('prepared_source_id') or source.get('business_identity_required') else None) or
                         source.get('case_directory') or source.get('data_directory') or Path(source['path']).parent))
        scope_groups.setdefault((source['side'],root),[]).append(source)
        identity = from_source(source)
        if identity:
            case, execution = identity['test_case_name'], identity['test_case_execution_id']
            scope_locators[source['source_id']] = dict(test_case_name=case, execution_id=execution)
            operation_files[source['side'], root, case, execution].update(source.get('operation_files', ()))
    scope_jobs=[]
    reused=[]
    declared=[]
    catalogs={}
    ready={(row['side'],str(resolve(row['data_directory']))) for row in
           (prepared or {}).get('coverage',[]) if row.get('status','succeeded')=='succeeded'}
    selected={(side,root) for side,root in scope_groups if (side,root) in ready}
    facts['scopes']=[dict(row) for row in (prepared or {}).get('scopes',[])
                     if (row['side'],str(resolve(row['data_directory']))) in selected]
    aliases={(source['side'],str(resolve(source.get('data_directory') or Path(source['path']).parent)),
              source.get('prepared_source_id')):source['source_id'] for source in scope_sources
             if source.get('prepared_source_id')}
    current={(source['side'],str(resolve(source.get('data_directory') or Path(source['path']).parent)),
              source['source_id']) for source in scope_sources}
    for row in facts['scopes']:
        row['operation_name']=row['operation_name'].rstrip()
        if row.get('source_id'):
            key=(row['side'],str(resolve(row['data_directory'])),row['source_id'])
            if key in aliases:row['source_id']=aliases[key]
            elif key in current:row.pop('_unresolved_source',None)
            else:row['_unresolved_source']=True
    sequence_started=perf_counter()
    total_jobs=sum(key not in ready and any('operation_files' not in s or s['operation_files'] for s in group)
                   for key,group in scope_groups.items())
    LOG.warning('stage=operation_sequence tool=scope_catalog status=running jobs=%d sources=%d message=从stepinfo生成操作序列',
                total_jobs,len(scope_sources))
    for index,((side,root),group) in enumerate(scope_groups.items()):
        if (side,root) in ready:
            reused.append(dict(data_directory=root,side=side,status='succeeded',prepared=True))
            continue
        if all('operation_files' in source and not source['operation_files'] for source in group):continue
        context=dict(side=side,data_directory=root)
        files=list(dict.fromkeys(path for source in group for path in source.get('operation_files',[])))
        if stepinfo_digests and files and all(path in stepinfo_digests for path in files):
            for path in files:
                if path not in catalogs:
                    try:catalogs[path]=_declared_steps(path,stepinfo_digests[path])
                    except (OSError,ValueError) as error:
                        LOG.warning('stage=declared_stepinfo error_type=%s error=%s',type(error).__name__,error)
                        catalogs[path]=type(error).__name__
            rows,status=_declared_scopes(group,context,files,scope_locators,catalogs)
            facts['scopes'].extend(rows)
            declared.append(dict(context,**status))
            if on_progress:on_progress(len(declared),total_jobs)
            continue
        scope_request=output_dir/('scope-request-%d.json' % index)
        scope_request.write_text(json.dumps(dict(schema=SCHEMA,jank_mode=mode,
            data_directory=root,side=side,
            **({'operation_files':files} if any('operation_files' in source for source in group) else {}),
            sources=[dict(source_id=source['source_id'],side=source['side'],
                          trace_path=source['path'],trace_id=Path(source['path']).name,
                          sha256=source.get('sha256'), **scope_locators.get(source['source_id'], {}))
                     for source in group]),ensure_ascii=False,indent=2),encoding='utf-8')
        scope_jobs.append((context,scope_request,'scope_catalog-%d' % index))
    capacity=min(max(1,int(workers)) if workers is not None else max(1,len(scope_jobs)+(mode=='external')),
                 max(1,len(scope_jobs)+(mode=='external')))
    with ThreadPoolExecutor(max_workers=capacity) as pool:
        scope_futures=[pool.submit(_collect_scope_job,context,directory,scope_request,
            output_dir,timeout_seconds,stem) for context,scope_request,stem in scope_jobs]
        jank_future=(pool.submit(_run_one,'external_jank',directory,request_path,
            output_dir,timeout_seconds) if mode=='external' else None)
        scope_results=[]
        for future in scope_futures:
            while True:
                try:
                    result=future.result(timeout=5 if on_progress else None)
                    break
                except TimeoutError:
                    if future.done():raise
                    if on_progress:on_progress(len(declared)+len(scope_results),total_jobs)
            scope_results.append(result)
            if on_progress:on_progress(len(declared)+len(scope_results),total_jobs)
        jank_result=jank_future.result() if jank_future else None
    per_source=reused+declared
    for (source,_,_), (rows,status) in zip(scope_jobs,scope_results):
        facts['scopes'].extend(rows)
        per_source.append(dict(data_directory=source['data_directory'],side=source['side'],**status))
    raw_count=len(facts['scopes'])
    copied = _copied_catalogs(facts['scopes'], operation_files)
    if copied:
        facts['scopes'] = [row for row in facts['scopes'] if (
            row['side'], row['data_directory'], row['test_case_name'], row['test_case_execution_id']) not in copied]
        recovered = _recover_copied_catalogs(copied, catalogs)
        # The original catalogue also needs to distinguish the executions.
        invalid = _copied_catalogs([row for group in recovered.values() for row in group], operation_files)
        retained_keys = recovered.keys() - invalid.keys()
        facts['scopes'].extend(row for key in sorted(retained_keys) for row in recovered[key])
        affected = {(side, directory) for side, directory, _, _ in copied.keys() - retained_keys}
        recovered_directories = {(side, directory) for side, directory, _, _ in retained_keys}
        retained = Counter((row['side'], row['data_directory']) for row in facts['scopes'])
        for item in per_source:
            key = item['side'], item['data_directory']
            if key in affected:
                item.update(status='partial' if retained[key] else 'failed', records=retained[key],
                            reason='shared_stepinfo_copied_across_executions')
            elif key in recovered_directories:
                item.update(records=retained[key])
        LOG.warning('stage=operation_catalog status=shared_stepinfo_copied_across_executions executions=%d recovered=%d records=%d',
                    len(copied), len(retained_keys), raw_count-len(facts['scopes']))
    states={item['status'] for item in per_source}
    aggregate=('not_installed' if not per_source or states=={'not_installed'} else
               'succeeded' if states=={'succeeded'} else
               'failed' if states=={'failed'} else 'partial')
    facts['scopes']=_ordered_scopes(facts['scopes'])
    if scope_sources and all(source.get('business_identity_required') for source in scope_sources):
        facts['scopes']=directory_scopes(facts['scopes'],scope_sources,resolve=resolve)
    facts['status']['scope_catalog']=dict(status=aggregate,records=len(facts['scopes']),
        sources=per_source,raw_records=raw_count,filtered_records=raw_count-len(facts['scopes']),
        operation_files=len({path for source in scope_sources for path in source.get('operation_files',[])}),
        reused_directories=len(reused),time_domains=dict(Counter(row.get('time_domain','trace') for row in facts['scopes'])))
    LOG.warning('stage=operation_catalog raw_records=%d retained_records=%d filtered_records=%d operation_files=%d '
                'reused_directories=%d queried_directories=%d time_domains=%s',raw_count,len(facts['scopes']),
                raw_count-len(facts['scopes']),facts['status']['scope_catalog']['operation_files'],len(reused),
                total_jobs,json.dumps(facts['status']['scope_catalog']['time_domains'],sort_keys=True))
    LOG.warning('stage=operation_sequence tool=scope_catalog status=%s jobs=%d succeeded=%d failed=%d not_installed=%d operations=%d target_operations=%d baseline_operations=%d elapsed_ms=%.3f',
                aggregate,total_jobs,sum(item['status']=='succeeded' for item in per_source),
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


def _source_matches(record, source, *, identity=_UNSET_IDENTITY, root=None, resolve=_directory):
    if record.get('_unresolved_source') or record.get('operation_window_basis')=='stepinfo_unbound':
        return False
    if identity is _UNSET_IDENTITY:identity=from_source(source)
    if source.get('business_identity_required') and not identity:return False
    if identity:
        if record.get('side')!=source.get('side'):return False
        if record.get('source_id') is not None and record['source_id']!=source.get('source_id'):return False
        if (str(record.get('test_case_name') or '').strip(),
            str(record.get('test_case_execution_id') or record.get('execution_id') or '').strip()) != (
                identity['test_case_name'],identity['test_case_execution_id']):return False
        left,right=record.get('data_directory'),source.get('data_directory')
        return not left or not right or left==right or resolve(left)==resolve(right)
    if record.get('source_id') is not None:
        return record['source_id']==source.get('source_id')
    if record.get('data_directory'):
        if root is None:
            root=resolve(source.get('case_directory') or source.get('data_directory') or Path(source.get('path','')).parent)
        return record.get('side')==source.get('side') and resolve(record['data_directory'])==root
    if record.get('side') != source.get('side'):
        return False
    locator = str(record.get('trace_path') or record.get('trace_id') or '')
    return locator in (source.get('path'), source.get('source_id'),
                       Path(source.get('path', '')).name)


def _index_scope_records(by_id, records, *, identities=None):
    """Narrow source candidates once; retain the shared identity decision/order."""
    if identities is None:
        identities={key:from_source(source) for key,source in by_id.items()}
    by_case={};by_directory={};by_locator={};roots={}
    resolve=cache(_directory)
    ordinal={key:index for index,key in enumerate(by_id)}
    for key,source in by_id.items():
        identity=identities[key]
        if identity:
            group=(source.get('side'),identity['test_case_name'],identity['test_case_execution_id'])
            by_case.setdefault(group,[]).append(key)
        elif not source.get('business_identity_required'):
            root=resolve(source.get('case_directory') or source.get('data_directory') or Path(source.get('path','')).parent)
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
                if by_directory:
                    candidates.extend(by_directory.get((record.get('side'),resolve(record['data_directory'])),()))
            else:
                locator=str(record.get('trace_path') or record.get('trace_id') or '')
                candidates.extend(by_locator.get((record.get('side'),locator),()))
            candidates.sort(key=ordinal.__getitem__)
        for key in candidates:
            if _source_matches(record,by_id[key],identity=identities[key],root=roots.get(key),resolve=resolve):
                output[key].append(record)
    return output,identities
