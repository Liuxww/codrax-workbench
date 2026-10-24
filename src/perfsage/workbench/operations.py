"""Local operator backup/restore; never exposed as arbitrary HTTP paths."""
import hashlib
from contextlib import closing
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import sqlite3
import tempfile
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED, ZIP_STORED

from .contracts import WorkbenchError
from .inputs import _fingerprint, resolve_relative
from .storage import Store, encode, SCHEMA_VERSION

MAX_BACKUP_FILES = 100000
MAX_MANIFEST_BYTES = 32 * 1024 * 1024


def _check_disk_space(directory,required,*,code,progress=None,files=0):
    free=shutil.disk_usage(directory).free
    if progress:progress(dict(phase='capacity',bytes=required,free_bytes=free,files=files))
    if required>free:
        raise WorkbenchError(code,507,message='%s: required %.2f GiB, available %.2f GiB, files %d, target %s' %
                             (code,required/1024**3,free/1024**3,files,directory))


def _sqlite_snapshot(source, destination, progress=None):
    with closing(sqlite3.connect(str(source))) as src, closing(sqlite3.connect(str(destination))) as dst:
        src.backup(dst,pages=256,progress=(lambda status,remaining,total:
                   progress(dict(phase='snapshot',file=source.name,pages=total-remaining,total_pages=total))) if progress else None)


def backup(store, destination, full=False, *, compression='deflated', progress=None,omit_completed_work=False,omit_raw_traces=False):
    """Snapshot metadata, optionally managed project files, while dispatch is stopped."""
    from .processes import DispatcherLock
    if compression not in ('deflated','stored'):raise ValueError('Unsupported backup compression')
    if (omit_completed_work or omit_raw_traces) and not full:raise ValueError('Work/input omission requires a managed-files backup')
    def notify(**event):
        if progress:progress(event)
    notify(phase='starting')
    destination = Path(destination).absolute()
    if destination.exists():
        raise WorkbenchError('backup_destination_exists', 409)
    try:
        destination.relative_to(store.root)
    except ValueError:
        pass
    else:
        raise WorkbenchError('backup_destination_inside_workspace')
    lock = DispatcherLock(store.root / 'scheduler.lock')
    lock.acquire()
    try:
        with tempfile.TemporaryDirectory(prefix='perfsage-backup-') as temporary:
            staging = Path(temporary)
            database = staging / 'service.sqlite'
            _sqlite_snapshot(store.path, database,progress)
            with closing(sqlite3.connect(str(database))) as db:
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='result_archives'").fetchone() and db.execute("SELECT 1 FROM result_archives WHERE state IN ('archiving','restoring') LIMIT 1").fetchone():
                    raise WorkbenchError('backup_requires_stopped_transfers',409)
                if full and db.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('running','preparing')").fetchone()[0]:
                    raise WorkbenchError('backup_requires_stopped_jobs', 409)
                selection=None
                if omit_completed_work or omit_raw_traces:
                    from .backup_selection import BackupSelection
                    selection=BackupSelection(store.root,db,omit_completed_work=omit_completed_work,omit_raw_traces=omit_raw_traces)
            paths = [('service.sqlite', database)]
            marker=store.root/'frame-marker-statistics.sqlite'
            if marker.is_file():
                saved_marker=staging/marker.name
                _sqlite_snapshot(marker,saved_marker,progress)
                paths.append((marker.name,saved_marker))
            skipped=[]
            excluded=[]
            raw_references=sorted(path.relative_to(store.root).as_posix() for path in selection.raw_paths) if omit_raw_traces else []
            def skip_missing(relative):
                skipped.append(relative)
                notify(phase='skipped',file=relative,reason='file_disappeared')
            notify(phase='scan',files=len(paths))
            if full:
                # e is the bounded-path engine workspace; projects stores uploads.
                # No external approved roots are traversed, even when referenced.
                for managed_name in ('projects', 'e'):
                    if not (store.root / managed_name).exists():
                        continue
                    resolve_relative(store.root, managed_name)
                    for current, directories, files in os.walk(store.root / managed_name, followlinks=False):
                        notify(phase='scan',files=len(paths))
                        for name in directories + files:
                            try:
                                resolve_relative(store.root, str((Path(current) / name).relative_to(store.root)))
                            except WorkbenchError as exc:
                                if not isinstance(exc.__cause__,FileNotFoundError):raise
                        if selection:
                            for name in list(directories):
                                candidate=Path(current)/name
                                if selection.omit(candidate,is_directory=True):
                                    directories.remove(name)
                                    relative=candidate.relative_to(store.root).as_posix()
                                    excluded.append(relative)
                                    notify(phase='excluded',file=relative)
                        for name in sorted(files):
                            path = Path(current) / name
                            if name.endswith(('-wal', '-shm', '.part')):
                                continue
                            relative = path.relative_to(store.root).as_posix()
                            if selection and selection.omit(path):
                                raw=omit_raw_traces and selection.is_raw_trace(path)
                                if raw:raw_references.append(relative)
                                excluded.append(relative);notify(phase='excluded',file=relative,reason='raw_trace' if raw else 'completed_work')
                                continue
                            if path.suffix in ('.sqlite', '.db'):
                                try:path.stat()
                                except FileNotFoundError:
                                    skip_missing(relative)
                                    continue
                                target = staging / relative
                                target.parent.mkdir(parents=True, exist_ok=True)
                                _sqlite_snapshot(path, target,progress)
                                path = target
                            paths.append((relative, path))
            available=[];total_bytes=0
            for relative,path in paths:
                try:size=path.stat().st_size
                except FileNotFoundError:
                    if relative=='service.sqlite':raise
                    skip_missing(relative)
                    continue
                available.append((relative,path,size));total_bytes+=size
            paths=available
            if len(paths) > MAX_BACKUP_FILES:
                raise WorkbenchError('backup_file_count_exceeded',507,message='backup_file_count_exceeded: files %d, limit %d' % (len(paths),MAX_BACKUP_FILES))
            manifest = dict(schema=1, full=bool(full), original_workspace=str(store.root), files=[],skipped=skipped,
                            policy='results_and_recovery_without_raw_traces' if omit_raw_traces else 'completed_results_and_recovery' if omit_completed_work else 'full' if full else 'metadata',excluded=excluded,
                            raw_trace_references=list(dict.fromkeys(raw_references)))
            destination.parent.mkdir(parents=True, exist_ok=True)
            # Stored ZIP requires the payload plus headers/manifest. DEFLATE can
            # slightly expand incompressible data; reserve an explicit margin.
            overhead=sum(512+6*len(relative.encode('utf-8')) for relative,_,_ in paths)
            required=total_bytes+(total_bytes//1000 if compression=='deflated' else 0)+overhead+len(encode(manifest).encode('utf-8'))+65536
            _check_disk_space(destination.parent,required,code='backup_disk_space_insufficient',progress=progress,files=len(paths))
            copied=0
            total_files=len(paths)
            notify(phase='write',bytes=copied,total_bytes=total_bytes,files=0,total_files=len(paths))
            try:
                with destination.open('xb') as output, ZipFile(output, 'w', ZIP_STORED if compression=='stored' else ZIP_DEFLATED) as archive:
                    for relative,path,size in paths:
                        try:before = _fingerprint(path.stat())
                        except FileNotFoundError:
                            if relative=='service.sqlite':raise
                            skip_missing(relative);total_bytes-=size;total_files-=1
                            continue
                        index=len(manifest['files'])
                        digest = hashlib.sha256()
                        try:source=path.open('rb')
                        except FileNotFoundError:
                            if relative=='service.sqlite':raise
                            skip_missing(relative);total_bytes-=size;total_files-=1
                            continue
                        with source, archive.open(relative, 'w',force_zip64=True) as target:
                            for block in iter(lambda: source.read(1024 * 1024), b''):
                                digest.update(block)
                                target.write(block)
                                copied+=len(block)
                                notify(phase='write',bytes=copied,total_bytes=total_bytes,files=index,total_files=total_files)
                        try:after=_fingerprint(path.stat())
                        except FileNotFoundError:
                            raise WorkbenchError('backup_input_changed',409) from None
                        if after != before:
                            raise WorkbenchError('backup_input_changed', 409)
                        manifest['files'].append(dict(path=relative, size=before[2], sha256=digest.hexdigest()))
                        notify(phase='write',bytes=copied,total_bytes=total_bytes,files=index+1,total_files=total_files)
                    encoded_manifest=encode(manifest).encode('utf-8')
                    if len(encoded_manifest)>MAX_MANIFEST_BYTES:
                        raise WorkbenchError('backup_manifest_capacity_exceeded',507)
                    archive.writestr('backup-manifest.json', encoded_manifest)
                count=len(manifest['files'])
                notify(phase='complete',bytes=copied,total_bytes=total_bytes,files=count,total_files=count)
                return dict(path=str(destination), full=bool(full), files=count, bytes=sum(row['size'] for row in manifest['files']),skipped=len(skipped),excluded=len(excluded))
            except BaseException:
                destination.unlink(missing_ok=True)
                raise
    finally:
        lock.close()


def _remap(path, original, destination):
    try:
        relative = Path(path).absolute().relative_to(Path(original).absolute())
    except (ValueError, TypeError):
        return None
    if not relative.parts or relative.parts[0] not in ('projects', 'e'):
        return None
    return str(destination / relative)


def restore(archive, destination):
    """Restore only validated members into a new workspace; invalidate external refs."""
    destination = Path(destination).absolute()
    if destination.exists():
        raise WorkbenchError('restore_destination_exists', 409)
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix='perfsage-restore-', dir=destination.parent))
    try:
        with ZipFile(archive) as source:
            infos = source.infolist()
            names = [info.filename for info in infos]
            if len(names) != len(set(names)) or len(infos) > MAX_BACKUP_FILES + 1:
                raise WorkbenchError('invalid_backup')
            _check_disk_space(destination.parent,sum(info.file_size for info in infos)+len(infos)*4096,
                              code='restore_disk_space_insufficient',files=len(infos))
            if 'service.sqlite' not in names or 'backup-manifest.json' not in names or source.getinfo('backup-manifest.json').file_size > MAX_MANIFEST_BYTES:
                raise WorkbenchError('invalid_backup')
            manifest = json.loads(source.read('backup-manifest.json'))
            if manifest.get('schema') != 1 or not isinstance(manifest.get('full'), bool):
                raise WorkbenchError('unsupported_backup_schema')
            files = manifest['files']
            if set(names) != {row['path'] for row in files} | {'backup-manifest.json'} or len(files) != len(names) - 1:
                raise WorkbenchError('invalid_backup')
            for row in files:
                relative = row['path']
                parts = PurePosixPath(relative).parts
                if not parts or relative.startswith('/') or any(part in ('..', '.') or ':' in part or '\\' in part for part in parts):
                    raise WorkbenchError('invalid_backup_path')
                reserved = {'CON', 'PRN', 'AUX', 'NUL'} | {'COM%d' % n for n in range(1, 10)} | {'LPT%d' % n for n in range(1, 10)}
                if any(part.rstrip(' .') != part or part.split('.')[0].upper() in reserved for part in parts):
                    raise WorkbenchError('invalid_backup_path')
                if relative not in ('service.sqlite','frame-marker-statistics.sqlite') and (not manifest['full'] or parts[0] not in ('projects', 'e')):
                    raise WorkbenchError('invalid_backup_path')
                info = source.getinfo(relative)
                if (info.external_attr >> 16) & 0o170000 == 0o120000 or info.file_size != row['size']:
                    raise WorkbenchError('invalid_backup')
                target = staging.joinpath(*parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                digest = hashlib.sha256()
                with source.open(info) as member, target.open('xb') as output:
                    for block in iter(lambda: member.read(1024 * 1024), b''):
                        digest.update(block)
                        output.write(block)
                if digest.hexdigest() != row['sha256']:
                    raise WorkbenchError('backup_checksum_mismatch')
        store = Store(staging)
        marker=staging/'frame-marker-statistics.sqlite'
        if marker.is_file():
            with closing(sqlite3.connect(marker.resolve().as_uri()+'?mode=ro',uri=True)) as stats:
                if stats.execute('PRAGMA integrity_check').fetchone()[0]!='ok':
                    raise WorkbenchError('invalid_backup_database')
        with store.db(write=True) as db:
            if db.execute('PRAGMA user_version').fetchone()[0] not in range(1,SCHEMA_VERSION+1) or db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise WorkbenchError('invalid_backup_database')
            db.execute('DELETE FROM sessions')
            db.execute('DELETE FROM login_attempts')
            db.execute("UPDATE jobs SET status='recovery_required',pid=NULL,start_identity=NULL,explicit_resume=0 WHERE status IN ('running','preparing','queued','accepted')")
            # Removing the approval avoids treating an empty path as the cwd.
            db.execute('DELETE FROM import_roots')
            for asset in db.execute('SELECT * FROM assets').fetchall():
                mapped = _remap(asset['storage_path'], manifest['original_workspace'], destination) if manifest['full'] and not asset['root_id'] else None
                available = bool(mapped and (staging / Path(mapped).relative_to(destination)).is_file())
                db.execute('UPDATE assets SET storage_path=?,available=? WHERE id=?', (mapped or '', int(available), asset['id']))
            for artifact in db.execute('SELECT * FROM artifacts').fetchall():
                if artifact['state']=='archived':
                    # Remote archive identity lives in result_archives and must
                    # survive service metadata recovery even without local files.
                    mapped=_remap(artifact['path'],manifest['original_workspace'],destination)
                    db.execute('UPDATE artifacts SET path=? WHERE id=?',(mapped or '',artifact['id']))
                    continue
                mapped = _remap(artifact['path'], manifest['original_workspace'], destination) if manifest['full'] else None
                available = bool(mapped and (staging / Path(mapped).relative_to(destination)).is_file())
                db.execute('UPDATE artifacts SET path=?,state=? WHERE id=?', (mapped or '', 'published' if available else 'unavailable', artifact['id']))
            for dataset in db.execute('SELECT * FROM datasets').fetchall():
                if not dataset['manifest']:
                    continue
                frozen = json.loads(dataset['manifest'])
                usable = []
                for entry in frozen.get('entries', []):
                    asset = db.execute('SELECT storage_path,available FROM assets WHERE id=?', (entry['asset_id'],)).fetchone()
                    if not asset or not asset['available']:
                        frozen.setdefault('errors', []).append(dict(asset_id=entry['asset_id'], name=entry['name'], error_code='restore_source_unavailable'))
                        continue
                    entry['path'] = asset['storage_path']
                    entry['fingerprint'] = _fingerprint((staging / Path(entry['path']).relative_to(destination)).stat())
                    usable.append(entry)
                frozen['entries'] = usable
                frozen['candidates'] = list(usable)
                db.execute('UPDATE datasets SET manifest=?,status=?,error_code=? WHERE id=?',
                           (encode(frozen), 'ready' if usable else 'failed', 'restore_source_unavailable' if len(usable) != len(json.loads(dataset['manifest']).get('entries', [])) else dataset['error_code'], dataset['id']))
        store.initialize()
        os.rename(staging, destination)
        from .report_index import refresh_restored_seals
        refresh_restored_seals(Store(destination))
        return dict(workspace=str(destination), full=manifest['full'], external_sources_available=False)
    except (BadZipFile, sqlite3.DatabaseError, ValueError, KeyError, TypeError) as exc:
        raise WorkbenchError('invalid_backup') from exc
    finally:
        if staging.exists():
            shutil.rmtree(staging)
