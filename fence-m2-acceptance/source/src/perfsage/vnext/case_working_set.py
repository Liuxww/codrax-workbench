"""Task-owned Trace copies; external inputs and their cache identities stay intact."""
from pathlib import Path
import os
import hashlib
from contextlib import contextmanager

from perfsage.source_identity import immutable_identity, fingerprint, LOCAL_KIND
from perfsage.result_retention import _owned_files
from perfsage.stage_cache_vnext import _native_path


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


def stage_sources(run, batch_id, sources, validate, cancelled):
    run_root = Path(run).resolve()
    root = run_root / 'case-inputs' / batch_id
    # Other source namespaces may be removed concurrently. Validate only our
    # subtree and its resolved ancestry, never enumerate another worker's tree.
    _owned_files(Path(_native_path(run_root)), Path(_native_path(root)))
    staged = []
    for source in sources:
        cancelled()
        if source.get('status') not in ('observed','discovered'):
            staged.append(source)
            continue
        try:
            error = validate(source) if source.get('file_identity') or not Path(_native_path(source.get('path',''))).is_file() else None
            if error:
                staged.append(dict(source, status='failed', error=error))
                continue
            original = Path(source['path'])
            original_io=Path(_native_path(original))
            original_attributes = fingerprint(original_io.stat())
        except OSError as exc:
            staged.append(dict(source,status='failed',error=str(exc),snapshot_validation='copy_failed_or_changed'))
            continue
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
            checksum = hashlib.sha256() if not source.get('file_identity') else None
            with original_io.open('rb') as incoming, temporary_io.open('wb') as outgoing:
                while True:
                    cancelled()
                    block = incoming.read(8 * 1024 * 1024)
                    if not block:
                        break
                    outgoing.write(block)
                    if checksum is not None:
                        checksum.update(block)
            error = validate(source) if source.get('file_identity') else None
            if error:
                raise ValueError(error)
            if fingerprint(original_io.stat()) != original_attributes:
                raise ValueError('external Trace changed during copy')
            if checksum is not None and source.get('sha256') and checksum.hexdigest() != source['sha256']:
                raise ValueError('external Trace content changed during copy')
            if temporary_io.stat().st_size != original_io.stat().st_size:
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
            staged.append(row)
        except (ValueError, OSError) as exc:
            staged.append(dict(source, status='failed', error=str(exc),
                               snapshot_validation='copy_failed_or_changed'))
        finally:
            if temporary_io.is_file():
                temporary_io.unlink()
    return staged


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
