"""Stream uploaded ZIP members into managed assets before input discovery."""
import hashlib
from pathlib import Path, PurePosixPath
import shutil
import stat
import tempfile
from contextlib import nullcontext
from zipfile import ZipFile, BadZipFile, LargeZipFile

from .contracts import WorkbenchError


def expand(store,dataset,sources,limits,cancelled):
    from .inputs import UploadSink,_authorized_path,_check_cancel,_fingerprint,_hash
    from ..vnext.importer import TRACE_EXTENSIONS
    result=[]
    for source in sources:
        if not isinstance(source,dict) or not source.get('asset_id') or source.get('kind','trace') not in ('trace','operations'):
            result.append(source);continue
        with store.db() as db:
            row=db.execute('SELECT * FROM assets WHERE id=? AND project_id=?',(source['asset_id'],dataset['project_id'])).fetchone()
        if not row or not row['name'].lower().endswith('.zip'):
            result.append(source);continue
        path,_=_authorized_path(store,dataset['project_id'],source)
        before=_fingerprint(path.stat())
        if _hash(path,before,cancelled)!=row['sha256']:raise WorkbenchError('input_changed',409)
        parent=store.project_dir(dataset['project_id'])/'uploads'
        parent.mkdir(parents=True,exist_ok=True)
        stage=Path(tempfile.mkdtemp(prefix='zip-',dir=parent));published=False;reservation=None
        try:
            members=[];seen=set()
            with ZipFile(path) as archive:
                infos=archive.infolist()
                if len(infos)>limits['max_files']:raise WorkbenchError('file_limit_exceeded',507)
                if sum(item.file_size for item in infos)>limits['max_project_bytes']:raise WorkbenchError('capacity_exceeded',507)
                selected=[]
                with store.db() as db:
                    registered={r['id']:dict(r) for r in db.execute('SELECT * FROM assets WHERE project_id=?',(dataset['project_id'],))}
                for item in infos:
                    _check_cancel(cancelled)
                    name=item.filename
                    parts=PurePosixPath(name).parts
                    reserved={'CON','PRN','AUX','NUL'}|{'COM%d'%n for n in range(1,10)}|{'LPT%d'%n for n in range(1,10)}
                    if not parts or name.startswith('/') or '\\' in name or any(p in ('.','..') or ':' in p or p.rstrip(' .')!=p or p.split('.')[0].upper() in reserved for p in parts):
                        raise WorkbenchError('invalid_archive_path')
                    key=name.rstrip('/').casefold()
                    if key in seen:raise WorkbenchError('duplicate_archive_path')
                    seen.add(key)
                    mode=(item.external_attr>>16)&0o170000
                    if mode not in (0,stat.S_IFREG,stat.S_IFDIR) or item.flag_bits&1:raise WorkbenchError('unsupported_archive_member')
                    if item.is_dir():continue
                    if source.get('kind','trace')=='trace' and not name.lower().endswith(tuple(ext for ext in TRACE_EXTENSIONS if ext!='.zip')):continue
                    if item.file_size>limits['max_upload_bytes']:raise WorkbenchError('upload_too_large',507)
                    asset='asset-'+hashlib.sha256((row['id']+'\0'+name).encode()).hexdigest()[:32]
                    selected.append((item,parts,asset,registered.get(asset)))
                if not selected:raise WorkbenchError('archive_no_operations' if source.get('kind')=='operations' else 'archive_no_traces')
                # Use the same project capacity fence and durable reservations as
                # HTTP/download uploads. The reservation covers the whole new
                # expansion before its first byte, including a killed worker.
                new=[entry for entry in selected if entry[3] is None]
                if sum(bool(r['available']) for r in registered.values())+len(new)>limits['max_files']:
                    raise WorkbenchError('file_limit_exceeded',507)
                expected=sum(item.file_size for item,_,_,_ in new)
                if expected:
                    reservation=UploadSink(store,dataset['project_id'],dataset['creator'],
                        'archive-reservation.zip',limits=dict(limits,max_upload_bytes=limits['max_project_bytes']),
                        serialize_stream_writes=False)
                    reservation.reserve(expected)
                for item,parts,asset,previous in selected:
                    _check_cancel(cancelled)
                    name=item.filename
                    destination=stage.joinpath(*parts)
                    if previous is None:destination.parent.mkdir(parents=True,exist_ok=True)
                    digest=hashlib.sha256();size=0
                    with archive.open(item) as incoming,(destination.open('xb') if previous is None else nullcontext()) as outgoing:
                        while True:
                            _check_cancel(cancelled);block=incoming.read(1024*1024)
                            if not block:break
                            size+=len(block)
                            if size>item.file_size or size>limits['max_upload_bytes']:raise WorkbenchError('capacity_exceeded',507)
                            if outgoing is not None:outgoing.write(block)
                            digest.update(block)
                    if size!=item.file_size:raise WorkbenchError('invalid_archive')
                    if previous and (previous['sha256']!=digest.hexdigest() or previous['size']!=size):
                        raise WorkbenchError('input_changed',409)
                    members.append(dict(id=asset,name=name,path=destination,size=size,sha256=digest.hexdigest()))
            if not members:raise WorkbenchError('archive_no_operations' if source.get('kind')=='operations' else 'archive_no_traces')
            if _fingerprint(path.stat())!=before:raise WorkbenchError('input_changed',409)
            _check_cancel(cancelled)
            side=source.get('side','target')
            if side not in ('target','baseline'):raise WorkbenchError('invalid_input_selection')
            # Transfer reserved bytes to registered assets under the same fence;
            # another uploader must never charge both representations.
            with (reservation._capacity_guard() if reservation is not None else nullcontext()):
                with store.db(write=True) as db:
                    registered={r['id']:dict(r) for r in db.execute('SELECT * FROM assets WHERE project_id=?',(dataset['project_id'],))}
                    new=[m for m in members if m['id'] not in registered]
                    active=[r for r in registered.values() if r['available']]
                    if len(active)+len(new)>limits['max_files']:
                        raise WorkbenchError('file_limit_exceeded',507)
                    if sum(r['size'] for r in active)+sum(m['size'] for m in new)>limits['max_project_bytes']:
                        raise WorkbenchError('capacity_exceeded',507)
                    for member in members:
                        previous=registered.get(member['id'])
                        if previous and (previous['sha256']!=member['sha256'] or previous['size']!=member['size']):raise WorkbenchError('input_changed',409)
                        if not previous:
                            db.execute('INSERT INTO assets(id,dataset_id,project_id,name,storage_path,sha256,size,side,kind) VALUES(?,?,?,?,?,?,?,?,?)',
                                (member['id'],dataset['id'],dataset['project_id'],member['name'],str(member['path']),member['sha256'],member['size'],side,source.get('kind','trace')))
                published=bool(new)
                if reservation is not None:reservation.abort()
            result.extend(dict(asset_id=m['id'],side=side,kind=source.get('kind','trace'),**({'context_key':source['context_key']} if source.get('context_key') else {})) for m in members)
        except WorkbenchError:raise
        except (OSError,ValueError,RuntimeError,NotImplementedError,BadZipFile,LargeZipFile) as error:
            raise WorkbenchError('invalid_archive') from error
        finally:
            if not published:
                stage.resolve().relative_to(parent.resolve())
                try:shutil.rmtree(stage)
                except BaseException:
                    # The owned members still occupy disk. Keep their quota
                    # promise if cleanup fails rather than over-admitting.
                    if reservation is not None:reservation.stream.close()
                    raise
            if reservation is not None:reservation.abort()
    return result
