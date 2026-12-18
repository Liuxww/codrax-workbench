"""Verified result-only migration to operator-mounted storage, outside SQL locks."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
import hashlib
import json
import logging
import os
import re
from pathlib import Path
from threading import BoundedSemaphore
import time
import uuid
import zipfile

from .contracts import WorkbenchError
from .storage import audit,encode,identity
from .artifacts import _controlled,_digest
from ..vnext.task_publication import PublicationGate
from .result_artifact_names import RESULT_NAMES,FRAME_EXPLANATIONS

NAMES=RESULT_NAMES
ACTIVE={'archiving','restoring'}


def validate_root(root,workspace):
    if root is None:return None
    if not isinstance(root,str) or not Path(root).is_absolute():raise WorkbenchError('invalid_archive_root')
    path=Path(root).resolve();local=Path(workspace).resolve()
    if path==local or local in path.parents or path in local.parents:raise WorkbenchError('invalid_archive_root')
    if not path.is_dir():raise WorkbenchError('archive_unavailable',409)
    return path


def summary(db,job_id):
    row=db.execute('SELECT state,finished_bytes,total_bytes,error_code FROM result_archives WHERE job_id=?',(job_id,)).fetchone()
    return dict(row) if row else dict(state='local',finished_bytes=0,total_bytes=0,error_code=None)


class ResultArchives:
    def __init__(self,store,root=None,*,recover=True):
        self.store=store;self.root=validate_root(root,store.root)
        self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='result-archive')
        self.capacity=BoundedSemaphore(1)
        if not recover:return
        # A single console service owns this workspace; interrupted transfers
        # retain their verified source and may be retried, never assumed complete.
        with store.db(write=True) as db:
            db.execute("UPDATE result_archives SET state=CASE WHEN state='restoring' THEN 'restore_failed' WHEN EXISTS(SELECT 1 FROM artifacts WHERE artifacts.job_id=result_archives.job_id AND artifacts.state='archived') THEN 'archived' ELSE 'archive_failed' END,error_code='archive_interrupted' WHERE state IN ('archiving','restoring')")

    def actions(self,job,*,catalog=None,saved=None):
        if self.root is None or job['kind']!='analysis' or job['status'] not in ('completed','partial'):return []
        with nullcontext(catalog) if catalog is not None else self.store.db() as db:
            if saved is None:saved=summary(db,job['id'])
            exists=db.execute('SELECT 1 FROM artifacts WHERE job_id=?',(job['id'],)).fetchone()
        if not exists:return []
        state=saved['state']
        if state in ('local','archive_failed'):return ['archive']
        if state=='archived':return (['archive'] if saved['error_code'] else [])+['load-results']
        if state=='restore_failed':return ['load-results']
        return []

    def deletion_directory(self,job):
        """Return only this task's managed remote subtree, never an arbitrary key."""
        with self.store.db() as db:
            saved=db.execute('SELECT object_key FROM result_archives WHERE job_id=?',(job['id'],)).fetchone()
        if self.root is None:
            if saved and saved['object_key']:raise WorkbenchError('archive_unavailable',409)
            return None
        prefix=job['project_id']+'/'+job['id']+'/'
        if saved and saved['object_key'] and not saved['object_key'].startswith(prefix):
            raise WorkbenchError('archive_invalid',409)
        return self._remote(prefix+'placeholder.zip').parent

    def submit(self,job,action,actor):
        if action not in self.actions(job):raise WorkbenchError('action_unavailable',409)
        if not self.capacity.acquire(blocking=False):raise WorkbenchError('archive_busy',409)
        try:
            state='archiving' if action=='archive' else 'restoring'
            with self.store.db(write=True) as db:
                current=db.execute('SELECT * FROM jobs WHERE id=?',(job['id'],)).fetchone()
                previous=summary(db,job['id'])['state']
                if actor.get('maintenance') and (dict(current)!=job or previous!='local'):
                    raise WorkbenchError('action_unavailable',409)
                if current['status'] not in ('completed','partial') or previous in ACTIVE:raise WorkbenchError('action_unavailable',409)
                db.execute('INSERT INTO result_archives(job_id,state,updated) VALUES(?,?,?) ON CONFLICT(job_id) DO UPDATE SET state=excluded.state,error_code=NULL,finished_bytes=0,updated=excluded.updated',(job['id'],state,time.time()))
                audit(db,None if actor.get('automatic') else actor['id'],'result.'+action,job['id'],job['project_id'])
            return self.pool.submit(self._run,dict(job),action,dict(actor))
        except BaseException:
            self.capacity.release();raise

    def _run(self,job,action,actor):
        try:
            with PublicationGate(self.store.root/'result-transfers',job['id']).hold():
                if action=='archive':self.archive(job,actor)
                else:self.restore(job,actor)
        except Exception as exc:
            logging.getLogger(__name__).exception('Result transfer failed: job=%s action=%s',job['id'],action)
            with self.store.db(write=True) as db:
                # Already verified and registered archives survive cleanup failure.
                db.execute("UPDATE result_archives SET state=CASE WHEN ?='archive' AND object_key IS NOT NULL AND EXISTS(SELECT 1 FROM artifacts WHERE job_id=? AND state='archived') THEN 'archived' ELSE ? END,error_code=?,updated=? WHERE job_id=?",(action,job['id'],'archive_failed' if action=='archive' else 'restore_failed',exc.code if isinstance(exc,WorkbenchError) else 'archive_transfer_failed',time.time(),job['id']))
        finally:self.capacity.release()

    def _progress(self,job_id,done,total):
        with self.store.db(write=True) as db:db.execute('UPDATE result_archives SET finished_bytes=?,total_bytes=?,updated=? WHERE job_id=?',(done,total,time.time(),job_id))

    def _remote(self,key):
        root=validate_root(str(self.root),self.store.root)
        if Path(key).is_absolute() or any(part in ('.','..') for part in Path(key).parts):raise WorkbenchError('archive_invalid',409)
        path=root/'codrax-result-archives'/key
        resolved=path.resolve()
        if root not in resolved.parents:raise WorkbenchError('archive_invalid',409)
        for part in (path, *path.parents):
            if part==root:break
            if part.is_symlink():raise WorkbenchError('archive_invalid',409)
        return path

    def _authorized(self,db,job,actor):
        from .worker import authorized
        current=dict(job,creator=actor['id'])
        if not authorized(db,current):raise WorkbenchError('forbidden',403)

    def archive(self,job,actor):
        self._register_explanations(job,actor)
        with self.store.db() as db:
            self._authorized(db,job,actor)
            rows=[dict(row) for row in db.execute("SELECT * FROM artifacts WHERE job_id=? AND state IN ('published','archived') ORDER BY name",(job['id'],))]
            previous=db.execute('SELECT object_key,manifest FROM result_archives WHERE job_id=?',(job['id'],)).fetchone()
        if not rows or any(row['name'] not in NAMES for row in rows):raise WorkbenchError('archive_invalid',409)
        if all(row['state']=='archived' for row in rows):
            self._verify(self._remote(previous['object_key']),json.loads(previous['manifest']))
            self._remove_local(job,rows)
            with self.store.db(write=True) as db:db.execute("UPDATE result_archives SET state='archived',error_code=NULL,updated=? WHERE job_id=?",(time.time(),job['id']))
            return
        files=[(_controlled(self.store,job['project_id'],row['path']),row) for row in rows]
        records=[]
        for path,row in files:
            record=dict(id=row['id'],name=row['name'],sha256=row['sha256'],size=path.stat().st_size)
            if self.store.root in path.parents:record['relative_path']=path.relative_to(self.store.root).as_posix()
            else:
                root=Path(self.store.runtime_storage()['results'])
                record.update(storage='results',relative_path=path.relative_to(root).as_posix())
            records.append(record)
        manifest=dict(schema='codrax-result-archive/1',job_id=job['id'],project_id=job['project_id'],files=records)
        if previous and previous['object_key'] and previous['manifest']==encode(manifest) and self._remote(previous['object_key']).is_file():
            self._verify(self._remote(previous['object_key']),manifest)
            self._finish_archive(job,actor,rows,previous['object_key'],manifest)
            return
        key=job['project_id']+'/'+job['id']+'/'+uuid.uuid4().hex+'.zip'
        target=self._remote(key);target.parent.mkdir(parents=True,exist_ok=True)
        temporary=target.with_suffix('.tmp');total=sum(item['size'] for item in records);done=0;last=0
        if previous and previous['object_key']:
            interrupted=self._remote(previous['object_key']).with_suffix('.tmp')
            if interrupted.exists():interrupted.unlink()
        with self.store.db(write=True) as db:
            db.execute('UPDATE result_archives SET object_key=?,manifest=?,updated=? WHERE job_id=?',(key,encode(manifest),time.time(),job['id']))
        self._progress(job['id'],0,total)
        try:
            with zipfile.ZipFile(str(temporary),'w',compression=zipfile.ZIP_STORED,allowZip64=True) as bundle:
                bundle.writestr('manifest.json',encode(manifest))
                for (path,row),record in zip(files,records):
                    digest=hashlib.sha256();size=0
                    with path.open('rb') as source,bundle.open(row['name'],'w',force_zip64=True) as dest:
                        for block in iter(lambda:source.read(1024*1024),b''):
                            dest.write(block);digest.update(block);size+=len(block);done+=len(block)
                            if time.monotonic()-last>1:self._progress(job['id'],done,total);last=time.monotonic()
                    if digest.hexdigest()!=record['sha256'] or size!=record['size']:raise WorkbenchError('artifact_changed',409)
            with temporary.open('r+b') as stream:os.fsync(stream.fileno())
            self._verify(temporary,manifest)
            os.replace(str(temporary),str(target))
            if os.name!='nt':
                fd=os.open(str(target.parent),os.O_RDONLY)
                try:os.fsync(fd)
                finally:os.close(fd)
            self._finish_archive(job,actor,rows,key,manifest)
        finally:
            if temporary.exists():temporary.unlink()

    def _register_explanations(self,job,actor):
        """Adopt an older task's valid internal snapshot, never create analysis."""
        with self.store.db() as db:
            self._authorized(db,job,actor)
            previous=db.execute('SELECT * FROM artifacts WHERE job_id=? AND name=?',(job['id'],FRAME_EXPLANATIONS)).fetchone()
            previous=dict(previous) if previous else None
            if previous and previous['state']!='published':return
            source=db.execute("SELECT * FROM artifacts WHERE job_id=? AND name='analysis.json' AND state='published'",(job['id'],)).fetchone()
            if source is None:return
            source=dict(source)
        from ..vnext.frame_explanation_assets import asset_path,open_asset
        from ..vnext.result_store import ResultReader
        path=_controlled(self.store,job['project_id'],source['path'])
        if not asset_path(path).is_file():return
        snapshot=_controlled(self.store,job['project_id'],asset_path(path))
        digest=_digest(snapshot)
        if previous:
            if previous['path']!=str(snapshot):raise WorkbenchError('artifact_changed',409)
            if previous['sha256']==digest:return
        asset=open_asset(ResultReader(path))
        if _digest(path)!=source['sha256'] or asset is None:
            raise WorkbenchError('artifact_changed',409)
        if previous and asset.read_metadata().get('supersedes_sha256')!=previous['sha256']:
            raise WorkbenchError('artifact_changed',409)
        with self.store.db(write=True) as db:
            self._authorized(db,job,actor)
            current=db.execute("SELECT * FROM artifacts WHERE id=? AND state='published'",(source['id'],)).fetchone()
            if current is None or dict(current)!=source:raise WorkbenchError('artifact_changed',409)
            if previous:
                current=db.execute('SELECT * FROM artifacts WHERE id=?',(previous['id'],)).fetchone()
                if current is None or dict(current)!=previous:raise WorkbenchError('artifact_changed',409)
                db.execute('UPDATE artifacts SET sha256=? WHERE id=?',(digest,previous['id']))
                audit(db,None if actor.get('automatic') else actor['id'],'result.snapshot_refreshed',job['id'],job['project_id'],
                    dict(previous_sha256=previous['sha256'],sha256=digest))
            else:
                db.execute('INSERT OR IGNORE INTO artifacts(id,job_id,project_id,name,path,media_type,access,sha256) VALUES(?,?,?,?,?,?,?,?)',
                    (identity('art'),job['id'],job['project_id'],FRAME_EXPLANATIONS,str(snapshot),'application/json','internal',digest))

    def _finish_archive(self,job,actor,rows,key,manifest):
        total=sum(item['size'] for item in manifest['files'])
        with self.store.db(write=True) as db:
            self._authorized(db,job,actor)
            current=[dict(row) for row in db.execute("SELECT * FROM artifacts WHERE job_id=? AND state='published' ORDER BY name",(job['id'],))]
            if actor.get('maintenance'):
                state=db.execute('SELECT * FROM jobs WHERE id=?',(job['id'],)).fetchone()
                if not state or dict(state)!=job or db.execute(
                        "SELECT 1 FROM jobs WHERE project_id=? AND status NOT IN ('completed','partial','failed','cancelled') LIMIT 1",
                        (job['project_id'],)).fetchone():
                    raise WorkbenchError('task_data_in_use',409)
            if current!=rows:raise WorkbenchError('artifact_changed',409)
            db.execute("UPDATE result_archives SET state='archiving',object_key=?,manifest=?,finished_bytes=?,total_bytes=?,error_code=NULL,updated=? WHERE job_id=?",(key,encode(manifest),total,total,time.time(),job['id']))
            db.execute("UPDATE artifacts SET state='archived' WHERE job_id=?",(job['id'],))
            audit(db,None if actor.get('automatic') else actor['id'],'result.archived',job['id'],job['project_id'],dict(bytes=total))
        # Commit the verified remote identity first. Never delete user inputs,
        # whole run directories, databases, or files not in the artifact registry.
        self._remove_local(job,rows)
        with self.store.db(write=True) as db:db.execute("UPDATE result_archives SET state='archived',updated=? WHERE job_id=?",(time.time(),job['id']))

    def _remove_local(self,job,rows):
        for row in rows:
            if not Path(row['path']).exists():continue
            path=_controlled(self.store,job['project_id'],row['path'])
            if _digest(path)!=row['sha256']:raise WorkbenchError('artifact_changed',409)
            from ..output_branding import REPORT_NAME
            if path.name in ('report.html',REPORT_NAME):
                alias=path.with_name(REPORT_NAME if path.name=='report.html' else 'report.html')
                if alias.exists():
                    alias=_controlled(self.store,job['project_id'],alias)
                    if alias.samefile(path) or _digest(alias)==row['sha256']:alias.unlink()
            path.unlink()

    def _verify(self,path,manifest,destinations=None,job_id=None):
        total=sum(item['size'] for item in manifest['files']);done=0;last=0
        with zipfile.ZipFile(str(path)) as bundle:
            names=[item['name'] for item in manifest['files']]
            if sorted(bundle.namelist())!=sorted(names+['manifest.json']):raise WorkbenchError('archive_invalid',409)
            info=bundle.getinfo('manifest.json')
            if info.file_size>1024*1024:raise WorkbenchError('archive_invalid',409)
            if json.loads(bundle.read('manifest.json'))!=manifest:raise WorkbenchError('archive_invalid',409)
            for item in manifest['files']:
                if item['name'] not in NAMES or bundle.getinfo(item['name']).file_size!=item['size']:raise WorkbenchError('archive_invalid',409)
                digest=hashlib.sha256()
                with bundle.open(item['name']) as source:
                    dest=destinations[item['name']].open('xb') if destinations else None
                    try:
                        for block in iter(lambda:source.read(1024*1024),b''):
                            digest.update(block);done+=len(block)
                            if dest:dest.write(block)
                            if job_id and time.monotonic()-last>1:self._progress(job_id,done,total);last=time.monotonic()
                        if dest:dest.flush();os.fsync(dest.fileno())
                    finally:
                        if dest:dest.close()
                if digest.hexdigest()!=item['sha256']:raise WorkbenchError('archive_corrupt',409)

    def restore(self,job,actor):
        with self.store.db() as db:
            self._authorized(db,job,actor)
            row=db.execute('SELECT * FROM result_archives WHERE job_id=?',(job['id'],)).fetchone()
            manifest=json.loads(row['manifest']);key=row['object_key']
        archive_path=self._remote(key)
        targets={}
        for item in manifest['files']:
            relative=Path(item['relative_path'])
            if relative.is_absolute() or '..' in relative.parts or relative.name!=item['name']:raise WorkbenchError('archive_invalid',409)
            role=item.get('storage')
            if role not in (None,'results'):raise WorkbenchError('archive_invalid',409)
            storage=self.store.runtime_storage()
            if role and not storage.get(role):raise WorkbenchError('archive_invalid',409)
            base=Path(storage[role]) if role else self.store.root
            target=base/relative
            # Keep original engine locations so history IDs remain usable after
            # loading; never overwrite a changed file or follow path aliases.
            from .worker import execution_workspace
            from .inputs import resolve_relative
            from ..runtime_storage import namespace
            workspace=execution_workspace(self.store,job)
            allowed=(self.store.project_dir(job['project_id']),workspace)
            if role:allowed+=(base/namespace(workspace),)
            if not any(root in target.parents for root in allowed):raise WorkbenchError('archive_invalid',409)
            ancestor=target.parent
            while not ancestor.exists():ancestor=ancestor.parent
            resolve_relative(base,str(ancestor.relative_to(base)))
            target.parent.mkdir(parents=True,exist_ok=True)
            _controlled(self.store,job['project_id'],target.parent)
            if target.exists() and _digest(_controlled(self.store,job['project_id'],target))!=item['sha256']:raise WorkbenchError('artifact_changed',409)
            targets[item['name']]=target
        nonce=uuid.uuid4().hex
        token_key='result-restore:'+job['id']
        with self.store.db() as db:previous_token=db.execute('SELECT value FROM settings WHERE key=?',(token_key,)).fetchone()
        if previous_token:
            token=previous_token['value']
            if not re.fullmatch('[0-9a-f]{32}',token):raise WorkbenchError('archive_invalid',409)
            for name,target in targets.items():
                stale=target.with_name(name+'.'+token+'.tmp')
                if stale.exists():_controlled(self.store,job['project_id'],stale).unlink()
        with self.store.db(write=True) as db:db.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)',(token_key,nonce))
        temporary={name:target.with_name(name+'.'+nonce+'.tmp') for name,target in targets.items()}
        total=sum(item['size'] for item in manifest['files']);self._progress(job['id'],0,total)
        try:
            self._verify(archive_path,manifest,temporary,job['id'])
            for name,path in temporary.items():os.replace(str(path),str(targets[name]))
            from .artifact_reads import file_stamp, record_stamp
            stamps={name:file_stamp(target) for name,target in targets.items()}
            from .report_index import NAME as INDEX_NAME, seal
            # All extracted files just passed the archive's full hash checks.
            index_identities=seal({name:path for name,path in targets.items()
                if name in (INDEX_NAME,'report.html','analysis.json','result.json')}) if INDEX_NAME in targets else None
            with self.store.db(write=True) as db:
                self._authorized(db,job,actor)
                for item in manifest['files']:
                    changed=db.execute("UPDATE artifacts SET path=?,state='published' WHERE id=? AND job_id=? AND sha256=?",(str(targets[item['name']]),item['id'],job['id'],item['sha256'])).rowcount
                    if changed!=1:raise WorkbenchError('artifact_changed',409)
                    record_stamp(db,item['id'],targets[item['name']],item['sha256'],stamps[item['name']])
                    if item['name']==INDEX_NAME:
                        db.execute('INSERT OR REPLACE INTO report_indexes VALUES(?,?)',(item['id'],encode(index_identities)))
                db.execute("UPDATE result_archives SET state='local',finished_bytes=?,total_bytes=?,error_code=NULL,updated=? WHERE job_id=?",(total,total,time.time(),job['id']))
                db.execute('DELETE FROM settings WHERE key=?',(token_key,))
                audit(db,actor['id'],'result.loaded',job['id'],job['project_id'])
        finally:
            for path in temporary.values():
                if path.exists():path.unlink()
