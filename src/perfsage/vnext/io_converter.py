"""Optional, batch, file-delivered enrichment for Trace block-IO identities."""
from pathlib import Path
from string import Formatter
from time import perf_counter
import json
import os
import subprocess

from perfsage.stage_cache_vnext import StageCache
from .contracts import stable_id


REQUEST_SCHEMA='perfsage-io-conversion-request/1'
RESULT_SCHEMA='perfsage-io-conversion-result/1'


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
    raw=dict(dev=str(row.get('dev') or ''),ino=row.get('ino'))
    return stable_id('io',[source_id,raw]),raw


def _io_requests(result):
    yield from ((result.get('kernel_wait_context') or {}).get('io_requests') or [])
    top=((result.get('sleep_investigation') or {}).get('top_blocker') or {})
    nested=top.get('result')
    if isinstance(nested,dict):yield from _io_requests(nested)


def _request(observations,sources):
    source_by_id={row['source_id']:row for row in sources};records={}
    for observation in observations:
        source_id=observation.get('source_id')
        source=source_by_id.get(source_id,{})
        requests=list(_io_requests(observation.get('result',{})))
        for row in requests:
            identity,raw=_identity(source_id,row)
            item=records.setdefault(identity,dict(conversion_id=identity,source_id=source_id,
                trace_id=source.get('trace_id') or Path(source.get('path','')).name,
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


def _execute(run_dir,request,config):
    directory=Path(run_dir)/'io-conversion';directory.mkdir(parents=True,exist_ok=True)
    request_path=directory/'request.json';output_path=directory/'result.json'
    if output_path.exists():output_path.unlink()
    request_path.write_text(json.dumps(request,ensure_ascii=False,indent=2),encoding='utf-8')
    values=dict(request_json=str(request_path),output_json=str(output_path))
    try:arguments=[item.format(**values) for item in config['args']]
    except KeyError as exc:raise ValueError('unknown IO conversion argument placeholder: '+str(exc)) from exc
    started=perf_counter();process=subprocess.Popen([config['executable']]+arguments,
        cwd=config.get('cwd'),stdout=subprocess.PIPE,stderr=subprocess.PIPE,shell=False)
    try:stdout,stderr=process.communicate(timeout=float(config['timeout_seconds']))
    except subprocess.TimeoutExpired:
        process.kill();process.communicate()
        raise TimeoutError('IO conversion exceeded %.1f seconds' % config['timeout_seconds'])
    if process.returncode:
        raise RuntimeError('IO converter exited with code %d: %s' %
            (process.returncode,stderr.decode('utf-8','replace')[-2000:]))
    if not output_path.is_file():raise RuntimeError('IO converter did not create '+str(output_path))
    try:payload=json.loads(output_path.read_text(encoding='utf-8-sig'))
    except (UnicodeDecodeError,json.JSONDecodeError) as exc:raise ValueError('IO converter output is not valid UTF-8 JSON') from exc
    return dict(records=_validate_result(payload,request),elapsed_ms=round((perf_counter()-started)*1000,3))


def enrich(run_dir,observations,sources,config):
    """Enrich existing IO rows in place and return an auditable stage summary."""
    config=validate_config(config);request=_request(observations,sources)
    summary=dict(enabled=config['enabled'],requested=len(request['records']),mapped=0,
                 unresolved=0,ambiguous=0,failed=0,cache_hit=False,status='disabled')
    if not config['enabled'] or not request['records']:
        summary['status']='not_applicable' if not request['records'] else 'disabled'
        return summary
    try:
        if config.get('cache',True):
            cache=StageCache(Path(run_dir).parent/'io-conversion-cache.sqlite')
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
