"""Task-owned Trace copies; external inputs and their cache identities stay intact."""
from pathlib import Path
import os
import hashlib
from contextlib import contextmanager

from perfsage.source_identity import immutable_identity, fingerprint, LOCAL_KIND
from perfsage.result_retention import _owned_files
from perfsage.stage_cache_vnext import _native_path
from .source_prefetch import SourcePrefetch


@contextmanager
def staged_trace(run,path,config,cancelled):
    """A window/startup worker owns one raw copy for its actual parse lifetime."""
    from .importer import scan
    from perfsage.vnext.source_snapshot import _source_snapshot_error
    from perfsage.startup_checkpoint import check_cancelled
    batch_id='window-'+hashlib.sha256(str(path).encode('utf-8')).hexdigest()[:16]
    sources=scan([path],workers=1,max_bytes=int(config['budgets']['max_trace_bytes']),
        trace_conversion=config.get('trace_conversion'),immutable_sources={key:row['file_identity']
            for key,row in (config.get('source_contexts') or {}).items() if row.get('file_identity')})
    try:
        staged=stage_sources(run,batch_id,[sources[0].to_dict()],_source_snapshot_error,
                            lambda:check_cancelled(cancelled))[0]
        yield staged
    finally:
        remove_owned(run,Path(run)/'case-inputs'/batch_id)


def _stage_root(run, batch_id):
    run_root = Path(run).resolve()
    root = run_root / 'case-inputs' / batch_id
    _owned_files(Path(_native_path(run_root)), Path(_native_path(root)))
    return run_root, root


def stage_sources(run, batch_id, sources, validate, cancelled):
    run_root, root = _stage_root(run, batch_id)
    return [_stage_source(run_root, root, batch_id, source, validate, cancelled) for source in sources]


def _stage_source(run_root, root, batch_id, source, validate, cancelled):
    cancelled()
    if source.get('status') not in ('observed','discovered'):
        return source
    received=bool(source.get('acquired_ref'))
    try:
        error = validate(source) if not received and (source.get('file_identity') or not Path(_native_path(source.get('path',''))).is_file()) else None
        if error:
            return dict(source, status='failed', error=error)
        original = Path(source['path'])
        original_io=Path(_native_path(original))
        original_attributes = None if received else fingerprint(original_io.stat())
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
        checksum = hashlib.sha256() if not received and not source.get('file_identity') else None
        with original_io.open('rb') as incoming, temporary_io.open('wb') as outgoing:
            while True:
                cancelled()
                block = incoming.read(8 * 1024 * 1024)
                if not block:
                    break
                outgoing.write(block)
                if checksum is not None:
                    checksum.update(block)
        error = validate(source) if not received and source.get('file_identity') else None
        if error:
            raise ValueError(error)
        if not received and fingerprint(original_io.stat()) != original_attributes:
            raise ValueError('external Trace changed during copy')
        if checksum is not None and source.get('sha256') and checksum.hexdigest() != source['sha256']:
            raise ValueError('external Trace content changed during copy')
        if not received and temporary_io.stat().st_size != original_io.stat().st_size:
            raise ValueError('Trace copy size changed')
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


def remove_owned(run, target):
    """Validate the complete subtree before unlinking; never traverse symlinks."""
    root = Path(run).resolve()
    target = Path(target).absolute()
    target_io=Path(_native_path(target))
    if not target_io.exists():
        return
    paths = _owned_files(Path(_native_path(root)), target_io)
    for path in sorted(paths, key=lambda item: len(item.parts), reverse=True):
        if path.is_dir():
            path.rmdir()
        else:
            path.unlink()


def restore_sources(sources):
    """Report links refer to external originals, never deleted working copies."""
    for source in sources:
        if source.get('original_path'):
            source['path'] = source.pop('original_path')
            source.pop('local_copy_identity', None)


class WorkingSetPrefetch(SourcePrefetch):
    """Shared-file acquisition using the version pipeline's bounded prefetch."""
    def __init__(self,run,jobs,lanes,check,needed):
        import shutil
        self.run=Path(run);self.states={}
        planned=[job for job in jobs if needed(job)]
        self.eligible={id(job) for job in planned}
        super().__init__(planned,lanes,shutil.disk_usage(run).free,None,check,
                         lambda job:id(job) in self.eligible)

    def _make_pool(self,workers):
        from concurrent.futures import ThreadPoolExecutor
        return ThreadPoolExecutor(max_workers=8,thread_name_prefix='shared-copy')

    def _weight(self,job):
        from .source_lifecycle import SourceCapacityError
        weight=0
        for source in job['batch']['sources']:
            try:weight+=int(source.get('size_bytes') or Path(_native_path(source['path'])).stat().st_size)
            except OSError:pass  # Acquisition preserves the per-source error.
        if weight>self.capacity:
            raise SourceCapacityError('shared working set exceeds available local storage')
        return weight

    def _storage_blocked(self,job):
        from .source_lifecycle import SourceCapacityError
        if not self.futures:
            raise SourceCapacityError('shared copy storage retained by failed units; no room for next unit')

    def _submit(self,job):
        from .source_snapshot import _source_snapshot_error
        sources=job['batch']['sources'];unit=job['request']['unit_identity']
        root,batch=_stage_root(self.run,unit)
        futures=[];unique={}
        self.states[id(job)]=dict(unit=unit,sources=sources,futures=futures,claimed=False)
        for source in sources:
            key=(source['source_id'],source['path'])
            if key not in unique:
                unique[key]=self.pool.submit(_stage_source,root,batch,unit,source,_source_snapshot_error,self._check)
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
                if self.resident+self._weight(job)>self.capacity:self._storage_blocked(job)
            return super().ready(job)

    def acquired_job(self,job):
        from .source_snapshot import _source_snapshot_error
        with self.guard:
            if self.error is not None:raise self.error
            state=self.states[id(job)];state['claimed']=True
        rows=[]
        for source,future in zip(state['sources'],state['futures']):
            self._check();row=dict(future.result())
            error=_source_snapshot_error(source) or _source_snapshot_error(row)
            if error:row.update(status='failed',error=error,snapshot_validation='changed_or_missing')
            rows.append(row)
        return rows

    def _retire(self,job,weight):
        state=self.states.get(id(job))
        if state and not state['claimed']:
            # A reusable checkpoint may retire an unconsumed prefetch. Drain
            # its writers before deleting their directories.
            for future in state['futures']:
                future.cancel()
            from concurrent.futures import wait
            wait(state['futures'])
            remove_owned(self.run,self.run/'case-inputs'/state['unit'])
        self.states.pop(id(job),None)
        return weight if state and not (self.run/'case-inputs'/state['unit']).exists() else 0

    def _close_pending(self):
        from contextlib import ExitStack
        with ExitStack() as cleanup:
            for state in self.states.values():
                if not state['claimed']:
                    cleanup.callback(remove_owned,self.run,self.run/'case-inputs'/state['unit'])

    def __exit__(self,*exc):
        if len(exc)>1 and exc[1] is not None:
            from ..failure_diagnostics import preserve_failure
            with preserve_failure(exc[1],'shared_prefetch_cleanup'):super().__exit__(*exc)
        else:super().__exit__(*exc)


def release_batch(run, batch_id, sources, manifest):
    remove_owned(run, Path(run) / 'case-inputs' / batch_id)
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
