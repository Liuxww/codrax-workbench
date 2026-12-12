"""Strict, optional adapter from binary trace containers to text ftrace.

workbench deliberately does not guess protobuf/HiTrace layouts.  A configured
converter owns that format-specific work and must create an on-disk artifact;
stdout is diagnostic only.  The converted artifact is then handled by the
same bounded text parser as native text inputs.
"""
from pathlib import Path
from string import Formatter
from time import perf_counter
import hashlib
import json
import os
import subprocess

from perfsage.trace_adapters import FTRACE_TOKENS
from perfsage.report_recovery import atomic_json
from perfsage.stage_cache_vnext import _native_path
from .fact_model import load_facts


TRACE_CONVERTER_VERSION='trace-converter/1'
# Plain ``.sys`` is a first-class workbench input and must never be routed
# through a binary-to-text converter. Compressed/container variants remain
# explicit adapter formats until their envelope handling is implemented.
DEFAULT_EXTENSIONS=['.perfetto-trace','.pftrace','.htrace',
                    '.sys.zip','.htrace.zip','.sys.gz','.htrace.gz']


def _template_fields(arguments):
    fields=[]
    for argument in arguments:
        try:parts=Formatter().parse(argument)
        except ValueError as exc:
            raise ValueError('trace_conversion.args: invalid format string: '+str(exc)) from exc
        for _,field_name,format_spec,conversion in parts:
            if field_name is None:continue
            if field_name not in ('input_path','output_path'):
                raise ValueError('trace_conversion.args: unknown placeholder {%s}' % field_name)
            if format_spec or conversion:
                raise ValueError('trace_conversion.args: placeholder {%s} must not use conversion or format spec' % field_name)
            fields.append(field_name)
    for required in ('input_path','output_path'):
        if required not in fields:
            raise ValueError('trace_conversion.args: {%s} is required for file-delivered conversion' % required)
    return fields


def validate_config(value):
    if value is None:value={}
    if not isinstance(value,dict):raise ValueError('trace_conversion: expected object')
    output=dict(value);output.setdefault('enabled',False);output.setdefault('semantic_version','unconfigured')
    output.setdefault('timeout_seconds',600)
    output.setdefault('output_format','text_ftrace')
    output.setdefault('args',['--input','{input_path}','--output','{output_path}'])
    output.setdefault('extensions',list(DEFAULT_EXTENSIONS))
    if not isinstance(output['enabled'],bool):raise ValueError('trace_conversion.enabled: expected boolean')
    if output['output_format'] not in ('text_ftrace','normalized_facts_json'):
        raise ValueError('trace_conversion.output_format: expected text_ftrace or normalized_facts_json')
    if (isinstance(output['timeout_seconds'],bool) or
            not isinstance(output['timeout_seconds'],(int,float)) or output['timeout_seconds']<=0):
        raise ValueError('trace_conversion.timeout_seconds: expected positive number')
    if not isinstance(output['args'],list) or any(not isinstance(item,str) for item in output['args']):
        raise ValueError('trace_conversion.args: expected string array')
    _template_fields(output['args'])
    extensions=output['extensions']
    if (not isinstance(extensions,list) or not extensions or
            any(not isinstance(item,str) or not item.strip().startswith('.') for item in extensions)):
        raise ValueError('trace_conversion.extensions: expected non-empty dot-prefixed string array')
    output['extensions']=sorted(set(item.strip().lower() for item in extensions))
    version=output.get('semantic_version')
    if output['enabled'] and (not isinstance(version,str) or not version.strip() or version=='unconfigured'):
        raise ValueError('trace_conversion.semantic_version: configured value required when enabled')
    output['semantic_version']=str(version or 'unconfigured').strip()
    executable=output.get('executable')
    if output['enabled']:
        if not isinstance(executable,str) or not executable.strip():
            raise ValueError('trace_conversion.executable: required when enabled')
        path=Path(os.path.expandvars(executable)).expanduser().resolve()
        if not path.is_file():raise ValueError('trace_conversion.executable: file not found: '+str(path))
        output['executable']=str(path)
    if output.get('cwd') is not None:
        if not isinstance(output['cwd'],str) or not output['cwd'].strip():
            raise ValueError('trace_conversion.cwd: expected non-empty string')
        cwd=Path(os.path.expandvars(output['cwd'])).expanduser().resolve()
        if output['enabled'] and not cwd.is_dir():
            raise ValueError('trace_conversion.cwd: directory not found: '+str(cwd))
        output['cwd']=str(cwd)
    return output


def supports(path,config):
    config=config or {}
    name=Path(path).name.lower()
    return bool(config.get('enabled') and any(name.endswith(extension)
        for extension in set(config.get('extensions') or ())))


def identity(config):
    value='|'.join([TRACE_CONVERTER_VERSION,str(config.get('semantic_version')),
        str(config.get('executable')),str(config.get('cwd')),repr(config.get('args')),
        repr(config.get('extensions')),str(config.get('output_format'))])
    return hashlib.sha256(value.encode('utf-8')).hexdigest()[:16]


class _InvalidArtifact(ValueError):
    """A conversion output with invalid content can be regenerated."""


def convert(input_path,source_sha256,config,output_root,max_bytes):
    """Run the converter once and return a validated, persistent artifact."""
    config=validate_config(config)
    if not supports(input_path,config):raise ValueError('trace conversion is not configured for '+str(input_path))
    if Path(input_path).stat().st_size>int(max_bytes):
        raise ValueError('binary trace input exceeds max_trace_bytes')
    root=Path(output_root);root.mkdir(parents=True,exist_ok=True)
    suffix='.json' if config['output_format']=='normalized_facts_json' else '.trace'
    output=root/('%s-%s%s' % (source_sha256,identity(config),suffix))
    # Atomic publication adds a random suffix beyond the artifact's path.
    receipt=Path(_native_path(output.with_name(output.name+'.metadata.json')))
    try:size=output.stat().st_size
    except FileNotFoundError:size=0
    if size>int(max_bytes):raise ValueError('converted trace exceeds max_trace_bytes: '+str(output))
    if size:
        try:saved=json.loads(receipt.read_text(encoding='utf-8'))
        except (FileNotFoundError,UnicodeDecodeError,json.JSONDecodeError):saved=None
        if (isinstance(saved,dict) and saved.get('path')==str(output)
                and saved.get('output_format')==config['output_format']
                and saved.get('semantic_version')==config['semantic_version']
                and isinstance(saved.get('sha256'),str) and len(saved['sha256'])==64
                and all(c in '0123456789abcdef' for c in saved['sha256'])):
            with output.open('rb'):pass
            return dict(saved,cache_hit=True,elapsed_ms=0,size_bytes=size)
        # Legacy artifacts without a valid receipt are verified once.
        try:
            saved=_validated(output,max_bytes,config,cache_hit=True,elapsed_ms=0)
        except _InvalidArtifact:
            pass
        else:
            atomic_json(receipt,saved)
            return saved
    temporary=output.with_suffix(output.suffix+'.tmp')
    if temporary.exists():temporary.unlink()
    values=dict(input_path=str(Path(input_path).resolve()),output_path=str(temporary.resolve()))
    arguments=[item.format(**values) for item in config['args']]
    started=perf_counter()
    process=subprocess.Popen([config['executable']]+arguments,cwd=config.get('cwd'),
        stdout=subprocess.PIPE,stderr=subprocess.PIPE,shell=False)
    try:stdout,stderr=process.communicate(timeout=float(config['timeout_seconds']))
    except subprocess.TimeoutExpired:
        process.kill();process.communicate()
        if temporary.exists():temporary.unlink()
        raise TimeoutError('trace conversion exceeded %.1f seconds' % config['timeout_seconds'])
    if process.returncode:
        if temporary.exists():temporary.unlink()
        raise RuntimeError('trace converter exited with code %d: %s' %
            (process.returncode,stderr.decode('utf-8','replace')[-2000:]))
    if not temporary.is_file():raise RuntimeError('trace converter did not create '+str(temporary))
    try:
        result=_validated(temporary,max_bytes,config,cache_hit=False,
                          elapsed_ms=round((perf_counter()-started)*1000,3))
        # Never pair replacement bytes with a previous conversion's digest.
        receipt.unlink(missing_ok=True)
        os.replace(str(temporary),str(output))
    finally:
        temporary.unlink(missing_ok=True)
    result['path']=str(output)
    atomic_json(receipt,result)
    return result


def _validated(path,max_bytes,config,cache_hit,elapsed_ms):
    path=Path(path);size=path.stat().st_size
    if size<=0:raise _InvalidArtifact('trace converter created an empty artifact')
    if size>int(max_bytes):raise ValueError('converted trace exceeds max_trace_bytes')
    if config['output_format']=='normalized_facts_json':
        # Parse now so malformed converter output never reaches the success
        # cache.  The engine loads the same immutable artifact after rename.
        try:load_facts(path,max_bytes)
        except ValueError as exc:raise _InvalidArtifact(str(exc)) from exc
    else:
        with path.open('rb') as stream:sample=stream.read(min(size,1024*1024))
        if b'\x00' in sample:raise _InvalidArtifact('trace converter output is still binary')
        try:sample.decode('utf-8')
        except UnicodeDecodeError as exc:raise _InvalidArtifact('trace converter output is not UTF-8 text') from exc
        if not any(token in sample for token in FTRACE_TOKENS):
            raise _InvalidArtifact('trace converter output contains no supported ftrace events')
    digest=hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):digest.update(chunk)
    return dict(path=str(path),sha256=digest.hexdigest(),size_bytes=size,cache_hit=cache_hit,
                elapsed_ms=elapsed_ms,semantic_version=config['semantic_version'],
                output_format=config['output_format'])
