"""Unit-admitted temporary version Traces with file-only completion publication."""
import hashlib
import os
from pathlib import Path
import re
import tempfile
from threading import Lock

from .contracts import WorkbenchError
from ..stage_cache_vnext import _native_path


def cache_directory(store,project,dataset):
    return store.root/'projects'/project/'uploads'/('version-files-'+hashlib.sha256(dataset.encode()).hexdigest()[:24])


def object_directory(store,entry):
    row=entry['source']
    return Path(entry.get('unit_directory') or cache_directory(store,entry['dataset']['project_id'],entry['dataset']['id']))/hashlib.sha256(
        row.get('source_id',row['acquisition_identity']).encode()).hexdigest()[:24]


def completed_file(directory):
    if not directory.exists():return None
    # Only this object's directory is inspected, never the whole project.
    for path in sorted(Path(_native_path(directory)).iterdir()):
        if re.fullmatch(r'[0-9a-f]{64}\.(?:sys|trace|txt|ftrace|html|hitrace|atrace)',path.name) and path.is_file():
            return dict(storage_path=str(path),size=path.stat().st_size,sha256=path.name.split('.')[0])
    return None


class UnitCapacity:
    """Reuse the input ledger's chunk growth only when a size was unknown."""
    def __init__(self,store,job,directory,amounts,reserved,limit,owner):
        self.store,self.job,self.directory=store,job,directory
        self.amounts,self.reserved,self.limit,self.owner=amounts,reserved,limit,owner
        self.demanded=reserved
        self.lock=Lock()

    def reserve(self,key,size):
        from . import input_capacity as capacity
        with self.lock:
            prior=self.amounts.get(key,0)
            total=self.demanded+max(0,size-prior)
            if total>self.reserved:
                desired=max(total,self.reserved+capacity.GROWTH_BYTES)
                with self.store.db(write=True) as db:
                    current=db.execute('SELECT attempt,cancel_requested FROM jobs WHERE id=?',(self.job['id'],)).fetchone()
                    if not current or current['attempt']!=self.job['attempt'] or current['cancel_requested']:
                        raise WorkbenchError('cancelled',409)
                    kwargs=dict(persistent=True,owner_pid=self.owner[0],owner_identity=self.owner[1])
                    try:amount=capacity.reserve(db,self.job['project_id'],self.directory,self.directory,desired,self.limit,**kwargs)
                    except WorkbenchError as error:
                        if error.code!='capacity_exceeded' or desired==total:raise
                        amount=capacity.reserve(db,self.job['project_id'],self.directory,self.directory,total,self.limit,**kwargs)
                self.reserved=amount
            self.amounts[key]=max(prior,size)
            self.demanded=total


def admit(store,job,entries,*,unit_id=None):
    """Admit one working unit, keeping known-size transfers free of SQL writes."""
    from . import input_capacity as capacity
    from .processes import process_identity
    if not entries:return []
    owner=(os.getpid(),process_identity(os.getpid()))
    if len({str(object_directory(store,entry)) for entry in entries})>min(entry['request']['limits']['max_files'] for entry in entries):
        raise WorkbenchError('file_limit_exceeded',507)
    groups={}
    for entry in entries:
        data=entry['dataset'];directory=cache_directory(store,data['project_id'],data['id'])
        if unit_id is not None:
            directory=directory/('unit-'+hashlib.sha256((job['id']+':'+unit_id).encode()).hexdigest()[:24])
            entry['unit_directory']=str(directory)
        group=groups.setdefault(str(directory),dict(directory=directory,missing={},entry=entry,entries=[]))
        group['entries'].append(entry)
        if entry.get('legacy_file') or completed_file(object_directory(store,entry)):continue
        amount=entry['item'].get('size') or 0
        group['missing'][str(object_directory(store,entry))]=amount
    for group in groups.values():
        directory=group['directory'];directory.mkdir(parents=True,exist_ok=True)
        # This is a task-start census of its own cache, outside the SQL writer.
        group['bytes']=sum(path.stat().st_size for path in directory.rglob('*') if path.is_file())+sum(group['missing'].values())
    with store.db(write=True) as db:
        current=db.execute('SELECT attempt,cancel_requested FROM jobs WHERE id=?',(job['id'],)).fetchone()
        if not current or current['attempt']!=job['attempt'] or current['cancel_requested']:
            raise WorkbenchError('cancelled',409)
        for group in groups.values():
            dataset=group['entry']['dataset']['id']
            state=db.execute('SELECT status FROM datasets WHERE id=? AND project_id=?',(dataset,job['project_id'])).fetchone()
            from .dataset_deletion import require_available_state
            if not state:raise WorkbenchError('input_changed',409)
            require_available_state(state['status'])
            entry=group['entry']
            capacity.reserve(db,job['project_id'],group['directory'],group['directory'],group['bytes'],
                             entry['request']['limits']['max_project_bytes'],persistent=True,
                             owner_pid=owner[0],owner_identity=owner[1])
    for group in groups.values():
        budget=UnitCapacity(store,job,group['directory'],dict(group['missing']),group['bytes'],
                            group['entry']['request']['limits']['max_project_bytes'],owner)
        for entry in group['entries']:entry['unit_capacity']=budget
    return [(group['directory'],owner) for group in groups.values()]


def settle(store,allocations):
    """Once at task exit, retain only actual bytes; never refund a newer owner."""
    if not allocations:return
    from .input_capacity import key
    sizes=[(sum(path.stat().st_size for path in directory.rglob('*') if path.is_file()),key(directory),*owner)
           for directory,owner in allocations]
    with store.db(write=True,write_wait_seconds=0) as db:
        db.executemany('UPDATE input_capacity_reservations SET bytes=? WHERE part_path=? AND owner_pid=? AND owner_identity=?',sizes)


def release(store,job,entries):
    """Called only after a successful unit checkpoint; refund after actual unlink."""
    from ..vnext.task_publication import PublicationGate
    from ..vnext.case_working_set import remove_owned
    from .input_capacity import forget_removed
    groups={}
    for entry in entries:
        if entry.get('unit_directory'):groups.setdefault(entry['dataset']['id'],[]).append(entry)
    for dataset,items in groups.items():
        with PublicationGate(store.root/'dataset-deletions',dataset).hold():
            with store.db() as db:
                current=db.execute('SELECT attempt,cancel_requested FROM jobs WHERE id=?',(job['id'],)).fetchone()
            if not current or current['attempt']!=job['attempt'] or current['cancel_requested']:
                raise WorkbenchError('cancelled',409)
            removed=[]
            for path in dict.fromkeys(entry['unit_directory'] for entry in items):
                directory=Path(path).absolute()
                root=cache_directory(store,job['project_id'],dataset).absolute()
                if directory.parent!=root or not directory.name.startswith('unit-'):
                    raise WorkbenchError('input_changed',409)
                remove_owned(root,directory)
                removed.append(directory)
            forget_removed(store,removed)


class TraceFileSink:
    """The existing transport's narrow write/size/digest interface, without SQL."""
    def __init__(self,directory,item,limits,capacity=None):
        directory.mkdir(parents=True,exist_ok=True)
        self.directory,self.item,self.limits=directory,item,limits
        self.max_bytes=limits['max_project_bytes']
        descriptor,name=tempfile.mkstemp(suffix='.part',dir=directory)
        self.temporary=Path(name);self.stream=os.fdopen(descriptor,'wb')
        self.size=0;self.digest=hashlib.sha256();self.closed=False
        self.capacity=capacity

    def reserve(self,expected_size):
        if expected_size>self.max_bytes:raise WorkbenchError('capacity_exceeded',507)
        if self.capacity is not None:self.capacity.reserve(str(self.directory),expected_size)

    def write(self,block):
        if self.closed:raise WorkbenchError('upload_closed',409)
        if self.item.get('size') and self.size+len(block)>self.item['size']:
            raise WorkbenchError('version_content_changed',409)
        self.reserve(self.size+len(block))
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
        os.replace(_native_path(self.temporary),_native_path(path))
        self.closed=True
        return dict(storage_path=_native_path(path),size=self.size,sha256=digest)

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
        sink=TraceFileSink(object_directory(store,entry),item,entry['request']['limits'],entry.get('unit_capacity'))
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
