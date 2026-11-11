"""Optional, batch, file-delivered enrichment for Trace block-IO identities."""
from pathlib import Path
from string import Formatter
from time import perf_counter
import json
import os
import subprocess
import sys

from perfsage.stage_cache_vnext import StageCache
from perfsage.result_retention import cache_home
from .contracts import stable_id


REQUEST_SCHEMA='perfsage-io-conversion-request/1'
RESULT_SCHEMA='perfsage-io-conversion-result/1'
MAP_REQUEST_SCHEMA='perfsage-io-map-request/1'
MAP_RESULT_SCHEMA='perfsage-io-map-result/1'


def prepared_directory_config(value,sources,*,enable=False):
    """Prepared input maps take precedence over an old converter mode.

    Workbench already enables prepared maps automatically. Low-level callers
    retain their explicit disabled IO setting unless enable=True is supplied.
    """
    if not (enable or (value or {}).get('enabled')) or not any(
            source.get('io_map_deferred') or source.get('io_map_prepared') or
            (source.get('prepared_source_id') and source.get('io_map_files')==[]
             and not source.get('io_map_file')) for source in sources):
        return value
    if (value or {}).get('enabled') and value.get('mode')=='directory_map':
        return value
    return dict(value or {},enabled=True,mode='directory_map',
                semantic_version='prepared-directory-map/1',executable=sys.executable)


def _validate_argument_template(arguments):
    fields=[]
    for argument in arguments:
        try:parts=Formatter().parse(argument)
        except ValueError as exc:raise ValueError('io_conversion.args: invalid format string: '+str(exc)) from exc
        for _,field_name,format_spec,conversion in parts:
            if field_name is None:continue
            if field_name not in ('request_json','output_json'):
                raise ValueError('io_conversion.args: unknown placeholder {%s}' % field_name)
            if format_spec or conversion:
                raise ValueError('io_conversion.args: placeholder {%s} must not use conversion or format spec' % field_name)
            fields.append(field_name)
    for required in ('request_json','output_json'):
        if required not in fields:
            raise ValueError('io_conversion.args: {%s} is required for file-delivered conversion' % required)


def validate_config(value):
    if value is None:return dict(enabled=False,semantic_version='unconfigured')
    if not isinstance(value,dict):raise ValueError('io_conversion: expected object')
    output=dict(value);output.setdefault('enabled',False);output.setdefault('timeout_seconds',120)
    output.setdefault('mode','batch_requests')
    if output['mode'] not in ('batch_requests','directory_map'):
        raise ValueError('io_conversion.mode must be batch_requests or directory_map')
    output.setdefault('args',['--request-json','{request_json}','--result-json','{output_json}'])
    if not isinstance(output['enabled'],bool):raise ValueError('io_conversion.enabled: expected boolean')
    if (isinstance(output['timeout_seconds'],bool) or
            not isinstance(output['timeout_seconds'],(int,float)) or output['timeout_seconds']<=0):
        raise ValueError('io_conversion.timeout_seconds: expected positive number')
    version=output.get('semantic_version')
    if output['enabled'] and (not isinstance(version,str) or not version.strip()):
        raise ValueError('io_conversion.semantic_version: required when enabled')
    output['semantic_version']=str(version or 'unconfigured').strip()
    if not isinstance(output['args'],list) or any(not isinstance(item,str) for item in output['args']):
        raise ValueError('io_conversion.args: expected string array')
    _validate_argument_template(output['args'])
    executable=output.get('executable')
    if output['enabled']:
        if not isinstance(executable,str) or not executable.strip():
            raise ValueError('io_conversion.executable: required when enabled')
        path=Path(os.path.expandvars(executable)).expanduser().resolve()
        if not path.is_file():raise ValueError('io_conversion.executable: file not found: '+str(path))
        output['executable']=str(path)
    if output.get('cwd') is not None:
        if not isinstance(output['cwd'],str) or not output['cwd'].strip():
            raise ValueError('io_conversion.cwd: expected non-empty string')
        cwd=Path(os.path.expandvars(output['cwd'])).expanduser().resolve()
        if output['enabled'] and not cwd.is_dir():raise ValueError('io_conversion.cwd: directory not found: '+str(cwd))
        output['cwd']=str(cwd)
    return output


def _identity(source_id,row):
    raw=dict(dev=str(row.get('dev') or ''),ino=row.get('ino_text') or row.get('ino'))
    return stable_id('io',[source_id,raw]),raw


def _io_requests(result):
    yield from (row for row in ((result.get('kernel_wait_context') or {}).get('io_requests') or [])
                if row.get('file_identity_source')!='trace_streamer_path')
    top=((result.get('sleep_investigation') or {}).get('top_blocker') or {})
    nested=top.get('result')
    if isinstance(nested,dict):yield from _io_requests(nested)


def _request(observations,sources):
    source_by_id={row['source_id']:row for row in sources};records={}
    for observation in observations:
        source_id=observation.get('source_id')
        source=source_by_id.get(source_id,{})
        trace_path=Path(source['path']).resolve() if source.get('path') else None
        requests=list(_io_requests(observation.get('result',{})))
        for row in requests:
            identity,raw=_identity(source_id,row)
            item=records.setdefault(identity,dict(conversion_id=identity,source_id=source_id,
                trace_id=source.get('trace_id') or Path(source.get('path','')).name,
                trace_path=str(trace_path) if trace_path else None,
                trace_directory=str(trace_path.parent) if trace_path else None,
                data_directory=source.get('data_directory') or (str(trace_path.parent) if trace_path else None),
                **({'io_map_file':source['io_map_file']} if source.get('io_map_file') else {}),
                **({'io_map_files':source['io_map_files']} if 'io_map_files' in source else {}),
                **({'io_map_prepared':True} if source.get('io_map_prepared') else {}),
                source_sha256=source.get('sha256'),raw_identity=raw,occurrences=[]))
            occurrence=dict(observation_id=observation.get('observation_id'),
                issuer_tid=row.get('issuer_tid'),timestamp_ns=row.get('timestamp_ns'))
            if occurrence not in item['occurrences']:item['occurrences'].append(occurrence)
    return dict(schema=REQUEST_SCHEMA,records=sorted(records.values(),key=lambda row:row['conversion_id']))


def _validate_result(payload,request):
    if not isinstance(payload,dict) or payload.get('schema')!=RESULT_SCHEMA:
        raise ValueError('IO conversion result.schema must be '+RESULT_SCHEMA)
    rows=payload.get('records')
    if not isinstance(rows,list):raise ValueError('IO conversion result.records must be an array')
    requested={row['conversion_id'] for row in request['records']};seen=set();output={}
    for index,row in enumerate(rows):
        if not isinstance(row,dict):raise ValueError('IO conversion records[%d]: expected object' % index)
        identity=row.get('conversion_id');status=row.get('status')
        if identity not in requested:raise ValueError('IO conversion returned unknown conversion_id: '+str(identity))
        if identity in seen:raise ValueError('IO conversion returned duplicate conversion_id: '+str(identity))
        seen.add(identity)
        if status not in ('mapped','unresolved','ambiguous','failed'):
            raise ValueError('IO conversion records[%d].status is invalid' % index)
        item=dict(row)
        if status=='mapped':
            mapped=item.get('mapped')
            if not isinstance(mapped,dict):raise ValueError('mapped IO record requires mapped object')
            allowed=('file_identity','normalized_key','display_name','path')
            if not any(isinstance(mapped.get(name),str) and mapped[name].strip() for name in allowed):
                raise ValueError('mapped IO record requires a non-empty file identity or name')
        output[identity]=item
    for identity in requested-seen:
        output[identity]=dict(conversion_id=identity,status='unresolved',reason='converter_omitted_record')
    return output


def _execute(run_dir,request,config,validator=_validate_result,cancel_check=None):
    directory=Path(run_dir)/'io-conversion';directory.mkdir(parents=True,exist_ok=True)
    request_path=directory/'request.json';output_path=directory/'result.json'
    if output_path.exists():output_path.unlink()
    request_path.write_text(json.dumps(request,ensure_ascii=False,indent=2),encoding='utf-8')
    values=dict(request_json=str(request_path),output_json=str(output_path))
    try:arguments=[item.format(**values) for item in config['args']]
    except KeyError as exc:raise ValueError('unknown IO conversion argument placeholder: '+str(exc)) from exc
    timeout=float(config['timeout_seconds'])
    stderr_path=directory/'stderr.log'
    started=perf_counter()
    with stderr_path.open('wb') as stderr:
        process=subprocess.Popen([config['executable']]+arguments,
            cwd=config.get('cwd'),stdout=subprocess.DEVNULL,stderr=stderr,shell=False)
        try:
            while True:
                if cancel_check is not None and cancel_check():
                    raise RuntimeError('IO conversion cancelled')
                remaining=timeout-(perf_counter()-started)
                if remaining<=0:
                    count=len(request.get('io_map_files', ())) or int(bool(request.get('io_map_file')))
                    raise TimeoutError(
                        f'IO conversion exceeded {timeout:.1f} seconds '
                        f'(pid={process.pid}, input_files={count}, request={request_path}, stderr={stderr_path})')
                try:
                    process.wait(timeout=min(.2,remaining))
                    break
                except subprocess.TimeoutExpired:
                    continue
        except BaseException:
            process.kill()
            process.wait()
            raise
    if process.returncode:
        with stderr_path.open('rb') as stderr:
            stderr.seek(max(0,stderr_path.stat().st_size-8000))
            detail=stderr.read(8000).decode('utf-8','replace')[-2000:]
        raise RuntimeError('IO converter exited with code %d: %s' % (process.returncode,detail))
    if not output_path.is_file():raise RuntimeError('IO converter did not create '+str(output_path))
    try:payload=json.loads(output_path.read_text(encoding='utf-8-sig'))
    except (UnicodeDecodeError,json.JSONDecodeError) as exc:raise ValueError('IO converter output is not valid UTF-8 JSON') from exc
    return dict(records=validator(payload,request),elapsed_ms=round((perf_counter()-started)*1000,3))


def _inode_key(value):
    text=str(value).strip()
    try:return str(int(text,16 if text.lower().startswith('0x') else 10))
    except ValueError:return text


def _validate_directory_map(payload,request):
    if not isinstance(payload,dict):raise ValueError('IO map result must be a dev-to-inode dictionary')
    # The tool returns {dev: {ino: file}} directly. Accept the earlier
    # versioned envelope as well so saved directory maps remain reusable.
    if 'schema' in payload:
        if payload['schema']!=MAP_RESULT_SCHEMA:
            raise ValueError('IO map result.schema must be '+MAP_RESULT_SCHEMA)
        files=payload.get('files')
    else:files=payload
    if not isinstance(files,dict):raise ValueError('IO map files must be a dev-to-inode dictionary')
    output={}
    for dev,inodes in files.items():
        if not isinstance(inodes,dict):raise ValueError('IO map device entries must be inode dictionaries')
        output[str(dev)]={}
        for inode,mapped in inodes.items():
            if isinstance(mapped,str) and mapped.strip():mapped=dict(path=mapped)
            if not isinstance(mapped,dict) or not any(isinstance(mapped.get(key),str) and mapped[key].strip()
                    for key in ('file_identity','normalized_key','display_name','path')):
                raise ValueError('IO map inode entries require a file path or mapped identity')
            key=_inode_key(inode)
            if key in output[str(dev)] and output[str(dev)][key]!=mapped:
                raise ValueError('IO map contains conflicting paths for device %s inode %s' % (dev,key))
            output[str(dev)][key]=dict(mapped)
    return output


def _load_directory_maps(run_dir,request,config,cancel_check=None,*,prepared_cache=None):
    """Input adapter: normalize each directory's map once."""
    directories=sorted({row['data_directory'] for row in request['records'] if row.get('data_directory')})
    maps={};errors={};elapsed_ms=0.0;loaded=0;reused=0
    if prepared_cache is None:prepared_cache={}
    for directory in directories:
        if cancel_check and cancel_check():raise RuntimeError("IO conversion cancelled")
        map_request=dict(schema=MAP_REQUEST_SCHEMA,data_directory=directory,
                         semantic_version=config['semantic_version'])
        files={row['io_map_file'] for row in request['records'] if row.get('data_directory')==directory and row.get('io_map_file')}
        if len(files)>1:raise ValueError('conflicting IO map files for data directory')
        if files:map_request['io_map_file']=next(iter(files))
        directory_rows=[row for row in request['records'] if row.get('data_directory')==directory]
        if files and all(row.get('io_map_prepared') for row in directory_rows):
            path=next(iter(files))
            try:
                if path not in prepared_cache:
                    prepared_cache[path]=_validate_directory_map(json.loads(Path(path).read_text(encoding='utf-8')),map_request)
                maps[directory]=prepared_cache[path]
                reused+=1
            except (OSError,ValueError) as exc:errors[directory]=str(exc)
            continue
        inventories=[row['io_map_files'] for row in directory_rows if 'io_map_files' in row]
        if inventories and len(inventories)==len(directory_rows):
            map_request['io_map_files']=list(dict.fromkeys(path for inventory in inventories for path in inventory))
            if not map_request['io_map_files']:
                maps[directory]={}
                continue
        if config['semantic_version']=='prepared-directory-map/1':
            errors[directory]='directory_map_not_prepared'
            continue
        map_run=Path(run_dir)/'io-maps'/stable_id('directory',directory)
        saved_request=map_run/'io-conversion'/'request.json'
        saved_result=map_run/'io-conversion'/'result.json'
        try:
            if (saved_request.is_file() and saved_result.is_file() and
                    json.loads(saved_request.read_text(encoding='utf-8'))==map_request):
                maps[directory]=_validate_directory_map(
                    json.loads(saved_result.read_text(encoding='utf-8-sig')),map_request)
                reused+=1
            else:
                result=_execute(map_run,map_request,config,validator=_validate_directory_map,cancel_check=cancel_check)
                maps[directory]=result['records'];elapsed_ms+=result['elapsed_ms'];loaded+=1
        except Exception as exc:
            errors[directory]=str(exc)
    return maps,errors,dict(mode='directory_map',directories=len(directories),
        maps_loaded=loaded,maps_reused=reused,elapsed_ms=round(elapsed_ms,3),
        cache_hit=bool(directories) and reused==len(directories))


def _resolve_directory_records(request,maps,errors):
    converted={}
    for row in request['records']:
        identity=row['conversion_id'];directory=row.get('data_directory');raw=row['raw_identity']
        inodes=maps.get(directory,{}).get(str(raw['dev']),{})
        mapped=inodes.get(str(raw['ino']))
        if mapped is None:mapped=inodes.get(_inode_key(raw['ino']))
        if mapped is not None:
            converted[identity]=dict(conversion_id=identity,status='mapped',mapped=mapped)
        elif directory in errors:
            error=errors[directory]
            converted[identity]=dict(conversion_id=identity,status='failed',
                **(error if isinstance(error,dict) else dict(reason=error)))
        else:
            converted[identity]=dict(conversion_id=identity,status='unresolved',
                reason='io_map_identity_not_found' if directory else 'data_directory_missing')
    return converted


class DirectoryMaps:
    """One run's normalized input maps, loaded before its analysis workers start.

    Queries only read these dictionaries. No process-global cache, lazy reload,
    per-unit file read or converter invocation belongs in resolve().
    """
    def __init__(self,run_dir,sources,config,*,cancelled):
        self.cancelled=cancelled
        from .execution_control import check_cancelled
        grouped={}
        for source in sources:
            directory=source.get('data_directory') or str(Path(source['path']).resolve().parent)
            grouped.setdefault(directory,[]).append(dict(source,data_directory=directory))
        self.maps={};self.errors={};prepared_cache={}
        self.summary=dict(mode='directory_map',directories=len(grouped),maps_loaded=0,maps_reused=0,elapsed_ms=0.)
        for directory,records in sorted(grouped.items()):
            check_cancelled(cancelled)
            try:
                maps,errors,summary=_load_directory_maps(run_dir,dict(records=records),config,cancel_check=cancelled,
                                                       prepared_cache=prepared_cache)
                self.maps.update(maps);self.errors.update(errors)
                for key in ('maps_loaded','maps_reused','elapsed_ms'):self.summary[key]+=summary[key]
            except Exception as exc:
                check_cancelled(cancelled)
                self.errors[directory]=dict(error_type=type(exc).__name__,reason=str(exc))
        check_cancelled(cancelled)

    def resolve(self,request):
        from .execution_control import check_cancelled
        check_cancelled(self.cancelled)
        result=_resolve_directory_records(request,self.maps,self.errors)
        check_cancelled(self.cancelled)
        return result


def _directory_map_records(run_dir,request,config,cancel_check=None):
    """Compatibility adapter; native batches share DirectoryMaps instead."""
    maps,errors,summary=_load_directory_maps(run_dir,request,config,cancel_check)
    return _resolve_directory_records(request,maps,errors),summary


def enrich(run_dir,observations,sources,config):
    """Enrich existing IO rows in place and return an auditable stage summary."""
    config=validate_config(config);request=_request(observations,sources)
    summary=dict(enabled=config['enabled'],requested=len(request['records']),mapped=0,
                 unresolved=0,ambiguous=0,failed=0,cache_hit=False,status='disabled')
    if not config['enabled'] or not request['records']:
        summary['status']='not_applicable' if not request['records'] else 'disabled'
        return summary
    try:
        if config['mode']=='directory_map':
            converted,map_summary=_directory_map_records(run_dir,request,config)
            summary.update(map_summary)
        elif config.get('cache',True):
            cache=StageCache(cache_home(run_dir)/'io-conversion-cache.sqlite')
            cached=cache.run('io_conversion',['io-conversion/2-dev-inode',config['semantic_version']],request,
                             lambda:_execute(run_dir,request,config))
            converted=cached.value['records'];summary['cache_hit']=cached.cache_hit
            summary['elapsed_ms']=cached.value.get('elapsed_ms')
        else:
            result=_execute(run_dir,request,config)
            converted=result['records'];summary['elapsed_ms']=result.get('elapsed_ms')
    except Exception as exc:
        summary.update(status='failed',failed=len(request['records']),error_type=type(exc).__name__,error=str(exc))
        return summary
    for observation in observations:
        source_id=observation.get('source_id')
        requests=list(_io_requests(observation.get('result',{})))
        for row in requests:
            identity,_=_identity(source_id,row);row['conversion']=converted[identity]
    for row in converted.values():summary[row['status']]+=1
    summary['status']='succeeded' if not (summary['failed'] or summary['ambiguous'] or summary['unresolved']) else 'partial'
    return summary
