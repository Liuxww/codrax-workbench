"""Low-burden source and external metric import."""
import csv
import hashlib
import json
import gzip
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from .contracts import (TraceSource, stable_id, validate_comparison_context,
                        validate_metric, validate_present_signal)
from perfsage.trace_adapters import (looks_like_systrace_html,extract_zip_trace,
                                     TraceAdapterError,ZIP_SIGNATURES,FTRACE_TOKENS)
from .trace_converter import supports as supports_external_conversion
from perfsage.sys_trace import probe as probe_sys_trace,SysTraceError


from .input_formats import IGNORED, IGNORED_FILES, TRACE_EXTENSIONS
SUPPORTED_FORMATS=('text_ftrace','gzip_text_ftrace','html_systrace','zip_text_ftrace',
                   'zip_html_systrace','external_binary','openharmony_sys')


def registered_input_path(path,configuration,registered_digests=None):
    """Reuse canonical registered keys; resolve unregistered paths once."""
    absolute=Path(path).absolute()
    if (str(absolute) in (registered_digests or {}) or
        ((configuration.get('source_contexts') or {}).get(str(absolute)) or {}).get('file_identity')):
        return absolute
    return Path(path).resolve()


def _trace_candidate(path,trace_conversion):
    name=Path(path).name.lower()
    if name.endswith('.txt'):
        return False
    return (name.endswith(TRACE_EXTENSIONS) or
            supports_external_conversion(path,trace_conversion))


def partition_parse_sources(sources,trace_conversion=None):
    """Exclude diagnostic/auxiliary entries from parse work and its counters."""
    accepted=[];excluded=[]
    for source in sources:
        if source.get('status') not in ('observed','discovered'):
            excluded.append(source)
        elif not _trace_candidate(source.get('path',''),trace_conversion):
            excluded.append(dict(source,status='unsupported',format='unsupported_extension',
                                 error='unsupported trace extension'))
        else:accepted.append(source)
    return accepted,excluded


def digest(path,*,check=None):
    h=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):
            if check is not None:check()
            h.update(chunk)
    return h.hexdigest()


def directory_trace_candidate(path,trace_conversion=None):
    """Generic containers/HTML need content recognition, not suffix alone."""
    if not _trace_candidate(path,trace_conversion):return False
    if Path(path).suffix.lower() not in ('.html','.gz','.zip'):return True
    try:return detect(path) in SUPPORTED_FORMATS+('zip_gzip_text_ftrace','zip_ambiguous')
    except (OSError,ValueError):return False


def _directory_candidates(root,trace_conversion,on_directory=None):
    """Filter DirEntry names before file checks; prune ignored directories."""
    pending=[root];found=[]
    while pending:
        directory=pending.pop()
        if on_directory:on_directory(directory,len(found))
        with os.scandir(directory) as entries:
            for entry in entries:
                if entry.name.lower() in IGNORED:continue
                if entry.is_dir(follow_symlinks=False):
                    pending.append(Path(entry.path));continue
                if entry.name.lower() in IGNORED_FILES:continue
                if _trace_candidate(entry.name,trace_conversion) and entry.is_file() and directory_trace_candidate(entry.path,trace_conversion):
                    found.append(Path(entry.path))
    return sorted(found)


def detect(path,event_names=(),max_bytes=256*1024*1024):
    path=Path(path)
    declared=tuple((str(name).strip()+':').encode('utf-8') for name in event_names if str(name).strip())
    # HiTrace has its own bounded container-header validation. Do not read a
    # text-format prefix first: shared-directory scans may contain thousands
    # of large .sys files.
    if path.suffix.lower()=='.sys':
        try:probe_sys_trace(path);return 'openharmony_sys'
        except (OSError,SysTraceError):return 'openharmony_sys_invalid'
    # Real atrace files may contain long option/category headers before their
    # first physical event.  Probe a bounded 1 MiB prefix instead of assuming
    # an event appears in the first 4 KiB; this remains O(1) with file size.
    with path.open('rb') as stream:head=stream.read(1024*1024)
    if head.startswith(b'\x1f\x8b'):
        try:
            with gzip.open(str(path),'rb') as stream:decoded=stream.read(1024*1024)
        except (OSError,EOFError):
            return 'gzip_invalid'
        if b'\x00' not in decoded and any(token in decoded for token in FTRACE_TOKENS+declared):
            return 'gzip_text_ftrace'
        return 'gzip_unsupported_payload'
    if head.startswith(ZIP_SIGNATURES):
        try:return extract_zip_trace(path,max_bytes,event_names)[1]
        except TraceAdapterError as exc:return exc.code
    if b'\x00' in head:return 'binary_unsupported'
    text=head.decode('utf-8','ignore').lstrip().lower()
    if text.startswith(('<html','<!doctype','<script')):
        # Standalone systrace files can place their trace-data script after a
        # sizeable viewer prelude.  Inspect a bounded prefix, never arbitrary
        # HTML, and let the parser perform the authoritative full extraction.
        sample=head
        if path.stat().st_size>len(head):
            with path.open('rb') as stream:sample=stream.read(min(path.stat().st_size,32*1024*1024))
        return 'html_systrace' if looks_like_systrace_html(sample,event_names) else 'html_unsupported'
    if any(token in head for token in FTRACE_TOKENS+declared):return 'text_ftrace'
    # A declared plain ftrace can be empty or contain only capture headers.
    # Let the parser classify that input as invalid/empty, rather than dropping
    # its explicit windows as an unsupported source before validation runs.
    # Binary and container checks above remain authoritative.
    if path.suffix.lower() in ('.ftrace','.systrace'):return 'text_ftrace'
    return 'unknown_text'


def scan(inputs, sides=None, event_names=(), max_bytes=256*1024*1024, trace_conversion=None,
         workers=1, immutable_sources=None, prepared_formats=None, defer_immutable=False,
         immutable_local=False, verified_sha256=None):
    from .phase_progress import PhaseProgress
    paths=[]
    with PhaseProgress('input_enumeration',inputs=len(inputs)) as progress:
        paths=_enumerate_inputs(inputs,sides,trace_conversion,immutable_sources,progress)
    if isinstance(workers,bool) or not isinstance(workers,int) or workers<1:
        raise ValueError('scan workers must be a positive integer')
    return _inspect_paths(paths,sides,event_names,max_bytes,trace_conversion,workers,
                          immutable_sources,prepared_formats,defer_immutable,immutable_local,verified_sha256)


def _enumerate_inputs(inputs,sides,trace_conversion,immutable_sources,progress):
    paths=[]
    for item in inputs:
        side=(sides or {}).get(str(Path(item).absolute()),'target')
        progress.update(side=side,current=str(item),discovered=len(paths))
        # Registered immutable inputs already contain canonical absolute paths.
        # Validate their paths/attributes in the worker rather than serially
        # resolving and stat-ing them again before workers can start.
        registered=Path(item).absolute()
        if (immutable_sources or {}).get(str(registered)):
            paths.append((registered,(sides or {}).get(str(registered),'target'),
                          None if _trace_candidate(registered,trace_conversion) else 'unsupported trace extension'))
            continue
        root=Path(item).resolve()
        if not root.exists():
            paths.append((root,'target','missing input'))
        elif root.is_file():
            paths.append((root,(sides or {}).get(str(root),'target'),
                          None if _trace_candidate(root,trace_conversion) else 'unsupported trace extension'))
        else:
            count=len(paths)
            for path in _directory_candidates(root,trace_conversion,
                    lambda directory,found:progress.update(current=str(directory),discovered=count+found)):
                paths.append((path,(sides or {}).get(str(root),(sides or {}).get(str(path),'target')),None))
    progress.update(discovered=len(paths))
    return paths


def _inspect_paths(paths,sides,event_names,max_bytes,trace_conversion,workers,
                   immutable_sources,prepared_formats,defer_immutable,immutable_local,verified_sha256=None):
    if isinstance(workers,bool) or not isinstance(workers,int) or workers<1:
        raise ValueError('scan workers must be a positive integer')
    def inspect(item):
        path,side,error=item
        if error:
            status='unsupported' if error=='unsupported trace extension' else 'failed'
            return TraceSource(stable_id('source',str(path)),str(path),'',0,
                               'unsupported_extension' if status=='unsupported' else 'missing',side,status,error)
        try:
            file_identity=(immutable_sources or {}).get(str(path))
            local_raw=immutable_local and path.suffix.lower() in ('.sys','.ftrace','.systrace')
            if local_raw and not file_identity:
                from ..source_identity import immutable_identity,fingerprint,LOCAL_KIND
                file_identity=immutable_identity(path,['cli-local',side],fingerprint(path.stat()),kind=LOCAL_KIND)
            if (defer_immutable or local_raw) and file_identity and path.suffix.lower() in ('.sys','.ftrace','.systrace'):
                sha=file_identity['key']
                return TraceSource(stable_id('source',[sha,side,str(path)]),str(path),sha,
                    file_identity['fingerprint'][2],'unverified_trace',side,'discovered',file_identity=file_identity)
            if file_identity:
                sha=file_identity['key'];info=path.stat()
            elif verified_sha256 is not None and str(path) in verified_sha256:
                sha=verified_sha256[str(path)]
                if not isinstance(sha,str) or len(sha)!=64:raise ValueError('invalid verified download digest')
            else:sha=digest(path)
            # Reuse the registered format and identity without freshness checks.
            # Archive extraction and budgets still run.
            prepared=(prepared_formats or {}).get(str(path)) if file_identity else None
            fmt=prepared if prepared in ('openharmony_sys','text_ftrace','gzip_text_ftrace','html_systrace') else detect(path,event_names,max_bytes)
            if fmt in ('binary_unsupported','openharmony_sys_invalid','unknown_text','gzip_unsupported_payload',
                       'zip_unsupported_payload') and supports_external_conversion(path,trace_conversion):
                fmt='external_binary'
            return TraceSource(stable_id('source',[sha,side,str(path)]),str(path),sha,
                               info.st_size if file_identity else path.stat().st_size,fmt,side,
                               'observed' if fmt in SUPPORTED_FORMATS else 'unsupported',file_identity=file_identity)
        except (OSError,ValueError) as exc:
            return TraceSource(stable_id('source',str(path)),str(path),'',0,'unreadable',side,'failed',str(exc))
    from .scan_progress import ScanProgress
    fast_count=sum(bool((immutable_sources or {}).get(str(path))) or
                   (immutable_local and path.suffix.lower() in ('.sys','.ftrace','.systrace'))
                   for path,_,error in paths if not error)
    deferred_count=sum((bool((immutable_sources or {}).get(str(path))) and defer_immutable or immutable_local)
                       and path.suffix.lower() in ('.sys','.ftrace','.systrace')
                       for path,_,error in paths if not error)
    with ScanProgress((side for _,side,_ in paths), identity_counts=(fast_count,len(paths)-fast_count),deferred_count=deferred_count) as progress:
        def inspect_with_progress(indexed):
            token,item=indexed
            path,side,_=item
            progress.begin(token,path,side)
            failed=True
            try:
                source=inspect(item)
                failed=source.status not in ('observed','discovered')
                return source
            finally:progress.finish(token,side,failed)
        if workers==1 or len(paths)<2:
            inspected=list(map(inspect_with_progress,enumerate(paths)))
        else:
            with ThreadPoolExecutor(max_workers=min(workers,len(paths))) as pool:
                inspected=list(pool.map(inspect_with_progress,enumerate(paths)))
    result=[];seen=set()
    for source in inspected:
        identity=(source.sha256,source.side,source.path)
        if identity in seen:continue
        seen.add(identity);result.append(source)
    return result


def read_metrics(path):
    return read_metric_bundle(path)['records']


def _dedupe_validated(rows,identity_field,label):
    """Idempotently collapse byte-equivalent identities and reject conflicts."""
    output=[];seen={}
    for index,row in enumerate(rows):
        identity=row[identity_field]
        canonical=json.dumps(row,ensure_ascii=False,sort_keys=True,separators=(',',':'))
        prior=seen.get(identity)
        if prior is None:
            seen[identity]=(canonical,index);output.append(row);continue
        if prior[0]!=canonical:
            raise ValueError('%s[%d]: identity %s conflicts with %s[%d]' % (
                label,index,identity,label,prior[1]))
    return output


def read_metric_bundle(path):
    if path is None:return dict(records=[],present_fences=[],comparison_context={})
    path=Path(path)
    present=[];comparison_context={}
    if path.suffix.lower()=='.csv':
        with path.open(encoding='utf-8-sig',newline='') as stream:rows=list(csv.DictReader(stream))
        for row in rows:
            if row.get('scope'):row['scope']=json.loads(row['scope'])
            if row.get('locations'):row['locations']=json.loads(row['locations'])
            if row.get('measurement'):row['measurement']=json.loads(row['measurement'])
            if row.get('count'):row['count']=float(row['count'])
    else:
        text=path.read_text(encoding='utf-8')
        if path.suffix.lower()=='.jsonl':rows=[json.loads(line) for line in text.splitlines() if line.strip()]
        else:
            payload=json.loads(text)
            if isinstance(payload,dict):
                rows=payload.get('records',[])
                present=payload.get('present_fences',[])
                comparison_context=payload.get('comparison_context',{})
            else:rows=payload
    records=[validate_metric(row,i) for i,row in enumerate(rows)]
    signals=[validate_present_signal(row,i) for i,row in enumerate(present)]
    return dict(records=_dedupe_validated(records,'metric_id','metrics'),
                present_fences=_dedupe_validated(signals,'event_id','present_fences'),
                comparison_context=validate_comparison_context(comparison_context))
