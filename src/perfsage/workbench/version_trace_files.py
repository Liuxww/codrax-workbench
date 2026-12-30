"""Unit-admitted temporary version Traces with file-only completion publication."""
import hashlib
import logging
import os
from pathlib import Path
import re
import tempfile
import shutil
from time import monotonic

from .contracts import WorkbenchError
from ..stage_cache_vnext import _native_path

LOG=logging.getLogger(__name__)


def trace_project_directory(store,project,*,storage=None):
    if storage is None:storage=store.runtime_storage()
    base=(Path(storage['traces'])/hashlib.sha256(str(store.root).encode()).hexdigest()[:24]
          if storage.get('traces') else store.root/'projects')
    return base/project


def cache_directory(store,project,dataset,*,storage=None):
    name='version-files-'+hashlib.sha256(dataset.encode()).hexdigest()[:24]
    return trace_project_directory(store,project,storage=storage)/'uploads'/name


def cache_directories(store,project,dataset):
    current=cache_directory(store,project,dataset)
    legacy=store.root/'projects'/project/'uploads'/current.name
    return tuple(dict.fromkeys((current,legacy)))


def object_directory(store,entry):
    row=entry['source']
    return Path(entry.get('unit_directory') or entry.get('cache_directory') or
                cache_directory(store,entry['dataset']['project_id'],entry['dataset']['id']))/hashlib.sha256(
        row.get('source_id',row['acquisition_identity']).encode()).hexdigest()[:24]


def completed_file(directory):
    directory=Path(_native_path(directory))
    if not directory.exists():return None
    # Only this object's directory is inspected, never the whole project.
    for path in sorted(Path(_native_path(directory)).iterdir()):
        if re.fullmatch(r'[0-9a-f]{64}\.(?:sys|trace|txt|ftrace|html|hitrace|atrace)',path.name) and path.is_file():
            return dict(storage_path=str(path),size=path.stat().st_size,sha256=path.name.split('.')[0])
    return None


def unit_name(job_id,unit_id):
    return 'unit-'+hashlib.sha256((job_id+':'+unit_id).encode()).hexdigest()[:24]


def admit(store,job,entries,*,unit_id=None,storage=None):
    """Prepare deterministic unit directories without reserving disk space."""
    if not entries:return
    objects={(entry['dataset']['id'],entry['source'].get('source_id') or entry['source']['acquisition_identity'])
             for entry in entries}
    if len(objects)>min(entry['request']['limits']['max_files'] for entry in entries):
        raise WorkbenchError('file_limit_exceeded',507)
    directories={}
    for entry in entries:
        data=entry['dataset']
        if data['id'] not in directories:
            directory=cache_directory(store,data['project_id'],data['id'],storage=storage)
            if unit_id is not None:
                directory=directory/unit_name(job['id'],unit_id)
                from .version_trace_retention import remember
                remember(store,job,data['id'],unit_id,directory)
            Path(_native_path(directory)).mkdir(parents=True,exist_ok=True)
            directories[data['id']]=str(directory)
        entry['unit_directory' if unit_id is not None else 'cache_directory']=directories[data['id']]


def release(store,job,entries):
    """Delete temporary files only after a successful, fenced unit checkpoint."""
    from ..vnext.task_publication import PublicationGate
    from ..vnext.case_working_set import remove_owned
    groups={}
    for entry in entries:
        if entry.get('unit_directory'):groups.setdefault(entry['dataset']['id'],[]).append(entry)
    for dataset,items in groups.items():
        with PublicationGate(store.root/'dataset-deletions',dataset).hold():
            with store.db() as db:
                current=db.execute('SELECT attempt,cancel_requested FROM jobs WHERE id=?',(job['id'],)).fetchone()
            if not current or current['attempt']!=job['attempt'] or current['cancel_requested']:
                raise WorkbenchError('cancelled',409)
            for path in dict.fromkeys(entry['unit_directory'] for entry in items):
                directory=Path(path).absolute()
                root=cache_directory(store,job['project_id'],dataset).absolute()
                if directory.parent!=root or not directory.name.startswith('unit-'):
                    raise WorkbenchError('input_changed',409)
                remove_owned(root,directory)
                from .version_trace_retention import forget
                forget(store,job['id'],dataset,directory.name)


class TraceFileSink:
    """The existing transport's narrow write/size/digest interface, without SQL."""
    def __init__(self,directory,item,limits):
        directory=Path(_native_path(directory))
        directory.mkdir(parents=True,exist_ok=True)
        self.directory,self.item,self.limits=directory,item,limits
        self.max_bytes=None
        self.extend_budget=None
        self.min_free=int(os.environ.get('CODRAX_TRACE_MIN_FREE_BYTES',str(1024**3)))
        self.next_check=self._check_space(item.get('size') or 0)
        descriptor,name=tempfile.mkstemp(suffix='.part',dir=directory)
        self.temporary=Path(name);self.stream=os.fdopen(descriptor,'wb')
        self.size=0;self.digest=hashlib.sha256();self.closed=False

    def _check_space(self,needed):
        if self.min_free>0:
            free=shutil.disk_usage(self.directory).free
            if free < self.min_free+needed:
                raise WorkbenchError('capacity_exceeded',507,
                    message=f'版本 Trace 下载空间不足 free={free} reserve={self.min_free} required={needed}')

            return min(16*1024**2,free-self.min_free)
        return float('inf')

    def reserve(self,total):
        """HTTP Content-Length and streaming bodies use the same high-water mark."""
        if self.extend_budget and total>self.covered:
            self.extend_budget(total-self.covered)
            self.covered=total

    def write(self,block):
        if self.closed:raise WorkbenchError('upload_closed',409)
        if self.item.get('size') and self.size+len(block)>self.item['size']:
            raise WorkbenchError('version_content_changed',409)
        if self.extend_budget and self.size+len(block)>self.covered:
            self.reserve(max(self.size+len(block),self.covered+16*1024**2))
        if self.size+len(block)>self.next_check:
            self.next_check=self.size+self._check_space(len(block))
        try:received=self.stream.write(block)
        except OSError as error:
            from .inputs import _disk_error
            raise _disk_error(error) from error
        if received!=len(block):raise OSError('short version Trace write')
        self.size+=received;self.digest.update(block)

    def finish(self):
        if not self.size:raise WorkbenchError('empty_upload')
        if self.item.get('size') and self.size!=self.item['size']:
            raise WorkbenchError('version_content_changed',409,retryable=self.size<self.item['size'])
        digest=self.digest.hexdigest()
        self.stream.flush();os.fsync(self.stream.fileno());self.stream.close()
        suffix=Path(self.item['name']).suffix.lower()
        if suffix not in ('.sys','.trace','.txt','.ftrace','.html','.hitrace','.atrace'):suffix='.trace'
        path=self.directory/(digest+suffix)
        os.replace(_native_path(self.temporary),_native_path(path))
        self.closed=True
        return dict(storage_path=_native_path(path),size=self.size,sha256=digest)

    def abort(self):
        self.stream.close();self.temporary.unlink(missing_ok=True);self.closed=True


def acquire(store,entry,provider,cancelled,*,download_admission=None):
    """No database access, per-file publication gate or completion journal."""
    from .version_transfer import TRANSFER_ATTEMPTS,_retry_pause,download_slot,source_failure,transfer_into
    if cancelled():raise WorkbenchError('cancelled',409)
    entry.pop('fresh_bytes',None)
    cached=entry.get('legacy_file') or completed_file(object_directory(store,entry))
    if cached:return cached
    item,group=entry['item'],entry['group']
    from .version_trace_budget import UNKNOWN
    covered=UNKNOWN
    for attempt in range(1,TRANSFER_ATTEMPTS+1):
        if cancelled():raise WorkbenchError('cancelled',409)
        sink=TraceFileSink(object_directory(store,entry),item,entry['request']['limits'])
        if entry.get('extend_budget'):
            sink.extend_budget=entry['extend_budget']
            sink.covered=covered
        try:
            queued=monotonic()
            with download_slot(download_admission,cancelled):
                started=monotonic()
                transfer_into(provider,group,item,sink,cancelled)
                transferred=monotonic()
            if cancelled():raise WorkbenchError('cancelled',409)
            publishing=monotonic()
            result=sink.finish()
            entry['fresh_bytes']=result['size']
            LOG.info('stage=version_trace_transfer source=%s attempt=%d bytes=%d slot_wait_s=%.6f '
                     'transfer_s=%.6f finish_s=%.6f',entry['source'].get('source_id'),attempt,
                     result['size'],started-queued,transferred-started,monotonic()-publishing)
            return result
        except BaseException as error:
            from ..failure_diagnostics import preserve_failure
            with preserve_failure(error,'version_file_cleanup'):sink.abort()
            if isinstance(error,OSError):
                from .inputs import _disk_error
                raise _disk_error(error) from error
            if isinstance(error,WorkbenchError):error.acquisition_attempts=attempt
            if not source_failure(error) or not error.retryable or attempt==TRANSFER_ATTEMPTS:raise
            if sink.extend_budget:covered=sink.covered
            _retry_pause(cancelled,attempt)
