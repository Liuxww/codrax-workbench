"""Task-owned Trace copies; external inputs and their cache identities stay intact."""
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import os
import logging
import stat

from perfsage.source_identity import immutable_identity, fingerprint, KIND, LOCAL_KIND
from perfsage.result_retention import _owned_files
from perfsage.runtime_storage import artifact_directory,run_storage
from perfsage.stage_cache_vnext import _native_path
from .source_prefetch import SourcePrefetch
from .source_snapshot import _source_location_error, _source_snapshot_error
from .task_publication import open_slot


def _cifs_servers():
    """Map Linux discovery device IDs to the backing CIFS server."""
    if os.name != 'posix':
        return {}
    try:
        mounts = Path('/proc/self/mountinfo').read_text(encoding='utf-8', errors='surrogateescape')
    except FileNotFoundError:
        return {}  # Non-Linux POSIX hosts use discovery's device identity.
    servers = {}
    for mount in mounts.splitlines():
        fields, _, filesystem = mount.partition(' - ')
        kind, source, options = filesystem.split(' ', 2)
        if kind not in ('cifs', 'smb3'):
            continue
        host = next((option[5:] for option in options.split(',') if option.startswith('addr=')),
                    source.lstrip('/').split('/', 1)[0].casefold())
        major, minor = fields.split()[2].split(':')
        servers[os.makedev(int(major), int(minor))] = host
    return servers


def _mount_key(source, servers):
    """Group CIFS mounts by endpoint and other inputs by discovered device."""
    identity=source.get('file_identity') or {}
    observed=identity.get('fingerprint') or []
    if observed and observed[0]:
        device = observed[0]
        return ('cifs', servers[device]) if device in servers else ('device', device)
    # Legacy manifests without device observations keep one conservative pool.
    return ('legacy',Path(source['path']).anchor)


def _interleave_mounts(jobs, servers):
    """Vary the acquisition frontier only; retain unit/source compute order."""
    from collections import deque
    groups={}
    for job in jobs:
        sources=job['batch']['sources']
        key=_mount_key(sources[0], servers) if sources else ('empty',)
        groups.setdefault(key,deque()).append(job)
    pending=deque(groups.values());ordered=[]
    while pending:
        group=pending.popleft();ordered.append(group.popleft())
        if group:pending.append(group)
    return ordered


def _stage_root(directory, batch_id):
    owner = directory.parent
    root = directory / batch_id
    _owned_files(Path(_native_path(owner)), Path(_native_path(root)))
    return owner, root


def stage_sources(run, batch_id, sources, validate, cancelled, *, borrow_local=False):
    run_root, root = _stage_root(artifact_directory(Path(run).resolve(),'case-inputs',unit=batch_id), batch_id)
    device=Path(run).stat().st_dev if borrow_local else None
    return [_stage_source(run_root, root, batch_id, source, validate, cancelled, device) for source in sources]


def _stage_source(run_root, root, batch_id, source, validate, cancelled, borrow_device=None):
    cancelled()
    if source.get('status') not in ('observed','discovered'):
        return source
    received=bool(source.get('acquired_ref'))
    identity=source.get('local_copy_identity') or source.get('file_identity') or {}
    try:
        original = Path(source.get('path',''))
        original_io=Path(_native_path(original))
        error=None
        if not received:
            if identity.get('kind')==KIND and not source.get('acquisition_ref'):
                # The copy below opens the original; only probe its registered location here.
                error=_source_location_error(original,identity)
            elif source.get('file_identity') or not original_io.is_file():
                error=validate(source)
        if error:
            return dict(source, status='failed', error=error)
        if received and source.get('unit_download'):
            # Already isolated by job, unit and source, even on a separate Trace disk.
            if not stat.S_ISREG(original_io.stat().st_mode):
                raise OSError('published Trace is not a regular file: '+str(original))
            return source
        # A published download stays leased through publication. Unmanaged
        # writable files and registered shares still need an isolated copy.
        if borrow_device is not None and identity.get('kind')!=KIND:
            info=original_io.stat()
            if (info.st_dev==borrow_device and stat.S_ISREG(info.st_mode)
                    and (received or not info.st_mode & 0o222)):
                return source
    except OSError as exc:
        return dict(source,status='failed',error=str(exc),snapshot_validation='copy_failed_or_changed')
    # Keep the basename for existing metric locations and converter dispatch.
    target = root / source['source_id'] / original.name
    target.resolve().relative_to(run_root)
    target_io=Path(_native_path(target))
    target_io.parent.mkdir(parents=True, exist_ok=True)
    # Initial preflight checks every existing batch. Only this source's
    # subtree is touched now; rescanning its siblings after every copy
    # makes a batch quadratic. Ancestor links are still rejected by the
    # resolved-path check, and deletion validates the full tree again.
    _owned_files(Path(_native_path(run_root)), target_io.parent)
    temporary = target.with_suffix(target.suffix + '.copying')
    temporary_io=Path(_native_path(temporary))
    try:
        copied=0
        with original_io.open('rb') as incoming, temporary_io.open('wb') as outgoing:
            while True:
                cancelled()
                block = incoming.read(8 * 1024 * 1024)
                if not block:
                    break
                written=outgoing.write(block)
                if written!=len(block):raise OSError('short Trace copy write')
                copied+=written
        if temporary_io.stat().st_size!=copied:raise OSError('incomplete Trace copy: wrote %d bytes'%copied)
        os.replace(temporary_io, target_io)
        identity = immutable_identity(target, batch_id, fingerprint(target_io.stat()), kind=LOCAL_KIND)
        row = dict(source, path=str(target), original_path=str(original),
                   local_copy_identity=identity)
        # Preserve directory identity after relocating outside hitrace.
        from .case_identity import from_source
        case = from_source(source)
        if case:
            row.update(case)
        return row
    except (ValueError, OSError) as exc:
        return dict(source, status='failed', error=str(exc),
                    snapshot_validation='copy_failed_or_changed')
    finally:
        if temporary_io.is_file():
            temporary_io.unlink()


def remove_owned(run, target, *, keep_file=None):
    """Validate the complete subtree before unlinking. Keep referenced files and their parents."""
    root = Path(run).resolve()
    target = Path(target).absolute()
    target_io=Path(_native_path(target))
    if not target_io.exists():
        return
    paths = _owned_files(Path(_native_path(root)), target_io)
    for path in sorted(paths, key=lambda item: len(item.parts), reverse=True):
        if path.is_dir():
            if keep_file is not None and any(path.iterdir()):continue
            path.rmdir()
        elif keep_file is None or not keep_file(path):
            path.unlink()


class WorkingSetPrefetch(SourcePrefetch):
    """Shared-file acquisition using the version pipeline's bounded prefetch."""
    def __init__(self,run,jobs,lanes,check,needed,*,ordered=False):
        import shutil
        run=Path(run).resolve()
        storage=run_storage(run)
        self.copy_workers=storage.get('copy_workers_per_server',8)
        self.control=storage.get('control')
        self.states={}
        self.buffer_candidates=set()
        self.servers = _cifs_servers()
        planned = [job for job in jobs if needed(job)]
        if not ordered:
            planned = _interleave_mounts(planned, self.servers)
        self.eligible={id(job) for job in planned}
        self.directories={}
        self.devices={}
        self.free={}
        for job in planned:
            directory=artifact_directory(run,'case-inputs',storage=storage,unit=job['request']['unit_identity'])
            self.directories[id(job)]=directory
            if directory in self.devices:continue
            if directory.resolve()!=directory:raise ValueError('working data contains an external link')
            directory.mkdir(parents=True,exist_ok=True)
            device=directory.stat().st_dev
            self.devices[directory]=device
            if device not in self.free:self.free[device]=shutil.disk_usage(directory).free
        capacity=sum(self.free.values())
        super().__init__(planned,lanes,capacity,None,check,
                         lambda job:id(job) in self.eligible)
        self.max_pending = lanes
        logging.getLogger('perfsage.vnext').warning(
            'stage=shared_copy_admission resident_unit_limit=%d limit_bytes=%d',
            self.max_pending,self.capacity)

    def _make_pool(self,workers):
        from concurrent.futures import ThreadPoolExecutor
        mounts=dict.fromkeys(_mount_key(source, self.servers) for job in self.jobs for source in job['batch']['sources'])
        # Separate executors prevent one slow mount from occupying another's
        # copy turns. Default eight per endpoint, at most 64 threads per run.
        count=min(64,max(1,len(mounts)))
        lanes=min(self.copy_workers,max(1,64//count))
        pools=[ThreadPoolExecutor(max_workers=lanes,thread_name_prefix='shared-copy') for _ in range(count)]
        self.copy_pools={key:pools[index%count] for index,key in enumerate(mounts)}
        self._copy_executors=pools
        self.slot_roots={}
        if self.control:
            for kind,server in mounts:
                if kind=='cifs':
                    root=Path(self.control)/'io-capacity'/('cifs-'+sha256(server.encode()).hexdigest())
                    root.mkdir(parents=True,exist_ok=True)
                    self.slot_roots[kind,server]=root
        logging.getLogger('perfsage.vnext').warning(
            'stage=shared_copy_pool mounts=%d pools=%d workers_per_pool=%d total_workers=%d '
            'shared_cifs_servers=%d slots_per_server=%d',
            len(mounts),count,lanes,count*lanes,len(self.slot_roots),self.copy_workers)
        return None  # This adapter owns per-mount pools, drained by the hook.

    def _shutdown_pool(self):
        for pool in self._copy_executors:pool.shutdown(wait=True)

    def _weight(self,job):
        from .source_lifecycle import SourceCapacityError
        weight=0
        for source in job['batch']['sources']:
            try:
                size=source.get('size_bytes')
                if size is None:
                    observed=(source.get('file_identity') or {}).get('fingerprint') or []
                    size=observed[2] if len(observed)>2 else Path(_native_path(source['path'])).stat().st_size
                weight+=int(size)
            except OSError:pass  # Acquisition preserves the per-source error.
        if weight>self.capacity:
            raise SourceCapacityError('shared working set exceeds available local storage')
        return weight

    def _storage_full(self,job,weight):
        return weight>self.free[self.devices[self.directories[id(job)]]]

    def _adjust_resident(self,job,delta):
        super()._adjust_resident(job,delta)
        self.free[self.devices[self.directories[id(job)]]]-=delta

    def release_copy(self,job):
        if id(job) in self.states:
            directory=self.directories[id(job)]
            remove_owned(directory.parent,directory/job['request']['unit_identity'])
        self.release(job)
        self.eligible.remove(id(job))

    def _storage_blocked(self,job):
        from .source_lifecycle import SourceCapacityError
        device=self.devices[self.directories[id(job)]]
        if not any(self.devices[self.directories[key]]==device for key in self.futures):
            raise SourceCapacityError(f'shared copy storage retained by failed units or insufficient space on device {device}, available={self.free[device]}')

    def prefer_buffer(self,job):
        """The private read buffer replaces the staging file, including on remote mounts."""
        self.buffer_candidates.add(id(job))

    @contextmanager
    def _read_slot(self,source):
        # Each workbench task has its own executors. Use the local control
        # disk for cross-process admission, including aliases of one server.
        root=self.slot_roots.get(_mount_key(source,self.servers))
        if root is None:
            yield
            return
        while True:
            self._check()
            for index in range(self.copy_workers):
                slot=open_slot(root/f'{index}.lock')
                if slot is not None:
                    with slot:
                        yield
                    return
            self.stop.wait(.05)

    @contextmanager
    def _open_buffer(self,source):
        with self._read_slot(source):
            error=_source_snapshot_error(source,probe_readable=False)
            if error:
                source.update(status='failed',error=error,snapshot_validation='changed_or_missing')
                yield None
                return
            # The real read checks readability. Do not open the share twice.
            with open(_native_path(source['path']),'rb',buffering=0) as stream:
                yield stream

    def read_buffers(self,job,*,reservation,max_trace_bytes,cancelled,stream_lease=None):
        from .source_preparation import read_window_inputs, native_raw_format
        sources=job['request']['manifest']['sources']
        # Shared snapshots must be complete before giving up their read slot.
        if any(
                (s.get('file_identity') or {}).get('kind')==KIND or
                _mount_key(s,self.servers)[0]=='cifs' or Path(s['path']).drive.startswith('\\\\')
                for s in sources):
            stream_lease=None
        rows=[dict(source) for source in sources]
        sizes={s['source_id']:s['size_bytes'] for s in job['batch']['sources']}
        if reservation<sum(sizes.values()):
            # The scheduler admitted one complete side of a registered pair.
            # Never open the other side for a speculative buffer read.
            index=next(i for i,s in enumerate(sources) if sizes[s['source_id']]==reservation)
            source=sources[index]
            pool=self.copy_pools[_mount_key(source,self.servers)]
            buffers=[None,None]
            buffers[index],=pool.submit(read_window_inputs,[source],[rows[index]],
                reservation=reservation,max_trace_bytes=max_trace_bytes,cancelled=cancelled,
                shared_open=self._open_buffer).result()
        # Each side owns its slice of the existing reservation and read slots.
        elif (len(sources)>1 and job['request'].get('frame_fact_window_ms')
                and all(size>8*1024*1024 for size in sizes.values())
                and (stream_lease is None or len(sources)==2 or all(native_raw_format(s)=='text_ftrace' for s in sources))):
            from concurrent.futures import wait
            pending=[]
            try:
                for source,row in zip(sources,rows):
                    pool=self.copy_pools[_mount_key(source,self.servers)]
                    pending.append(pool.submit(read_window_inputs,[source],[row],
                        reservation=sizes[source['source_id']],max_trace_bytes=max_trace_bytes,
                        cancelled=cancelled,shared_open=self._open_buffer))
                buffers=[future.result()[0] for future in pending]
            finally:
                wait([f for f in pending if not f.cancel()])
        else:
            pool=self.copy_pools[_mount_key(sources[0],self.servers)]
            buffers=pool.submit(read_window_inputs,sources,rows,reservation=reservation,
                max_trace_bytes=max_trace_bytes,cancelled=cancelled,shared_open=self._open_buffer,
                stream_lease=stream_lease).result()
        # Keep a successful private read even when its peer outgrew its grant.
        missing=[i for i,(row,buf) in enumerate(zip(rows,buffers))
                 if buf is None and row.get('status') in ('observed','discovered')]
        if missing:
            if not (len(rows)==2 and job['request'].get('frame_fact_window_ms')
                    and all((s.get('file_identity') or {}).get('kind')==KIND for s in sources)
                    and any(buf is not None for buf in buffers)):
                return None,None
            index,=missing
            rows[index],=self.acquired_job(job,copy_id=sources[index]['source_id'])
        return rows,buffers

    def _submit(self,job):
        if id(job) in self.buffer_candidates:
            # Keep the usual frontier and disk reservation for a possible
            # fallback. The input worker owns the global buffer lease.
            return []
        return self._submit_copies(job)

    def _submit_copies(self,job,copy_id=None):
        sources=job['batch']['sources'];unit=job['request']['unit_identity']
        if copy_id is not None:sources=[s for s in sources if s['source_id']==copy_id]
        root,batch=_stage_root(self.directories[id(job)],unit)
        device=self.devices[self.directories[id(job)]]
        logging.getLogger('perfsage.vnext').info('stage=shared_copy_device unit=%s device=%s remaining_bytes=%d',
                                                unit,device,self.free[device])
        futures=[];unique={}
        self.states[id(job)]=dict(unit=unit,sources=sources,futures=futures,claimed=False)
        def copy(source):
            with self._read_slot(source):
                return _stage_source(root,batch,unit,source,_source_snapshot_error,self._check)
        for source in sources:
            key=(source['source_id'],source['path'])
            if key not in unique:
                unique[key]=self.copy_pools[_mount_key(source, self.servers)].submit(copy,source)
            futures.append(unique[key])
        return futures

    def _done(self,pending):
        return all(future.done() for future in pending)

    def _result(self,pending):
        return [future.result() for future in pending]

    def _cancel(self,pending):
        for future in pending:future.cancel()

    def contains_job(self,job):
        return id(job) in self.eligible

    def ready(self,job):
        with self.guard:
            if self.contains_job(job) and id(job) not in self.futures and not self.futures:
                if self._storage_full(job,self._weight(job)):self._storage_blocked(job)
            return super().ready(job)

    def acquired_job(self,job,*,copy_id=None):
        with self.guard:
            if self.error is not None:raise self.error
            if id(job) in self.buffer_candidates:
                self._submit_copies(job,copy_id)
            state=self.states[id(job)];state['claimed']=True
        rows=[]
        for source,future in zip(state['sources'],state['futures']):
            self._check();row=dict(future.result())
            with self._read_slot(source):
                error=_source_snapshot_error(source)
            error=error or _source_snapshot_error(row)
            if error:row.update(status='failed',error=error,snapshot_validation='changed_or_missing')
            rows.append(row)
        return rows

    def _retire(self,job,weight):
        state=self.states.get(id(job))
        if state is None:return weight  # No disk copy was submitted.
        if not state['claimed']:
            # A reusable checkpoint may retire an unconsumed prefetch. Drain
            # its writers before deleting their directories.
            for future in state['futures']:
                future.cancel()
            from concurrent.futures import wait
            wait(state['futures'])
            directory=self.directories[id(job)]
            remove_owned(directory.parent,directory/state['unit'])
        self.states.pop(id(job),None)
        return weight if not (self.directories[id(job)]/state['unit']).exists() else 0

    def _close_pending(self):
        from contextlib import ExitStack
        with ExitStack() as cleanup:
            for key,state in self.states.items():
                if not state['claimed']:
                    directory=self.directories[key]
                    cleanup.callback(remove_owned,directory.parent,directory/state['unit'])

    def __exit__(self,*exc):
        if len(exc)>1 and exc[1] is not None:
            from ..failure_diagnostics import preserve_failure
            with preserve_failure(exc[1],'shared_prefetch_cleanup'):super().__exit__(*exc)
        else:super().__exit__(*exc)


def release_batch(run, batch_id, sources, manifest):
    directory=artifact_directory(Path(run).resolve(),'case-inputs',unit=batch_id)
    remove_owned(directory.parent,directory/batch_id)
    # Old manifests may use shared caches. Never remove those.
    if manifest.get('cache_scope') != 'run':
        return
    from perfsage.result_retention import source_cache_root, cache_home
    if manifest.get('_case_cache_namespace'):
        remove_owned(run, cache_home(run, manifest))
        return
    remove_owned(run, source_cache_root(run, manifest))
    for name in ('fact-query-cache.sqlite', 'analysis-cache.sqlite'):
        for suffix in ('', '-wal', '-shm', '.artifacts', '.leases'):
            remove_owned(run, Path(run) / (name + suffix))
