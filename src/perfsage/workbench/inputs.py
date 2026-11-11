"""Bounded file admission and cancellable input preparation.

The HTTP layer authorizes resources and writes upload chunks. This module never
submits an engine task, downloads a URL, or selects a private configuration.
"""
import errno
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import stat
import sqlite3
import time
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, LargeZipFile, ZipFile

from .contracts import LIMITS, WorkbenchError, runtime_limits
from .storage import audit, encode, identity
from ..source_identity import fingerprint as _fingerprint


def _limits(overrides):
    return runtime_limits(overrides)


def _linked(path):
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, 'st_file_attributes', 0) & 0x400)


def relative_parts(relative):
    """Validate an unambiguous root-relative path without accessing storage."""
    if not isinstance(relative, str) or not relative or '\x00' in relative:
        raise WorkbenchError('invalid_relative_path')
    windows = PureWindowsPath(relative)
    if windows.drive or windows.root or relative.startswith(('/', '\\')):
        raise WorkbenchError('invalid_relative_path')
    parts = relative.replace('\\', '/').split('/')
    if any(part in ('', '..') or ':' in part or part.rstrip(' .') != part
           for part in parts if part != '.'):
        raise WorkbenchError('invalid_relative_path')
    reserved = {'CON', 'PRN', 'AUX', 'NUL'} | {'COM%d' % n for n in range(1, 10)} | {'LPT%d' % n for n in range(1, 10)}
    if any(part.split('.')[0].upper() in reserved for part in parts):
        raise WorkbenchError('invalid_relative_path')
    return parts


def resolve_relative(root, relative):
    """Reject aliases/reparse points as well as lexical Windows path escapes."""
    parts = relative_parts(relative)
    root_windows = PureWindowsPath(str(root))
    if root_windows.drive.startswith('\\\\') or str(root).startswith(('\\\\', '//')):
        raise WorkbenchError('invalid_import_root')
    root = Path(root).absolute()
    try:
        for path in list(reversed(root.parents)) + [root]:
            if _linked(path):
                raise WorkbenchError('path_alias_forbidden')
        current = root
        for part in parts:
            if part == '.':
                continue
            current = current / part
            if _linked(current):
                raise WorkbenchError('path_alias_forbidden')
        current.resolve(strict=True).relative_to(root.resolve(strict=True))
    except (OSError, ValueError) as exc:
        raise WorkbenchError('input_unavailable') from exc
    return current


def _selection(side, kind):
    if side not in ('target', 'baseline') or kind not in ('trace', 'metrics', 'windows','operations','io_map'):
        raise WorkbenchError('invalid_input_selection')


def _disk_error(exc):
    if isinstance(exc,TimeoutError):
        return WorkbenchError('input_lock_timeout',503,
                              message='输入发布锁等待超时，请检查服务日志中的锁路径和原始异常。',retryable=True)
    return WorkbenchError('capacity_exceeded', 507) if exc.errno in (errno.ENOSPC, errno.EDQUOT) else WorkbenchError('input_io_failed')


def _project_asset_sizes(db,project_id):
    """Legacy inventory view; quota admission uses input_capacity instead."""
    from .local_input_inventory import project_asset_sizes
    return project_asset_sizes(db,project_id)


def validate_portal_upload_type(name,kind):
    """Reject mismatched portal selections before receiving upload bytes."""
    suffix=Path(name).suffix.lower()
    if kind=='trace' and suffix in ('.xlsx','.xls'):
        raise WorkbenchError('excel_selected_as_trace')
    if kind=='windows' and suffix!='.xlsx':
        raise WorkbenchError('non_excel_selected_as_windows')


def reuse_upload(store,project_id,creator,name,sha256,size,side='target',kind='trace',limits=None):
    """Reuse verified upload bytes, independently of parser/analysis outcomes."""
    _selection(side,kind)
    if not isinstance(name,str) or not name or len(name)>255 or any(c in name for c in '/\\:\x00') or name in ('.','..') or name.rstrip(' .')!=name:
        raise WorkbenchError('invalid_upload_name')
    validate_portal_upload_type(name,kind)
    if not isinstance(sha256,str) or len(sha256)!=64 or any(c not in '0123456789abcdef' for c in sha256):
        raise WorkbenchError('invalid_upload_identity')
    if isinstance(size,bool) or not isinstance(size,int) or size<=0:
        raise WorkbenchError('invalid_upload_identity')
    quota=_limits(limits)
    if size>quota['max_upload_bytes']:raise WorkbenchError('upload_too_large',507)
    directory=store.project_dir(project_id)/'uploads'
    with store.db() as db:
        candidates=db.execute("SELECT a.*,d.request AS dataset_request FROM assets a JOIN datasets d ON d.id=a.dataset_id "
            "WHERE a.project_id=? AND a.sha256=? AND a.size=? AND a.kind=? "
            "AND a.root_id IS NULL AND a.available=1 AND d.status!='cleaned' ORDER BY a.id LIMIT 20",
            (project_id,sha256,size,kind)).fetchall()
    seen=set()
    for candidate in candidates:
        # Version downloads have an automatic deletion lease; they are not
        # reusable uploaded attachments and must not gain hidden dependents.
        if json.loads(candidate['dataset_request']).get('version_groups'):continue
        path=Path(candidate['storage_path'])
        if str(path) in seen or path.parent!=directory or Path(candidate['name']).suffix.lower()!=Path(name).suffix.lower():continue
        seen.add(str(path))
        try:
            fingerprint=_fingerprint(path.stat())
            if fingerprint[2]!=size or _hash(path,fingerprint,lambda:False)!=sha256:continue
        except (OSError,WorkbenchError):continue
        with store.db(write=True) as db:
            if not db.execute("SELECT 1 FROM assets a JOIN datasets d ON d.id=a.dataset_id "
                    "WHERE a.id=? AND a.available=1 AND d.status!='cleaned'",(candidate['id'],)).fetchone():continue
            try:
                if _linked(path) or _fingerprint(path.stat())!=fingerprint:continue
            except OSError:continue
            from . import input_capacity as capacity
            count=capacity.snapshot(db,project_id)['available_files']
            if count>=quota['max_files']:raise WorkbenchError('file_limit_exceeded',507)
            capacity.check(db,project_id,quota['max_project_bytes'])
            dataset_id,asset_id=identity('dataset'),identity('asset')
            selection=dict(sources=[dict(asset_id=asset_id,side=side,kind=kind)],limits=quota)
            db.execute('INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES(?,?,?,?,?,?)',
                       (dataset_id,project_id,creator,'accepted',encode(selection),time.time()))
            db.execute('INSERT INTO assets(id,dataset_id,project_id,name,storage_path,sha256,size,side,kind) VALUES(?,?,?,?,?,?,?,?,?)',
                       (asset_id,dataset_id,project_id,name,str(path),sha256,size,side,kind))
            capacity.check(db,project_id,quota['max_project_bytes'])
            audit(db,creator,'upload.reused',asset_id,project_id,dict(source_asset_id=candidate['id'],size=size))
        return dict(id=dataset_id,asset_id=asset_id,status='accepted',reused=True)
    return dict(reused=False)


class UploadSink:
    """An unfinished upload has no dataset or asset record and cannot execute."""
    def __init__(self, store, project_id, creator, name, side='target', kind='trace', limits=None, temporary_prefix='',
                 *, serialize_stream_writes=True):
        self._configure(store,project_id,creator,name,side,kind,limits,temporary_prefix,serialize_stream_writes)
        try:
            self.stream = self.temporary.open('xb')
        except OSError as exc:
            raise _disk_error(exc) from exc

    def _configure(self,store,project_id,creator,name,side,kind,limits,temporary_prefix,serialize_stream_writes,
                   asset_id=None,dataset_id=None):
        _selection(side, kind)
        if not isinstance(name, str) or not name or len(name) > 255 or any(c in name for c in '/\\:\x00'):
            raise WorkbenchError('invalid_upload_name')
        if name in ('.', '..') or name.rstrip(' .') != name:
            raise WorkbenchError('invalid_upload_name')
        self.store, self.project_id, self.creator = store, project_id, creator
        self.name, self.side, self.kind = name, side, kind
        self.limits = _limits(limits)
        if not isinstance(serialize_stream_writes,bool):
            raise ValueError('serialize_stream_writes must be boolean')
        self.serialize_stream_writes=serialize_stream_writes
        self.size, self.digest, self.closed = 0, hashlib.sha256(), False
        self.dataset_id, self.asset_id = dataset_id or identity('dataset'), asset_id or identity('asset')
        self.directory = store.project_dir(project_id) / 'uploads'
        self.directory.mkdir(parents=True, exist_ok=True)
        # User names are metadata, never filesystem components.
        if any(c in temporary_prefix for c in '/\\:\x00'):
            raise WorkbenchError('invalid_upload_name')
        self.temporary = self.directory / (temporary_prefix + self.asset_id + '.part')
        self.destination = self.directory / (self.asset_id + Path(name).suffix.lower())
        self.reservation = self.temporary.with_name(self.temporary.name+'.capacity.json')
        self.reserved_size = None
        self.capacity_bytes = 0
        from .processes import process_identity
        self.capacity_owner=(os.getpid(),process_identity(os.getpid()))
        self.capacity_persistent=False
        self.capacity_cleanup=None
        self.capacity_external=None
        self.capacity_cancelled=None

    @classmethod
    def reopen_reserved(cls,store,record,limits):
        """Reopen only a server-issued, reserved resumable HTTP upload identity."""
        import re
        for key,prefix in (('asset_id','asset'),('dataset_id','dataset')):
            if not re.fullmatch(prefix+r'-[0-9a-f]{32}',record[key]):
                raise WorkbenchError('invalid_upload_identity')
        sink=cls.__new__(cls)
        sink._configure(store,record['project_id'],record['creator'],record['name'],record['side'],
                        record['kind'],limits,'',False,record['asset_id'],record['dataset_id'])
        try:
            from .input_capacity import key
            with store.db() as db:
                promise=db.execute('SELECT bytes FROM input_capacity_reservations WHERE part_path=? AND project_id=? AND cleanup_requested=0',
                                   (key(sink.temporary),record['project_id'])).fetchone()
            from .input_capacity import cancellation_marker
            if (cancellation_marker(sink.temporary).exists() or _linked(sink.temporary) or not stat.S_ISREG(sink.temporary.lstat().st_mode)
                    or not promise or promise['bytes']<record['size']):
                raise WorkbenchError('input_changed',409)
            sink.stream=sink.temporary.open('r+b')
        except (OSError,ValueError):raise WorkbenchError('input_changed',409) from None
        sink.reserved_size=record['size']
        sink.capacity_bytes=promise['bytes']
        sink.capacity_persistent=True
        return sink

    def write(self, block):
        if self.closed:
            raise WorkbenchError('upload_closed', 409)
        if not isinstance(block, bytes):
            raise WorkbenchError('invalid_upload_chunk')
        try:
            if self.size + len(block) > self.limits['max_upload_bytes']:
                raise WorkbenchError('upload_too_large', 507)
            # Known sizes have one durable allocation and no per-block SQL.
            # Unknown streams acquire bounded slabs before writing their bytes.
            if self.reserved_size is not None and self.size+len(block)>self.reserved_size:
                raise WorkbenchError('version_content_changed',409)
            self._ensure_capacity(self.size+len(block))
            self.stream.write(block)
            self.stream.flush()
            self.size += len(block)
            self.digest.update(block)
        except OSError as exc:
            from ..failure_diagnostics import preserve_failure
            with preserve_failure(exc,'input_stream_cleanup'):self.abort()
            raise _disk_error(exc) from exc
        except BaseException as exc:
            from ..failure_diagnostics import preserve_failure
            with preserve_failure(exc,'input_stream_cleanup'):self.abort()
            raise

    def _ensure_capacity(self,needed,*,exact=False):
        if needed<=self.capacity_bytes:return
        from . import input_capacity as capacity
        desired=needed if exact else min(self.limits['max_upload_bytes'],max(needed,self.capacity_bytes+capacity.GROWTH_BYTES))
        admission={'cancelled':self.capacity_cancelled} if self.capacity_cancelled is not None else {}
        with self.store.db(write=True,**admission) as db:
            owner=dict(owner_pid=self.capacity_owner[0],owner_identity=self.capacity_owner[1],
                       persistent=self.capacity_persistent,cleanup_path=self.capacity_cleanup)
            try:
                amount=capacity.reserve(db,self.project_id,self.temporary,self.destination,desired,self.limits['max_project_bytes'],**owner)
            except WorkbenchError as exc:
                if exc.code!='capacity_exceeded' or desired==needed:raise
                amount=capacity.reserve(db,self.project_id,self.temporary,self.destination,needed,self.limits['max_project_bytes'],**owner)
        self.capacity_bytes=amount

    def prepare_external(self,expected_size):
        """Admit the tool's upper bound before it is allowed to write bytes."""
        self._ensure_capacity(expected_size or self.limits['max_upload_bytes'],exact=True)
        from .input_capacity import key
        admission={'cancelled':self.capacity_cancelled} if self.capacity_cancelled is not None else {}
        with self.store.db(write=True,**admission) as db:
            # Fail closed if the worker dies between launching the tool and
            # attaching its existing process identity to the reservation.
            db.execute('UPDATE input_capacity_reservations SET persistent=1,external_owner=2 WHERE part_path=?',(key(self.temporary),))

    def bind_external(self,pid):
        from .processes import process_identity
        from .input_capacity import key
        owner=dict(owner_pid=pid,owner_identity=process_identity(pid),external_group=pid if os.name!='nt' else None)
        self.capacity_external=owner
        admission={'cancelled':self.capacity_cancelled} if self.capacity_cancelled is not None else {}
        with self.store.db(write=True,**admission) as db:
            db.execute('UPDATE input_capacity_reservations SET owner_pid=?,owner_identity=?,external_group=?,external_owner=1,persistent=0 WHERE part_path=?',
                       (owner['owner_pid'],owner['owner_identity'],owner['external_group'],key(self.temporary)))

    def external_finished(self,*,aborting=False):
        from .input_capacity import external_alive,key
        if self.capacity_external and external_alive(self.capacity_external):return
        admission=({'write_wait_seconds':0} if aborting else
                   {'cancelled':self.capacity_cancelled} if self.capacity_cancelled is not None else {})
        try:
            with self.store.db(write=True,**admission) as db:
                pending=db.execute('SELECT external_owner FROM input_capacity_reservations WHERE part_path=?',
                                   (key(self.temporary),)).fetchone()
                if pending and pending['external_owner']==2 and self.capacity_external is None:return
                db.execute('UPDATE input_capacity_reservations SET owner_pid=?,owner_identity=?,persistent=?,external_owner=0,external_group=NULL WHERE part_path=?',
                           (*self.capacity_owner,int(self.capacity_persistent),key(self.temporary)))
        except sqlite3.OperationalError as exc:
            from .storage import is_write_admission_timeout
            if not aborting or not is_write_admission_timeout(exc):raise
        self.capacity_external=None

    def _clear_reservation(self):
        try:self.reservation.unlink(missing_ok=True)
        except OSError:
            import logging
            logging.getLogger(__name__).warning('stage=download_capacity status=cleanup_pending')

    def reserve(self, expected_size):
        """Known download bytes reserve quota once; streaming owns no shared lock."""
        if self.closed:raise WorkbenchError('upload_closed',409)
        if self.serialize_stream_writes:raise ValueError('reservations require a download sink')
        if isinstance(expected_size,bool) or not isinstance(expected_size,int) or expected_size<1:
            raise ValueError('reservation size must be positive')
        if self.reserved_size is not None:raise ValueError('download already reserved')
        if expected_size>self.limits['max_upload_bytes']:raise WorkbenchError('upload_too_large',507)
        if expected_size<self.size:raise WorkbenchError('version_content_changed',409)
        self._ensure_capacity(expected_size,exact=True)
        self.reserved_size=expected_size

    def _disk_usage(self):
        """Legacy physical census for diagnostics only; never quota admission."""
        disk=0;parts={};reservations=[]
        for path in self.directory.iterdir():
            if path.name.endswith('.capacity.json'):
                reservations.append(path);continue
            if path.name.endswith('.capacity.writing'):continue
            try:
                info=path.stat()
                if stat.S_ISREG(info.st_mode):disk+=info.st_size;parts[path.name]=info.st_size
            except FileNotFoundError:
                # Another download can publish or abort its owned part while
                # a read-only streaming capacity check scans this directory.
                continue
        for path in reservations:
            part=path.name[:-len('.capacity.json')]
            if part not in parts:continue  # Published/aborted/crash-cleaned owner.
            try:promised=int(path.read_text(encoding='ascii'))
            except FileNotFoundError:continue
            if promised<1:raise ValueError('invalid download capacity reservation')
            disk+=max(0,promised-parts[part])
        return disk

    def check_external(self,expected_size):
        """Monitor a trusted local downloader writing this owned, unpublished file."""
        if self.closed:raise WorkbenchError('upload_closed',409)
        info=self.temporary.lstat();opened=os.fstat(self.stream.fileno())
        if not stat.S_ISREG(info.st_mode) or (info.st_dev,info.st_ino)!=(opened.st_dev,opened.st_ino):
            raise WorkbenchError('input_changed',409)
        if info.st_size>expected_size:raise WorkbenchError('version_content_changed',409)
        if expected_size>self.limits['max_upload_bytes']:raise WorkbenchError('upload_too_large',507)
        if self.reserved_size is not None:
            if info.st_size>self.reserved_size:raise WorkbenchError('version_content_changed',409)
            return
        if max(info.st_size,expected_size)>self.capacity_bytes:
            raise WorkbenchError('input_changed',409,message='外部写入必须先登记容量预留。')

    def accept_external(self,cancelled):
        """Hash completed tool bytes in place; publication still goes through finish."""
        info=self.temporary.stat();self.check_external(info.st_size)
        expected=_fingerprint(info);digest=hashlib.sha256();size=0
        with self.temporary.open('rb') as stream:
            while True:
                _check_cancel(cancelled)
                block=stream.read(1024*1024)
                if not block:break
                digest.update(block);size+=len(block)
        if self.kind not in ('trace','operations','io_map') and _fingerprint(self.temporary.stat())!=expected:raise WorkbenchError('input_changed',409)
        self.digest,self.size=digest,size

    def _registration_snapshot(self,context,version_context):
        """Build the potentially large request before writer admission."""
        request=dict(sources=[dict(asset_id=self.asset_id,side=self.side,kind=self.kind)],limits=self.limits)
        if context and len(context)>4:request['sources'][0]['context_key']=context[4]
        if not context:return None,encode(request),False
        with self.store.db() as db:
            dataset=db.execute('SELECT request FROM datasets WHERE id=? AND project_id=?',
                               (context[0],self.project_id)).fetchone()
        if not dataset:raise WorkbenchError('cancelled',409)
        original=dataset['request'];prior=json.loads(original)
        missing_inputs=bool(prior.get('input_reconciliation',{}).get('missing_asset_ids'))
        prior.setdefault('sources',[]).extend(request['sources'])
        prior.setdefault('version_completed' if version_context else 'link_completed',{})[context[3]]=self.asset_id
        if version_context and len(version_context)>5:
            prior.setdefault('version_verification',{})[context[3]]=version_context[5]
        return original,encode(prior),missing_inputs

    def finish(self, version_context=None, dataset_context=None, *, cancelled=None, version_trace=False):
        context=version_context or dataset_context
        if version_trace and (not version_context or self.kind!='trace'):
            raise ValueError('version trace receipts require a version trace context')
        if self.closed:
            raise WorkbenchError('upload_closed', 409)
        if not self.size:
            self.abort()
            raise WorkbenchError('empty_upload')
        try:
            if cancelled is not None:self.capacity_cancelled=cancelled
            if self.capacity_external:
                from .input_capacity import external_alive
                if external_alive(self.capacity_external):raise WorkbenchError('input_changed',409,message='外部下载进程仍在写入，不能发布输入。')
            self._ensure_capacity(self.size)
            self.stream.flush()
            os.fsync(self.stream.fileno())
            self.stream.close()
            admission={'cancelled':cancelled} if cancelled is not None else {}
            from contextlib import nullcontext
            from ..vnext.task_publication import PublicationGate
            # Dataset deletion gate -> SQL. No project filesystem gate or
            # directory census is needed for transactional byte accounting.
            gate=(PublicationGate(self.store.root/'dataset-deletions',context[0]).hold()
                  if context else nullcontext())
            with gate:
                for revision_attempt in range(8):
                    if cancelled is not None:_check_cancel(cancelled)
                    if version_trace:
                        original=request_text=None
                    else:
                        original,request_text,missing_inputs=self._registration_snapshot(context,version_context)
                    with self.store.db(write=True,**admission) as db:
                        account = db.execute('SELECT enabled FROM users WHERE id=?', (self.creator,)).fetchone()
                        if not account or not account['enabled']:
                            raise WorkbenchError('resource_not_found', 404)
                        from . import input_capacity as capacity
                        count = capacity.snapshot(db,self.project_id)['available_files']
                        if count >= self.limits['max_files']:
                            raise WorkbenchError('file_limit_exceeded', 507)
                        if context:
                            dataset_id,job_id,attempt,object_key=context[:4]
                            job=db.execute('SELECT attempt,cancel_requested FROM jobs WHERE id=?',(job_id,)).fetchone()
                            if version_trace:
                                dataset=db.execute('SELECT d.status,s.missing_inputs FROM datasets d JOIN input_capacity_dataset_state s ON s.dataset_id=d.id '
                                                   'WHERE d.id=? AND d.project_id=?',(dataset_id,self.project_id)).fetchone()
                            else:
                                dataset=db.execute('SELECT status,request FROM datasets WHERE id=? AND project_id=?',(dataset_id,self.project_id)).fetchone()
                            if not job or job['attempt']!=attempt or job['cancel_requested'] or not dataset:
                                raise WorkbenchError('cancelled',409)
                            from .dataset_deletion import require_available_state
                            # Status is fresh; the scalar missing-input flag is only
                            # authoritative while its exact JSON snapshot still matches.
                            require_available_state(dataset['status'])
                            if version_trace:
                                require_available_state(dataset['status'],bool(dataset['missing_inputs']))
                            else:
                                if dataset['request']!=original:continue
                                require_available_state(dataset['status'],missing_inputs)
                            self.dataset_id=dataset_id
                        capacity.check(db,self.project_id,self.limits['max_project_bytes'])
                        capacity.consume(db,self.temporary,self.size)
                        os.replace(self.temporary, self.destination)
                        if context and not version_trace:
                            changed=db.execute('UPDATE datasets SET request=? WHERE id=? AND request=?',
                                               (request_text,self.dataset_id,original)).rowcount
                            if changed!=1:raise WorkbenchError('input_changed',409)
                        elif not context:
                            db.execute('INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES(?,?,?,?,?,?)',
                                       (self.dataset_id, self.project_id, self.creator, 'accepted', request_text, time.time()))
                        db.execute('INSERT INTO assets(id,dataset_id,project_id,name,storage_path,sha256,size,side,kind) VALUES(?,?,?,?,?,?,?,?,?)',
                                   (self.asset_id, self.dataset_id, self.project_id, self.name, str(self.destination), self.digest.hexdigest(), self.size, self.side, self.kind))
                        if version_trace:
                            from .version_trace_receipts import register
                            register(db,self.dataset_id,context[3],self.asset_id,
                                     context[4] if len(context)>4 else None,
                                     context[5] if len(context)>5 else None)
                        audit(db, self.creator, 'upload.completed', self.asset_id, self.project_id, dict(size=self.size))
                    break
                else:raise WorkbenchError('input_changed',409,retryable=True)
            self.closed = True
            self._clear_reservation()
            return dict(id=self.dataset_id, asset_id=self.asset_id, status='accepted')
        except OSError as exc:
            from ..failure_diagnostics import preserve_failure
            with preserve_failure(exc,'input_publication_cleanup'):
                self.abort()
            import logging
            logging.getLogger(__name__).exception('stage=input_publication status=failed project_id=%s dataset_id=%s',
                                                  self.project_id,self.dataset_id)
            raise _disk_error(exc) from exc
        except BaseException as exc:
            from ..failure_diagnostics import preserve_failure
            with preserve_failure(exc,'input_publication_cleanup'):
                self.abort()
            raise

    def abort(self):
        if not self.closed:
            self.closed = True
            try:
                self.stream.close()
                # Commit can succeed immediately before cancellation or an I/O
                # exception is delivered. Never erase a registered asset while
                # cleaning an apparently unfinished sink.
                with self.store.db() as db:
                    published=db.execute('SELECT 1 FROM assets WHERE id=? AND project_id=? AND storage_path=?',
                                         (self.asset_id,self.project_id,str(self.destination))).fetchone()
                    from .input_capacity import key
                    pending=db.execute('SELECT external_owner FROM input_capacity_reservations WHERE part_path=?',
                                       (key(self.temporary),)).fetchone()
                if published:
                    self._clear_reservation()
                    return
                if pending and pending['external_owner']==2 and self.capacity_external is None:
                    return  # The tool may have launched before its PID handoff.
                if self.capacity_external:
                    from .input_capacity import external_alive
                    if external_alive(self.capacity_external):
                        return
                self.temporary.unlink(missing_ok=True)
                self.destination.unlink(missing_ok=True)
            except OSError as exc:
                from .input_capacity import request_cleanup
                from ..failure_diagnostics import preserve_failure
                with preserve_failure(exc,'input_capacity_cleanup_request'):request_cleanup(self.store,self.temporary)
                raise
            from .input_capacity import refund_removed_part
            refund_removed_part(self.store,self.temporary)
            self._clear_reservation()


def _check_cancel(cancelled):
    if cancelled():
        raise WorkbenchError('cancelled', 409, retryable=True)


def _hash(path, expected, cancelled):
    _check_cancel(cancelled)
    if _linked(path) or _fingerprint(path.stat()) != expected:
        raise WorkbenchError('input_changed', 409)
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        if _fingerprint(os.fstat(stream.fileno())) != expected:
            raise WorkbenchError('input_changed', 409)
        while True:
            _check_cancel(cancelled)
            block = stream.read(1024 * 1024)
            if not block:
                break
            digest.update(block)
        if _fingerprint(os.fstat(stream.fileno())) != expected:
            raise WorkbenchError('input_changed', 409)
    if _linked(path) or _fingerprint(path.stat()) != expected:
        raise WorkbenchError('input_changed', 409)
    return digest.hexdigest()


def _entry_identity(path,entry,cancelled):
    _check_cancel(cancelled)
    identity=entry.get('file_identity')
    if identity:
        from ..source_identity import validate_identity
        if not entry.get('root_id') or entry.get('kind')!='trace' or _linked(path):
            raise WorkbenchError('input_changed',409)
        try:return validate_identity(path,identity)
        except OSError:raise WorkbenchError('input_unavailable',503,retryable=True) from None
        except ValueError:raise WorkbenchError('input_changed',409) from None
    expected=entry['fingerprint']
    if os.name=='nt' and len(expected)==5:
        actual=_fingerprint(path.stat())
        # Older Windows Python persisted a 32-bit volume serial; newer Python
        # can expose its 64-bit form. Only content-hashed entries may bridge
        # that representation change. Keep file ID, size and times exact, and
        # let _hash verify the full current fingerprint around the entire read.
        if (actual[1:]==expected[1:] and type(expected[0]) is int
                and 0<=expected[0]<=0xffffffff<actual[0]
                and actual[0]&0xffffffff==expected[0]):
            expected=actual
    return _hash(path,expected,cancelled)


def decode_windows(path, default_application=None, max_bytes=None, *, allow_trace_sources=False):
    """Decode existing Excel/JSON adapters only; never acquire referenced traces.

    Registered-only callers retain the default boundary. Workbook analysis may
    opt into the original local-path and HTTP acquisition contract.
    """
    from perfsage.vnext.window_inputs import read_windows, validate_window_rows
    path = Path(path)
    limit = max_bytes or LIMITS['max_upload_bytes']
    try:
        if path.stat().st_size > limit:
            raise WorkbenchError('window_input_too_large', 507)
        if path.suffix.lower() == '.xlsx':
            with ZipFile(path) as archive:
                # XML expansion has a separate bounded budget; no extraction.
                if sum(item.file_size for item in archive.infolist()) > min(limit, 32 * 1024 * 1024) or len(archive.infolist()) > 1000:
                    raise WorkbenchError('window_container_too_large', 507)
            rows = read_windows(path, default_application=default_application,
                                resolve_relative_paths=False)
            rows = validate_window_rows(rows, default_application=default_application)
        elif path.suffix.lower() == '.json':
            value = json.loads(path.read_text(encoding='utf-8'))
            rows = validate_window_rows(value.get('windows') if isinstance(value, dict) else value,
                                        default_application=default_application)
        else:
            raise WorkbenchError('unsupported_window_format')
        for row in rows:
            trace = str(row['trace'])
            # Drive-letter paths remain a caller-side registered asset lookup.
            if not allow_trace_sources and ('://' in trace or trace.startswith(('//', '\\\\'))):
                raise WorkbenchError('window_remote_source_forbidden')
        return rows
    except WorkbenchError:
        raise
    except (OSError, ValueError, KeyError, IndexError, UnicodeError, ParseError, BadZipFile, LargeZipFile, RuntimeError) as exc:
        # Only expose adapter validation text, never OS paths or ZIP/XML errors.
        detail=str(exc) if isinstance(exc,ValueError) and str(exc).startswith(('Excel row ','Excel missing columns:','Excel has no ','window ')) else ''
        raise WorkbenchError('invalid_windows',message=detail or '时间窗文件格式无效，请使用模板并核对字段。') from exc


def _format(path, kind, limits):
    if kind in ('operations','io_map'):return 'auxiliary_'+kind
    if kind == 'windows':
        decode_windows(path, max_bytes=limits['max_upload_bytes'],allow_trace_sources=True)
        return 'windows_' + path.suffix.lower().lstrip('.')
    if kind == 'metrics':
        if path.suffix.lower() not in ('.json', '.csv'):
            raise WorkbenchError('unsupported_metrics_format')
        if path.suffix.lower() == '.json':
            try:
                json.loads(path.read_text(encoding='utf-8'))
            except (ValueError, UnicodeError) as exc:
                raise WorkbenchError('invalid_metrics') from exc
        return 'metrics_' + path.suffix.lower().lstrip('.')
    from perfsage.vnext.importer import detect, TRACE_EXTENSIONS
    if not path.name.lower().endswith(TRACE_EXTENSIONS):
        raise WorkbenchError('unsupported_trace_format')
    detected = detect(path, max_bytes=limits['max_upload_bytes'])
    if detected not in ('openharmony_sys', 'text_ftrace', 'gzip_text_ftrace', 'html_systrace', 'zip_text_ftrace', 'zip_html_systrace', 'zip_gzip_text_ftrace'):
        raise WorkbenchError('unsupported_trace_format')
    return detected


def _authorized_path(store, project_id, item):
    if item.get('root_id'):
        with store.db() as db:
            from .shared_directories import require_allowed
            require_allowed(db,item['root_id'])
            root = db.execute('SELECT path,revision FROM import_roots WHERE id=? AND project_id=?', (item['root_id'], project_id)).fetchone()
        if not root or not root['path']:
            raise WorkbenchError('resource_not_found', 404)
        if item.get('root_revision') is not None and root['revision'] != item['root_revision']:
            raise WorkbenchError('import_root_changed', 409)
        return resolve_relative(root['path'], item['relative_path']), root['revision']
    with store.db() as db:
        asset = db.execute('SELECT * FROM assets WHERE id=? AND project_id=? AND available=1', (item.get('asset_id'), project_id)).fetchone()
    if not asset:
        raise WorkbenchError('resource_not_found', 404)
    managed = store.project_dir(project_id)
    try:
        relative = str(Path(asset['storage_path']).absolute().relative_to(managed.absolute()))
    except ValueError as exc:
        raise WorkbenchError('input_unavailable') from exc
    return resolve_relative(managed, relative), None


def _discover(store, dataset, request, cancelled, limits, progress=None, *, workers=None):
    sources = request.get('sources')
    if not isinstance(sources, list) or not sources:
        raise WorkbenchError('invalid_input_sources')
    candidates, errors, total = [], [], 0
    selection=request.get('trace_selection')
    trace_names=set(selection['filenames']) if selection else None
    matched_names=set()
    scanned_directories=scanned_files=0
    found_counts=dict(found_operations=0,found_inode=0,found_sys=0)
    found=set()
    selected={}
    scan_diagnostics=dict(ignored_names=0,filtered_files=0,repeated_selection=0)
    if selection:scan_diagnostics['skipped_traces']=0
    with store.db() as db:
        setting=db.execute("SELECT value FROM settings WHERE key='shared-directory-allowlist'").fetchone()
        registered_roots=[row[0] for row in db.execute('SELECT id FROM import_roots WHERE project_id=?',(dataset['project_id'],))] if not setting else []
    immutable_roots=set(json.loads(setting[0])) if setting else set(registered_roots)
    from .input_progress import InputProgress
    with InputProgress(progress,workers=workers,dataset_id=dataset['id']) as reporter:
        from perfsage.vnext.importer import directory_trace_candidate
        from .input_inventory import input_kind,shared_directory_kind
        def selection_key(side,kind,path):
            return side,kind,os.path.normcase(os.path.abspath(str(path)))
        def found_file(side,kind,path):
            counter={'operations':'found_operations','io_map':'found_inode'}.get(kind)
            if kind=='trace' and path.suffix.lower()=='.sys':counter='found_sys'
            key=selection_key(side,kind,path)
            if counter and key not in found:
                found.add(key)
                found_counts[counter]+=1
        for source in sources:
            _check_cancel(cancelled)
            if not isinstance(source, dict):
                raise WorkbenchError('invalid_input_sources')
            side, kind = source.get('side', 'target'), source.get('kind', 'trace')
            _selection(side, kind)
            filter_trace_entries=kind=='trace'
            try:
                reporter.report('input_discovery',len(candidates),current_file=Path(source.get('relative_path') or source.get('name') or '输入').name,force=True,
                    scanned_directories=scanned_directories,scanned_files=scanned_files,found_counts=found_counts,diagnostics=scan_diagnostics)
                path, revision = _authorized_path(store, dataset['project_id'], source)
                directory_input=path.is_dir()
                shared_trace_directory=bool(source.get('root_id')) and directory_input and filter_trace_entries
                root_path=None
                if source.get('root_id'):
                    with store.db() as db:
                        root_path=Path(db.execute('SELECT path FROM import_roots WHERE id=?',(source['root_id'],)).fetchone()['path']).absolute()
                from .input_scan import scan_input
                base_directories,base_files=scanned_directories,scanned_files
                scan_metrics={}
                def scan_progress(directories,files,current):
                    reporter.report('input_discovery',len(candidates),current_file=Path(current).name,
                        scanned_directories=base_directories+directories,scanned_files=base_files+files,found_counts=found_counts,
                        diagnostics={key:scan_diagnostics.get(key,0)+scan_metrics.get(key,0) for key in scan_diagnostics})
                    scan_counts[:]=[directories,files]
                def discovered_files(rows):
                    for current,info in rows:found_file(side,shared_directory_kind(current),current)
                scan_counts=[0,0]
                observations=scan_input(path,workers,cancelled,scan_progress,
                    filter_trace_entries=filter_trace_entries,shared_trace_directory=shared_trace_directory,
                    on_files=discovered_files if shared_trace_directory else None,diagnostics=scan_metrics,
                    **({'trace_names':trace_names} if trace_names is not None and filter_trace_entries else {}))
                for key,count in scan_metrics.items():scan_diagnostics[key]+=count
                scanned_directories+=scan_counts[0]
                scanned_files+=scan_counts[1]
                for current,info in observations:
                    _check_cancel(cancelled)
                    if stat.S_ISLNK(info.st_mode) or bool(getattr(info,'st_file_attributes',0)&0x400):
                        errors.append(dict(name=current.name,error_code='path_alias_forbidden'))
                        continue
                    if filter_trace_entries:
                        selected_kind=(shared_directory_kind(current) if shared_trace_directory else
                                       input_kind(current)) if directory_input else 'trace'
                        if not selected_kind:continue
                        if selected_kind=='trace' and directory_input and not directory_trace_candidate(current):continue
                    else:selected_kind=kind
                    if selected_kind=='trace' and trace_names is not None:
                        if current.name not in trace_names:continue
                        matched_names.add(current.name)
                    if not stat.S_ISREG(info.st_mode):
                        errors.append(dict(name=current.name, error_code='input_not_regular'))
                        continue
                    key=selection_key(side,selected_kind,current)
                    if source.get('root_id') and key in selected:
                        scan_diagnostics['repeated_selection']+=1
                    external=bool(source.get('root_id'))
                    if not external:total += info.st_size
                    if len(candidates)>=limits['max_files']:
                        raise WorkbenchError('file_limit_exceeded',507)
                    if not external and (info.st_size > limits['max_upload_bytes'] or total > limits['max_project_bytes']):
                        raise WorkbenchError('capacity_exceeded', 507)
                    upload = None
                    if source.get('asset_id'):
                        with store.db() as db:
                            upload = db.execute('SELECT name,sha256,size FROM assets WHERE id=? AND project_id=?',
                                                (source['asset_id'], dataset['project_id'])).fetchone()
                        if selected_kind not in ('trace','operations','io_map') and upload['size'] != info.st_size:
                            raise WorkbenchError('input_changed', 409)
                    item = dict(asset_id=source.get('asset_id') or identity('asset'), path=str(current), name=upload['name'] if upload else current.name,
                                size=info.st_size, side=side, kind=selected_kind, root_id=source.get('root_id'),
                                relative_path=source.get('relative_path'), root_revision=revision, fingerprint=_fingerprint(info))
                    if source.get('context_key'):item['context_key']=source['context_key']
                    if directory_input and filter_trace_entries:item['selection_root']=str(path)
                    if upload:
                        item['expected_sha256'] = upload['sha256']
                    if item['root_id']:
                        item['relative_path'] = str(current.relative_to(root_path))
                        if (item['root_id'] in immutable_roots and selected_kind=='trace'
                                and (setting is not None or current.suffix.lower() in ('.sys','.ftrace','.systrace'))):item['immutable_source']=True
                    candidates.append(item)
                    if source.get('root_id'):selected[key]=item['fingerprint']
                    found_file(side,selected_kind,current)
            except WorkbenchError as exc:
                if exc.code=='input_unavailable':raise WorkbenchError('input_unavailable',503,retryable=True) from None
                if exc.code in ('cancelled', 'capacity_exceeded', 'file_limit_exceeded', 'input_changed'):
                    raise
                errors.append(dict(name=source.get('relative_path', 'upload'), error_code=exc.code))
            except OSError:
                raise WorkbenchError('input_unavailable',503,retryable=True) from None
        reporter.report('input_discovery',len(candidates),len(candidates),force=True,
            scanned_directories=scanned_directories,scanned_files=scanned_files,found_counts=found_counts,diagnostics=scan_diagnostics)
        manifest=dict(schema=1, frozen=True, complete=False, entries=[], candidates=candidates, errors=errors)
        if selection:
            from .trace_selection import digest
            manifest['trace_selection']=dict(unique_count=len(trace_names),matched_count=len(matched_names),
                row_count=selection.get('row_count',len(trace_names)),
                duplicate_count=selection.get('row_count',len(trace_names))-len(trace_names),
                missing_names=sorted(trace_names-matched_names),skipped_traces=scan_diagnostics.get('skipped_traces',0),digest=digest(selection))
        return manifest


ANALYSIS_INPUT_KINDS=('trace','operations','io_map')


def _require_readable_input(path,cancelled):
    _check_cancel(cancelled)
    if _linked(path) or not path.is_file():raise WorkbenchError('input_unavailable',503,retryable=True)
    with path.open('rb'):pass


def validate_manifest_entry(store, project_id, entry, cancelled=lambda: False):
    """Verify an exact registered observation before the task facade handoff."""
    with store.db() as db:
        registered = db.execute('SELECT * FROM assets WHERE id=? AND project_id=? AND available=1',
                                (entry['asset_id'], project_id)).fetchone()
    if not registered:
        raise WorkbenchError('resource_not_found', 404)
    # Compare saved descriptors only; no current file bytes/attributes are read.
    keys=('sha256','side','kind','root_id') if entry['kind'] in ANALYSIS_INPUT_KINDS else ('sha256','size','side','kind','root_id')
    if any(registered[key] != entry[key] for key in keys):
        raise WorkbenchError('input_changed', 409)
    path, _ = _authorized_path(store, project_id, entry)
    if Path(registered['storage_path']).absolute() != path.absolute():
        raise WorkbenchError('input_changed', 409)
    if entry['kind'] in ANALYSIS_INPUT_KINDS:
        try:_require_readable_input(path,cancelled)
        except OSError as exc:raise WorkbenchError('input_unavailable',503,retryable=True) from exc
    elif path.stat().st_size != entry['size'] or _entry_identity(path, entry, cancelled) != entry['sha256']:
        raise WorkbenchError('input_changed', 409)
    return path


def _prepare_candidate(store,dataset,candidate,limits,cancelled):
    _check_cancel(cancelled)
    try:
        path, _ = _authorized_path(store, dataset['project_id'], candidate)
        if candidate.get('immutable_source'):
            from ..source_identity import immutable_identity
            candidate=dict(candidate,file_identity=immutable_identity(path,
                [candidate['root_id'],candidate.get('root_revision'),candidate['side']],candidate['fingerprint']))
        if candidate['kind'] in ANALYSIS_INPUT_KINDS:
            _require_readable_input(path,cancelled)
            from ..vnext.importer import digest
            sha256=candidate.get('expected_sha256') or (candidate.get('file_identity') or {}).get('key') or digest(path,check=lambda:_check_cancel(cancelled))
        else:sha256=_entry_identity(path,candidate,cancelled)
        if candidate['kind'] not in ANALYSIS_INPUT_KINDS and candidate.get('expected_sha256') and sha256 != candidate['expected_sha256']:
            raise WorkbenchError('input_changed', 409)
        # Immutable raw Trace discovery is metadata-only. The parser
        # validates the container/text format when this file is used.
        if candidate.get('immutable_source') and path.suffix.lower() in ('.sys','.ftrace','.systrace'):
            detected='unverified_trace'
        else:detected = _format(path, candidate['kind'],dict(limits,
            max_upload_bytes=max(limits['max_upload_bytes'],candidate['size']))
            if candidate.get('root_id') else limits)
        if candidate['kind'] not in ANALYSIS_INPUT_KINDS and detected!='unverified_trace' and _fingerprint(path.stat()) != candidate['fingerprint']:
            raise WorkbenchError('input_changed', 409)
        return dict(candidate,sha256=sha256,format=detected),None
    except WorkbenchError as exc:
        if exc.code=='input_unavailable':raise WorkbenchError('input_unavailable',503,retryable=True) from None
        if exc.code in ('cancelled', 'input_changed','input_unavailable'):
            raise
        return None,dict(asset_id=candidate['asset_id'],name=candidate['name'],error_code=exc.code,
            message=exc.message if exc.code=='invalid_windows' else exc.code)
    except OSError:
        if candidate.get('root_id'):raise WorkbenchError('input_unavailable',503,retryable=True) from None
        return None,dict(asset_id=candidate['asset_id'],name=candidate['name'],error_code='input_unavailable')


def _check_prepared_entry(store,dataset,entry,cancelled):
    try:
        path,_=_authorized_path(store,dataset['project_id'],entry)
        if entry['kind'] in ANALYSIS_INPUT_KINDS:_require_readable_input(path,cancelled)
        elif _entry_identity(path,entry,cancelled)!=entry['sha256']:raise WorkbenchError('input_changed',409)
    except OSError:raise WorkbenchError('input_unavailable',503,retryable=True) from None
    except WorkbenchError as exc:
        if exc.code=='input_unavailable':raise WorkbenchError('input_unavailable',503,retryable=True) from None
        raise


def _input_results(values,check,workers,cancelled):
    """Parallel metadata/identity IO; preserve manifest order and atomic publish."""
    from concurrent.futures import ThreadPoolExecutor
    from ..query_runtime import bounded_results
    workers=max(1,int(workers or 1))
    if workers<=1 or len(values)<2:
        for value in values:_check_cancel(cancelled);yield value,check(value)
    else:
        with ThreadPoolExecutor(max_workers=min(workers,len(values))) as pool:
            yield from bounded_results(pool,lambda value:(value,check(value)),values,workers,
                                       lambda:_check_cancel(cancelled))


def prepare_dataset(store, dataset_id, cancelled=lambda: False, progress=None, *, workers=None):
    """Freeze a selection once, then hash/check its exact files on every retry."""
    with store.db() as db:
        dataset = db.execute('SELECT * FROM datasets WHERE id=?', (dataset_id,)).fetchone()
    if not dataset:
        raise WorkbenchError('resource_not_found', 404)
    from .dataset_deletion import UNAVAILABLE
    if dataset['status'] in UNAVAILABLE:raise WorkbenchError('dataset_deleted',409)
    request = json.loads(dataset['request'])
    limits = _limits(request.get('limits'))
    manifest = json.loads(dataset['manifest']) if dataset['manifest'] else None
    from .input_progress import InputProgress
    with InputProgress(progress,workers=workers,dataset_id=dataset['id']) as reporter:
        original_cancelled=cancelled
        def observed_cancelled():
            if reporter.diagnostic:reporter.diagnostic.update()
            return original_cancelled()
        cancelled=observed_cancelled
        if manifest and manifest.get('complete'):
            _check_cancel(cancelled)
            # No re-enumeration or changed digest on retries after publication.
            checked=_input_results(manifest['entries'],lambda entry:_check_prepared_entry(store,dataset,entry,cancelled),workers,cancelled)
            for position,(entry,_) in enumerate(checked,1):
                stage='input_available' if entry['kind'] in ANALYSIS_INPUT_KINDS else 'input_hash'
                reporter.report(stage,position,len(manifest['entries']),entry['name'],force=position==len(manifest['entries']))
            reporter.finish()
            from .prepared_metadata import prepare
            try:
                updated=prepare(store,dataset,request,manifest,cancelled,progress,workers=workers)
                _check_cancel(cancelled)
            except WorkbenchError as exc:
                if exc.code in ('operation_preparation_failed','inode_preparation_failed'):
                    with store.db(write=True) as db:
                        db.execute("UPDATE datasets SET status='failed',error_code=? WHERE id=?",(exc.code,dataset_id))
                raise
            if updated!=manifest or (dataset['status']=='failed' and dataset['error_code'] in
                                    ('operation_preparation_failed','inode_preparation_failed')):
                with store.db(write=True) as db:
                    db.execute('UPDATE datasets SET manifest=?,status=?,error_code=? WHERE id=?',
                        (encode(updated),'partial' if updated.get('errors') else 'ready',
                         'partial_inputs' if updated.get('errors') else None,dataset_id))
            manifest=updated
            return manifest
        try:
            if manifest is None:
                from .zip_uploads import expand
                sources=expand(store,dataset,request.get('sources',[]),limits,cancelled)
                proposed = _discover(store, dataset, dict(request,sources=sources), cancelled, limits,progress=progress,workers=workers)
                with store.db(write=True) as db:
                    prior = db.execute('SELECT manifest FROM datasets WHERE id=?', (dataset_id,)).fetchone()[0]
                    if prior:
                        manifest = json.loads(prior)
                    else:
                        manifest = proposed
                        db.execute('UPDATE datasets SET manifest=?,status=? WHERE id=?', (encode(manifest), 'preparing', dataset_id))
            entries, errors = [], list(manifest['errors'])
            candidates=manifest['candidates']
            if request.get('trace_selection'):
                if not any(item['kind']=='trace' for item in candidates):
                    raise WorkbenchError('no_matching_traces',message='未找到清单中的 Trace，辅助文件不构成可分析数据。')
            if candidates:
                reporter.report('input_identity' if candidates[0].get('immutable_source') else 'input_hash',0,len(candidates),candidates[0]['name'],force=True)
            checked=_input_results(candidates,lambda candidate:_prepare_candidate(store,dataset,candidate,limits,cancelled),workers,cancelled)
            for position,(candidate,(entry,error)) in enumerate(checked,1):
                if entry is not None:entries.append(entry)
                if error is not None:errors.append(error)
                stage='input_identity' if candidate.get('immutable_source') else 'input_hash'
                reporter.report(stage,position,len(candidates),candidate['name'],force=position==len(candidates))
            _check_cancel(cancelled)
            reporter.finish()
            if request.get('trace_selection') and not any(entry['kind']=='trace' for entry in entries):
                failed=dict(manifest,errors=errors)
                with store.db(write=True) as db:
                    db.execute('UPDATE datasets SET manifest=? WHERE id=? AND manifest=?',
                        (encode(failed),dataset_id,encode(manifest)))
                reason='；'.join(error.get('name','')+': '+error['error_code'] for error in errors[:3])
                raise WorkbenchError('no_matching_traces',message='清单命中的 Trace 均未准备成功。'+reason)
            from .input_inventory import attach_inventory
            manifest = dict(manifest, entries=attach_inventory(entries), errors=errors, complete=True)
            from .prepared_metadata import prepare
            manifest=prepare(store,dataset,request,manifest,cancelled,progress,workers=workers)
            from .input_progress import PreparationStage
            with PreparationStage('input_registration',dataset_id=dataset_id,entries=len(entries),errors=len(errors)):
                with store.db(write=True) as db:
                    # A concurrent retry cannot replace an already published manifest.
                    prior = json.loads(db.execute('SELECT manifest FROM datasets WHERE id=?', (dataset_id,)).fetchone()[0])
                    if prior.get('complete'):
                        return prior
                    registered = {row['id'] for row in db.execute('SELECT id FROM assets WHERE project_id=?', (dataset['project_id'],))}
                    from . import input_capacity as capacity
                    active_count = capacity.snapshot(db,dataset['project_id'])['available_files']
                    new_entries = [entry for entry in entries if entry['asset_id'] not in registered]
                    if active_count + len(new_entries) > limits['max_files']:
                        raise WorkbenchError('file_limit_exceeded', 507)
                    for entry in entries:
                        db.execute('INSERT OR IGNORE INTO assets(id,dataset_id,project_id,name,storage_path,sha256,size,side,kind,root_id,relative_path) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                                   (entry['asset_id'], dataset_id, dataset['project_id'], entry['name'], entry['path'], entry['sha256'], entry['size'], entry['side'], entry['kind'], entry['root_id'], entry['relative_path']))
                    capacity.check(db,dataset['project_id'],limits['max_project_bytes'])
                    metadata_ready=bool(request.get('version_groups') and request.get('version_metadata_only')
                                        and manifest.get('prepared_metadata') and not errors)
                    status = 'ready' if entries or metadata_ready else 'failed'
                    codes={error['error_code'] for error in errors}
                    failure=next(iter(codes)) if len(codes)==1 else 'no_supported_inputs'
                    db.execute('UPDATE datasets SET manifest=?,status=?,error_code=? WHERE id=?',
                               (encode(manifest), status, 'partial_inputs' if entries and errors else (failure if status=='failed' else None), dataset_id))
            return manifest
        except WorkbenchError as exc:
            with store.db(write=True) as db:
                db.execute('UPDATE datasets SET status=?,error_code=? WHERE id=? AND status!=?',
                           ('cancelled' if exc.code == 'cancelled' else 'failed', exc.code, dataset_id, 'ready'))
            raise
