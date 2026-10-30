"""Task-admitted version Trace files: completion is an atomic rename, not SQL."""
import hashlib
import os
from pathlib import Path
import re
import tempfile

from .contracts import WorkbenchError


def cache_directory(store,project,dataset):
    return store.root/'projects'/project/'uploads'/('version-files-'+hashlib.sha256(dataset.encode()).hexdigest()[:24])


def object_directory(store,entry):
    row=entry['source']
    return cache_directory(store,entry['dataset']['project_id'],entry['dataset']['id'])/hashlib.sha256(
        row.get('source_id',row['acquisition_identity']).encode()).hexdigest()[:24]


def completed_file(directory):
    if not directory.exists():return None
    # Only this object's directory is inspected, never the whole project.
    for path in sorted(directory.iterdir()):
        if re.fullmatch(r'[0-9a-f]{64}\.(?:sys|trace|txt|ftrace|html|hitrace|atrace)',path.name) and path.is_file():
            return dict(storage_path=str(path),size=path.stat().st_size,sha256=path.name.split('.')[0])
    return None


def admit(store,job,entries):
    """One SQL admission for all selected datasets; downloads never write SQL.

    A persistent directory allocation also accounts for retained files after
    task exit. Explicit physical deletion is the only operation that refunds it.
    """
    from . import input_capacity as capacity
    from .processes import process_identity
    if not entries:return []
    owner=(os.getpid(),process_identity(os.getpid()))
    if len({str(object_directory(store,entry)) for entry in entries})>min(entry['request']['limits']['max_files'] for entry in entries):
        raise WorkbenchError('file_limit_exceeded',507)
    groups={}
    for entry in entries:
        data=entry['dataset'];directory=cache_directory(store,data['project_id'],data['id'])
        group=groups.setdefault(data['id'],dict(directory=directory,missing={},entry=entry))
        if entry.get('legacy_file') or completed_file(object_directory(store,entry)):continue
        amount=entry['item'].get('size') or entry['request']['limits']['max_upload_bytes']
        if amount>entry['request']['limits']['max_upload_bytes']:raise WorkbenchError('upload_too_large',507)
        group['missing'][str(object_directory(store,entry))]=amount
    for group in groups.values():
        directory=group['directory'];directory.mkdir(parents=True,exist_ok=True)
        # This is a task-start census of its own cache, outside the SQL writer.
        group['bytes']=sum(path.stat().st_size for path in directory.rglob('*') if path.is_file())+sum(group['missing'].values())
    with store.db(write=True) as db:
        current=db.execute('SELECT attempt,cancel_requested FROM jobs WHERE id=?',(job['id'],)).fetchone()
        if not current or current['attempt']!=job['attempt'] or current['cancel_requested']:
            raise WorkbenchError('cancelled',409)
        for dataset,group in groups.items():
            state=db.execute('SELECT status FROM datasets WHERE id=? AND project_id=?',(dataset,job['project_id'])).fetchone()
            from .dataset_deletion import require_available_state
            if not state:raise WorkbenchError('input_changed',409)
            require_available_state(state['status'])
            entry=group['entry']
            capacity.reserve(db,job['project_id'],group['directory'],group['directory'],group['bytes'],
                             entry['request']['limits']['max_project_bytes'],persistent=True,
                             owner_pid=owner[0],owner_identity=owner[1])
    return [(group['directory'],owner) for group in groups.values()]


def settle(store,allocations):
    """Once at task exit, retain only actual bytes; never refund a newer owner."""
    if not allocations:return
    from .input_capacity import key
    sizes=[(sum(path.stat().st_size for path in directory.rglob('*') if path.is_file()),key(directory),*owner)
           for directory,owner in allocations]
    with store.db(write=True,write_wait_seconds=0) as db:
        db.executemany('UPDATE input_capacity_reservations SET bytes=? WHERE part_path=? AND owner_pid=? AND owner_identity=?',sizes)


class TraceFileSink:
    """The existing transport's narrow write/size/digest interface, without SQL."""
    def __init__(self,directory,item,limits):
        directory.mkdir(parents=True,exist_ok=True)
        self.directory,self.item,self.limits=directory,item,limits
        descriptor,name=tempfile.mkstemp(suffix='.part',dir=directory)
        self.temporary=Path(name);self.stream=os.fdopen(descriptor,'wb')
        self.size=0;self.digest=hashlib.sha256();self.closed=False

    def write(self,block):
        if self.closed:raise WorkbenchError('upload_closed',409)
        if self.size+len(block)>min(self.limits['max_upload_bytes'],self.item.get('size') or self.limits['max_upload_bytes']):
            raise WorkbenchError('upload_too_large',507)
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
        if self.item.get('sha256') and digest!=self.item['sha256']:
            raise WorkbenchError('version_content_changed',409)
        self.stream.flush();os.fsync(self.stream.fileno());self.stream.close()
        suffix=Path(self.item['name']).suffix.lower()
        if suffix not in ('.sys','.trace','.txt','.ftrace','.html','.hitrace','.atrace'):suffix='.trace'
        path=self.directory/(digest+suffix)
        os.replace(self.temporary,path)
        self.closed=True
        return dict(storage_path=str(path),size=self.size,sha256=digest)

    def abort(self):
        self.stream.close();self.temporary.unlink(missing_ok=True);self.closed=True


def acquire(store,entry,provider,cancelled):
    """No database access, per-file publication gate or completion journal."""
    from .version_transfer import TRANSFER_ATTEMPTS,_retry_pause,source_failure,transfer_into
    if cancelled():raise WorkbenchError('cancelled',409)
    cached=entry.get('legacy_file') or completed_file(object_directory(store,entry))
    if cached:return cached
    item,group=entry['item'],entry['group']
    for attempt in range(1,TRANSFER_ATTEMPTS+1):
        if cancelled():raise WorkbenchError('cancelled',409)
        sink=TraceFileSink(object_directory(store,entry),item,entry['request']['limits'])
        try:
            transfer_into(provider,group,item,sink,cancelled)
            if cancelled():raise WorkbenchError('cancelled',409)
            return sink.finish()
        except BaseException as error:
            from ..failure_diagnostics import preserve_failure
            with preserve_failure(error,'version_file_cleanup'):sink.abort()
            if isinstance(error,OSError):
                from .inputs import _disk_error
                raise _disk_error(error) from error
            if isinstance(error,WorkbenchError):error.acquisition_attempts=attempt
            if not source_failure(error) or not error.retryable or attempt==TRANSFER_ATTEMPTS:raise
            _retry_pause(cancelled,attempt)
