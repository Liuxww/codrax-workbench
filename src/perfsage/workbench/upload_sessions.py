"""Durable HTTP chunk receipts; byte admission/publication remains in UploadSink."""
import hashlib
import os
import time

from .contracts import WorkbenchError
from .inputs import UploadSink,validate_portal_upload_type,_selection
from .storage import encode,identity
from . import upload_session_storage
from ..vnext.task_publication import PublicationGate

CHUNK_SIZE=upload_session_storage.DEFAULT_CHUNK_SIZE
PARALLEL_REQUESTS=4
MAX_ACTIVE_CHUNKS=16


class UploadSessions:
    def __init__(self,store,limits):
        self.store,self.limits=store,limits

    def _gate(self,session_id):
        return PublicationGate(self.store.root/'http-upload-gates',session_id).hold()

    def _load(self,session_id,project,creator):
        import json
        import re
        if not isinstance(session_id,str) or not re.fullmatch(r'upload-[0-9a-f]{32}',session_id):
            raise WorkbenchError('resource_not_found',404)
        with self.store.db() as db:
            row=db.execute('SELECT value FROM settings WHERE key=?',('http-upload:'+session_id,)).fetchone()
        if not row:raise WorkbenchError('resource_not_found',404)
        value=json.loads(row[0])
        if value['project_id']!=project or value['creator']!=creator:
            raise WorkbenchError('resource_not_found',404)
        try:return upload_session_storage.expand(value)
        except (KeyError,TypeError,ValueError) as error:
            raise WorkbenchError('input_changed',409) from error

    def _save(self,value):
        value['updated']=time.time()
        key=upload_session_storage.PREFIX+value['session_id']
        with self.store.db(write=True) as db:
            db.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)',
                       (key,encode(upload_session_storage.compact(value,CHUNK_SIZE))))
            upload_session_storage.index_receipt(db,key,value)

    def _view(self,value):
        return {key:value[key] for key in ('session_id','name','size','sha256','side','kind','status','received','updated')}

    def listing(self,project,creator):
        import json
        with self.store.db() as db:
            values=[json.loads(row[0]) for row in db.execute(
                'SELECT s.value FROM http_upload_sessions i JOIN settings s ON s.key=?||i.session_id '
                "WHERE i.project_id=? AND i.creator=? AND i.status='receiving' ORDER BY s.rowid",
                (upload_session_storage.PREFIX,project,creator))]
        return {'items':[self._view(value) for value in values if value['project_id']==project
                         and value['creator']==creator and value['status']=='receiving']}

    def begin(self,project,creator,name,size,sha256,side='target',kind='trace'):
        _selection(side,kind)
        if (not isinstance(name,str) or not name or len(name)>255 or any(c in name for c in '/\\:\x00')
                or name in ('.','..') or name.rstrip(' .')!=name):raise WorkbenchError('invalid_upload_name')
        validate_portal_upload_type(name,kind)
        if type(size) is not int or size<=0:raise WorkbenchError('invalid_upload_identity')
        if (not isinstance(sha256,str) or len(sha256)!=64
                or any(c not in '0123456789abcdef' for c in sha256)):
            raise WorkbenchError('invalid_upload_identity')
        if size>self.limits['max_upload_bytes']:raise WorkbenchError('upload_too_large',507)
        # The same file selected after a lost response/refresh resumes receipts.
        # Serialize admission per project with a separate gate, outside SQL.
        with PublicationGate(self.store.root/'http-upload-admission',project).hold():
            for old in self.listing(project,creator)['items']:
                if all(old[key]==value for key,value in dict(name=name,size=size,sha256=sha256,side=side,kind=kind).items()):
                    return dict(old,chunk_size=CHUNK_SIZE,parallel_requests=PARALLEL_REQUESTS)
            import json
            with self.store.db() as db:
                active=db.execute("SELECT COUNT(*) FROM http_upload_sessions WHERE project_id=? AND status='receiving'",
                                  (project,)).fetchone()[0]
            if active>=min(32,self.limits['max_files']):raise WorkbenchError('upload_busy',429)
            sink=UploadSink(self.store,project,creator,name,side,kind,self.limits,serialize_stream_writes=False)
            sink.capacity_persistent=True
            try:
                sink.reserve(size)
                value=dict(session_id=identity('upload'),project_id=project,creator=creator,name=name,size=size,
                           sha256=sha256,side=side,kind=kind,asset_id=sink.asset_id,dataset_id=sink.dataset_id,
                           status='receiving',received=[],updated=time.time())
                self._save(value)
                sink.stream.close()
            except BaseException:
                sink.abort();raise
        return dict(self._view(value),chunk_size=CHUNK_SIZE,parallel_requests=PARALLEL_REQUESTS)

    def status(self,session_id,project,creator):
        return dict(self._view(self._load(session_id,project,creator)),chunk_size=CHUNK_SIZE,
                    parallel_requests=PARALLEL_REQUESTS)

    def chunk_length(self,session_id,project,creator,index):
        value=self._load(session_id,project,creator)
        if value['status']!='receiving':raise WorkbenchError('upload_closed',409)
        if type(index) is not int or index<0 or index*CHUNK_SIZE>=value['size']:
            raise WorkbenchError('invalid_upload_chunk')
        return min(CHUNK_SIZE,value['size']-index*CHUNK_SIZE)

    def put(self,session_id,project,creator,index,block,sha256):
        expected=self.chunk_length(session_id,project,creator,index)
        if len(block)!=expected or hashlib.sha256(block).hexdigest()!=sha256:
            raise WorkbenchError('invalid_upload_chunk')
        # Network bodies arrive concurrently; only bounded local writes/receipts
        # are serialized per session. No network wait or file I/O in SQL.
        with self._gate(session_id):
            value=self._load(session_id,project,creator)
            if value['status']!='receiving':raise WorkbenchError('upload_closed',409)
            sink=UploadSink.reopen_reserved(self.store,value,self.limits)
            try:
                sink.check_external(value['size'])
                offset=index*CHUNK_SIZE
                if index in value['received']:
                    sink.stream.seek(offset)
                    if sink.stream.read(expected)!=block:raise WorkbenchError('input_changed',409)
                else:
                    sink.stream.seek(offset);sink.stream.write(block);sink.stream.flush();os.fsync(sink.stream.fileno())
                    value['received']=sorted([*value['received'],index]);self._save(value)
            finally:sink.stream.close()
        return self._view(value)

    def complete(self,session_id,project,creator,cancelled=lambda:False):
        with self._gate(session_id):
            value=self._load(session_id,project,creator)
            if value['status']=='cancelled':raise WorkbenchError('upload_closed',409)
            # Recover a response lost after UploadSink's atomic asset commit.
            with self.store.db() as db:
                asset=db.execute('SELECT dataset_id FROM assets WHERE id=? AND available=1',(value['asset_id'],)).fetchone()
            if asset:
                value['status']='completed';self._save(value)
                return dict(id=asset['dataset_id'],asset_id=value['asset_id'],status='accepted')
            if value['status']=='completed':raise WorkbenchError('input_changed',409)
            count=(value['size']+CHUNK_SIZE-1)//CHUNK_SIZE
            if value['received']!=list(range(count)):raise WorkbenchError('upload_incomplete',409)
            sink=UploadSink.reopen_reserved(self.store,value,self.limits)
            try:
                if sink.temporary.stat().st_size!=value['size']:raise WorkbenchError('input_changed',409)
                sink.accept_external(cancelled)
                if sink.digest.hexdigest()!=value['sha256']:raise WorkbenchError('upload_checksum_mismatch',409)
                if cancelled():raise WorkbenchError('cancelled',409)
                result=sink.finish()
                value['status']='completed';self._save(value)
                return result
            finally:
                if not sink.stream.closed:sink.stream.close()

    def cancel(self,session_id,project,creator):
        with self._gate(session_id):
            value=self._load(session_id,project,creator)
            with self.store.db() as db:
                published=db.execute('SELECT 1 FROM assets WHERE id=?',(value['asset_id'],)).fetchone()
            if value['status']=='completed' or published:raise WorkbenchError('upload_closed',409)
            path=self.store.project_dir(project)/'uploads'/(value['asset_id']+'.part')
            value['status']='cancelled';self._save(value)
            from .input_capacity import forget_removed,request_cleanup
            try:path.unlink(missing_ok=True)
            except OSError as exc:
                from ..failure_diagnostics import preserve_failure
                with preserve_failure(exc,'http_upload_cleanup_request'):request_cleanup(self.store,path)
                raise
            forget_removed(self.store,[path])
            path.with_name(path.name+'.capacity.json').unlink(missing_ok=True)
            return {'status':'cancelled'}
