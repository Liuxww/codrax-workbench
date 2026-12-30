"""Publish confirmed artifacts and serve a sandboxed report projection."""
import hashlib
import logging
import mmap
import json
import re
import sqlite3
import os
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from threading import Lock
from urllib.parse import unquote, urlsplit
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from .artifact_reads import file_stamp, record_stamp, verified_file
from .contracts import WorkbenchError, request_digest
from .job_names import artifact_name
from .online_view import full_report
from .storage import identity, encode
from .result_artifact_names import RESULT_NAMES,INTERNAL_NAMES,FRAME_EXPLANATIONS
from .report_snapshots import create_revision,pin,read_guard
from ..analysis_execution_policy import uses_framewise_codrax as uses_summary_publication
from ..memory_observation import MemoryObservation

LOG=logging.getLogger(__name__)
ONLINE_REPORT_KEY='online-report-projection:'
ONLINE_CACHE_KEY='online-report-cache:'
TRACE_LINK_ENCODING='obs-query-v2:'
TRACE_PRIORITY_ENCODING=TRACE_LINK_ENCODING+'priority-v1:'
# Match the report iframe so a viewer opened in a new tab gets its own origin.
ONLINE_REPORT_HEADERS={'Content-Security-Policy':"sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox; default-src 'none'; frame-src about:; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; connect-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'",'Cache-Control':'private, no-store'}


class OnlineReport:
    """Keep a bounded cache of disk-backed HTML and share it across readers."""
    def __init__(self, directory, chunks):
        directory.mkdir(parents=True,exist_ok=True)
        self.file=tempfile.TemporaryFile(dir=directory,prefix='online-report-')
        self.lock=Lock()
        try:
            for chunk in chunks:self.file.write(chunk.encode('utf-8'))
            self.size=self.file.tell()
            self.file.flush()
        except BaseException:
            self.file.close()
            raise

    def chunks(self):
        position=0
        while position<self.size:
            with self.lock:
                self.file.seek(position)
                chunk=self.file.read(256*1024)
            position+=len(chunk)
            yield chunk


def _scopes(value,entry):
    """Extract only saved ranges tied to this registered observation."""
    if isinstance(value,list):
        for item in value:yield from _scopes(item,entry)
    elif isinstance(value,dict):
        refs=value.get('evidence_refs') or []
        matches=entry['path'] in refs or any(value.get(key)==entry['path'] for key in ('local_trace','trace_path'))
        if matches:
            start=value.get('start_ns');end=value.get('end_ns')
            if start is None and 'start_ms' in value and 'end_ms' in value:
                start=round(value['start_ms']*1e6);end=round(value['end_ms']*1e6)
            if isinstance(start,(int,float)) and isinstance(end,(int,float)) and end>start:
                yield dict(start_ns=int(start),end_ns=int(end),thread_id=value.get('thread_id'),source_id=value.get('source_id'),range_status='registered',interval='half_open')
        for item in value.values():
            if isinstance(item,(dict,list)):yield from _scopes(item,entry)


def artifact_path_resolver(store,project,*,db=None):
    """Load this project's allowed directories once for a single artifact read operation."""
    from .inputs import resolve_relative
    from .worker import execution_workspace
    workspace=execution_workspace(store,{'project_id':project},db=db)
    roots=[store.project_dir(project,db=db),workspace]
    storage=store.runtime_storage(db=db)
    if storage.get('results'):
        from ..runtime_storage import namespace
        roots.append(Path(storage['results'])/namespace(workspace))
    def resolve(path):
        absolute=Path(path).absolute()
        for root in roots:
            try:relative=absolute.relative_to(root.absolute())
            except ValueError:continue
            pin(absolute)
            return resolve_relative(root,str(relative))
        raise WorkbenchError('artifact_unavailable',404)
    return resolve


def _controlled(store,project,path,*,db=None):
    return artifact_path_resolver(store,project,db=db)(path)


def _digest(path, *, cancelled=None):
    digest=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):
            if cancelled and cancelled():raise WorkbenchError('cancelled',409)
            digest.update(block)
    return digest.hexdigest()


def _copy_digest(source,destination):
    """Hash the bytes sent to the new private revision. Indexing verifies the copy."""
    import shutil
    digest=hashlib.sha256()
    with source.open('rb') as src,destination.open('xb') as dst:
        for block in iter(lambda:src.read(1024*1024),b''):
            dst.write(block)
            digest.update(block)
    shutil.copystat(source,destination)
    return digest.hexdigest()


def _link_snapshot_file(source,destination):
    """Pin one engine generation, falling back to private storage across volumes."""
    try:
        os.link(source,destination)
    except OSError as error:
        LOG.info('stage=artifact_publication file=%s fallback=private reason=%s',source.name,error)
        return False
    return True


def _scope_index(value,paths,*,descriptors=False):
    """Visit the result once, preserving per-observation scope order."""
    indexed={path:{} for path in paths}
    def add(node):
        if isinstance(node,dict):
            refs=node.get('evidence_refs') or []
            candidates=set(refs) if isinstance(refs,list) and all(isinstance(ref,str) for ref in refs) else {path for path in indexed if path in refs}
            candidates.update(node[key] for key in ('local_trace','trace_path') if isinstance(node.get(key),str))
            matched=candidates.intersection(indexed)
            if matched:
                start=node.get('start_ns');end=node.get('end_ns')
                if start is None and 'start_ms' in node and 'end_ms' in node:
                    start=round(node['start_ms']*1e6);end=round(node['end_ms']*1e6)
                if isinstance(start,(int,float)) and isinstance(end,(int,float)) and end>start:
                    scope=dict(start_ns=int(start),end_ns=int(end),thread_id=node.get('thread_id'),source_id=node.get('source_id'),range_status='registered',interval='half_open')
                    key=encode(scope)
                    for path in matched:indexed[path][key]=scope
    def visit(node):
        if isinstance(node,list):
            for child in node:visit(child)
        elif isinstance(node,dict):
            add(node)
            for child in node.values():
                if isinstance(child,(dict,list)):visit(child)
    if descriptors:
        for node in value:add(node)
    else:visit(value)
    return {path:list(scopes.values()) for path,scopes in indexed.items()}


def publish_job(store,job_id,engine_status,*,attempt,outcome_status=None,outcome_progress=None,progressive=False):
    """Publication is atomic with cancellation/permission revalidation."""
    if not isinstance(job_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',job_id):
        raise WorkbenchError('invalid_job')
    with ExitStack() as cleanup:
        return _publish_job(store,job_id,engine_status,attempt=attempt,
                            outcome_status=outcome_status,outcome_progress=outcome_progress,cleanup=cleanup,progressive=progressive)


def _publish_job(store,job_id,engine_status,*,attempt,outcome_status,outcome_progress,cleanup,progressive=False):
    from .worker import authorized
    started=time.monotonic()
    obs=MemoryObservation('artifact_publication',job_id,full=False,timing=True)
    obs.mark('start')
    from .report_index import NAME as INDEX_NAME, build as build_query_index,file_identity
    copy_s=hash_s=index_s=projection_s=0.
    copied_bytes=0
    linked_files=set()
    linked_bytes=0
    linked_frame_bytes=0
    copy_device=None
    if engine_status.get('status') not in ('completed','partial','failed') or engine_status.get('cancel_requested'):return
    with store.db() as db:
        job=db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
        if not job or job['cancel_requested'] or not authorized(db,job):return
        if job['attempt']!=attempt or job['status']!='running':return
        if job['engine_run_id']!=engine_status['run_id']:return
        entries=[]
        needs_evidence=not db.execute('SELECT 1 FROM evidence WHERE job_id=?',(job_id,)).fetchone()
        request=json.loads(job['request'])
        if needs_evidence:
            for dataset in request.get('dataset_ids',[]):
                row=db.execute('SELECT manifest FROM datasets WHERE id=? AND project_id=?',(dataset,job['project_id'])).fetchone()
                if row and row['manifest']:entries.extend(json.loads(row['manifest']).get('entries',[]))
    from .trace_links import report_projection
    link_inputs=[]
    has_link_projection,link_projection=report_projection(store,job_id,link_inputs)
    reused_report=has_link_projection and bool(json.loads(job['projection'] or '{}').get('reused_engine_request_id'))
    kind=request.get('kind','trace')
    copied_digests={}
    obs.mark('authorize_and_resolve')
    # File reads, hashing and result traversal must never hold the catalog writer.
    if progressive or reused_report:
        # Published revisions are immutable: a concurrent download keeps its
        # original file during a progressive publish or when another job reuses its result.
        import shutil
        revision=create_revision(store,job)
        if revision is None:return
        sealed=[False]
        cleanup.callback(lambda:None if sealed[0] else shutil.rmtree(revision,ignore_errors=True))
        paths={}
        for name,path in engine_status.get('artifacts',{}).items():
            if name=='report.html' or (progressive and name in ('analysis.json','result.json')):
                source=_controlled(store,job['project_id'],path)
                destination=revision/source.name
                before=time.monotonic()
                # The engine publishes final generations by atomic replacement.
                # In-progress previews still need their own private copies.
                if (outcome_status in ('completed','partial') and name in ('report.html','analysis.json')
                        and _link_snapshot_file(source,destination)):
                    linked_files.add(name)
                elif name=='report.html' and progressive and has_link_projection and kind=='trace':
                    # Trace projection reads the saved JSON, never the old HTML.
                    # Reserve the controlled path for atomic replacement below.
                    file_stamp(source)
                    destination.touch(exist_ok=False)
                    paths[name]=str(destination)
                    continue
                else:
                    copied_digests[name]=_copy_digest(source,destination)
                copy_s+=time.monotonic()-before
                saved=destination.stat()
                copy_device=saved.st_dev
                if name not in linked_files:copied_bytes+=saved.st_size
                if name=='analysis.json':
                    from ..vnext.result_store import ResultReader
                    # The engine can already have replaced its manifest. Bind
                    # only the sealed frames named by this revision's copy.
                    published=ResultReader(destination)
                    payload_name=published.frame_payload_name
                    if payload_name is not None:
                        payload=_controlled(store,job['project_id'],source.with_name(payload_name))
                        attached=revision/payload_name
                        before=time.monotonic()
                        if _link_snapshot_file(payload,attached):
                            linked_frame_bytes=attached.stat().st_size
                        else:
                            shutil.copy2(payload,attached)
                            copied_bytes+=attached.stat().st_size
                        copy_s+=time.monotonic()-before
                        before=time.monotonic()
                        key=('verified-frame-payload',job_id,payload_name,tuple(file_identity(attached,shared=True)))
                        store.artifact_reads.get(key,published.verify_frame_payload)
                        hash_s+=time.monotonic()-before
                paths[name]=str(destination)
            else:paths[name]=path
        engine_status=dict(engine_status,artifacts=paths)
    obs.mark('copy_and_seal_frames')
    prepared=[]
    stamps={}
    replacements={}
    online_identity=None
    def projection(value):return _project(link_projection(value))
    for name,path in engine_status.get('artifacts',{}).items():
        if name not in RESULT_NAMES:continue
        candidate=_controlled(store,job['project_id'],path)
        content=candidate
        digest=copied_digests.get(name)
        if name.endswith('.html') and (has_link_projection or request.get('kind')=='startup'):
            with store.db() as db:
                existing=db.execute('SELECT sha256 FROM artifacts WHERE job_id=? AND name=?',(job_id,name)).fetchone()
            if existing is None or progressive:
                sources=engine_status.get('artifacts',{})
                source=next((sources[key] for key in ('analysis.json','result.json') if key in sources),None)
                if source is None:raise WorkbenchError('report_projection_unavailable',409)
                source=_controlled(store,job['project_id'],source)
                fd,temporary=tempfile.mkstemp(prefix='publication-html-',suffix='.tmp',dir=candidate.parent)
                content=Path(temporary)
                cleanup.callback(content.unlink,missing_ok=True)
                gap_status=_online_gap_status(store,job_id) if kind=='trace' else None
                before=time.monotonic()
                projected_digest=hashlib.sha256()
                with os.fdopen(fd,'wb') as stream:
                    for chunk in _report_chunks(candidate,source,kind,projection,gap_status,store.artifact_reads):
                        payload=chunk.encode('utf-8')
                        stream.write(payload)
                        projected_digest.update(payload)
                    stream.flush();os.fsync(stream.fileno())
                digest=projected_digest.hexdigest()
                # Only keep the pinned engine HTML if it matches the actual
                # projection. Index and stamp the exact file we will serve.
                if (name in linked_files and candidate.stat().st_size==content.stat().st_size
                        and _digest(candidate)==digest):
                    content=candidate
                else:
                    replacements[name]=(content,candidate)
                projection_s+=time.monotonic()-before
                if name=='report.html':online_identity=_online_projection_identity(request,link_inputs)
        stamp=file_stamp(content)
        if digest is None:
            before=time.monotonic()
            digest=_digest(content)
            hash_s+=time.monotonic()-before
            if file_stamp(content)!=stamp:raise WorkbenchError('artifact_changed',409)
        stamps[name]=stamp
        if name in linked_files and content==candidate:linked_bytes+=stamp[0]
        prepared.append((name,str(candidate),'text/html' if name.endswith('.html') else 'application/json',digest))
    obs.mark('project_and_hash')
    if outcome_status is not None:
        names={row[0] for row in prepared}
        if 'report.html' not in names or not names.intersection(('analysis.json','result.json')):
            raise WorkbenchError('publication_incomplete')
    index_identities=None
    source_rows={name:(replacements[name][0] if name in replacements else Path(path),digest) for name,path,_,digest in prepared
                 if name in ('report.html','analysis.json','result.json')}
    online_cache=None
    if 'report.html' in source_rows:
        report=next(Path(path) for name,path,_,_ in prepared if name=='report.html')
        index_path=report.parent/(report.stem+'-query')/INDEX_NAME
        index_path.parent.mkdir(parents=True,exist_ok=True)
        descriptor,temporary=tempfile.mkstemp(prefix='publication-',suffix='.sqlite',dir=index_path.parent)
        os.close(descriptor);index_candidate=Path(temporary)
        cleanup.callback(index_candidate.unlink,missing_ok=True)
        last_check=[0.]
        def check_index():
            now=time.monotonic()
            if now-last_check[0]<.25:return
            last_check[0]=now
            with store.db() as db:
                active=db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
                if (not active or active['cancel_requested'] or not authorized(db,active)
                        or active['attempt']!=attempt or active['status']!='running'):
                    raise WorkbenchError('publication_cancelled',409)
        before=time.monotonic()
        try:
            _,index_digest,index_identities=build_query_index(
                {name:item[0] for name,item in source_rows.items()},
                {name:item[1] for name,item in source_rows.items()},check=check_index,destination=index_candidate)
        except WorkbenchError as error:
            if error.code=='publication_cancelled':return
            raise
        index_s=time.monotonic()-before
        prepared.append((INDEX_NAME,str(index_path),'application/vnd.sqlite3',index_digest))
        # Final Trace publications without viewer links still need the online
        # path filter. Leave the engine download and its query index untouched.
        if (outcome_status in ('completed','partial') and kind=='trace' and not has_link_projection
                and 'analysis.json' in source_rows):
            source,sha=source_rows['analysis.json']
            gap_status=_online_gap_status(store,job_id)
            projection_id=_online_projection_identity(request,link_inputs)
            target=_online_path(report,projection_id,source_rows['report.html'][1],sha)
            before=time.monotonic()
            try:
                staged=_stage_online(target,_report_chunks(report,source,kind,projection,gap_status,store.artifact_reads,
                                      verified_source_sha256=sha),cleanup,check_index)
            except WorkbenchError as error:
                if error.code=='publication_cancelled':return
                raise
            online_cache=(staged,target)
            projection_s+=time.monotonic()-before
    obs.mark('query_index')
    entries=[entry for entry in entries if entry.get('kind')=='trace']
    scopes_by_path={}
    if entries:
        name='analysis.json' if request.get('kind','trace')=='trace' else 'result.json'
        if name in engine_status.get('artifacts',{}):
            from ..vnext.result_store import ResultReader
            reader=ResultReader(_controlled(store,job['project_id'],engine_status['artifacts'][name]))
            scopes_by_path=_scope_index(reader.iter_scope_descriptors(),
                                        {entry['path'] for entry in entries},descriptors=True)
    obs.mark('scope_registry')
    artifact_rows=[(identity('art'),job_id,job['project_id'],name,path,media,
                    'internal' if name in (FRAME_EXPLANATIONS,INDEX_NAME) else 'report',digest)
                   for name,path,media,digest in prepared]
    evidence_rows=[]
    for entry in entries:
        for saved in scopes_by_path.get(entry['path']) or [dict(range_status='not_registered')]:
            scope=dict(saved,capture_id=entry['asset_id'],side=entry['side'])
            evidence_rows.append((identity('ev'),job_id,job['project_id'],entry['asset_id'],
                                  saved.get('source_id'),encode(scope),entry['name']))
    from ..vnext.task_publication import PublicationGate
    # Hashing and index generation precede exclusion. A running job cannot be
    # archived; the fresh owner/status checks below reject late preparation.
    with PublicationGate(store.root/'result-transfers',job_id).hold(),store.db(write=True) as db:
        current=db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
        if not current or current['cancel_requested'] or not authorized(db,current):return
        if current['attempt']!=attempt or current['status']!='running' or current['engine_run_id']!=engine_status['run_id']:return
        if current['request']!=job['request']:return
        for name,(temporary,target) in replacements.items():
            existing=db.execute('SELECT sha256 FROM artifacts WHERE job_id=? AND name=?',(job_id,name)).fetchone()
            digest=next(row[3] for row in prepared if row[0]==name)
            if existing is not None and not progressive:
                if existing['sha256']!=digest:raise WorkbenchError('artifact_changed',409)
            else:
                os.replace(temporary,target)
            if index_identities is not None and name in index_identities:
                index_identities[name]=file_identity(target)
        if index_identities is not None:
            os.replace(index_candidate,index_path)
            index_identities[INDEX_NAME]=file_identity(index_path)
        if progressive:
            db.executemany('INSERT INTO artifacts(id,job_id,project_id,name,path,media_type,access,sha256) VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(job_id,name) DO UPDATE SET path=excluded.path,media_type=excluded.media_type,access=excluded.access,sha256=excluded.sha256,state=\'published\'',artifact_rows)
        else:
            db.executemany('INSERT OR IGNORE INTO artifacts(id,job_id,project_id,name,path,media_type,access,sha256) VALUES(?,?,?,?,?,?,?,?)',artifact_rows)
        if online_identity is not None:
            source=source_rows.get('analysis.json') or source_rows.get('result.json')
            receipt=(online_identity,source_rows['report.html'][1],source[1])
            db.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)',
                       (ONLINE_REPORT_KEY+job_id,encode(receipt)))
        if online_cache:
            _save_online(db,job_id,*online_cache)
        for artifact_id,_,_,name,path,_,_,digest in artifact_rows:
            if name not in stamps:continue
            if progressive:
                artifact_id=db.execute('SELECT id FROM artifacts WHERE job_id=? AND name=?',(job_id,name)).fetchone()['id']
            elif not db.execute('SELECT 1 FROM artifacts WHERE id=?',(artifact_id,)).fetchone():
                continue
            record_stamp(db,artifact_id,path,digest,stamps[name])
        if index_identities is not None:
            index_row=db.execute('SELECT id,sha256 FROM artifacts WHERE job_id=? AND name=?',(job_id,INDEX_NAME)).fetchone()
            if index_row['sha256']!=index_digest:raise WorkbenchError('artifact_changed',409)
            db.execute('INSERT OR REPLACE INTO report_indexes VALUES(?,?)',(index_row['id'],encode(index_identities)))
        if not db.execute('SELECT 1 FROM evidence WHERE job_id=?',(job_id,)).fetchone():
            db.executemany('INSERT INTO evidence VALUES(?,?,?,?,?,?,?)',evidence_rows)
        if outcome_status is not None:
            from .job_authority import record_worker_outcome
            if outcome_status not in ('completed','partial','failed'):raise ValueError('invalid publication outcome')
            failure_code=((outcome_progress or {}).get('analysis_error_code') or 'analysis_failed') if outcome_status=='failed' else None
            if not record_worker_outcome(db,job_id,attempt,outcome_status,outcome_progress or {},
                    authorized=authorized,error_code=failure_code):
                raise RuntimeError('publication owner changed inside transaction')
        if outcome_status in ('completed','partial'):
            from .evolution_collection import enqueue_publication
            enqueue_publication(db,current,prepared)
    if progressive or reused_report:sealed[0]=True
    obs.mark('commit')
    LOG.warning('stage=artifact_publication job_id=%s run_id=%s terminal=%s copy_s=%.6f bytes=%d device=%s '
                'projection_s=%.6f hash_s=%.6f index_s=%.6f total_s=%.6f linked_frame_bytes=%d linked_report_bytes=%d',
                job_id,engine_status['run_id'],outcome_status is not None,copy_s,copied_bytes,copy_device,projection_s,
                hash_s,index_s,time.monotonic()-started,linked_frame_bytes,linked_bytes)
    return True



def _http_link(value):
    """Keep user-supplied viewers, never server filesystem navigation."""
    if not isinstance(value,str) or any(char.isspace() or ord(char)<32 for char in value):return ''
    try:
        url=urlsplit(value)
        return value if url.scheme in ('http','https') and url.hostname else ''
    except ValueError:return ''


def _project(value,*,label=False):
    """Remove local navigation, preserving explicitly supplied HTTP viewers."""
    if isinstance(value,list):return [_project(item,label=label) for item in value]
    if isinstance(value,dict):
        projected={}
        for key,item in value.items():
            if key=='evidence_refs':
                projected[key]=[link for ref in item if (link:=_http_link(ref))] if isinstance(item,list) else []
            elif key in ('trace_url','baseline_trace_url','base_trace_url'):
                projected[key]=_http_link(item)
                # Retain only an explicit capture version, never a local path.
                if key=='trace_url' and 'vsync_id' in value and isinstance(item,str) and item.startswith('file:'):
                    match=re.match(r'(\d+(?:\.\d+)*)版本_',unquote(item.rsplit('/',1)[-1]))
                    if match:projected['trace_version_label']=match[1]+' 版'
            elif key in ('local_trace','file_url','source_path','trace_path','path','run_dir','workspace'):
                projected[key]=''
            else:
                projected[key]=_project(item,label=key in ('name','title','resolved_title') or key.endswith(('_name','_names')))
        return projected
    if not label and isinstance(value,str) and (value.startswith(('file:','/')) or re.match(r'^[A-Za-z]:[\\/]',value)):
        return value.replace('\\','/').rsplit('/',1)[-1]
    return value


def public_artifact(job,row):
    # Internal analytical facts remain available to rendering, statistics and QA.
    if row['name'] in INTERNAL_NAMES:return False
    return not (json.loads(job['request']).get('kind')=='startup' and row['name']=='result.json')


def _online_path(report,projection_id,report_sha,source_sha):
    from .inputs import resolve_relative
    key=request_digest((projection_id,report_sha,source_sha))
    directory=report.parent/(report.stem+'-query')
    directory.mkdir(exist_ok=True)
    return resolve_relative(report.parent,directory.name)/('online-'+key+'.html')


def _stage_online(target,chunks,cleanup,check=None):
    with tempfile.NamedTemporaryFile(dir=target.parent,prefix='online-',suffix='.tmp',delete=False) as stream:
        staged=Path(stream.name)
        cleanup.callback(staged.unlink,missing_ok=True)
        for chunk in chunks:
            if check:check()
            stream.write(chunk.encode('utf-8'))
    return staged


def _save_online(db,job_id,staged,target):
    from .report_index import file_identity
    os.replace(staged,target)
    db.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)',
               (ONLINE_CACHE_KEY+job_id,encode([target.name,file_identity(target)])))


async def warm_recent_reports(store):
    """Warm one recent Trace at a time on release startup, outside request admission."""
    import anyio
    from .report_snapshots import snapshot_reads

    def recent():
        with store.db() as db:
            return db.execute("""SELECT a.* FROM jobs j JOIN artifacts a ON a.job_id=j.id
                WHERE j.status IN ('completed','partial') AND a.state='published'
                AND a.name='report.html' AND a.media_type='text/html' AND a.access='report'
                AND coalesce(json_extract(j.request,'$.kind'),'trace')='trace'
                ORDER BY j.updated DESC,j.id DESC LIMIT ?""",(store.online_parts.max_entries,)).fetchall()

    def prepare(row):
        with store.db() as db:
            if db.execute("SELECT 1 FROM jobs WHERE status IN ('preparing','running','stopping') LIMIT 1").fetchone():
                return False
        with snapshot_reads():
            artifact_response(store,row,'online')
        return True

    for row in await anyio.to_thread.run_sync(recent):
        started=time.monotonic()
        try:
            while not await anyio.to_thread.run_sync(prepare,row):
                await anyio.sleep(30)
        except Exception:
            LOG.exception('stage=online_warmup status=failed job_id=%s',row['job_id'])
        else:
            LOG.info('stage=online_warmup status=ready job_id=%s elapsed_s=%.3f',
                     row['job_id'],time.monotonic()-started)


def artifact_response(store,row,operation,load_id=None,*,viewer=None):
    if row['state']!='published' or operation not in ('online','download'):raise WorkbenchError('not_found',404)
    # Select and pin the same publication before the collector can detach it.
    refresh_priority=False
    with store.db() as db:
        with read_guard:
            db.execute('BEGIN')
            job=db.execute('SELECT project_id,request FROM jobs WHERE id=?',(row['job_id'],)).fetchone()
            row=db.execute("SELECT * FROM artifacts WHERE id=? AND state='published'",(row['id'],)).fetchone()
            if not row or not job or not public_artifact(job,row):raise WorkbenchError('not_found',404)
            pin(row['path'])
            source_row=receipt=cached=None
            if row['media_type']=='text/html':
                saved=db.execute('SELECT value FROM settings WHERE key=?',(ONLINE_REPORT_KEY+row['job_id'],)).fetchone()
                receipt=json.loads(saved[0]) if saved else None
                if operation=='online':
                    cached=db.execute('SELECT value FROM settings WHERE key=?',(ONLINE_CACHE_KEY+row['job_id'],)).fetchone()
                refresh_priority=(operation=='download' and json.loads(job['request']).get('kind','trace')=='trace'
                                  and (not receipt or not receipt[0].startswith(TRACE_PRIORITY_ENCODING)))
                if operation=='online' or refresh_priority or not receipt or not receipt[0].startswith(TRACE_LINK_ENCODING):
                    source_row=db.execute("SELECT * FROM artifacts WHERE job_id=? AND state='published' "
                                          "AND name IN ('analysis.json','result.json') ORDER BY name LIMIT 1",(row['job_id'],)).fetchone()
                    if source_row:pin(source_row['path'])
        if operation=='download':filename=artifact_name(db,job,row['name'])
        # Release the publication snapshot before file I/O. Reuse only this
        # request's read connection, never a transaction across the stream.
        db.rollback()
        path,report_stamp=verified_file(store,row,db=db)
        download=None
        if operation=='download' and row['media_type']!='application/json':
            download=(full_report(path,filename=filename) if row['media_type']=='text/html'
                      else FileResponse(path,media_type=row['media_type'],filename=filename))
            if not source_row:return download
        from .trace_links import needs_obs_query_refresh,report_projection
        link_inputs=[]
        _,link_projection=report_projection(store,row['job_id'],link_inputs,db)
        request=json.loads(job['request'])
        kind=request.get('kind','trace')
        projection_id=_online_projection_identity(request,link_inputs)
        compact=viewer is not None and operation=='online' and kind=='trace'
        scope=(row['id'],projection_id)
        previous=None
        if operation=='online' and source_row:
            source,source_stamp=verified_file(store,source_row,db=db)
            if compact and 'part' in viewer.query_params:
                # Progressive publication reuses the artifact ID. Resolve only a
                # view we served for this artifact and link projection.
                view=store.online_layouts.get((scope,viewer.query_params.get('view')))
                if view and (revision:=view.active_revision) and revision not in path.parents:
                    previous=_controlled(store,row['project_id'],view.path,db=db)
    def projection(value):return _project(link_projection(value))
    if operation=='download' and row['media_type']=='application/json':
        from ..vnext.result_store import read_result
        return JSONResponse(projection(read_result(path)),headers={'Content-Disposition':'attachment; filename="'+row['name']+'"'})
    # Upgrade old downloads only when the sealed analysis is still available.
    if refresh_priority and path.stat().st_size:
        with path.open('rb') as stream, mmap.mmap(stream.fileno(),0,access=mmap.ACCESS_READ) as html:
            refresh_priority=html.find('优先级 0，Runnable'.encode())>=0
    if download and (not (refresh_priority or needs_obs_query_refresh(link_inputs)) or not Path(source_row['path']).is_file()):
        return download
    if row['media_type']!='text/html':raise WorkbenchError('online_report_required')
    if not source_row:raise WorkbenchError('report_projection_unavailable',409)
    if operation=='download':source,source_stamp=verified_file(store,source_row)
    def serve_report(report):
        if compact:
            from .online_view import online_view
            return online_view(store,report,viewer,ONLINE_REPORT_HEADERS,scope=scope)
        return full_report(report,headers=ONLINE_REPORT_HEADERS)

    if previous is not None:
        return serve_report(previous)
    if receipt==[projection_id,row['sha256'],source_row['sha256']]:
        return serve_report(path)
    if operation=='online' and kind=='trace':
        from .report_index import file_identity
        target=_online_path(path,projection_id,row['sha256'],source_row['sha256'])
        if not (cached and target.is_file() and json.loads(cached[0])==[target.name,file_identity(target)]):
            def refresh():
                with ExitStack() as cleanup:
                    chunks=_report_chunks(path,source,kind,projection,_online_gap_status(store,row['job_id']),store.artifact_reads,
                                          verified_source_sha256=source_row['sha256'])
                    staged=_stage_online(target,chunks,cleanup)
                    with store.db(write=True) as db:
                        _save_online(db,row['job_id'],staged,target)
            store.online_report_reads.get(('refresh',target),refresh,retain=False)
        return serve_report(target)
    gap_status=_online_gap_status(store,row['job_id']) if kind=='trace' else None
    report=store.online_report_reads.get((report_stamp,source_stamp,projection_id),lambda:OnlineReport(
        store.root/'tmp',_report_chunks(path,source,kind,projection,gap_status,store.artifact_reads,
                                        verified_source_sha256=source_row['sha256'])))
    headers={'Content-Disposition':download.headers['content-disposition']} if download else ONLINE_REPORT_HEADERS
    return StreamingResponse(report.chunks(),media_type='text/html',
                             headers=dict(headers,**{'Content-Length':str(report.size)}))


def _online_projection_identity(request,link_inputs):
    kind=request.get('kind','trace')
    # Trace and Fence reports embed the Trace link renderer in the saved HTML.
    version=3 if kind=='fence-gap' else 1
    if kind=='trace':
        # Refresh both frame directions, including historical unmatched cards.
        version=52 if request.get('frame_platform')=='auto' else 51
    prefix=TRACE_PRIORITY_ENCODING if kind=='trace' else TRACE_LINK_ENCODING
    # Gap delivery changes after publication and is shown in job details only.
    return prefix+request_digest((f'workbench-online-report/{version}',kind,link_inputs,None))


def _online_gap_status(store,job_id):
    from .evolution_collection import read_job_status
    try:
        with store.db() as db:return read_job_status(db,job_id)
    except (sqlite3.Error,ValueError,TypeError,KeyError) as exc:
        return dict(status='unavailable',coverage='unknown',
                    reason='gap_collection_status_unavailable',error=type(exc).__name__)


def _report_chunks(path,source,kind,projection,gap_collection_status,reads,*,verified_source_sha256=None):
    """Shared projection for publication, online viewing and legacy OBS downloads."""
    if kind=='trace':
        from ..vnext.frame_explanation_assets import prepare
        from ..vnext.report import render_saved_chunks
        from .report_index import file_identity
        # Concurrent views of one legacy analysis share its single explanation file.
        reads.get(('prepare-explanations',str(source),*file_identity(source)),
                  lambda:prepare(source,verified_source_sha256=verified_source_sha256),retain=False)
        yield from render_saved_chunks(source,projection=projection,
            gap_collection_status=gap_collection_status,verified_source_sha256=verified_source_sha256)
    else:
        from ..vnext.result_store import read_result
        saved=read_result(source)
        data=projection(saved)
        if kind=='fence-gap':
            from ..vnext.window_report import render_fence_window_report as render
            yield render(data)
        elif saved.get('schema_version')=='startup-agent-report/1':
            # Agent reports are self-contained published artifacts. Re-rendering
            # projected JSON turns private report paths into basenames and also
            # needlessly depends on the original agent workspace remaining live.
            from ..startup_report_projection import without_request_html
            yield without_request_html(path.read_text(encoding='utf-8-sig'))
        else:
            from ..startup_report import render_startup_report
            yield render_startup_report(data)
