"""HTTP composition: authorization and admission, never analysis in a request."""
from .identifiers import JOB_ID
import json
import re
import base64
import hashlib
import secrets
import sqlite3
import time
import asyncio
import anyio
import logging
import os
import sys
from threading import Event
from threading import BoundedSemaphore, Lock
from pathlib import Path
from contextlib import asynccontextmanager,nullcontext

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, HTMLResponse, Response, StreamingResponse
from starlette.concurrency import run_in_threadpool
from .auth import Auth
from .contracts import API_PREFIX as API, LIMITS, MODES, TASK_KINDS, WorkbenchError, fields, public_job as base_public_job, public_job_status, request_digest, runtime_limits
from .storage import Store, audit, cleanup_exempt, encode, identity, is_write_admission_timeout
from .frame_issue_replay import has_replay_history
from .job_names import artifact_name, display_name, catalog_version_name
from .report_snapshots import revision_directory
from . import analysis_requests


ANALYSIS_FIELDS = ('request_key','dataset_ids','dataset_roles','profile_id','kind','mode','windows',
                   'history_ids','history_comparison_pairs','application_name','frame_platform',
                   'frame_platform_by_side','scheduled_at','duration_threshold_ms',
                   'frame_interval_threshold_ms','fence_gap_threshold_ms','radar_frames_gt',
                   'analysis_intensity','analysis_intent','test_case_name','test_case_names')


class UpdateAdmission:
    """Share the workspace directory lock through the last ASGI response chunk."""

    def __init__(self, app, workspace):
        self.app = app
        self.workspace = workspace

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http' or scope['method'] in ('GET', 'HEAD', 'OPTIONS'):
            return await self.app(scope, receive, send)
        import fcntl
        directory = os.open(self.workspace, os.O_RDONLY | os.O_DIRECTORY)
        try:
            try:
                fcntl.flock(directory, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                response = JSONResponse(dict(error_code='update_in_progress', retryable=True,
                    request_id=scope['state']['request_id'], message='服务正在更新，请稍后重试。'), status_code=503)
                return await response(scope, receive, send)
            await self.app(scope, receive, send)
        finally:
            os.close(directory)


def create_app(workspace, *, hosts=('127.0.0.1:8765',), origins=('http://127.0.0.1:8765',), secure=False, scheduler=None, limits=None, assistant_model=None, version_source=None, shared_directories=None, result_archive_root=None, cluster_monitor=None, evolution_gap_collection=None, trace_open_url_prefix="", agent_chat=None, storage=None):
    from .trace_links import validate_prefix
    trace_open_url_prefix=validate_prefix(trace_open_url_prefix)
    store=Store(workspace)
    external=getattr(scheduler,'external_dispatcher',False)
    if not external:store.initialize()
    quota=runtime_limits(limits)
    store.configure_storage(storage)
    from .evolution_collection import configure as configure_gap_collection
    if not external:configure_gap_collection(store,evolution_gap_collection)
    from .job_progress import with_progress
    def public_job(row,allowed_actions=()):
        return base_public_job(with_progress(store.root,row),allowed_actions)
    auth=Auth(store,on_revoke=scheduler.notify_revocation if scheduler else None)
    from .shared_directories import configure,public_roots,browse,require_allowed
    # The service launcher installs its policy under the dispatch lock before recovery.
    if scheduler is None or shared_directories is not None:
        configure(store,shared_directories)
    from .result_archives import ResultArchives,summary as archive_summary
    result_archives=ResultArchives(store,result_archive_root,recover=not external)
    from .report_audit import ReportAudit
    report_audit=ReportAudit(store)
    @asynccontextmanager
    async def lifespan(app):
        try:
            async with anyio.create_task_group() as tasks:
                app.state.background_tasks = tasks
                tasks.start_soon(analysis_requests.run, store, submit_analysis_value)
                tasks.start_soon(report_audit.run)
                from .artifacts import warm_recent_reports
                tasks.start_soon(warm_recent_reports,store)
                try:yield
                finally:tasks.cancel_scope.cancel()
        finally:
            await run_in_threadpool(report_audit.close)
            await run_in_threadpool(result_archives.pool.shutdown,wait=True)
    app=FastAPI(title='codrax API',docs_url='/docs',redoc_url=None,openapi_url='/openapi.json',lifespan=lifespan)
    from .report_snapshots import SnapshotReads
    app.add_middleware(SnapshotReads)
    from .ui_assets import guide_files, load_ui, workbench_version
    from .default_codrax import agent_versions
    release, index_html, ui_assets = load_ui()
    runtime_root=Path(__file__).resolve().parents[3]
    versions = {**workbench_version(runtime_root), 'codrax_agent': agent_versions(store)}
    runtime_release=runtime_root.name if (runtime_root/'release.json').is_file() else None
    update_admission=sys.platform=='linux' and runtime_release is not None
    if update_admission:
        app.add_middleware(UpdateAdmission,workspace=store.root)
    from ..vnext.window_tasks import _engine_revision
    analysis_revision = _engine_revision()
    app.state.store=store;app.state.auth=auth
    app.state.result_archives=result_archives
    from .upload_sessions import UploadSessions,MAX_ACTIVE_CHUNKS
    upload_sessions=UploadSessions(store,quota)
    upload_capacity=BoundedSemaphore(MAX_ACTIVE_CHUNKS)
    assistant_capacity=BoundedSemaphore(2)
    from . import agent_chat as agent_runtime
    agent_config=agent_runtime.validate_config(agent_chat)
    agent_limit=2
    agent_capacity=BoundedSemaphore(agent_limit)
    active_agent_calls={}
    from .codrax_dispatch import CodraxDispatch
    codrax_dispatch=CodraxDispatch(store.root/'codrax-capacity')
    app.state.codrax_dispatch=codrax_dispatch
    from .conversations import Conversations, validate_snapshot
    conversations=Conversations(store)
    from .personal_skills import PersonalSkills
    personal_skills=PersonalSkills(store)
    from .version_provider import create_provider,VersionCatalog
    version_provider=create_provider(version_source,store.root) if version_source else None
    version_catalog=VersionCatalog(store,version_provider) if version_provider else None
    version_capacity=BoundedSemaphore(2)
    with store.db(write=True) as db:
        db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('trace-open-url-prefix',?)",(encode(trace_open_url_prefix),))
        if version_provider:db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('version-provider',?)",(encode(version_provider.settings),))
        else:db.execute("DELETE FROM settings WHERE key='version-provider'")
    if assistant_model is not None:
        from .assistant import validate_model_settings
        assistant_model=validate_model_settings(assistant_model)
        if len(assistant_model.get('endpoints', ())) > 1:
            # Share the worker's slot directory even in isolated chat processes.
            assistant_model['capacity_directory'] = str(store.root/'codrax-capacity')
    from .operation_summary_replay import OperationSummaryReplays, saved_operations
    from .version_summary_replay import VersionSummaryReplays, saved_version
    operation_replays = OperationSummaryReplays(store, assistant_model)
    version_replays = VersionSummaryReplays(store, assistant_model)

    @app.middleware('http')
    async def boundary(request,call_next):
        rid=secrets.token_hex(12);request.state.request_id=rid
        if request.headers.get('host') not in hosts:
            return JSONResponse({'error_code':'host_rejected','message':'访问地址未授权','retryable':False,'request_id':rid},status_code=400)
        if request.method not in ('GET','HEAD','OPTIONS') and request.headers.get('x-workbench-release') not in (None,release):
            response=JSONResponse({'error_code':'release_changed','message':'服务已更新，请刷新页面','retryable':False,'request_id':rid},status_code=409)
        else:response=await call_next(request)
        response.headers['Cache-Control']='private, no-store'
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['Referrer-Policy']='no-referrer'
        response.headers['X-Request-ID']=rid
        response.headers['X-Workbench-Release']=release
        if 'Content-Security-Policy' not in response.headers:
            if request.url.path==app.docs_url:
                response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self' https://cdn.jsdelivr.net 'unsafe-inline'; style-src 'self' https://cdn.jsdelivr.net 'unsafe-inline'; img-src 'self' data: https://fastapi.tiangolo.com; object-src 'none'; base-uri 'none'; frame-ancestors 'self'"
            else:
                response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'self'"
        return response

    @app.exception_handler(WorkbenchError)
    async def error(request,exc):
        if (request.path_params.get('operation')=='online' and request.headers.get('sec-fetch-dest')=='iframe'):
            from .artifacts import ONLINE_REPORT_HEADERS
            return HTMLResponse('<p>报告加载失败，请刷新页面或重新登录。请求编号 '+request.state.request_id+'</p>',
                                status_code=exc.status,headers=ONLINE_REPORT_HEADERS)
        return JSONResponse({'error_code':exc.code,'message':exc.message,'retryable':exc.retryable,'request_id':request.state.request_id},status_code=exc.status)

    @app.exception_handler(sqlite3.OperationalError)
    async def sqlite_error(request,exc):
        if not is_write_admission_timeout(exc):
            raise exc
        return await error(request,WorkbenchError(
            'timeout',503,'服务元数据写入繁忙，请稍后重试。',retryable=True))

    async def body(request,allowed,required=()):
        data=bytearray()
        async for part in request.stream():
            data.extend(part)
            if len(data)>quota['max_http_bytes']:raise WorkbenchError('request_too_large',413)
        def invalid_constant(value):raise ValueError('non-finite JSON')
        try:value=json.loads(data,parse_constant=invalid_constant)
        except (ValueError,UnicodeError):raise WorkbenchError('invalid_json') from None
        return fields(value,allowed,required)

    def user(request,mutation=False):
        token=request.cookies.get('perfsage_session')
        if mutation:return auth.check_mutation(token,request.headers.get('x-csrf-token'),request.headers.get('origin'),origins)
        return auth.authenticate(token)

    def resource(request,table,key,capability='read',mutation=False,*,owner_only=False):
        actor=user(request,mutation)
        with store.db() as db:row=db.execute('SELECT * FROM '+table+' WHERE id=?',(key,)).fetchone()
        if not row:raise WorkbenchError('not_found',404)
        auth.authorize(actor,row['project_id'],capability)
        if owner_only and not actor['admin'] and row['creator']!=actor['id']:
            raise WorkbenchError('forbidden',403)
        return actor,dict(row)

    def page(request):
        try:
            limit=int(request.query_params.get('limit','50'));value=request.query_params.get('cursor')
            cursor=json.loads(base64.urlsafe_b64decode(value.encode())) if value else [1e20,'~']
            if not 1<=limit<=100 or not isinstance(cursor,list) or len(cursor)!=2 or not isinstance(cursor[0],(float,int)) or not isinstance(cursor[1],str):raise ValueError()
        except (ValueError,TypeError,UnicodeError):raise WorkbenchError('invalid_pagination') from None
        return limit,cursor

    def next_cursor(rows,limit):
        return base64.urlsafe_b64encode(encode([rows[limit-1]['created'],rows[limit-1]['id']]).encode()).decode() if len(rows)>limit else None

    def actions(actor,project):
        auth.authorize(actor,project,'read')
        return ['read','analyze']

    def queued(db,actor,project,kind,request,key,dataset=None,scheduled_at=None):
        digest=request_digest(dict(request,scheduled_at=scheduled_at) if scheduled_at is not None else request)
        old=db.execute('SELECT * FROM jobs WHERE project_id=? AND creator=? AND request_key=?',(project,actor['id'],key)).fetchone()
        if old:
            if old['request_digest']!=digest:raise WorkbenchError('idempotency_conflict',409)
            return dict(old)
        from .version_lifecycle import check_job
        check_job(db,kind,request,dataset)
        now=time.time();job=identity('job',created=now)
        engine_request='eng-'+job.removeprefix('job-') if kind=='analysis' else None
        db.execute('INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,dataset_id,engine_request_id,created,updated,scheduled_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                   (job,project,actor['id'],kind,key,digest,encode(request),'queued',dataset,engine_request,now,now,scheduled_at))
        from .job_intents import enqueue
        enqueue(db,job,1,'start')
        from .evolution_collection import freeze_job
        freeze_job(db,job,kind,request)
        from .job_choices import creation_choices
        profile=db.execute('SELECT name FROM profiles WHERE id=? AND revision=?',(request.get('profile_id'),request.get('profile_revision'))).fetchone()
        choices=creation_choices(db,request,kind,dataset,profile['name'] if profile else None,scheduled_at)
        name=display_name(db,dict(kind=kind,request=request,dataset_id=dataset,project_id=project))
        db.execute('UPDATE jobs SET projection=? WHERE id=?',(encode(dict(creation_choices=choices,display_name=name)),job))
        from .version_lifecycle import mark_cleanup_due
        mark_cleanup_due(db,job,[dataset] if dataset else request.get('dataset_ids',[]))
        audit(db,actor['id'],'job.submit',job,project,dict(scheduled_at=scheduled_at) if scheduled_at is not None else None)
        return dict(db.execute('SELECT * FROM jobs WHERE id=?',(job,)).fetchone())

    @app.post(API+'/projects/{project}/version/{action}')
    async def version_query(project:str,action:str,request:Request):
        actor=user(request,True);auth.authorize(actor,project,'dataset.write')
        if not version_catalog:raise WorkbenchError('provider_unavailable',503)
        if action not in ('products','versions','files','summary'):raise WorkbenchError('not_found',404)
        value=await body(request,('parent_query_id','selected_id','jank_only'))
        if 'jank_only' in value and type(value['jank_only']) is not bool:
            raise WorkbenchError('invalid_version_tool_message')
        if not version_capacity.acquire(blocking=False):raise WorkbenchError('rate_limited',429,retryable=True)
        try:
            result=await run_in_threadpool(version_catalog.query,project,'lookup' if action in ('files','summary') else action,
                                          value.get('parent_query_id'),value.get('selected_id'),
                                          filters={'jank_only':value['jank_only']} if 'jank_only' in value else None)
            if action=='summary':
                items=result.pop('items')
                result.update(file_count=len(items),trace_count=sum(item['kind']=='trace' for item in items),
                              test_case_count=len({item.get('labels',{}).get('test_case') for item in items
                                                   if item.get('labels',{}).get('test_case')}))
            return result
        finally:version_capacity.release()

    @app.post(API+'/projects/{project}/version-import',status_code=202)
    async def version_import(project:str,request:Request):
        actor=user(request,True);auth.authorize(actor,project,'dataset.write')
        if not version_catalog:raise WorkbenchError('provider_unavailable',503)
        value=await body(request,('groups','request_key'),('groups','request_key'))
        from .version_source_contract import version_group_selection
        groups=version_group_selection(value['groups'])
        key=value['request_key']
        if not isinstance(key,str) or not 1<=len(key)<=128:raise WorkbenchError('invalid_request_key')
        # Replay available registrations even after their catalog snapshots expire.
        from .version_registration import replay_registration
        with store.db() as db:old=replay_registration(db,project,actor['id'],key,groups)
        if old:return old
        frozen=[];objects=set()
        for group in groups:
            record=version_catalog.load(group['query_id'],project,'lookup')
            source=record['request']
            if source['product_id']!=group['product_id'] or source['version_id']!=group['version_id']:
                raise WorkbenchError('version_selection_unresolved',409)
            by_id={item['id']:item for item in record['result']['items']}
            items=[]
            for candidate_id in group.get('candidate_ids',by_id):
                if candidate_id not in by_id:raise WorkbenchError('version_candidate_not_found',404)
                item=by_id[candidate_id];identity_key=(group['side'],group['product_id'],group['version_id'],item['id'],item['revision'])
                if identity_key in objects:raise WorkbenchError('duplicate_version_candidate')
                objects.add(identity_key);items.append(item)
            if not items:raise WorkbenchError('version_selection_unresolved',409)
            with store.db() as db:version_name=catalog_version_name(db,project,record,group['version_id'])
            frozen.append(dict(group,items=items,version_name=version_name,snapshot_id=record['result']['snapshot_id'],
                               product_revision=source['product_revision'],version_revision=source['version_revision']))
        # A metadata selection is not the simultaneous raw working set. Byte
        # quotas are enforced at bounded case admission and every actual write.
        if len(objects)>quota['max_files']:
            raise WorkbenchError('capacity_exceeded',507)
        if any(item['size']>quota['max_upload_bytes'] for group in frozen for item in group['items']):
            raise WorkbenchError('upload_too_large',507)
        frozen_request=dict(sources=[],limits=quota,version_groups=frozen,
                            version_provider=[version_provider.settings['id'],version_provider.settings['revision']],
                            version_download_mode='on_analysis',version_import_key=key,version_selection=groups)
        frozen_request['version_auxiliary_prepare']=bool(version_provider.settings.get('download'))
        from .version_units import plan_execution_units
        frozen_request['version_execution_units']=plan_execution_units(frozen)
        if version_provider.settings.get('download'):
            frozen_request['version_download_fingerprint']=request_digest(version_provider.settings['download'])
        with store.db(write=True) as db:
            old=replay_registration(db,project,actor['id'],key,groups)
            if old:return old
            dataset=identity('dataset')
            db.execute('INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES(?,?,?,?,?,?)',
                       (dataset,project,actor['id'],'registered',encode(frozen_request),time.time()))
            from .version_lifecycle import adopt_for_cleanup
            adopt_for_cleanup(db,dataset)
            audit(db,actor['id'],'version.selection_registered',dataset,project)
            preparation=(queued(db,actor,project,'prepare',dict(metadata_only=True),dataset+'-metadata',dataset)
                         if frozen_request['version_auxiliary_prepare'] else None)
        return dict(id=dataset,job_id=preparation['id'] if preparation else None,
                    status='queued' if preparation else 'registered')

    @app.get(API+'/version-datasets')
    def version_dataset_list(request:Request):
        user(request)
        from .version_lifecycle import listing
        with store.db() as db:result=listing(db)
        return conditional_page(request,result)

    @app.get(API+'/version-capacity')
    def version_capacity_status(request:Request):
        """Compatibility projection; registration is no longer capacity-gated."""
        user(request)
        from .version_lifecycle import legacy_capacity
        with store.db() as db:return legacy_capacity(db)

    def set_cleanup_exemption(request,kind,key,enabled):
        from ..vnext.task_publication import PublicationGate
        permission='dataset.write' if kind=='datasets' else 'task.submit'
        actor,row=resource(request,kind,key,permission,True,owner_only=True)
        if kind=='jobs' and row['kind']!='analysis':raise WorkbenchError('action_unavailable',409)
        setting=f'cleanup-exempt:{kind}:{key}'
        try:
            with PublicationGate(store.root/'version-trace-recovery','nightly').hold(timeout_seconds=0),store.db(write=True) as db:
                current=db.execute('SELECT status,error_code FROM '+kind+' WHERE id=?',(key,)).fetchone()
                if not current or current['status'] in ('deleted','deleting','cleaned','deletion_failed') or current['error_code'] in ('task_deletion_pending','task_deletion_failed'):
                    raise WorkbenchError('action_unavailable',409)
                if enabled:db.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,'true')",(setting,))
                else:db.execute('DELETE FROM settings WHERE key=?',(setting,))
                audit(db,actor['id'],kind+'.cleanup_exemption',key,row['project_id'],dict(enabled=enabled))
        except TimeoutError as error:
            raise WorkbenchError('maintenance_busy',409) from error
        return dict(cleanup_exempt=enabled)

    @app.put(API+'/datasets/{dataset_id}/cleanup-exemption')
    def dataset_exemption(dataset_id:str,enabled:bool,request:Request):
        return set_cleanup_exemption(request,'datasets',dataset_id,enabled)

    @app.put(API+'/jobs/{job_id}/cleanup-exemption')
    def job_exemption(job_id:str,enabled:bool,request:Request):
        return set_cleanup_exemption(request,'jobs',job_id,enabled)

    @app.delete(API+'/datasets/{dataset_id}')
    async def dataset_delete(dataset_id:str,request:Request):
        actor,data=resource(request,'datasets',dataset_id,'dataset.write',True,owner_only=True)
        from .dataset_deletion import delete_dataset
        result=await run_in_threadpool(delete_dataset,store,dataset_id,actor)
        if scheduler:scheduler.notify_revocation()
        return result

    @app.post(API+'/datasets/{dataset_id}/release-version',status_code=202)
    async def release_version(dataset_id:str,request:Request):
        actor,data=resource(request,'datasets',dataset_id,'dataset.write',True,owner_only=True)
        await body(request,())
        with store.db(write=True) as db:
            data=db.execute('SELECT * FROM datasets WHERE id=?',(dataset_id,)).fetchone()
            frozen=json.loads(data['request'])
            from .dataset_deletion import require_available
            require_available(db,{},dataset_id,allow_missing_inputs=True)
            if not frozen.get('version_groups'):raise WorkbenchError('action_unavailable',409)
            if frozen.get('version_cleanup',{}).get('status')=='released':return {'accepted':True}
            from .dataset_deletion import dataset_users
            for job in dataset_users(db,dataset_id,actor):
                if job['status'] not in ('completed','partial','failed','cancelled'):
                    raise WorkbenchError('version_capacity_busy',409)
            cleanup=frozen.get('version_cleanup',{})
            if cleanup.pop('blocked',False):cleanup.pop('error_logged',None)
            frozen['version_abandoned']=True
            db.execute('UPDATE datasets SET status=?,request=? WHERE id=?',('cleanup_pending',encode(frozen),dataset_id))
            audit(db,actor['id'],'version.inputs_release_requested',dataset_id,data['project_id'])
        if scheduler:scheduler.notify_revocation()
        return {'accepted':True}

    @app.post(API+'/register',status_code=201)
    async def register(request:Request):
        if request.headers.get('origin') not in origins:raise WorkbenchError('origin_rejected',403)
        value=await body(request,('username','password'),('username','password'))
        account=await run_in_threadpool(auth.register,value['username'],value['password'],request.client.host if request.client else 'local')
        return {'user':account}

    @app.post(API+'/login',summary='登录工作台',
              description='提交用户名和密码。成功后浏览器保存会话 Cookie；返回的 csrf 用于后续写请求的 X-CSRF-Token。',
              openapi_extra={'requestBody':{'required':True,'content':{'application/json':{
                  'schema':{'type':'object','required':['username','password'],'additionalProperties':False,
                            'properties':{'username':{'type':'string','title':'用户名'},
                                          'password':{'type':'string','format':'password','title':'密码'}}},
                  'example':{'username':'your-account','password':'your-password'}}}}})
    async def login(request:Request):
        if request.headers.get('origin') not in origins:raise WorkbenchError('origin_rejected',403)
        value=await body(request,('username','password'),('username','password'))
        result=await run_in_threadpool(auth.login,value['username'],value['password'],request.client.host if request.client else 'local')
        response=JSONResponse({'user':result['user'],'csrf':result['csrf']})
        response.set_cookie('perfsage_session',result['token'],httponly=True,samesite='strict',secure=secure,max_age=auth.SESSION_SECONDS,path='/')
        return response

    @app.get(API+'/session')
    def session(request:Request):
        actor=user(request)
        import hashlib
        with store.db() as db:csrf=db.execute('SELECT csrf FROM sessions WHERE digest=?',(hashlib.sha256(request.cookies['perfsage_session'].encode()).hexdigest(),)).fetchone()[0]
        return {'user':actor,'csrf':csrf}

    @app.get(API+'/bootstrap')
    def bootstrap(request:Request):
        # Being signed out is an expected page state, not a failed request.
        try:return session(request)
        except WorkbenchError as exc:
            if exc.code!='unauthenticated':raise
            return {'user':None,'csrf':''}

    @app.get(API+'/capabilities')
    def capabilities(request:Request):
        user(request)
        return {'kinds':list(TASK_KINDS),'modes':list(MODES),'models':'disabled_in_basic_profile','viewers':[],'access_mode':'shared_authenticated',
                'versions':versions,'input_limits':{key:quota[key] for key in ('max_upload_bytes','max_project_bytes','max_files')}}

    @app.get('/health')
    @app.get(API+'/status')
    def health():
        value={'status':'ok','release':release,'runtime_release':runtime_release}
        if update_admission:
            value['idle_update']='busy' if operation_replays.pending or version_replays.pending else 'ready'
        return value

    @app.get(API+'/codrax/slots')
    def codrax_slots(request:Request):
        user(request)
        from .codrax_status import snapshot
        return snapshot(store)

    @app.put(API+'/codrax/slots/{slot_id}/dispatch')
    async def codrax_slot_dispatch(slot_id:str,request:Request):
        user(request,True)
        value=await body(request,('enabled',),('enabled',))
        if type(value['enabled']) is not bool:raise WorkbenchError('invalid_request',400,'Agent 分发状态必须为布尔值。')
        from .codrax_status import change_dispatch
        return await run_in_threadpool(change_dispatch,store,slot_id,value['enabled'])

    @app.get(API+'/cluster/nodes')
    def cluster_nodes(request:Request,after:str='',limit:int=50):
        user(request)
        if len(after)>256 or not 1<=limit<=100:raise WorkbenchError('invalid_request',400,'节点分页参数无效。')
        if cluster_monitor is None:return dict(configured=False,items=[],summary=None,next_cursor=None)
        try:return cluster_monitor.snapshot(after,limit)
        except Exception:raise WorkbenchError('cluster_unavailable',503,'集群状态暂时无法读取，请稍后刷新。') from None

    storage_probe=Lock()
    storage_sample=None
    @app.get(API+'/cluster/storage')
    def cluster_storage(request:Request):
        nonlocal storage_sample
        user(request)
        from .maintenance import filesystem_usage
        # A slow mount must not accumulate probes from other viewers.
        if storage_sample and time.time()-storage_sample['checked_at']<60:return storage_sample
        if not storage_probe.acquire(blocking=False):
            if storage_sample:return dict(storage_sample,refreshing=True)
            raise WorkbenchError('storage_sampling',503,'正在采集存储容量。')
        try:
            filesystems=filesystem_usage(store,result_archives)
            storage_sample=dict(filesystems=filesystems,checked_at=time.time())
            return storage_sample
        finally:storage_probe.release()

    @app.get(API+'/cluster/performance')
    def cluster_performance(request:Request):
        actor=user(request)
        from .analysis_performance import snapshot
        console=snapshot(store)
        console['replay_calls']=operation_replays.running_calls(actor['id'])+version_replays.running_calls(actor['id'])
        calls=[dict(activity=call['activity'],job_ids=call['job_ids'] if call['owner']==actor['id'] else [])
               for call in active_agent_calls.copy().values()]
        result=dict(console=console,cluster=None,cluster_available=cluster_monitor is not None,
                    workbench_agent=dict(enabled=agent_config['enabled'],installed=agent_runtime.available(),
                                         running_calls=len(calls),capacity=agent_limit,tasks=calls))
        if cluster_monitor is not None:
            try:result['cluster']=cluster_monitor.performance()
            except Exception:result['cluster_available']=False
        return result

    @app.get(API+'/skills')
    def list_skills(request:Request):
        return dict(items=personal_skills.list(user(request)['id']))

    @app.get(API+'/skills/{skill_id}')
    def get_skill(skill_id:str, request:Request):
        return personal_skills.get(user(request)['id'],skill_id)

    @app.post(API+'/skills')
    async def create_skill(request:Request):
        actor=user(request,True)
        value=await body(request,('name','body'),('name','body'))
        return await run_in_threadpool(personal_skills.save,actor['id'],value)

    @app.post(API+'/skills/draft')
    async def generate_skill_draft(request:Request):
        from .personal_skills import generate_draft
        user(request,True)
        value=await body(request,('description','draft'),('description',))
        if not assistant_capacity.acquire(blocking=False):
            raise WorkbenchError('assistant_busy',429,message='对话模型正在处理其他请求，请稍后再生成。')
        try:
            return await generate_draft(assistant_model,value['description'],value.get('draft'))
        finally:
            assistant_capacity.release()

    @app.put(API+'/skills/{skill_id}')
    async def edit_skill(skill_id:str, request:Request):
        actor=user(request,True)
        value=await body(request,('name','body','version'),('name','body','version'))
        return await run_in_threadpool(personal_skills.save,actor['id'],value,skill_id)

    @app.delete(API+'/skills/{skill_id}')
    async def delete_skill(skill_id:str, request:Request):
        actor=user(request,True)
        value=await body(request,('version',),('version',))
        await run_in_threadpool(personal_skills.delete,actor['id'],skill_id,value['version'])
        return dict(deleted=True)

    @app.get(API+'/conversations')
    def conversation_list(request:Request, query:str='', archived:bool=False):
        return {'items':conversations.list(user(request)['id'],query,archived)}

    @app.get(API+'/conversations/{conversation_id}')
    def conversation_get(conversation_id:str,request:Request):
        return conversations.get(user(request)['id'],conversation_id)

    @app.put(API+'/conversations/{conversation_id}')
    async def conversation_save(conversation_id:str,request:Request):
        actor=user(request,True)
        value=await body(request,('revision','snapshot'),('revision','snapshot'))
        snapshot,_=validate_snapshot(value['snapshot'])
        if snapshot['selected_job_id']:resource(request,'jobs',snapshot['selected_job_id'],'report.read')
        for job_id in snapshot.get('inquiry_context',{}).get('job_ids',[]):resource(request,'jobs',job_id,'report.read')
        for message in snapshot['messages']:
            for source in message.get('sources',[]):resource(request,'jobs',source['job_id'],'report.read')
            if ref:=message.get('frame_replay'):
                resource(request,'jobs',ref['job_id'],'report.read')
                with store.db() as db:
                    if not has_replay_history(db) or not db.execute('SELECT 1 FROM frame_issue_replays WHERE job_id=? AND id=? AND owner=?',
                            (ref['job_id'],ref['id'],actor['id'])).fetchone():
                        raise WorkbenchError('not_found',404)
        for attachment in snapshot['attachments']:resource(request,'datasets',attachment['dataset_id'])
        return await run_in_threadpool(conversations.save,actor['id'],conversation_id,value['revision'],snapshot)

    @app.patch(API+'/conversations/{conversation_id}')
    async def conversation_update(conversation_id:str,request:Request):
        actor=user(request,True)
        value=await body(request,('revision','pinned','archived'),('revision',))
        revision=value.pop('revision')
        return await run_in_threadpool(conversations.update,actor['id'],conversation_id,revision,value)

    @app.delete(API+'/conversations/{conversation_id}')
    async def conversation_delete(conversation_id:str,request:Request):
        actor=user(request,True)
        value=await body(request,('revision',),('revision',))
        await run_in_threadpool(conversations.delete,actor['id'],conversation_id,value['revision'])
        return {'deleted':True}

    @app.get(API+'/jobs/{job_id}/frame-issue-replays/{replay_id}')
    def read_frame_issue_replay(job_id:str,replay_id:str,request:Request):
        actor,_=resource(request,'jobs',job_id,'report.read')
        with store.db() as db:
            if not has_replay_history(db):raise WorkbenchError('not_found',404)
            row=db.execute('SELECT * FROM frame_issue_replays WHERE job_id=? AND id=? AND owner=?',
                (job_id,replay_id,actor['id'])).fetchone()
            if not row:raise WorkbenchError('not_found',404)
            data=json.loads(row['result'])
            asset=db.execute('SELECT project_id FROM assets WHERE id=? AND available=1',(data['asset_id'],)).fetchone()
        if not asset:raise WorkbenchError('source_unavailable',409)
        auth.authorize(actor,asset['project_id'],'raw_trace.read')
        return JSONResponse(dict(id=replay_id,job_id=job_id,observation_id=row['observation_id'],
            report_sha256=row['report_sha256'],receipt=json.loads(row['receipt']),**data),headers={'Cache-Control':'no-store'})

    @app.post(API+'/chat')
    async def unified_chat(request:Request,stream:bool=True):
        actor=user(request,True)
        value=getattr(request.state,'unified_value',None)
        if value is None:
            value=await body(request,('message','history','profile_id','selected_job_id','attachment_ids','inquiry_context','skill','has_analysis_draft','continue_preanalysis','report_frame','preview_vsync','related_frames'),('message',))
        if not isinstance(value.get('has_analysis_draft',False),bool):
            raise WorkbenchError('invalid_assistant_context')
        message,history=agent_runtime.validate_message(value)
        if 'report_frame' in value:
            from .report_frame_table import validate_card, validate_related
            excerpt=validate_card(value['report_frame'])
            related=validate_related(value.get('related_frames',[]))
            job_id=value.get('selected_job_id')
            preview=value.get('preview_vsync')
            if preview is not None and (type(preview) is not int or not 0<=preview<2**63):
                raise WorkbenchError('invalid_frame')
            if not isinstance(job_id,str):
                raise WorkbenchError('invalid_frame',message='帧定位信息不完整，请刷新报告。')
            reader,job=resource(request,'jobs',job_id,'report.read')
            raw_denied=False
            try:
                auth.authorize(reader,job['project_id'],'raw_trace.read')
            except WorkbenchError as error:
                if error.status!=403:
                    raise
                # Previous replies may contain Trace-only details that can no
                # longer be shared with the model under this session.
                raw_denied=True
                history=[row for row in history if row['role']=='user']
            request.state.workspace_scope={job_id}
            request.state.agent_value=dict(message=message,history=history,mode='task',selected_job_id=job_id,
                                           frame_excerpt=excerpt,preview_vsync=preview,related_frames=related,raw_denied=raw_denied)
            return await agent_chat_reply(request,stream=stream)
        if value.get('continue_preanalysis') is True:
            job_id=value.get('selected_job_id')
            if not isinstance(job_id,str) or not re.fullmatch(JOB_ID,job_id) or value.get('attachment_ids'):
                raise WorkbenchError('invalid_assistant_context')
            _,job=resource(request,'jobs',job_id,'report.read')
            if job['status'] not in ('completed','partial'):
                raise WorkbenchError('codrax_task_not_ready',409)
            from .chat_intent import Decision
            paired=len(json.loads(job['request']).get('dataset_ids',[]))>1
            request.state.chat_intent=Decision('report' if paired else 'performance',message,job_id)
            request.state.agent_value=dict(message=message,history=history,mode='inquiry',selected_job_id=job_id)
            return await agent_chat_reply(request,stream=stream)
        attachments=value.get('attachment_ids',[])
        if (not isinstance(attachments,list) or len(attachments)>10 or
                any(not isinstance(identity,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',identity) for identity in attachments)):
            raise WorkbenchError('invalid_assistant_attachments')
        from .frame_issue_replay import chat_command
        replay = chat_command(message)
        if replay:
            from .codrax_inquiry import response as inquiry_response, SAVED_SCOPE
            current = value.get('inquiry_context') or {}
            jobs = current.get('job_ids',[])
            job_id = value.get('selected_job_id') or (jobs[0] if len(jobs)==1 else None)
            if not job_id:
                raise WorkbenchError('replay_report_required',message='请先在工作台选择一份已完成的报告。')
            resource(request,'jobs',job_id,'report.read')
            if 'skill' in value:
                raise WorkbenchError('replay_fixed_rule',message='复判执行已登记的调度等待判据，请在选帧或深入调查时使用个人 Skill。')
            has_seed = job_id in jobs and current.get('question','').startswith(SAVED_SCOPE)
            focus = f"vsync ID {replay['vsync_id']}" if replay['vsync_id'] is not None else '继续该帧' if has_seed else '根据预分析自动复查调度等待'
            def session():return user(request,True)
            def authorize(project,capability):auth.authorize(session(),project,capability)
            return await inquiry_response(store,authorize,session,dict(value,message=focus,selected_job_id=job_id),
                                          stream,codrax_dispatch,replay=replay)
        from .assistant_actions import resource_context
        from .assistant_intents import personal_trace_intent,requested_analysis_kind
        skill=personal_skills.resolve(actor['id'],value['skill']) if 'skill' in value else None
        if skill is not None:request.state.personal_skill=skill
        async def attachment_overview(intent):
            overview_mode,wanted=intent
            datasets={identity:resource(request,'datasets',identity,'raw_trace.read')[1]
                      for identity in dict.fromkeys(attachments)}
            inputs=(await run_in_threadpool(resource_context,store,None,attachments,message))['attachments']
            if overview_mode=='radar_scope_required':
                plan=dict(action='chat',reply='已识别你要求按雷达。当前前台严格雷达只支持本轮完整 Trace；所指定的附加范围或条件尚无法按此口径核验。')
            elif (wanted and len(inputs)!=wanted) or len(inputs)>2:
                limit='要对比的两份' if wanted==2 else '要调查的一份' if wanted==1 else '一份或两份'
                plan=dict(action='chat',reply=f'本轮附有 {len(inputs)} 份文件。请在附件栏只保留{limit} Trace。')
            elif any(row['status'] not in ('ready','completed') for row in inputs):
                plan=dict(action='chat',reply='请等本轮 Trace 附件准备完成后再调查。')
            elif any(row['kind']!='trace' or len(row['files'])!=1 for row in inputs):
                plan=dict(action='chat',reply='请附上独立的 Trace 文件。含多份 Trace 的数据包或 Excel 时间窗需要先明确源文件。')
            elif overview_mode=='auto' and requested_analysis_kind(message)=='startup':
                plan=dict(action='chat',reply='已定位本轮 Trace 附件。启动差异需要核对两侧启动类型与同义起止点，当前回调快查不足以得出启动结论。')
            else:
                labels=[re.sub(r'\.[^.]+$','',row['files'][0]).casefold() for row in inputs]
                if (len(labels)==2 and (labels[0] in ('baseline','基线') or labels[1] in ('target','目标'))
                    and labels[0] not in ('target','目标') and labels[1] not in ('baseline','基线')):
                    inputs.reverse()
                from .trace_overview import investigate
                from ..vnext.configuration import load_configuration
                defaults=load_configuration()
                configuration={'frame_platform':'all','budgets':defaults['budgets'],
                               'jank_detection':defaults['jank_detection']}
                profile_id=value.get('profile_id')
                projects={row['project_id'] for row in datasets.values()}
                selected_config={}
                if isinstance(profile_id,str) and profile_id:
                    with store.db() as db:
                        profile=db.execute('SELECT config,project_id FROM profiles WHERE id=?',(profile_id,)).fetchone()
                    if profile and (profile['project_id'] is None or projects=={profile['project_id']}):
                        selected_config=json.loads(profile['config'])
                    else:
                        profile_id=None
                else:
                    profile_id=None
                codrax_profile=None
                if overview_mode=='radar':
                    detection=dict(defaults['jank_detection'],**selected_config.get('jank_detection',{}))
                    configuration['jank_detection']=dict(detection,mode='jank_event_sync')
                else:
                    detector=dict(defaults['jank_detection'],**selected_config.get('jank_detection',{}))
                    if detector['mode']=='external':
                        detector['mode']='frame_duration'
                    configuration['jank_detection']=detector
                    configuration['thresholds']=dict(defaults['thresholds'],**selected_config.get('thresholds',{}))
                    if profile_id and selected_config.get('codrax',{}).get('enabled'):
                        codrax_profile=profile_id
                def session():return user(request,True)
                def authorize(project,capability):auth.authorize(session(),project,capability)
                return await investigate(store,codrax_dispatch,session,authorize,inputs,configuration,overview_mode,stream,
                    question=message,codrax_profile=codrax_profile)
            result=dict(source='builtin',plan=plan,execution='review')
            if not stream:return result
            async def attachment_comparison_events():
                yield json.dumps(dict(type='result',result=result),ensure_ascii=False)+'\n'
            return StreamingResponse(attachment_comparison_events(),media_type='application/x-ndjson')
        from .dialogue_disclosure import public_answer
        if agent_config.get('report_harness') and public_answer(message,history) is None:
            from .agent_frame_scope import without_vsync_ids
            from .assistant_intents import explicit_filenames,literal_named
            from .identifiers import job_handles
            identity=without_vsync_ids(message)
            selected=value.get('selected_job_id')
            handles=job_handles(identity)
            explicit=set()
            if handles or not attachments and explicit_filenames(identity):
                context=await run_in_threadpool(resource_context,store,selected,[],identity)
                for handle in handles:
                    matches=[row['id'] for row in context['jobs'] if handle in (row['id'],row['id'][-8:])]
                    if not matches and handle.isdecimal():
                        # Numeric coordinates can also have the width of a job suffix.
                        continue
                    if len(matches)!=1:
                        raise WorkbenchError('invalid_agent_query',message='请使用可唯一定位的任务完整 ID。')
                    explicit.update(matches)
                if handles and not explicit:
                    raise WorkbenchError('invalid_agent_query',message='请使用可唯一定位的任务完整 ID。')
                if not handles:
                    named={row['id'] for row in context['jobs'] if any(literal_named(name,identity) for name in row.get('trace_names',[]) if name)}
                    if len(named)==1:explicit=named
                    elif named:selected=None
            if len(explicit)>2:
                raise WorkbenchError('invalid_agent_query',message='一次最多比较两份报告。')
            if explicit:
                selected=next(iter(explicit)) if len(explicit)==1 else None
                if value.get('inquiry_context') and set(value['inquiry_context']['job_ids'])!=explicit:
                    value.pop('inquiry_context')
            if skill and not selected:
                raise WorkbenchError('skill_scope_required',message='请选定一份报告使用个人 Skill。')
            for job_id in explicit or ([selected] if selected else []):resource(request,'jobs',job_id)
            request.state.workspace_scope=explicit
            request.state.attachment_overview=attachment_overview
            request.state.agent_value=dict(value,selected_job_id=selected,message=message,history=history,mode='task')
            return await agent_chat_reply(request,stream=stream)
        intent=personal_trace_intent(message) if attachments else None
        if intent:return await attachment_overview(intent)
        context=await run_in_threadpool(resource_context,store,value.get('selected_job_id'),[],message)
        context=dict(context,attachments=[dict(id=identity) for identity in attachments],
                     has_analysis_draft=value.get('has_analysis_draft',False))
        if skill is not None:
            context['selected_skill']={key:skill[key] for key in ('name','body')}
        from .chat_intent import classify, packet
        decision=None
        try:
            if public_answer(message,history) is None:
                candidates=packet(message,history,context)['allowed_job_ids']
                for identity in candidates:resource(request,'jobs',identity)
                if not assistant_capacity.acquire(blocking=False):
                    raise WorkbenchError('assistant_busy',429,message='意图识别正在处理其他请求，请稍后重试。')
                pending=asyncio.create_task(classify(assistant_model,message,history,context))
                try:
                    while not pending.done():
                        if await request.is_disconnected():raise asyncio.CancelledError
                        await asyncio.wait((pending,),timeout=.2)
                    decision=await pending
                finally:
                    if not pending.done():pending.cancel()
                    try:
                        with anyio.CancelScope(shield=True):
                            await asyncio.gather(pending,return_exceptions=True)
                    finally:assistant_capacity.release()
                user(request,True)
        except ValueError:
            raise WorkbenchError('invalid_assistant_parameters',400,message='请求中的数据选择、来源路径或分析范围无效，请核对后重试。') from None
        report_pair=decision and decision.intent=='report' and len(set(re.findall(rf'{JOB_ID}(?![a-f0-9])',decision.focus)))==2
        if 'skill' in value and report_pair and not decision.target_job_id:
            raise WorkbenchError('skill_scope_required',message='本轮个人 Skill 适用于一份报告，请指定要调查的任务。')
        if decision and (decision.intent=='clarify' or decision.intent in ('report','saved_trace','select_frame','verify_mechanism') and not decision.target_job_id and not report_pair):
            reply=decision.clarification or '请先选择或明确要解释、调查的任务或报告。'
            result=dict(source='builtin',plan=dict(action='chat',reply=reply),execution='review')
            if decision.intent=='clarify':
                from .assistant_intents import JOB_WORDS
                rerun_pattern=next(pattern for action,pattern in JOB_WORDS if action=='rerun')
                if re.search(rerun_pattern,message,re.I):
                    from .dialogue_disclosure import public_history
                    job_pattern=rf'{JOB_ID}(?![a-f0-9])'
                    known=set(candidates)
                    for row in public_history(history)[-6:]:
                        known.update(re.findall(job_pattern,row['content'][-1500:]))
                    choices=[]
                    for job_id in dict.fromkeys(re.findall(job_pattern,reply)):
                        if job_id not in known:continue
                        try:
                            _,job=resource(request,'jobs',job_id)
                        except WorkbenchError as error:
                            if error.status in (403,404):continue
                            raise
                        choices.append(dict(id=job_id,status=public_job_status(job['status']),selected=job_id==value.get('selected_job_id')))
                        if len(choices)==4:break
                    if len(choices)>1:
                        result['job_choices']=choices
                        result['plan']['reply']='请选择要重新分析的任务。'
            if not stream:return result
            async def clarification_events():
                yield json.dumps(dict(type='result',result=result),ensure_ascii=False)+'\n'
            return StreamingResponse(clarification_events(),media_type='application/x-ndjson')
        if decision:
            request.state.chat_intent=decision
            source_target=decision.target_job_id
            if decision.intent in ('performance','mcp') and not source_target and not attachments:
                source_target=value.get('selected_job_id')
            value=dict(value,selected_job_id=source_target)
            if (decision.intent=='report' and source_target and value.get('inquiry_context')
                    and source_target not in value['inquiry_context']['job_ids']):
                value.pop('inquiry_context')
            context=dict(context,selected_job_id=source_target)
            if decision.target_job_id and decision.intent in ('performance','mcp'):
                attachments=[]
                value['attachment_ids']=[]
        if 'skill' in value and decision and decision.intent not in ('report','saved_trace','select_frame','verify_mechanism'):
            raise WorkbenchError('skill_scope_required',message='请选定已有报告，并说明需要按 Skill 调查的问题。')
        target='inquiry' if decision and decision.intent in ('report','performance','saved_trace','select_frame','verify_mechanism','mcp') else 'platform'
        if target=='inquiry':
            if decision.intent=='report' and decision.target_job_id and not report_pair and skill is None and not agent_config.get('report_harness'):
                from .report_operation_answers import asks_for_regressed_operations, published_regressed_operations
                if asks_for_regressed_operations(decision.focus):
                    _,job=resource(request,'jobs',decision.target_job_id,'report.read')
                    reply=await run_in_threadpool(published_regressed_operations,store,job)
                    if reply is not None:
                        result=dict(source='builtin',plan=dict(action='chat',reply=reply,report_job_id=job['id']),execution='review')
                        if not stream:
                            return result
                        async def operation_answer_events():
                            yield json.dumps(dict(type='result',result=result),ensure_ascii=False)+'\n'
                        return StreamingResponse(operation_answer_events(),media_type='application/x-ndjson')
            request.state.agent_value=dict(value,message=message,history=history,mode='inquiry')
            request.state.codrax_attachment_ids=attachments
            if decision.intent=='report':
                request.state.agent_value['attachment_ids']=[]
                if decision.target_job_id and not report_pair and not skill and not agent_runtime.report_restricted(message):
                    request.state.workspace_scope={decision.target_job_id}
            return await agent_chat_reply(request,stream=stream)
        if decision:
            from .assistant_actions import resolve_job
            if decision.intent=='operation':
                for identity in attachments:resource(request,'datasets',identity)
                context=await run_in_threadpool(resource_context,store,decision.target_job_id,attachments,decision.focus,admin=actor['admin'])
            else:
                context=dict(context,attachments=[])
            legacy_target=resolve_job('',decision.focus,context)
            context=dict(context,current_message=message,semantic_intent=dict(intent=decision.intent,
                target_job_id=decision.target_job_id,automatic_target=legacy_target==decision.target_job_id,
                create_analysis=decision.create_analysis,application_name=decision.application_name,draft_action=decision.draft_action))
        request.state.assistant_context=context
        request.state.assistant_value={key:value[key] for key in ('profile_id','selected_job_id','attachment_ids') if key in value}
        request.state.assistant_value.update(message=decision.focus if decision else message,history=[dict(row,content=row['content'][:4096]) for row in history[-6:]])
        return await assistant_stream(request) if stream else await assistant_plan(request)

    @app.post(API+'/assistant/plan')
    async def assistant_plan(request:Request):
        actor=user(request,True)
        value=getattr(request.state,'assistant_value',None)
        if value is None:value=await body(request,('message','profile_id','selected_job_id','history','attachment_ids'),('message',))
        from .statistics import statistics_intent, published_statistics
        statistics_query=None if getattr(request.state,'preparing_task',False) else statistics_intent(value['message'])
        if statistics_query:
            model_config={}
        elif assistant_model is not None:
            model_config={'llm':assistant_model}
        else:
            if not isinstance(value.get('profile_id'),str):raise WorkbenchError('invalid_profile')
            with store.db() as db:
                profile=db.execute('SELECT config FROM profiles WHERE id=?',(value['profile_id'],)).fetchone()
            if not profile:raise WorkbenchError('not_found',404)
            model_config=json.loads(profile['config'])
        if not assistant_capacity.acquire(blocking=False):raise WorkbenchError('assistant_busy',429,message='助手正在处理其他请求，请稍后重试。')
        try:
            from .assistant import plan
            from .assistant_actions import resource_context
            if getattr(request.state,'assistant_emit',None):request.state.assistant_emit(dict(type='status',phase='locating_data',message='正在定位数据…'))
            context=getattr(request.state,'assistant_context',None)
            if context is None:context=resource_context(store,value.get('selected_job_id'),value.get('attachment_ids'),value['message'],admin=actor['admin'])
            from .assistant import is_source_operation
            semantic=context.get('semantic_intent')
            try:
                new_source=(semantic['create_analysis'] or bool(semantic.get('draft_action'))
                            if semantic else is_source_operation(value['message'],context))
            except ValueError:
                raise WorkbenchError('invalid_assistant_parameters',400,message='请求中的数据选择、来源路径或分析范围无效，请核对后重试。') from None
            if new_source:statistics_query=None
            if statistics_query:
                if statistics_query.get('unsupported'):
                    return dict(source='builtin',plan=dict(action='chat',reply='图表支持丢帧／窗口的数量、区间时长和主要根因影响时长；启动结果支持完整业务分组的次数和已保存阶段中位数。暂不支持启动根因统计、平均数、百分位及CPU／内存时间序列统计。'))
                from .assistant_actions import resolve_job
                target=resolve_job('',value['message'],context)
                explicit_jobs=set(re.findall(rf'{JOB_ID}(?![a-f0-9])',value['message']))
                if len(explicit_jobs)==1:target=next(iter(explicit_jobs))
                elif len(explicit_jobs)>1:target=None
                if not target and not re.search(r'job-[a-f0-9]+|(?<![a-f0-9])[a-f0-9]{8}(?![a-f0-9])',value['message']):
                    target=value.get('selected_job_id')
                if not target:
                    return dict(source='builtin',plan=dict(action='chat',reply='请先打开要统计的分析任务，或在消息中指定任务ID，再说明丢帧统计维度或启动次数、首帧／阶段耗时。'))
                _,job=resource(request,'jobs',target,'report.read')
                statistics_result=await run_in_threadpool(published_statistics,store,job,**statistics_query)
                return dict(source='builtin',plan=dict(action='statistics',statistics=statistics_result))
            from .report_answers import is_report_question, report_context, report_followup_query
            semantic_operation=context.get('semantic_intent',{}).get('intent')=='operation'
            if not new_source and not semantic_operation and is_report_question(value['message'],value.get('history') or (),value.get('selected_job_id')):
                if getattr(request.state,'assistant_emit',None):request.state.assistant_emit(dict(type='status',phase='reading_report',message='正在读取已发布报告…'))
                from .assistant_actions import resolve_job
                target=resolve_job('',value['message'],context)
                if not target and not re.search(r'job-[a-f0-9]+|(?<![a-f0-9])[a-f0-9]{8}(?![a-f0-9])',value['message']):target=value.get('selected_job_id')
                if target:
                    _,job=resource(request,'jobs',target,'report.read')
                    query=report_followup_query(value['message'],value.get('history') or ())
                    context['report']=await run_in_threadpool(report_context,store,job,query)
                else:
                    explicit=re.search(r'job-[a-f0-9]+|(?<![a-f0-9])[a-f0-9]{8}(?![a-f0-9])',value['message'])
                    matches=[job for job in context['jobs'] if job['id'] in value['message'] or job['id'][-8:] in value['message']]
                    context['report']=dict(status=('ambiguous' if len(matches)>1 else 'not_found') if explicit else 'select_task',excerpts=[])
            emit=getattr(request.state,'assistant_emit',None)
            if emit:emit(dict(type='status',phase='processing',message='正在处理请求…'))
            try:
                result=await run_in_threadpool(plan,model_config,value['message'],context=context,
                                              **({'history':value['history']} if 'history' in value else {}),
                                              **({'emit':emit} if emit else {}))
            except ValueError:
                raise WorkbenchError('invalid_assistant_parameters',400,message='请求中的数据选择、来源路径或分析范围无效，请核对后重试。') from None
            draft=result.get('plan',{})
            if draft.get('action') in ('accounts','resources','audit','create_account','disable_account','reset_account'):
                auth.require_admin(actor)
            parameters=draft.get('parameters',{})
            relative=parameters.get('relative_path','')
            if (draft.get('action')=='import_directory' and '服务器' in value['message'] and
                    relative and relative!='.' and not any(char in relative for char in '/\\')):
                from .shared_directories import resolve_directory_name
                parameters['relative_path']=await run_in_threadpool(
                    resolve_directory_name,store,parameters['root_id'],relative)
            if context.get('report',{}).get('status')=='ready' and result.get('plan',{}).get('action')=='chat':
                result['plan']['report_job_id']=context['report']['job_id']
            return result
        finally:assistant_capacity.release()

    @app.post(API+'/assistant/stream')
    async def assistant_stream(request:Request):
        user(request,True)
        # Validate and cache the body before headers are sent; reuse the same admission path.
        if getattr(request.state,'assistant_value',None) is None:
            request.state.assistant_value=await body(request,('message','profile_id','selected_job_id','history','attachment_ids'),('message',))
        loop=asyncio.get_running_loop();events=asyncio.Queue();stopped=Event()
        def emit(event):
            if stopped.is_set():raise asyncio.CancelledError()
            loop.call_soon_threadsafe(events.put_nowait,event)
        request.state.assistant_emit=emit
        async def execute():
            try:
                result=await assistant_plan(request)
                emit(dict(type='result',result=result))
            except WorkbenchError as exc:
                if not stopped.is_set():emit(dict(type='error',error_code=exc.code,message=exc.message))
            except asyncio.CancelledError:pass
            except Exception:
                import logging
                logging.getLogger(__name__).exception('assistant_stream_failed')
                if not stopped.is_set():emit(dict(type='error',error_code='assistant_unavailable',message='回答暂未完成，请稍后重试。'))
            finally:
                if not stopped.is_set():emit(dict(type='end'))
        async def stream():
            task=asyncio.create_task(execute())
            try:
                yield json.dumps(dict(type='status',phase='received',message='已收到请求'),ensure_ascii=False)+'\n'
                while True:
                    try:event=await asyncio.wait_for(events.get(),timeout=10)
                    except asyncio.TimeoutError:
                        yield '{"type":"heartbeat"}\n';continue
                    if event['type']=='end':break
                    yield json.dumps(event,ensure_ascii=False)+'\n'
            finally:
                # No task mutation: stopping text generation never cancels an analysis job.
                stopped.set()
                # Keep the waiter alive until its bounded model call exits; it owns the semaphore.
                task.add_done_callback(lambda done:done.exception() if not done.cancelled() else None)
        return StreamingResponse(stream(),media_type='application/x-ndjson',
            headers={'Cache-Control':'no-store','X-Accel-Buffering':'no'})

    @app.get(API+'/agent/status')
    def agent_status(request:Request):
        user(request)
        return dict(enabled=agent_config['enabled'], installed=agent_runtime.available(),
                    provider='langchain', modes=['inquiry','task'], inquiry_task_submission=False)

    def disabled_agent_plugins(owner):
        prefix=f'agent-plugin:{owner}:'
        with store.db() as db:
            return {row['key'][len(prefix):] for row in db.execute(
                'SELECT key FROM settings WHERE key>=? AND key<?',(prefix,prefix[:-1]+';'))}

    @app.get(API+'/agent/plugins')
    def agent_plugins(request:Request):
        owner=user(request)['id']
        disabled=disabled_agent_plugins(owner) if agent_config['mcp_servers'] else set()
        items=[]
        for name,server in sorted(agent_config['mcp_servers'].items()):
            display_name=server.get('name')
            if display_name is None and any(Path(arg).name=='perf_mcp_stdio.mjs' for arg in server.get('args', ())):
                display_name='Perf MCP（鸿蒙性能分析）'
            items.append(dict(name=name,display_name=display_name or name,enabled=agent_config['enabled'] and name not in disabled))
        return dict(enabled=agent_config['enabled'],items=items)

    @app.put(API+'/agent/plugins/{name}')
    async def update_agent_plugin(name:str,request:Request):
        owner=user(request,True)['id']
        if name not in agent_config['mcp_servers']:
            raise WorkbenchError('not_found',404)
        if not agent_config['enabled']:
            raise WorkbenchError('agent_unavailable',503,message='部署尚未启用工作台对话插件。')
        value=await body(request,('enabled',),('enabled',))
        enabled=value['enabled']
        if type(enabled) is not bool:
            raise WorkbenchError('invalid_agent_configuration')
        key=f'agent-plugin:{owner}:{name}'
        with store.db(write=True) as db:
            if enabled:
                db.execute('DELETE FROM settings WHERE key=?',(key,))
            else:
                db.execute('INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)',(key,'false'))
        return dict(name=name,enabled=enabled)

    @app.post(API+'/agent/chat')
    async def agent_chat_reply(request:Request, stream:bool=True):
        actor=user(request,True)
        owner=actor['id']
        value=getattr(request.state,'agent_value',None)
        if value is None:
            value=await body(request,('message','history','mode','profile_id','selected_job_id','attachment_ids','inquiry_context','skill'),('message',))
            if 'skill' in value:
                if value.get('mode','inquiry')!='inquiry':
                    raise WorkbenchError('skill_scope_required')
                request.state.unified_value={key:item for key,item in value.items() if key!='mode'}
                return await unified_chat(request,stream)
        message,history=agent_runtime.validate_message(value)
        mode=value.get('mode','inquiry')
        decision=getattr(request.state,'chat_intent',None)
        workspace_turn=hasattr(request.state,'workspace_scope') and (mode=='task' or decision is not None and decision.intent=='report')
        from .agent_frame_scope import without_vsync_ids
        focus=decision.focus if decision else message
        selected_job=value.get('selected_job_id')
        skill=getattr(request.state,'personal_skill',None)
        from .agent_frame_scope import requested_vsync
        from .codrax_inquiry import CONTINUATION
        mechanism=bool(decision and decision.intent=='verify_mechanism')
        selecting=bool(decision and (decision.intent in ('select_frame','verify_mechanism') or
            skill and decision.intent=='saved_trace' and decision.vsync_id is None and requested_vsync(focus) is None))
        method_id=None
        method=None
        previous=value.get('inquiry_context') or {}
        if skill and selected_job:
            actor,_=resource(request,'jobs',selected_job,'report.read')
            method=dict(skill=skill,request=message)
            method_id=personal_skills.freeze(actor['id'],selected_job,skill,message)
        elif (previous.get('method_id') and previous.get('job_ids')==[selected_job] and CONTINUATION.search(message)
              and (workspace_turn and re.search(r'Skill|方法|规则|标准',message,re.I) or decision and (
                   decision.intent=='saved_trace' and decision.vsync_id is None and requested_vsync(focus) is None
                   or decision.intent in ('select_frame','verify_mechanism','report') and re.search(r'Skill|方法|规则|标准',message,re.I)))):
            actor,_=resource(request,'jobs',selected_job,'report.read')
            method_id=previous['method_id']
            method=personal_skills.restore(actor['id'],selected_job,method_id)
        report_targets=({decision.target_job_id} if decision.target_job_id else set(re.findall(rf'{JOB_ID}(?![a-f0-9])',focus))) if decision and decision.intent=='report' else set()
        if workspace_turn:report_targets=request.state.workspace_scope
        identity_message=without_vsync_ids(focus) if mode=='inquiry' or workspace_turn else focus
        attachment_ids=value.get('attachment_ids',[])
        if (not isinstance(attachment_ids,list) or len(attachment_ids)>(10 if workspace_turn else 8)
                or any(not isinstance(identity,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',identity) for identity in attachment_ids)):
            raise WorkbenchError('invalid_assistant_attachments')
        for identity in attachment_ids:resource(request,'datasets',identity,'raw_trace.read')
        lock_filters=None
        if mechanism and decision.mechanism_check=='lock_wait' and not method and not attachment_ids:
            from .agent_frame_scope import lock_sample_filters
            lock_filters=lock_sample_filters(focus,decision.application_name)
        lightweight=workspace_turn or selecting or (decision.intent=='report' if decision else mode=='inquiry' and not agent_runtime.needs_investigation(message,attachment_ids,value.get('selected_job_id')))
        autonomous=agent_config.get('report_harness') if workspace_turn or decision and decision.intent in ('report','select_frame') else None
        def check_session():return user(request,True)
        def authorize(project,capability):auth.authorize(check_session(),project,capability)
        if mode=='inquiry' and not selecting and (decision is None or decision.intent in ('performance','saved_trace')):
            from .codrax_inquiry import response as codrax_inquiry_response
            direct=await codrax_inquiry_response(store,authorize,check_session,
                dict(value,message=message,history=history,
                     attachment_ids=getattr(request.state,'codrax_attachment_ids',attachment_ids)),stream,codrax_dispatch,
                **({'decision':decision} if decision else {}),**({'method':method,'method_id':method_id} if method else {}))
            if direct is not None:return direct
        if not agent_config['enabled'] or (lock_filters is None and not agent_runtime.available()):
            raise WorkbenchError('agent_unavailable',503,message='深入调查服务尚未启用或未安装；本轮未启动MCP或提交分析任务。')
        servers=agent_config['mcp_servers']
        disabled=disabled_agent_plugins(owner) if servers and not lightweight else set()
        turn_config=dict(agent_config,mcp_servers={name:server for name,server in servers.items() if name not in disabled})
        pinned='frame_excerpt' in value
        if workspace_turn and not autonomous:
            autonomous=turn_config['report_harness']='langchain'
        pinned_filters=None
        if not agent_capacity.acquire(blocking=False):
            raise WorkbenchError('agent_busy',429,message='调查并发已满，请稍后重试。')
        # Never project prompts, attachment names or model responses into telemetry.
        admission=object()
        activity='report' if report_targets or pinned else 'task' if workspace_turn or mode=='task' else 'inquiry'
        current_call=dict(owner=owner,activity=activity,job_ids=[])
        active_agent_calls[admission]=current_call
        def release():
            if active_agent_calls.pop(admission,None) is not None:
                agent_capacity.release()
        from .agent_queries import resources as query_resources
        from .report_query_session import ReportQuerySession
        inquiry_context=value.get('inquiry_context')
        report_queries=None
        resource_snapshot=None
        candidate_ids={}
        candidate_pages={}
        from .frame_trace_queries import TraceScope
        trace_scope=TraceScope()
        related=value.get('related_frames',{})
        previous_scopes={}
        candidate_filters=None
        exploratory_frame=None
        next_page=None
        selected_frames=set()
        frame_limit=decision.frame_limit if autonomous and decision else 1
        if workspace_turn:
            # Full investigations retain their separate single-frame default.
            counts=re.findall(r'(?<![第\d.])([1-6一二两三四五六])\s*(?:个)?帧',message)
            if counts:
                frame_limit=min(int(n) if n.isdigit() else '零一二三四五六'.index(n.replace('两','二')) for n in counts)
            # One pinned target, its confirmed peer and an independent preview.
            scan_limit=3 if pinned else frame_limit if counts else 48
        job_scope=set(report_targets) or ({selected_job} if selected_job else set())
        discover=workspace_turn and not report_targets and not method
        charts=[]
        queried_jobs=set()

        async def list_jobs(status=''):
            def recent():
                with store.db() as db:
                    rows=db.execute("SELECT id,project_id,kind,status,created,updated FROM jobs WHERE (?='' OR status=? OR (?='completed' AND status='partial')) ORDER BY updated DESC,id DESC LIMIT 21",
                                    (status,status,status)).fetchall()
                    return [dict(row,status=public_job_status(row['status'])) for row in rows]
            jobs=await run_in_threadpool(recent)
            for project in {job['project_id'] for job in jobs[:20]}:
                authorize(project,'task.read')
            if discover:
                job_scope.update(job['id'] for job in jobs[:20])
            return dict(jobs=jobs[:20],truncated=len(jobs)>20)

        def scoped_job(job_id,capability):
            if job_id not in job_scope:
                raise WorkbenchError('invalid_agent_query',message='只能查询本轮明确选定或已列出的任务。')
            job=resource(request,'jobs',job_id,capability)[1]
            current_call['job_ids']=[job_id]
            return job

        async def get_job(job_id):
            job=scoped_job(job_id,'task.read')
            detail=await run_in_threadpool(public_job,job)
            queried_jobs.add(job_id)
            return {key:detail[key] for key in ('id','kind','status','created','updated','cancel_requested','error_code','progress')}

        async def query_statistics(job_id,group,metric,side):
            from .statistics import published_statistics
            job=scoped_job(job_id,'report.read')
            try:
                data=await run_in_threadpool(published_statistics,store,job,group=group,metric=metric,side=side)
            except WorkbenchError as error:
                if error.code not in ('statistics_unavailable','statistics_schema_unsupported','invalid_statistics','statistics_too_many_groups'):raise
                return dict(status=error.code,message=error.message)
            if not any(item['job_id']==job_id and item['query']==data['query'] for item in charts):
                charts.append(data)
            queried_jobs.add(job_id)
            return dict(data,rows=data['rows'][:20],group_count=len(data['rows']),truncated=len(data['rows'])>20)

        async def list_resources():
            nonlocal resource_snapshot
            started=time.monotonic()
            try:
                context=await run_in_threadpool(query_resources,store,authorize,value.get('selected_job_id'),identity_message,attachment_ids,bool(trace_handlers),report_only=lightweight)
            finally:
                elapsed=time.monotonic()-started
                logging.getLogger(__name__).log(logging.WARNING if elapsed>=1 else logging.INFO,
                    'agent_builtin_stage stage=resource_query report_only=%s elapsed_seconds=%.3f',lightweight,elapsed)
            if granted_sources:
                for dataset_id in {source['dataset_id'] for source in granted_sources.values()}:
                    resource(request,'datasets',dataset_id,'raw_trace.read')
                # These exact sources already passed manifest, digest and session checks
                # before starting the isolated turn; do not make the model re-fetch them.
                context['authorized_trace_sources']=[{key:item for key,item in source.items() if key!='fingerprint'}
                                                     for source in granted_sources.values()]
            if inquiry_context:
                for job_id in inquiry_context['job_ids']:resource(request,'jobs',job_id,'report.read')
                context['inquiry_context']=inquiry_context
            if lightweight:resource_snapshot=context
            if report_targets:context['jobs']=[row for row in context.get('jobs',[]) if row['id'] in report_targets]
            if report_targets or selected_job:
                current_call['job_ids']=[row['id'] for row in context.get('jobs',[])
                                         if row['id'] in report_targets or row['id']==selected_job]
            if discover and not selected_job:
                job_scope.update(job['id'] for job in context['jobs'])
            return context
        def report_session(job_id):
            nonlocal report_queries
            if report_queries is None:
                previous=inquiry_context['question'] if inquiry_context and job_id in inquiry_context['job_ids'] else ''
                report_queries=ReportQuerySession(store,authorize,value.get('selected_job_id'),previous)
            return report_queries

        async def read_report(job_id,question,excerpt_id='',filters=None,*,ranking=False,analysis=None,document=None):
            nonlocal candidate_filters,next_page,exploratory_frame,pinned_filters
            if pinned and filters:
                if not pinned_filters or any(filters.get(k,v)!=v for k,v in pinned_filters.items()):
                    return dict(status='invalid_query',message='只能核验当前帧卡所绑定的原始帧。',excerpts=[])
                filters={**filters,**pinned_filters}
            if selecting and job_id!=selected_job:
                return dict(status='clarification_required',message='本轮只查询所选任务。',excerpts=[])
            if mechanism:
                if candidate_filters is not None or excerpt_id or filters and set(filters)-{'side','thread_id','application','source_id','start_ns','end_ns'}:
                    return dict(status='sample_limit',message='本轮只读一组有界候选，请使用已返回的帧和证据。',excerpts=[])
                candidate_filters={}
                filters=dict(filters or {},sample_terms=question[:256],after=-1)
            if (report_targets or workspace_turn) and job_id not in job_scope:
                return dict(status='clarification_required',message='只能查询本轮明确选择的报告。',excerpts=[])
            # Identity metadata is a turn-local snapshot. The selected report
            # still rechecks current authorization and artifact identity below.
            context=resource_snapshot if lightweight and resource_snapshot is not None else await list_resources()
            from .assistant_actions import resolve_job
            # History and model arguments cannot silently choose a different task.
            explicit=bool(re.search(rf'{JOB_ID}|(?<![a-f0-9])[a-f0-9]{{8}}(?![a-f0-9])',identity_message))
            requested=''
            try:
                requested=resolve_job('',identity_message,context)
                resolved=resolve_job(job_id,identity_message,context)
            except ValueError:resolved=''
            cited={int(number) for number in re.findall(r'\[(\d+)\]',message)}
            reference_mismatch=False
            if cited and inquiry_context and not explicit and not requested:
                linked=[row for row in inquiry_context.get('references',[]) if row['reference'] in cited]
                resolved=job_id if any(row['job_id']==job_id and row['excerpt_id']==excerpt_id for row in linked) else ''
                reference_mismatch=not resolved
            if (report_targets or workspace_turn) and job_id in job_scope and not reference_mismatch:resolved=job_id
            ambiguous=inquiry_context and len(inquiry_context['job_ids'])>1 and not explicit and not resolved
            selected=value.get('selected_job_id')
            wrong_target=bool(requested and requested!=job_id and not resolved)
            needs_target=not resolved and (explicit or job_id!=selected)
            if ambiguous or wrong_target or needs_target or reference_mismatch:
                return dict(status='clarification_required',message='请明确要追问的任务完整ID、唯一尾号或唯一文件名；本轮未选择报告。',excerpts=[])
            started=time.monotonic()
            try:
                report=await run_in_threadpool(report_session(job_id).read,job_id,question,excerpt_id,filters,
                                               **({'ranking':True} if ranking else {'analysis':analysis} if analysis else
                                                  {'document':document} if document is not None else {}))
                if report.get('status')=='ready':
                    current_call['job_ids']=[job_id]
                if pinned and excerpt_id==value['frame_excerpt']:
                    pinned_filters=report.get('frame_filters')
                    if value.get('preview_vsync') is not None:
                        report['preview_vsync']=value['preview_vsync']
                if (selecting or workspace_turn and job_id==selected_job) and filters and 'after' in filters and not excerpt_id and report.get('status')=='ready':
                    if report.get('excerpts') and not report.get('frame_candidates'):
                        return dict(status='index_upgrade_required',message='当前索引没有可用于自动选帧的身份，只能核对已选帧卡和报告原文。',excerpts=[])
                    if len(json.dumps(report,ensure_ascii=False).encode('utf-8'))>47*1024:
                        return dict(status='too_large',message='候选页超过读取预算，请用对比侧、应用或线程限定范围。',excerpts=[])
                    scope={k:v for k,v in filters.items() if k!='after'}
                    scope_key=tuple(sorted(scope.items()))
                    if filters['after']==-1:
                        candidate_ids.clear()
                        candidate_filters=scope
                    elif workspace_turn and candidate_pages.get(scope_key, (None,))[0]==filters['after']:
                        candidate_filters=scope
                        candidate_ids.clear()
                        candidate_ids.update(candidate_pages[scope_key][1])
                    elif scope!=candidate_filters or filters['after']!=next_page:
                        return dict(status='invalid_cursor',message='请按同一查询范围的 next_after 连续翻页。',excerpts=[])
                    next_page=report.get('next_after')
                    for row in report.get('frame_candidates',[]):
                        candidate_ids[row['observation_id']]=report['sha256']
                    if workspace_turn and report.get('frame_candidates'):
                        trace_scope.admit(report)
                        candidate_pages[scope_key]=(next_page,candidate_ids.copy())
                    if mechanism and not method and (decision.mechanism_check!='lock_wait' or lock_filters is not None):
                        exploratory_frame=report.get('exploratory_frame')
                return report
            except WorkbenchError as error:
                if error.code!='invalid_agent_query' or not workspace_turn:
                    raise
                return dict(status='invalid_query',excerpts=[],message=(
                    '报告查询参数无效。请按工具定义修正，excerpt_id 只用已返回的完整值。'
                    '筛选只用 observation_id、source_id、application、side、thread_id、vsync_id、'
                    'start_ns 和 end_ns、cause、contains 或 after。按操作文字检索用 contains。'))
            finally:
                elapsed=time.monotonic()-started
                logging.getLogger(__name__).log(logging.WARNING if elapsed>=1 else logging.INFO,
                    'agent_builtin_stage stage=report_query job_id=%s elapsed_seconds=%.3f',job_id,elapsed)
        async def request_frame_investigation(observation_id,question,reason,*,saved=False):
            if observation_id not in candidate_ids or next_page is not None:
                if saved:return None
                raise WorkbenchError('frame_selection_incomplete',409,message='选帧范围尚未查全或指定帧未在本轮候选中。请缩小范围再调查。')
            if not 1<=len(question.strip())<=2048 or not 1<=len(reason.strip())<=512:
                raise WorkbenchError('invalid_agent_query',message='选帧须给出具体调查问题和简短依据。')
            if not saved:
                if observation_id not in selected_frames and len(selected_frames) >= frame_limit:
                    raise WorkbenchError('frame_selection_ambiguous',409,message='已达到本轮指定的调查帧数。')
                selected_frames.add(observation_id)
            return dict(observation_id=observation_id,question=question,reason=reason,report_sha256=candidate_ids[observation_id])

        async def investigate_frame(observation_id,question,reason,*,investigation_deadline):
            selection=await request_frame_investigation(observation_id,question,reason)
            from .codrax_inquiry import response
            return await response(store,authorize,check_session,value,stream,codrax_dispatch,
                decision=decision,selected_frame=selection,method=method,method_id=method_id,events_only=True,
                investigation_deadline=investigation_deadline)

        async def read_analysis(job_id,**analysis):
            return await read_report(job_id,focus[:2048],analysis=analysis)

        async def regressed_operations(job_id):
            return await read_report(job_id,focus[:2048],ranking=True)

        async def request_exploratory_frame():
            return await request_frame_investigation(exploratory_frame['observation_id'],message[:2048],
                '报告索引未命中机制线索。从本次 %d 条候选中选取已保存窗口最长的一帧（%.3f ms）做探索性核验。' %
                (len(candidate_ids),exploratory_frame['duration_ns']/1e6))

        async def select_lock_frame():
            started=time.monotonic()
            page=await read_report(selected_job,'锁竞 锁等 等锁 持锁 monitor futex mutex InternTable',filters=lock_filters)
            yield dict(type='tool_call',call=dict(id=1,kind='builtin',server='',tool='read_report',status='succeeded',
                                                 elapsed_seconds=round(time.monotonic()-started,3)))
            if page.get('status')!='ready' or not page.get('frame_candidates'):
                yield dict(type='result',result=dict(provider='codrax',reply=page.get('message') or '当前范围没有可核验的卡帧，证据不足。'))
                return
            if exploratory_frame:
                selection=await request_exploratory_frame()
            else:
                selection=await request_frame_investigation(page['frame_candidates'][0]['observation_id'],message[:2048],
                    '选取当前授权范围内与锁机制检索词匹配度最高的已保存帧，核验实际等待与持锁关系。')
            yield dict(type='result',result=dict(frame_request=selection))

        def tool_scope(intent,application_name=None,**options):
            from .chat_intent import validate
            from jsonschema import ValidationError
            target=None if options.get('create_analysis') or options.get('draft_action') or attachment_ids and intent in ('performance','mcp') else selected_job
            try:
                return validate(dict(intent=intent,focus=message,target_job_id=target,clarification='',
                    create_analysis=False,application_name=application_name) | options,
                    dict(message=message,history=history,allowed_job_ids=list(job_scope),
                         has_analysis_draft=value.get('has_analysis_draft',False)))
            except (ValueError,ValidationError) as error:
                raise WorkbenchError('invalid_agent_query',message='请核对本轮应用、草案和调查范围。') from error

        async def prepare_task(draft_action='',application_name=None,analysis_intent=''):
            if mode!='task':raise WorkbenchError('agent_read_only',403)
            if workspace_turn and draft_action=='continue':
                if not selected_job or len(report_targets)>1 or attachment_ids or not analysis_intent.strip():
                    raise WorkbenchError('invalid_agent_query',400,'请选定一份双版本报告并明确要补查的问题。')
                reader,job=resource(request,'jobs',selected_job,'report.read')
                auth.authorize(reader,job['project_id'],'task.submit')
                from .report_findings import continuation
                revision=await run_in_threadpool(continuation,store,job)
                return dict(source='builtin',execution='confirm',plan=dict(action='rerun',job_id=selected_job,
                    followup=analysis_intent,report_sha256=revision['report_sha256'],analysis_sha256=revision['analysis_sha256']))
            if workspace_turn:
                from .assistant_actions import resource_context,resolve_job
                if len(report_targets)>1:raise WorkbenchError('invalid_agent_query',message='请明确操作一个任务。')
                operation=tool_scope('operation',application_name,create_analysis=draft_action=='prepare',
                                     **({'draft_action':draft_action} if draft_action else {}))
                target=operation.target_job_id
                context=await run_in_threadpool(resource_context,store,target,attachment_ids,message,admin=actor['admin'])
                context.update(current_message=message,has_analysis_draft=value.get('has_analysis_draft',False),
                    semantic_intent=dict(intent='operation',target_job_id=target,automatic_target=resolve_job('',message,context)==target,
                        create_analysis=operation.create_analysis,draft_action=operation.draft_action,application_name=application_name))
                request.state.assistant_context=context
                request.state.preparing_task=True
            request.state.assistant_value={k:value[k] for k in ('message','profile_id','selected_job_id','attachment_ids') if k in value}
            request.state.assistant_value['history']=[dict(row,content=row['content'][:4096]) for row in history[-6:]]
            result=await assistant_plan(request)
            draft=result['plan']
            if analysis_intent and draft_action in ('prepare','edit') and draft['action']!='chat':
                draft['parameters']=dict(draft.get('parameters') or {},analysis_intent=analysis_intent)
            return dict(result,execution='confirm',message='以下为经原助手校验的操作建议，请核对后在界面确认。')

        investigation_scope=None
        async def start_investigation(intent,**options):
            nonlocal investigation_scope
            investigation_scope=tool_scope(intent,**options)
            return dict(status='accepted')

        async def dispatch_investigation():
            check_session()
            if attachment_ids and investigation_scope.intent=='performance':
                from .assistant_intents import personal_trace_intent
                overview=personal_trace_intent(message)
                if overview:return await request.state.attachment_overview(overview)
            request.state.chat_intent=investigation_scope
            request.state.agent_value=dict(value,mode='inquiry',selected_job_id=investigation_scope.target_job_id,
                attachment_ids=attachment_ids if investigation_scope.intent in ('performance','mcp') else [])
            return await agent_chat_reply(request,stream=stream)
        from .agent_mcp import transport as mcp_transport
        trace_handlers={}
        granted_sources={}
        if mode=='inquiry' and not lightweight and any(mcp_transport(server)=='stdio' for server in turn_config['mcp_servers'].values()):
            from .agent_trace_sources import list_trace_files as trace_files,get_trace_source as trace_source
            async def list_trace_files(dataset_id,after=''):
                return await run_in_threadpool(trace_files,store,authorize,dataset_id,after)
            async def get_trace_source(asset_id):
                if asset_id not in granted_sources:
                    raise WorkbenchError('agent_trace_scope_required',403,message='只能读取本轮明确选择的 Trace，请先附加文件或指定所属任务。')
                import asyncio
                import anyio
                from threading import Event
                cancelled=Event()
                worker=asyncio.create_task(asyncio.to_thread(trace_source,store,authorize,asset_id,cancelled.is_set))
                try:return await asyncio.shield(worker)
                finally:
                    cancelled.set()
                    with anyio.CancelScope(shield=True):await asyncio.gather(worker,return_exceptions=True)
            trace_handlers=dict(list_trace_files=list_trace_files,get_trace_source=get_trace_source)
        if mode=='inquiry' and not lightweight and attachment_ids and not trace_handlers:
            release()
            raise WorkbenchError('agent_mcp_unavailable',503,message='Trace 附件分析需要配置可读取源文件的同机 stdio MCP；不会提交 codrax 分析任务。')
        async def events():
            nonlocal report_queries
            try:
                import asyncio,time,anyio
                from .agent_limits import TURN_SECONDS
                turn_deadline=time.monotonic()+TURN_SECONDS
                async def read_related(previous_frame,question):
                    # A prior card is a locator, never a grant. Reopen its exact revision
                    # under the current session and the same report byte budget.
                    job_id,excerpt,vsync=related[previous_frame]
                    session=report_session(job_id)
                    card=await run_in_threadpool(session.read,job_id,question,excerpt)
                    if card.get('status')=='ready' and vsync is not None and card.get('vsync_id')!=vsync:
                        return dict(status='invalid_query',message='历史帧号与选帧不符，请重新选择。',excerpts=[])
                    if card.get('status')!='ready' or not card.get('frame_filters'):
                        return card
                    selected=await run_in_threadpool(session.read,job_id,question,
                        filters={'after':-1,**card['frame_filters']})
                    if selected.get('status')=='ready' and len(selected.get('frame_candidates',()))==1:
                        scope=previous_scopes.setdefault(previous_frame,TraceScope())
                        scope.admit(selected)
                        card=dict(card,excerpts=[*card['excerpts'],*selected['excerpts']],
                                  related_candidate=selected['frame_candidates'][0])
                    return card

                card_contents={}
                async def query_trace_windows(action,observation_ids,reason,previous_frame=0,**arguments):
                    from .agent_limits import MODEL_TIMEOUT_MAX
                    job_id,scope=(related[previous_frame][0],previous_scopes[previous_frame]) if previous_frame else (selected_job,trace_scope)
                    _,job=resource(request,'jobs',job_id,'report.read')
                    current_call['job_ids']=[job_id]
                    if pinned and action=='verify_trace_sources':
                        # Only cards reauthorized in this turn share a content namespace.
                        arguments['card_contents']=card_contents
                    return await scope.query(store,authorize,check_session,codrax_dispatch,job,report_queries,
                        message[:2048],scan_limit,turn_deadline-2*MODEL_TIMEOUT_MAX,action,observation_ids,reason,
                        allow_intervals=not counts and not pinned,**arguments)

                async def query_frame_trace(observation_id,reason,view,call_name=''):
                    from .agent_limits import MODEL_TIMEOUT_MAX
                    from .frame_trace_queries import query_frame
                    if view!='diagnosis':
                        return await query_trace_windows('query_frame_trace',[observation_id],reason,
                                                         view=view,call_name=call_name)
                    selection=await request_frame_investigation(observation_id,message[:2048],reason,saved=True)
                    if selection is None:
                        return dict(status='frame_selection_incomplete',message='未读取诊断。可直接引用已取得的报告结论。确需诊断时用 read_report 按 observation_id 和 after=-1 查全候选。')
                    _,job=resource(request,'jobs',selected_job,'report.read')
                    return await query_frame(store,authorize,check_session,codrax_dispatch,job,selection,view,
                                             trace_scope.quick_views,turn_deadline-2*MODEL_TIMEOUT_MAX,call_name=call_name)
                yield dict(type='status',phase='processing',message='正在处理工作台请求…' if workspace_turn else '正在查询已发布报告…' if lightweight else '正在调查…')
                from .dialogue_disclosure import public_answer
                if trace_handlers and not public_answer(message,history):
                    from .agent_trace_sources import trace_grants
                    from .agent_frame_scope import requested_vsync,requested_cause,selection_notice,select_report,query_frame,resolve_frame,clarification,scope_error
                    vsync=requested_vsync(focus)
                    cause=requested_cause(focus)
                    grant_job=value.get('selected_job_id')
                    grant_identity=None
                    if vsync is not None or cause is not None:
                        context=await list_resources()
                        selection=select_report(identity_message,context)
                        prepared=await query_frame(read_report,selection['job_id'],focus,vsync) if selection['status']=='selected' else selection
                        frame=resolve_frame(prepared,context)
                        error=scope_error(frame) if frame['status']=='unique' else clarification(frame,prepared)
                        if error:
                            from .report_references import ReportReferences
                            references=ReportReferences()
                            prepared=references.register(prepared,message)
                            if frame['status']!='unique':error=clarification(resolve_frame(prepared,context),prepared)
                            yield dict(type='result',result=references.finish(error))
                            return
                        grant_job=selection['job_id']
                        grant_identity=frame['frame'].get('source_identity') or dict(kind='content_sha256',key=frame['frame']['source_sha256'])
                        notice=selection_notice(prepared,context)
                        if notice:yield dict(type='status',phase='selecting_frame',message=notice)
                    from threading import Event
                    cancelled=Event()
                    grant_task=asyncio.create_task(asyncio.to_thread(trace_grants,store,authorize,attachment_ids,grant_job,cancelled.is_set,
                        **({'source_identity':grant_identity} if grant_identity else {})))
                    try:
                        granted_sources.update(await asyncio.wait_for(asyncio.shield(grant_task),max(.001,turn_deadline-time.monotonic())))
                    except asyncio.TimeoutError:
                        raise WorkbenchError('agent_timeout',504,message='Trace 授权校验超时，本轮调查已停止。') from None
                    finally:
                        cancelled.set()
                        with anyio.CancelScope(shield=True):await asyncio.gather(grant_task,return_exceptions=True)
                handlers=dict(list_resources=list_resources,read_report=read_report,**trace_handlers,**({'prepare_task':prepare_task} if mode=='task' else {}))
                if autonomous:
                    handlers['regressed_operations']=regressed_operations
                    if not selecting:
                        handlers.update(get_job=get_job,query_statistics=query_statistics)
                        if workspace_turn:
                            handlers['read_analysis']=read_analysis
                            if discover:handlers['list_jobs']=list_jobs
                            if method or pinned:handlers.pop('prepare_task',None)
                            report_restricted=value.get('raw_denied') or agent_runtime.report_restricted(message,history)
                            if related:
                                handlers['read_related']=read_related
                            if selected_job and not attachment_ids and not report_restricted:
                                handlers['investigate_frame']=investigate_frame
                                if not method:
                                    handlers.update(query_frame_trace=query_frame_trace,query_trace_windows=query_trace_windows)
                            if mode=='task' and not pinned and not report_restricted:handlers['start_investigation']=start_investigation
                    if selecting:handlers['investigate_frame']=investigate_frame
                elif selecting:
                    handlers['request_frame_investigation']=request_frame_investigation
                if lock_filters is not None:
                    source=select_lock_frame()
                elif lightweight:
                    # Raw Trace access stays behind the authorized inquiry dispatcher.
                    prior=inquiry_context if inquiry_context and set(inquiry_context['job_ids'])==job_scope else {}
                    source=agent_runtime.reply(dict(turn_config,mcp_servers={}),assistant_model,message,history,mode,handlers,check_session,
                        **({'workspace':dict(selected_job_id=selected_job,explicit_job_ids=sorted(report_targets),
                            related_frames={k:dict(job=job[-8:],vsync=vsync) for k,(job,_,vsync) in related.items()},
                            raw_denied=value.get('raw_denied',False),
                            attachment_count=len(attachment_ids),frame_limit=frame_limit,scan_limit=scan_limit,
                            has_analysis_draft=value.get('has_analysis_draft',False),
                            mcp_available=bool(servers and not method and re.search('mcp',message,re.I)),
                            previous_question=prior.get('question',''),references=prior.get('references',[]))} if workspace_turn else {}),
                        **({'report_only':True,'intent_focus':decision.focus} if decision else {}),
                        **({'report_frame':(selected_job,value['frame_excerpt'])} if 'frame_excerpt' in value else {}),
                        **({'mechanism_sample':True} if mechanism else {}),
                        **({'analysis_method':method} if method else {}))
                else:
                    from .agent_process import reply as isolated_agent_reply
                    source=isolated_agent_reply(turn_config,assistant_model,message,history,mode,handlers,check_session,
                        trace_paths=[dict(path=item['path'],fingerprint=item['fingerprint']) for item in granted_sources.values()],turn_deadline=turn_deadline,
                        **({'intent_focus':decision.focus} if decision else {}))
                calls={}
                frame_request=None
                try:
                    async for event in source:
                        if lightweight:
                            from .agent_tool_calls import validate_tool_calls
                            if event['type']=='tool_call':
                                call=validate_tool_calls([event['call']])[0]
                                calls[call['id']]=call
                                if lock_filters is None and exploratory_frame and call['tool']=='read_report' and call['status']=='succeeded':
                                    frame_request=await request_exploratory_frame()
                                    yield event
                                    break
                            elif event['type']=='result':
                                if investigation_scope:
                                    yield dict(type='handoff')
                                    return
                                if charts:event['result']['statistics']=charts
                                if pinned and len(event['result'].get('inquiry_context',{}).get('job_ids',()))>2:
                                    # Card selection is persisted separately. A three-card
                                    # answer cannot become a two-job report comparison.
                                    del event['result']['inquiry_context']
                                if len(queried_jobs)==1 and 'inquiry_context' not in event['result'] and 'plan' not in event['result']:
                                    job_id,=queried_jobs
                                    event['result'].update(report_job_id=job_id,
                                        inquiry_context=dict(job_ids=[job_id],question=focus[:2048]))
                                if selecting and 'frame_request' in event['result']:
                                    frame_request=event['result']['frame_request']
                                    break
                                if selecting and not autonomous:
                                    event['result']['reply']='本轮仅查询已发布报告，未发起 Trace 深查。\n\n'+event['result']['reply']
                                if method_id and event['result'].get('inquiry_context'):
                                    event['result']['inquiry_context']['method_id']=method_id
                                if calls:event['result']['tool_calls']=validate_tool_calls(list(calls.values()))
                        yield event
                finally:await source.aclose()
                if frame_request:
                    if report_queries is not None:
                        await run_in_threadpool(report_queries.close)
                        report_queries=None
                    release()
                    from .codrax_inquiry import response as codrax_inquiry_response
                    investigation=await codrax_inquiry_response(store,authorize,check_session,value,stream,codrax_dispatch,
                        decision=decision,selected_frame=frame_request,method=method,method_id=method_id,events_only=True)
                    try:
                        async for event in investigation:
                            if event['type']=='result' and calls:event['result']['tool_calls']=list(calls.values())
                            yield event
                    finally:
                        with anyio.CancelScope(shield=True):await investigation.aclose()
            except WorkbenchError as exc:
                yield dict(type='error',error_code=exc.code,message=exc.message,status_code=exc.status)
            finally:
                try:
                    if report_queries is not None:
                        import anyio
                        with anyio.CancelScope(shield=True):await run_in_threadpool(report_queries.close)
                finally:release()
        async def encoded():
            iterator=events()
            try:
                yield json.dumps(dict(type='status',phase='received',message='已收到追问，正在准备…'),ensure_ascii=False)+'\n'
                async for event in iterator:
                    if event['type']=='handoff':
                        await iterator.aclose()
                        response=await dispatch_investigation()
                        try:
                            async for chunk in response.body_iterator:yield chunk
                        finally:await response.body_iterator.aclose()
                        return
                    yield json.dumps(event,ensure_ascii=False)+'\n'
            except WorkbenchError as exc:
                yield json.dumps(dict(type='error',error_code=exc.code,message=exc.message),ensure_ascii=False)+'\n'
            finally:await iterator.aclose()
        if not stream:
            iterator=events()
            try:
                async for event in iterator:
                    if event['type']=='handoff':
                        await iterator.aclose()
                        return await dispatch_investigation()
                    if event['type']=='error':raise WorkbenchError(event['error_code'],event.get('status_code',503),message=event['message'])
                    if event['type']=='result':return event['result']
            finally:await iterator.aclose()
        output=encoded()
        class AgentResponse(StreamingResponse):
            async def __call__(self,scope,receive,send):
                try:await super().__call__(scope,receive,send)
                finally:
                    try:await output.aclose()
                    finally:release()
        return AgentResponse(output,media_type='application/x-ndjson',
                             headers={'Cache-Control':'no-store','X-Accel-Buffering':'no'})

    @app.get(API+'/jobs/{job_id}/statistics')
    async def job_statistics(job_id:str, request:Request):
        _,job=resource(request,'jobs',job_id,'report.read')
        from .statistics import published_statistics, excel_bytes
        params=dict(request.query_params)
        format=params.pop('format','json')
        if set(params)-{'group','metric','side','chart'} or format not in ('json','xlsx'):
            raise WorkbenchError('invalid_statistics')
        if not assistant_capacity.acquire(blocking=False):raise WorkbenchError('assistant_busy',429)
        try:
            result=await run_in_threadpool(published_statistics,store,job,**params)
            if format=='json':return result
            content=await run_in_threadpool(excel_bytes,result)
            return Response(content,media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                            headers={'Content-Disposition':'attachment; filename="statistics.xlsx"'})
        finally:assistant_capacity.release()

    @app.get(API+'/jobs/{job_id}/frame-matching')
    async def frame_matching_result(job_id:str,request:Request):
        _,job=resource(request,'jobs',job_id,'report.read')
        from .frame_matching import published_matching, render_summary, validate_query
        query=validate_query(dict(request.query_params))
        if not assistant_capacity.acquire(blocking=False):raise WorkbenchError('assistant_busy',429)
        try:
            result=await run_in_threadpool(published_matching,store,job,limit=query['limit'],cursor=query['cursor'],
                                           observation_id=query['observation_id'])
            if query['format']=='json':return result
            content=await run_in_threadpool(render_summary,result)
            return HTMLResponse(content,headers={
                'Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'self'",
                'X-Content-Type-Options':'nosniff'})
        finally:assistant_capacity.release()

    @app.get(API+'/jobs/{job_id}/frame-evidence')
    def frame_debug_evidence(job_id:str, observation_id:str, request:Request, runnable_threshold_ns:int=None):
        from .frame_debug import observation, read_evidence
        actor,job=resource(request,'jobs',job_id,'report.read')
        def authorize(project,capability):return auth.authorize(actor,project,capability)
        authorize(job['project_id'],'raw_trace.read')
        return read_evidence(store,job,actor,authorize,observation(observation_id),runnable_threshold_ns)

    @app.post(API+'/jobs/{job_id}/codrax-frame-investigation')
    async def investigate_saved_frame(job_id:str, request:Request, stream:bool=False):
        from . import codrax_inquiry
        from .chat_intent import Decision
        from .frame_debug import observation

        actor,job=resource(request,'jobs',job_id,'task.submit',True)
        auth.authorize(actor,job['project_id'],'report.read')
        auth.authorize(actor,job['project_id'],'raw_trace.read')
        value=await body(request,('observation_id','report_sha256','question'),('observation_id','report_sha256'))
        identity=observation(value['observation_id'])
        stamp=value['report_sha256']
        question=value.get('question','请检查这一帧具体慢在哪个阶段或依赖。')
        if not isinstance(stamp,str) or not re.fullmatch(r'[0-9a-f]{64}',stamp):
            raise WorkbenchError('invalid_report_sha256')
        if not isinstance(question,str) or not 1<=len(question.strip())<=2000:
            raise WorkbenchError('invalid_agent_query')
        def check_session():return user(request,True)
        def authorize(project,capability):return auth.authorize(check_session(),project,capability)
        question='重新调查指定帧。'+question.strip()
        result=await codrax_inquiry.response(store,authorize,check_session,
            dict(message=question,selected_job_id=job_id),stream,codrax_dispatch,
            decision=Decision('saved_trace',question,target_job_id=job_id),
            selected_frame=dict(observation_id=identity,report_sha256=stamp,question=question,reason='用户指定单帧'))
        if result is None:
            raise WorkbenchError('codrax_unavailable',503)
        return dict(result,job_id=job_id,observation_id=identity,report_sha256=stamp) if isinstance(result,dict) else result

    from .maintenance import register_maintenance
    register_maintenance(app,store,auth,user,result_archives)
    if scheduler is not None and hasattr(scheduler,'result_cleanup'):
        scheduler.result_cleanup.archives=result_archives

    @app.get(API+'/admin/resources')
    def resources(request:Request):
        auth.require_admin(user(request))
        with store.db() as db:
            rows=db.execute('SELECT status,COUNT(*) AS count FROM jobs GROUP BY status').fetchall()
            active=db.execute("SELECT id,kind,status,cancel_requested FROM jobs WHERE status IN ('accepted','queued','ready','preparing','running','stopping') ORDER BY created,id LIMIT 100").fetchall()
        return {'limits':quota,'jobs':{row['status']:row['count'] for row in rows},'active_jobs':[dict(row) for row in active],'memory_measurement':'sampled_process_tree_peak'}

    @app.get(API+'/admin/health')
    def admin_health(request:Request):
        auth.require_admin(user(request))
        return {'status':'ok','scheduler_started':bool(scheduler and scheduler.started),'schema':1}

    @app.post(API+'/admin/jobs/{job_id}/stop',status_code=202)
    async def operational_stop(job_id:str,request:Request):
        actor=user(request,True);auth.require_admin(actor)
        value=await body(request,('reason',),('reason',))
        if not isinstance(value['reason'],str) or not 1<=len(value['reason'].strip())<=256:raise WorkbenchError('invalid_stop_reason')
        with store.db(write=True) as db:
            row=db.execute('SELECT project_id,status FROM jobs WHERE id=?',(job_id,)).fetchone()
            if not row:raise WorkbenchError('not_found',404)
            if row['status'] not in ('accepted','queued','ready','preparing','running','stopping'):raise WorkbenchError('task_not_active',409)
            from .job_authority import request_cancel
            request_cancel(db,job_id)
            audit(db,actor['id'],'admin.task_stop',job_id,row['project_id'],{'reason':value['reason'].strip()})
        if scheduler:scheduler.notify_revocation()
        return {'id':job_id,'cancel_requested':True}

    @app.get(API+'/admin/audit')
    def audit_get(request:Request):
        auth.require_admin(user(request))
        try:cursor=int(request.query_params.get('cursor','0'));limit=int(request.query_params.get('limit','50'))
        except ValueError:raise WorkbenchError('invalid_pagination') from None
        if cursor<0 or not 1<=limit<=100:raise WorkbenchError('invalid_pagination')
        report_audit.flush()
        with store.db() as db:
            if request.query_params.get('latest')=='true':
                rows=db.execute('SELECT id,actor,project_id,action,object_id,created FROM audit ORDER BY id DESC LIMIT ?',(limit,)).fetchall()
            else:
                rows=db.execute('SELECT id,actor,project_id,action,object_id,created FROM audit WHERE id>? ORDER BY id LIMIT ?',(cursor,limit+1)).fetchall()
        return {'items':[dict(row) for row in rows[:limit]],'next_cursor':rows[limit-1]['id'] if len(rows)>limit else None}

    @app.post(API+'/logout')
    def logout(request:Request):
        user(request,True);auth.logout(request.cookies.get('perfsage_session'))
        response=JSONResponse({'ok':True});response.delete_cookie('perfsage_session',path='/');return response

    @app.post(API+'/password')
    async def password(request:Request):
        actor=user(request,True);value=await body(request,('current_password','new_password'),('current_password','new_password'))
        await run_in_threadpool(auth.change_password,actor,**value);return {'ok':True}

    @app.get(API+'/projects')
    def projects(request:Request):
        actor=user(request);rows=auth.list_projects(actor)
        return {'items':[dict(row,allowed_actions=actions(actor,row['id'])) for row in rows],'next_cursor':None}

    @app.post(API+'/projects')
    async def project_create(request:Request):
        actor=user(request,True);value=await body(request,('name','admin_user_id'),('name',))
        return auth.create_project(actor,**value)

    @app.delete(API+'/projects/{project}')
    def project_delete(project:str,request:Request):
        actor=auth.require_admin(user(request,True))
        with store.db(write=True) as db:
            if db.execute("SELECT 1 FROM settings WHERE key='portal_workspace' AND value=?",(project,)).fetchone():
                raise WorkbenchError('workspace_in_use',409,message='当前共享工作区不能删除。')
            if db.execute('SELECT 1 FROM profiles WHERE project_id=?',(project,)).fetchone():
                raise WorkbenchError('project_in_use',409,message='项目仍有关联配置。')
            if db.execute('SELECT 1 FROM input_capacity_reservations WHERE project_id=? UNION ALL '
                          'SELECT 1 FROM input_capacity_paths WHERE project_id=? LIMIT 1',(project,project)).fetchone():
                raise WorkbenchError('project_in_use',409,message='项目仍有上传或存储占用。')
            db.execute('DELETE FROM input_capacity_projects WHERE project_id=?',(project,))
            try:
                removed=db.execute('DELETE FROM projects WHERE id=?',(project,))
            except sqlite3.IntegrityError as exc:
                raise WorkbenchError('project_in_use',409,message='只能删除没有关联数据或任务的空项目。') from exc
            if not removed.rowcount:raise WorkbenchError('not_found',404)
            audit(db,actor['id'],'project.delete',project,project)
        return {'deleted':True}

    @app.post(API+'/workspace')
    async def workspace_open(request:Request):
        actor=user(request,True)
        await body(request,())
        row=auth.ensure_workspace(actor)
        return dict(row,allowed_actions=actions(actor,row['id']))

    def conditional_page(request, payload):
        response=JSONResponse(payload)
        etag='"'+hashlib.sha256(response.body).hexdigest()+'"'
        validators=[tag.strip() for tag in request.headers.get('if-none-match','').split(',')]
        if any(tag in ('*',etag,'W/'+etag) for tag in validators):
            return Response(status_code=304,headers={'ETag':etag})
        response.headers['ETag']=etag
        return response

    def dataset_page(limit,cursor,*,project=None):
        from .dataset_views import public_dataset
        where="status!='deleted' AND (created<? OR (created=? AND id<?))"
        args=[cursor[0],cursor[0],cursor[1]]
        if project is not None:
            where+=' AND project_id=?'
            args.append(project)
        query=f'FROM datasets WHERE {where} ORDER BY created DESC,id DESC LIMIT ?'
        with store.db() as db:
            rows=db.execute(f'SELECT id,project_id,status,error_code,created,revision,request,creator,'
                            f'(SELECT username FROM users WHERE id=datasets.creator) AS creator_name,'
                            f'(SELECT summary FROM dataset_manifest_summaries WHERE dataset_id=datasets.id) AS manifest_summary '
                            f'{query}',(*args,limit+1)).fetchall()
            result=[public_dataset(db,row) for row in rows[:limit]]
            for item in result:item['cleanup_exempt']=cleanup_exempt(db,'datasets',item['id'])
        return {'items':result,'next_cursor':next_cursor(rows,limit)}

    @app.get(API+'/datasets')
    def shared_datasets(request:Request):
        user(request)
        return conditional_page(request,dataset_page(*page(request)))

    @app.get(API+'/profiles')
    def shared_profiles(request:Request):
        user(request)
        with store.db() as db:rows=db.execute('SELECT id,project_id,name,revision,config FROM profiles ORDER BY name,id').fetchall()
        from .contracts import public_profile
        return {'items':[public_profile(row) for row in rows]}

    @app.get(API+'/roots')
    def shared_roots(request:Request):
        user(request)
        return {'items':public_roots(store)}

    @app.get(API+'/roots/{root_id}/browse')
    def browse_root(root_id:str,request:Request):
        user(request)
        return browse(store,root_id,request.query_params.get('relative_path','.'),request.query_params.get('cursor',''))

    @app.get(API+'/jobs')
    def shared_jobs(request:Request):
        actor=user(request);limit,cursor=page(request)
        status=request.query_params.get('status','');query=request.query_params.get('q','').strip()
        if status and status not in ('accepted','queued','ready','preparing','running','stopping','completed','partial','failed','cancelled','recovery_required'):raise WorkbenchError('invalid_status_filter')
        if len(query)>128:raise WorkbenchError('invalid_search')
        job_ids=request.query_params.getlist('job_id')
        if len(job_ids)>100 or any(not value or len(value)>128 for value in job_ids):raise WorkbenchError('invalid_job_filter')
        where='(j.created,j.id)<(?,?)';args=list(cursor)
        if job_ids:
            where+=' AND j.id IN ('+','.join('?' for _ in job_ids)+')';args.extend(job_ids)
        from .job_filters import query_filter
        extra, parameters=query_filter(request.query_params)
        where+=extra;args.extend(parameters)
        if status=='completed':where+=" AND j.status IN ('completed','partial')"
        elif status:where+=' AND j.status=?';args.append(status)
        if query:
            match='%'+query.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%'
            # Keep the task's dataset IDs on the outer side of the asset lookup.
            where+=r""" AND (j.id LIKE ? ESCAPE '\' OR u.username LIKE ? ESCAPE '\'
                OR j.project_id=? OR j.engine_run_id=? OR j.engine_request_id=?
                OR EXISTS (
                    SELECT 1 FROM (
                        SELECT j.dataset_id AS id
                        UNION ALL
                        SELECT value FROM json_each(CASE WHEN json_valid(j.request) THEN j.request ELSE '{}' END,'$.dataset_ids')
                    ) AS related LEFT JOIN assets a ON a.dataset_id=related.id AND a.project_id=j.project_id
                    WHERE related.id=? OR a.name LIKE ? ESCAPE '\'
                ) OR json_extract(CASE WHEN json_valid(j.projection) THEN j.projection ELSE '{}' END,'$.display_name') LIKE ? ESCAPE '\'"""
            args.extend((match,match,query,query,query,query,match,match))
            if query.startswith('r-'):
                where+=" OR EXISTS (SELECT 1 FROM artifacts a WHERE a.job_id=j.id AND instr(replace(a.path,char(92),'/'),?)>0)"
                args.append(f'/{query}/')
            where+=')'
        with store.db() as db:
            rows=db.execute('SELECT j.*,u.username AS creator_name FROM jobs j LEFT JOIN users u ON u.id=j.creator WHERE '+where+' ORDER BY j.created DESC,j.id DESC LIMIT ?',args+[limit+1]).fetchall()
            result=[]
            for row in rows[:limit]:
                item=public_job(row,job_actions(row,['read','analyze'],actor,catalog=db));item['creator_name']=row['creator_name']
                item['cleanup_exempt']=cleanup_exempt(db,'jobs',row['id'])
                try:frozen=json.loads(row['request']);projection=json.loads(row['projection'] or '{}')
                except (ValueError,TypeError):frozen={};projection={}
                datasets=frozen.get('dataset_ids',[]) if isinstance(frozen,dict) else []
                datasets=[value for value in datasets[:100] if isinstance(value,str)] if isinstance(datasets,list) else []
                if row['dataset_id']:datasets.append(row['dataset_id'])
                item['trace_names']=[]
                if datasets:
                    names=db.execute('SELECT DISTINCT name FROM assets WHERE project_id=? AND dataset_id IN ('+','.join('?' for _ in datasets)+') ORDER BY name LIMIT 3',[row['project_id']]+datasets).fetchall()
                    item['trace_names']=[name['name'] for name in names]
                if not item['trace_names'] and isinstance(frozen,dict):
                    item['trace_names']=[link['name'] for link in frozen.get('download_links',[])[:3] if isinstance(link,dict) and isinstance(link.get('name'),str)]
                item['display_name']=display_name(db,row,item['trace_names'])
                resources=projection.get('resources',{}) if isinstance(projection,dict) else {}
                elapsed=resources.get('elapsed_seconds') if isinstance(resources,dict) else None
                item['elapsed_seconds']=elapsed if isinstance(elapsed,(int,float)) and not isinstance(elapsed,bool) and 0<=elapsed<1e12 else None
                report=db.execute("SELECT id FROM artifacts WHERE job_id=? AND state='published' AND access!='raw' AND media_type='text/html' ORDER BY name,id LIMIT 1",(row['id'],)).fetchone()
                item['report_artifact_id']=report['id'] if report else None
                item['result_storage']=archive_summary(db,row['id'])
                result.append(item)
        return conditional_page(request,{'items':result,'next_cursor':next_cursor(rows,limit)})

    @app.get(API+'/projects/{project}/roots')
    def roots(project:str,request:Request):
        auth.authorize(user(request),project,'read')
        return {'items':public_roots(store,project),'next_cursor':None}

    @app.get(API+'/projects/{project}/profiles')
    def profiles(project:str,request:Request):
        auth.authorize(user(request),project,'read')
        with store.db() as db:rows=db.execute('SELECT id,name,revision,config FROM profiles WHERE project_id=? OR project_id IS NULL',(project,)).fetchall()
        from .contracts import public_profile
        return {'items':[public_profile(row) for row in rows],'next_cursor':None}

    @app.get(API+'/projects/{project}/datasets')
    def datasets(project:str,request:Request):
        auth.authorize(user(request),project,'read')
        return conditional_page(request,dataset_page(*page(request),project=project))

    @app.get(API+'/templates/trace-selection.xlsx')
    async def trace_selection_template(request:Request):
        user(request)
        from .trace_selection import template_bytes
        content=await run_in_threadpool(template_bytes)
        return Response(content,media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                        headers={'Content-Disposition':'attachment; filename="codrax-trace-selection.xlsx"'})

    @app.post(API+'/projects/{project}/trace-selection/parse')
    async def trace_selection_parse(project:str,request:Request):
        actor=user(request,True);auth.authorize(actor,project,'dataset.write')
        from .trace_selection import parse,MAX_BYTES
        content=bytearray()
        async for part in request.stream():
            if len(content)+len(part)>MAX_BYTES:raise WorkbenchError('request_too_large',413)
            content.extend(part)
        return await run_in_threadpool(parse,bytes(content),request.query_params.get('name',''))

    @app.get(API+'/datasets/{dataset_id}/trace-selection')
    def trace_selection_details(dataset_id:str,request:Request):
        _,data=resource(request,'datasets',dataset_id,'raw_trace.read')
        selection=json.loads(data['request']).get('trace_selection')
        if not selection:raise WorkbenchError('not_found',404)
        manifest=json.loads(data['manifest'] or '{}')
        result=dict(dataset_id=dataset_id,selection=selection,summary=manifest.get('trace_selection'),
            prepared=[dict(name=entry['name'],relative_path=entry.get('relative_path'))
                      for entry in manifest.get('entries',[]) if entry['kind']=='trace'],
            errors=manifest.get('errors',[]))
        return Response(json.dumps(result,ensure_ascii=False),media_type='application/json',
                        headers={'Content-Disposition':'attachment; filename="trace-selection.json"'})

    @app.post(API+'/projects/{project}/datasets',status_code=202)
    async def dataset_create(project:str,request:Request):
        actor=user(request,True);auth.authorize(actor,project,'dataset.write')
        value=await body(request,('sources','trace_selection'),('sources',))
        if 'trace_selection' in value:
            from .trace_selection import validate
            value['trace_selection']=validate(value['trace_selection'])
        if not isinstance(value['sources'],list) or not 1<=len(value['sources'])<=quota['max_files']:raise WorkbenchError('invalid_sources')
        with store.db(write=True) as db:
            dataset,job=register_shared_dataset(db,actor,project,value)
        return {'id':dataset,'status':'accepted','job':public_job(job)}

    def register_shared_dataset(db,actor,project,value):
        for source in value['sources']:
            fields(source,('root_id','relative_path','side','kind'),('root_id','relative_path'))
            if not isinstance(source['root_id'],str) or not source['root_id']:raise WorkbenchError('invalid_source_id')
            if not isinstance(source['relative_path'],str):raise WorkbenchError('invalid_path')
            from .inputs import relative_parts
            relative_parts(source['relative_path'])
            require_allowed(db,source['root_id'])
            root=db.execute('SELECT revision FROM import_roots WHERE id=? AND project_id=?',(source['root_id'],project)).fetchone()
            if not root:raise WorkbenchError('not_found',404)
            source['root_revision']=root['revision']
        now=time.time();dataset=identity('dataset',created=now)
        db.execute('INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES(?,?,?,?,?,?)',(dataset,project,actor['id'],'accepted',encode(dict(value,limits=quota)),now))
        job=queued(db,actor,project,'prepare',{},identity('request'),dataset)
        return dataset,job

    @app.post(API+'/projects/{project}/download-links',status_code=202)
    async def link_create(project:str,request:Request):
        actor=user(request,True);auth.authorize(actor,project,'dataset.write')
        value=await body(request,('links','request_key'),('links','request_key'))
        if not isinstance(value['request_key'],str) or not 1<=len(value['request_key'])<=128:raise WorkbenchError('invalid_request_key')
        from .link_inputs import validate_links
        links=validate_links(value['links'],quota['max_files'])
        with store.db(write=True) as db:
            old=db.execute('SELECT * FROM jobs WHERE project_id=? AND creator=? AND request_key=?',
                (project,actor['id'],value['request_key'])).fetchone()
            if old:
                if old['kind']!='prepare' or json.loads(old['request']).get('download_links')!=links:raise WorkbenchError('idempotency_conflict',409)
                return dict(id=old['dataset_id'],job=public_job(old),reused=True)
            now=time.time();dataset=identity('dataset',created=now)
            db.execute('INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES(?,?,?,?,?,?)',
                (dataset,project,actor['id'],'accepted',encode(dict(download_links=links,sources=[],limits=quota)),now))
            job=queued(db,actor,project,'prepare',dict(download_links=links),value['request_key'],dataset)
            audit(db,actor['id'],'dataset.links_registered',dataset,project,dict(files=len(links)))
        return dict(id=dataset,status='accepted',job=public_job(job))

    @app.post(API+'/projects/{project}/uploads/reuse')
    async def reuse_attachment(project:str,request:Request):
        actor=user(request,True);auth.authorize(actor,project,'dataset.write')
        value=await body(request,('name','sha256','size','side','kind'),('name','sha256','size'))
        from .inputs import reuse_upload
        result=await run_in_threadpool(reuse_upload,store,project,actor['id'],value['name'],value['sha256'],value['size'],
                                      value.get('side','target'),value.get('kind','trace'),quota)
        if result['reused']:
            with store.db(write=True) as db:job=queued(db,actor,project,'prepare',{},identity('request'),result['id'])
            result['job']=public_job(job)
        return result

    def upload_actor(project,request,mutation=False):
        actor=user(request,mutation);auth.authorize(actor,project,'dataset.write')
        return actor

    @app.get(API+'/projects/{project}/uploads/sessions')
    def list_upload_sessions(project:str,request:Request):
        actor=upload_actor(project,request)
        return upload_sessions.listing(project,actor['id'])

    @app.post(API+'/projects/{project}/uploads/sessions')
    async def begin_upload_session(project:str,request:Request):
        actor=await run_in_threadpool(upload_actor,project,request,True)
        value=await body(request,('name','size','sha256','side','kind'),('name','size','sha256'))
        return await run_in_threadpool(upload_sessions.begin,project,actor['id'],**value)

    @app.get(API+'/projects/{project}/uploads/sessions/{session_id}')
    def upload_session_status(project:str,session_id:str,request:Request):
        actor=upload_actor(project,request)
        return upload_sessions.status(session_id,project,actor['id'])

    @app.post(API+'/projects/{project}/uploads/sessions/{session_id}/chunks/{index}')
    async def upload_session_chunk(project:str,session_id:str,index:int,request:Request):
        actor=await run_in_threadpool(upload_actor,project,request,True)
        expected=await run_in_threadpool(upload_sessions.chunk_length,session_id,project,actor['id'],index)
        if not upload_capacity.acquire(blocking=False):raise WorkbenchError('upload_busy',429,'上传繁忙，请稍后重试。')
        try:
            block=bytearray()
            async for part in request.stream():
                await run_in_threadpool(upload_actor,project,request)
                if len(block)+len(part)>expected:raise WorkbenchError('invalid_upload_chunk')
                block.extend(part)
            def commit_chunk():
                upload_actor(project,request)
                return upload_sessions.put(session_id,project,actor['id'],index,block,
                                           request.headers.get('x-chunk-sha256',''))
            return await run_in_threadpool(commit_chunk)
        finally:upload_capacity.release()

    @app.post(API+'/projects/{project}/uploads/sessions/{session_id}/complete',status_code=202)
    async def complete_upload_session(project:str,session_id:str,request:Request):
        actor=await run_in_threadpool(upload_actor,project,request,True)
        def complete():
            def authorized():upload_actor(project,request);return False
            result=upload_sessions.complete(session_id,project,actor['id'],authorized)
            with store.db(write=True) as db:
                job=db.execute("SELECT * FROM jobs WHERE dataset_id=? AND kind='prepare' ORDER BY created LIMIT 1",(result['id'],)).fetchone()
                if job is None:job=queued(db,actor,project,'prepare',{},identity('request'),result['id'])
            return dict(result,job=public_job(job))
        return await run_in_threadpool(complete)

    @app.delete(API+'/projects/{project}/uploads/sessions/{session_id}')
    async def cancel_upload_session(project:str,session_id:str,request:Request):
        actor=await run_in_threadpool(upload_actor,project,request,True)
        return await run_in_threadpool(upload_sessions.cancel,session_id,project,actor['id'])

    @app.post(API+'/projects/{project}/uploads',status_code=202)
    async def upload(project:str,request:Request):
        actor=user(request,True);auth.authorize(actor,project,'dataset.write')
        from .inputs import UploadSink,validate_portal_upload_type
        name=request.query_params.get('name','upload');kind=request.query_params.get('kind','trace')
        validate_portal_upload_type(name,kind)
        sink=UploadSink(store,project,actor['id'],name,request.query_params.get('side','target'),kind,quota)
        pending=bytearray();write_size=1024*1024
        def write_chunk(part):
            # Permission/database waits belong off the HTTP event loop, along
            # with disk writes; keep the fresh check before every chunk.
            auth.authorize(user(request),project,'dataset.write')
            if sink.size+len(pending)+len(part)>quota['max_upload_bytes']:
                raise WorkbenchError('upload_too_large',507)
            # ASGI message sizes are transport-dependent. Bound the staging
            # buffer and amortize capacity scans/locking across small messages.
            data=memoryview(part);offset=0
            while offset<len(data):
                count=min(write_size-len(pending),len(data)-offset)
                pending.extend(data[offset:offset+count]);offset+=count
                if len(pending)==write_size:
                    sink.write(bytes(pending));pending.clear()
        def finish_upload():
            auth.authorize(user(request),project,'dataset.write')
            if pending:
                sink.write(bytes(pending));pending.clear()
                # Match the final stream permission check even when the last
                # write was deferred until EOF.
                auth.authorize(user(request),project,'dataset.write')
            return sink.finish()
        try:
            async for part in request.stream():
                await run_in_threadpool(write_chunk,part)
            result=await run_in_threadpool(finish_upload)
        except BaseException as exc:
            logging.getLogger(__name__).warning(
                'stage=upload_stream status=interrupted request_id=%s received_bytes=%d error_type=%s error_code=%s',
                request.state.request_id,sink.size+len(pending),type(exc).__name__,getattr(exc,'code',''))
            pending.clear()
            sink.abort();raise
        with store.db(write=True) as db:job=queued(db,actor,project,'prepare',{},identity('request'),result['id'])
        return dict(result,job=public_job(job))

    @app.get(API+'/projects/{project}/history-choices')
    def history_choices(project:str,request:Request):
        auth.authorize(user(request),project,'read');limit,cursor=page(request)
        from .history_choices import list_choices
        with store.db() as db:items,rows=list_choices(db,project,limit,cursor,request.query_params.get('q','').strip())
        return {'items':items,'next_cursor':next_cursor(rows,limit)}

    @app.get(API+'/projects/{project}/jobs')
    def jobs(project:str,request:Request):
        actor=user(request);allowed=actions(actor,project);limit,cursor=page(request)
        with store.db() as db:
            rows=db.execute('SELECT * FROM jobs WHERE project_id=? AND (created<? OR (created=? AND id<?)) ORDER BY created DESC,id DESC LIMIT ?',(project,cursor[0],cursor[0],cursor[1],limit+1)).fetchall()
            items=[public_job(row,job_actions(row,allowed,actor,catalog=db)) for row in rows[:limit]]
            for item in items:item['cleanup_exempt']=cleanup_exempt(db,'jobs',item['id'])
        return conditional_page(request,{'items':items,'next_cursor':next_cursor(rows,limit)})

    shared_job_actions=('rerun','load-results')

    def job_actions(row,allowed,actor,*,catalog=None,requested_action=None):
        available=task_actions(row,allowed,catalog,requested_action)
        if actor['admin'] or row['creator']==actor['id']:
            return available
        return [action for action in available if action in shared_job_actions]

    def task_actions(row,allowed,catalog,requested_action):
        if 'analyze' not in allowed:return []
        from .job_deletion import deletable
        # List pages borrow the service catalog and leave result actions to the task detail.
        catalog_only=catalog is not None
        with nullcontext(catalog) if catalog_only else store.db() as db:
            saved=archive_summary(db,row['id'])
            archive_actions=result_archives.actions(row,catalog=db,saved=saved)
        deletion=['delete'] if deletable(row,saved['state']) else []
        if row['error_code'] in ('task_deletion_pending','task_deletion_failed'):return deletion
        if row['status'] in ('accepted','queued','ready','preparing','running'):
            return [] if row['cancel_requested'] else ['cancel']
        from .analysis_reuse import published_frame_resume_run
        published_run=(published_frame_resume_run(store,row,preview=True) if not catalog_only and
                       (row['status'] in ('completed','partial') or row['error_code']=='analysis_engine_changed') else None)
        from .version_lifecycle import version_datasets
        try:
            with nullcontext(catalog) if catalog_only else store.db() as db:
                from .dataset_deletion import require_available
                frozen=json.loads(row['request'])
                deferred=(row['engine_run_id'] and row['kind']=='analysis' and frozen.get('kind','trace')=='trace'
                          and row['status'] in ('failed','cancelled','recovery_required'))
                missing=require_available(db,frozen,row['dataset_id'],defer_files=deferred)
                version_datasets(db,row['kind'],frozen,row['dataset_id'])
        except WorkbenchError as error:
            shared_denied=error.code in ('import_root_disabled','import_root_changed')
            if shared_denied and requested_action=='rerun':raise
            if not catalog_only and (shared_denied or error.code=='input_missing') and (published_run or row['status'] in ('failed','cancelled','recovery_required')
                                                and published_frame_resume_run(store,row,preview=True)):
                return ['resume']+archive_actions+deletion
            if shared_denied and requested_action=='resume':raise
            return archive_actions+deletion
        if row['status'] in ('failed','cancelled','recovery_required'):
            from .analysis_reuse import compatible_resume_run
            incompatible=(row['error_code']=='analysis_engine_changed' and
                          (catalog_only or not (published_run or compatible_resume_run(store,row))))
            if missing:return ([] if incompatible else ['resume'])+deletion
            return (['rerun'] if incompatible else ['resume','rerun'])+deletion
        if row['status'] in ('completed','partial'):
            if catalog_only:return ['rerun']+archive_actions+deletion
            from .analysis_reuse import incomplete_summary
            engine_complete=row['status']=='completed' or bool(json.loads(row['projection'] or '{}').get('goal_outcome'))
            resume=['resume'] if (published_run or
                                  engine_complete and incomplete_summary(store,row,preview=True)) else []
            from .analysis_reuse import retryable_version_summary
            retry=['regenerate-version-summary'] if engine_complete and retryable_version_summary(store,row,preview=True) else []
            return resume+retry+['rerun']+archive_actions+deletion
        return []

    @app.post(API+'/projects/{project}/jobs',status_code=202)
    async def submit(project:str,request:Request):
        return await submit_analysis(project,request)

    @app.post(API+'/projects/{project}/frame-matching',status_code=202)
    async def submit_frame_matching(project:str,request:Request):
        job=await submit_analysis(project,request,matching=True)
        endpoint=API+'/jobs/'+job['id']
        return dict(job,status_url=endpoint,result_url=endpoint+'/frame-matching',
                    report_url=endpoint+'/frame-matching?format=html')

    async def submit_analysis(project,request,*,matching=False):
        actor=user(request,True);auth.authorize(actor,project,'task.submit')
        value=await body(request,ANALYSIS_FIELDS,('request_key','dataset_ids','profile_id') if matching else ('request_key','dataset_ids','profile_id','kind'))
        return await submit_analysis_value(project,actor,value,matching=matching)

    async def submit_analysis_value(project,actor,value,*,matching=False,analysis_request_id=None):
        if analysis_request_id:
            # Queued requests retain only the creator ID and account revision.
            actor=auth.require_account(actor)
            auth.authorize(actor,project,'task.submit')
        if 'analysis_intent' in value:
            intent=value.pop('analysis_intent')
            if not isinstance(intent,str) or len(intent)>4096 or '\0' in intent:
                raise WorkbenchError('invalid_analysis_intent',400,'分析关注点须为不超过 4096 个字符的文本。')
            if intent.strip():
                if matching or value.get('kind')!='trace':
                    raise WorkbenchError('invalid_analysis_intent',400,'分析思路适用于整份 Trace 的丢帧分析。')
                value['analysis_intent']=intent.strip()
        if matching:
            if value.get('kind','trace')!='trace':raise WorkbenchError('invalid_analysis_kind')
            value['kind']='trace'
        from .case_selection import selected_cases
        cases=selected_cases(value)
        if 'application_name' in value:
            name=value['application_name']
            if not isinstance(name,str) or not 1<=len(name.strip())<=128 or any(ord(c)<32 for c in name):
                raise WorkbenchError('invalid_application_name',400,'请填写有效的应用名或包名。')
            value['application_name']=name.strip()
        if 'test_case_names' in value:value['test_case_names']=list(cases)
        from ..analysis_intensity import validate_intensity
        try:value['analysis_intensity']=validate_intensity(value.get('analysis_intensity','medium'))
        except ValueError:raise WorkbenchError('invalid_analysis_intensity',400,'请选择低、中或高分析强度。')
        from .reservations import execution_time
        schedule_value=value.pop('scheduled_at',None)
        from ..vnext.platform_scope import PLATFORMS
        if value.get('frame_platform','all') not in PLATFORMS:raise WorkbenchError('invalid_frame_platform')
        if 'frame_platform_by_side' in value:
            from ..vnext.platform_scope import validate_side_platforms
            try:validate_side_platforms(value['frame_platform_by_side'])
            except ValueError:raise WorkbenchError('invalid_frame_platform')
            if value['kind']!='trace':raise WorkbenchError('invalid_analysis_kind')
        if value['kind'] not in TASK_KINDS or value.get('mode','frame_duration') not in MODES:raise WorkbenchError('invalid_analysis_kind')
        if value['kind']=='startup':value.pop('mode',None)
        if 'duration_threshold_ms' in value:
            from .contracts import analysis_threshold,duration_threshold
            if value['kind']!='trace' or value.get('mode','frame_duration')!='frame_duration':raise WorkbenchError('invalid_duration_threshold')
            value['duration_threshold_ms']=duration_threshold(value['duration_threshold_ms'])
        else:
            from .contracts import analysis_threshold
        # Each threshold belongs to exactly one detector; a mismatched pair is rejected.
        if 'frame_interval_threshold_ms' in value:
            if value['kind']!='trace' or value.get('mode','frame_duration')!='frame_interval':raise WorkbenchError('invalid_analysis_threshold')
            value['frame_interval_threshold_ms']=analysis_threshold(value['frame_interval_threshold_ms'])
        if value.get('radar_frames_gt') is None:value.pop('radar_frames_gt',None)
        if 'radar_frames_gt' in value:
            from .contracts import radar_frames_threshold
            if value['kind']!='trace' or value.get('mode','frame_duration')!='jank_event_sync' or value.get('windows'):
                raise WorkbenchError('invalid_radar_threshold')
            value['radar_frames_gt']=radar_frames_threshold(value['radar_frames_gt'])
        if 'fence_gap_threshold_ms' in value:
            if value['kind']!='fence-gap':raise WorkbenchError('invalid_analysis_threshold')
            value['fence_gap_threshold_ms']=analysis_threshold(value['fence_gap_threshold_ms'])
        if not isinstance(value['request_key'],str) or not 1<=len(value['request_key'])<=128:raise WorkbenchError('invalid_request_key')
        if not isinstance(value['dataset_ids'],list) or not value['dataset_ids'] or len(value['dataset_ids'])>100:raise WorkbenchError('invalid_datasets')
        if any(not isinstance(item,str) or not item for item in value['dataset_ids']):raise WorkbenchError('invalid_datasets')
        if len(set(value['dataset_ids']))!=len(value['dataset_ids']):raise WorkbenchError('invalid_datasets')
        if 'dataset_roles' in value:
            from .dataset_roles import validate_roles
            validate_roles(value['dataset_roles'],value['dataset_ids'])
        elif len(value['dataset_ids'])>1:
            # Roles are never defaulted for a comparison: they decide which side
            # each dataset contributes, and the console always states them.
            raise WorkbenchError('dataset_roles_required',400,'多份数据必须各自指定目标或基线角色。')
        if value.get('analysis_intent') and not cases and 'baseline' not in value.get('dataset_roles',{}).values():
            raise WorkbenchError('invalid_analysis_intent',400,'定向分析需要选择测试用例或基线数据。')
        if (not matching and value['kind']=='trace' and value['analysis_intensity']!='low'
                and (cases or 'baseline' in value.get('dataset_roles',{}).values())):
            value['workbench_agent_policy']='version-goal/7' if value.get('analysis_intent') else 'version-goal/14'
        if not isinstance(value['profile_id'],str) or not value['profile_id']:raise WorkbenchError('invalid_profile')
        if not isinstance(value.get('history_ids',[]),list) or len(value.get('history_ids',[]))>100:raise WorkbenchError('invalid_history_selection')
        if any(not isinstance(item,str) or not item for item in value.get('history_ids',[])):raise WorkbenchError('invalid_history_selection')
        if 'history_comparison_pairs' in value:
            from ..vnext.history_snapshots import validate_history_comparison_pairs
            from ..native_unit import NativeUnitRejected
            try:value['history_comparison_pairs']=validate_history_comparison_pairs(value['history_comparison_pairs'])
            except NativeUnitRejected:raise WorkbenchError('invalid_history_comparison_pairs') from None
        if not isinstance(value.get('windows',[]),list) or len(value.get('windows',[]))>quota['max_files']:raise WorkbenchError('invalid_windows')
        for window in value.get('windows',[]):
            fields(window,('asset_id','start_ms','end_ms','start_ns','end_ns','time_basis','application_name','test_case_name','operation_name','row','unit','clock_domain'),('asset_id','start_ms','end_ms','application_name'))
            if not isinstance(window['asset_id'],str):raise WorkbenchError('invalid_windows')
        if value.get('windows'):
            from ..vnext.window_inputs import validate_window_rows
            try:normalized=validate_window_rows([dict(window,trace=window['asset_id']) for window in value['windows']])
            except ValueError:raise WorkbenchError('invalid_windows') from None
            value['windows']=[dict(asset_id=original['asset_id'],**{key:item for key,item in row.items() if key not in ('trace','trace_url','asset_id')}) for original,row in zip(value['windows'],normalized)]
        from .analysis_reuse import submission_identity,reusable_job,reusable_job_id,remember_job,verified_report_paths,defer_shared_identity
        deferred_identity=await run_in_threadpool(defer_shared_identity,store,project,value['dataset_ids'])
        if not deferred_identity:
            from .local_input_inventory import reconcile_local_inputs
            await run_in_threadpool(reconcile_local_inputs,store,dataset_ids=value['dataset_ids'])
            from .dataset_deletion import require_available
            with store.db() as db:require_available(db,value)
        reuse_config,reuse_key,historical_job=await run_in_threadpool(submission_identity,store,project,value,analysis_revision,workers=quota['workers']) if schedule_value is None and not deferred_identity else (None,None,None)
        verified_paths=await run_in_threadpool(verified_report_paths,store,reuse_key,historical_job)
        allowed=actions(actor,project)
        with store.db(write=True) as db:
            profile=db.execute('SELECT * FROM profiles WHERE id=? AND (project_id=? OR project_id IS NULL)',(value['profile_id'],project)).fetchone()
            if not profile:raise WorkbenchError('not_found',404)
            from ..analysis_execution_policy import deterministic_configuration,execution_policy
            frozen=dict(value);key=frozen.pop('request_key');frozen['configuration']=deterministic_configuration(json.loads(profile['config']),kind=value.get('kind','trace'),analysis_intensity=value['analysis_intensity']);frozen['profile_revision']=profile['revision']
            frozen['execution_policy']=execution_policy(value.get('kind','trace'),value['analysis_intensity'])
            if deferred_identity:frozen['submission_identity']='background-shared/1'
            frozen['configuration']['workers']=quota['workers']
            old=db.execute('SELECT * FROM jobs WHERE project_id=? AND creator=? AND request_key=?',(project,actor['id'],key)).fetchone()
            alias_key='analysis-request:'+request_digest([project,actor['id'],key])
            alias=None if old else db.execute('SELECT value FROM settings WHERE key=?',(alias_key,)).fetchone()
            previous=old
            if alias:
                remembered=json.loads(alias['value'])
                previous=db.execute('SELECT * FROM jobs WHERE id=? AND project_id=?',(remembered['job'],project)).fetchone()
            if previous:
                original=json.loads(previous['request'])
                if old and 'submission_identity' not in original:
                    frozen.pop('submission_identity',None)
                policy=original.get('workbench_agent_policy')
                if policy:
                    frozen['workbench_agent_policy']=policy
                else:
                    frozen.pop('workbench_agent_policy',None)
            # Replays remain valid after the reservation time has passed.
            scheduled_at=execution_time(schedule_value,replay=bool(old))
            digest=request_digest(dict(frozen,scheduled_at=scheduled_at) if scheduled_at is not None else frozen)
            if old and old['request_digest']==digest:
                if analysis_request_id:analysis_requests.link_job(db,analysis_request_id,old['id'])
                return base_public_job(old,job_actions(old,allowed,actor,catalog=db))
            if alias:
                if remembered['digest']!=digest:raise WorkbenchError('idempotency_conflict',409)
                if previous:
                    if analysis_request_id:analysis_requests.link_job(db,analysis_request_id,previous['id'])
                    return dict(base_public_job(previous,job_actions(previous,allowed,actor,catalog=db)),reused=True)
            if frozen['configuration']['codrax']['enabled']:
                from ..vnext.codrax_runner import validate_config as validate_codrax
                try:
                    validate_codrax(frozen['configuration']['codrax'])
                except ValueError as error:
                    raise WorkbenchError('invalid_startup_codrax_profile',422,
                        f'当前强度的启动分析需要可用的 codrax 执行器。请选择已配置的分析配置。详情：{error}') from error
            case_groups=[]
            for dataset in value['dataset_ids']:
                from .dataset_deletion import require_available
                require_available(db,{},dataset)
                if not db.execute('SELECT 1 FROM datasets WHERE id=? AND project_id=?',(dataset,project)).fetchone():raise WorkbenchError('not_found',404)
                data=db.execute('SELECT status,request,error_code FROM datasets WHERE id=?',(dataset,)).fetchone()
                dataset_request=json.loads(data['request'])
                if 'radar_frames_gt' in value and (
                        any(source.get('kind')=='windows' for source in dataset_request.get('sources',[])) or
                        db.execute("SELECT 1 FROM assets WHERE dataset_id=? AND kind='windows' LIMIT 1",(dataset,)).fetchone()):
                    raise WorkbenchError('invalid_radar_threshold',message='Excel 时间窗不使用雷达丢帧阈值。')
                from .case_selection import choices,common_cases,requires_case_selection
                saved=db.execute('SELECT manifest FROM datasets WHERE id=?',(dataset,)).fetchone()
                dataset_cases=set(choices(dataset_request,json.loads(saved[0] or '{}')))
                case_groups.append((value.get('dataset_roles',{}).get(dataset,'target'),dataset_cases))
                from .version_registration import is_deferred_version
                deferred=is_deferred_version(dataset_request) and not dataset_request.get('version_auxiliary_prepare')
                if dataset_request.get('version_groups') and not deferred and (data['status']!='ready' or data['error_code']):
                    raise WorkbenchError('version_data_not_ready',409)
                if dataset_request.get('version_groups') and not deferred and not db.execute("SELECT 1 FROM jobs WHERE dataset_id=? AND kind='prepare' AND status='completed' AND cancel_requested=0",(dataset,)).fetchone():
                    raise WorkbenchError('version_data_not_ready',409)
            available_cases=common_cases(case_groups)
            require_cases=requires_case_selection(value['kind'],case_groups)
            if require_cases and 'baseline' in value.get('dataset_roles',{}).values() and not available_cases:
                raise WorkbenchError('no_common_test_cases',400,message='目标与基线没有共同用例，请重新选择数据。')
            if cases and not set(cases)<=set(available_cases):
                raise WorkbenchError('test_case_unavailable',409,message='所选用例不属于当前可分析范围，请重新选择用例。')
            if require_cases and available_cases and not cases:
                raise WorkbenchError('test_case_required',400,message='请至少选择一个测试用例。')
            for prior in value.get('history_ids',[]):
                if not db.execute("SELECT 1 FROM jobs WHERE id=? AND project_id=? AND status IN ('completed','partial')",(prior,project)).fetchone():raise WorkbenchError('not_found',404)
                if archive_summary(db,prior)['state'] not in ('local','archive_failed'):raise WorkbenchError('history_results_archived',409)
            if old and old['request_digest']!=digest:raise WorkbenchError('idempotency_conflict',409)
            if reuse_config!=frozen['configuration']:reuse_key=None;historical_job=None
            job=(reusable_job_id(db,historical_job,verified_paths=verified_paths,store=store) if historical_job else None) or reusable_job(db,reuse_key,verified_paths=verified_paths,store=store)
            reused=job is not None
            if not reused:
                job=queued(db,actor,project,'analysis',frozen,key,scheduled_at=scheduled_at)
                remember_job(db,reuse_key,job)
            else:
                remember_job(db,reuse_key,job)
                audit(db,actor['id'],'job.reused',job['id'],project)
                db.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)',(alias_key,encode(dict(digest=digest,job=job['id']))))
            if analysis_request_id:analysis_requests.link_job(db,analysis_request_id,job['id'])
            return dict(base_public_job(job,job_actions(job,allowed,actor,catalog=db)),reused=reused)

    @app.post(API+'/analysis-requests',status_code=202,summary='提交数据到报告的分析请求',
              openapi_extra={'requestBody':{'required':True,'content':{'application/json':{
                  'schema':{'type':'object','required':['request_key','source','analysis'],'additionalProperties':False,
                            'properties':{'request_key':{'type':'string'},'source':{'type':'object'},
                                          'analysis':{'type':'object'},'profile_id':{'type':'string'}}},
                  'example':{'request_key':'perf-001','source':{'type':'shared','root_id':'root_perf',
                                                              'target':'release-123/target'},
                             'analysis':{'kind':'trace'}}}}}})
    async def create_analysis_request(request:Request):
        actor=user(request,True)
        value=await body(request,('request_key','source','analysis','profile_id'),
                         ('request_key','source','analysis'))
        fields(value['analysis'],tuple(key for key in ANALYSIS_FIELDS
                                       if key not in ('request_key','dataset_ids','dataset_roles','profile_id')),('kind',))
        return await run_in_threadpool(analysis_requests.create,store,auth,actor,value,register_shared_dataset)

    @app.get(API+'/analysis-requests/{request_id}/report',response_class=Response,summary='查询进度或下载报告',
             responses={200:{'description':'HTML 报告附件','content':{'text/html':{'schema':{'type':'string'}}}},
                        202:{'description':'分析或报告仍在准备','content':{'application/json':{}}},
                        409:{'description':'当前请求无法交付报告','content':{'application/json':{}}}})
    def get_analysis_request_report(request_id:str,request:Request):
        actor,row=resource(request,'analysis_requests',request_id,'report.read')
        return analysis_requests.report(store,actor,row)

    @app.get(API+'/jobs/{job_id}')
    def job_get(job_id:str,request:Request):
        actor,row=resource(request,'jobs',job_id)
        row=with_progress(store.root,row)
        result=public_job(row,job_actions(row,actions(actor,row['project_id']),actor))
        if row['status']=='partial':result['progress']['incomplete_coverage']=True
        with store.db() as db:
            result['result_storage']=archive_summary(db,job_id)
            result['cleanup_exempt']=cleanup_exempt(db,'jobs',job_id)
            frozen=json.loads(row['request'])
            datasets=list(frozen.get('dataset_ids') or ())
            if row['dataset_id']:datasets.append(row['dataset_id'])
            report_paths=db.execute("SELECT path FROM artifacts WHERE job_id=? AND name='report.html'",(job_id,))
            result['related_ids']=dict(dataset_ids=list(dict.fromkeys(datasets)),
                                       engine_run_id=row['engine_run_id'],engine_request_id=row['engine_request_id'],
                                       report_revision_ids=[revision.name for path, in report_paths
                                                            if (revision:=revision_directory(path)) is not None])
            from .job_choices import detail_choices
            result['creation_choices']=detail_choices(db,row)
            result['display_name']=display_name(db,row)
            from .evolution_collection import read_job_status
            gap_status=read_job_status(db,job_id)
            if gap_status is not None:result['evolution_gap_collection']=gap_status
        projection=json.loads(row['projection'] or '{}')
        if row['kind']=='analysis' and row['status'] in ('failed','partial') and not projection.get('analysis_error_code'):
            # Older jobs did not persist the engine's failure classification.
            # Read-only compatibility projection leaves their judgments intact.
            from .worker import execution_workspace,analysis_failure_summary
            from ..vnext import tasks
            workspace=execution_workspace(store,row)
            engine_status=tasks.lookup_task(workspace,row['engine_request_id']) if row['engine_request_id'] else None
            if engine_status:projection.update(analysis_failure_summary(workspace,engine_status))
        result['progress'].update({k:v for k,v in projection.items() if k in ('checked_at','frozen_entries','input_error_count','input_notice','application_checks','goal_outcome')})
        resource_fields=('uss_bytes','peak_uss_bytes','global_tree_uss_bytes','memory_metric','memory_sample_complete','unmeasured_processes','process_count','rss_bytes','peak_rss_bytes','cpu_seconds','output_bytes','elapsed_seconds','global_tree_rss_bytes','disk_free_bytes','memory_budget_bytes')
        result['progress']['resources']={key:value for key,value in projection.get('resources',{}).items() if key in resource_fields}
        result['progress']['stage_resources']={phase:{key:value for key,value in values.items() if key in ('peak_uss_bytes','memory_metric','peak_rss_bytes','sampled_seconds','cpu_seconds')} for phase,values in projection.get('stage_resources',{}).items()}
        result['analysis_diagnostic']={key:value for key,value in projection.items()
                                      if key in ('analysis_error_code','analysis_coverage','resource_limit_kind','memory_metric','memory_budget_bytes','memory_observed_bytes','time_budget_seconds','time_observed_seconds','resource_limit_value','resource_observed_value')}
        # Bounded service history: no worker paths, command lines or engine owners.
        with store.db() as db:
            attempts=db.execute('SELECT number,phase,status,started,finished,reason FROM attempts WHERE job_id=? ORDER BY number DESC LIMIT 21',(job_id,)).fetchall()
        result['attempts']=[dict(item,status=public_job_status(item['status'])) for item in attempts[:20]]
        result['attempts_truncated']=len(attempts)>20
        return result

    replay_path = API+'/jobs/{job_id}/operation-summary-replays'
    version_replay_path = API+'/jobs/{job_id}/version-summary-replays'

    def read_summary_replay(replays, endpoint, job_id, replay_id, request, *, preview=False):
        actor,job=resource(request,'jobs',job_id,'report.read')
        auth.authorize(actor,job['project_id'],'raw_trace.read')
        record=replays.read(job_id,replay_id,actor['id'])
        if preview:
            if not record.get('preview_available'):
                raise WorkbenchError(replays.error_prefix+'_preview_unavailable',409)
            from .artifacts import ONLINE_REPORT_HEADERS
            return FileResponse(replays.directory(job_id,replay_id)/'preview.html',
                                media_type='text/html',headers=ONLINE_REPORT_HEADERS)
        if record.get('preview_available'):
            record['preview_url']=endpoint.format(job_id=job_id)+'/'+replay_id+'/preview'
        return record

    @app.post(version_replay_path,status_code=202)
    async def create_version_summary_replay(job_id:str, request:Request):
        actor,job=resource(request,'jobs',job_id,'task.submit',True)
        auth.authorize(actor,job['project_id'],'report.read')
        auth.authorize(actor,job['project_id'],'raw_trace.read')
        value=await body(request,('mode','platform'),('mode',))
        platform=value.get('platform')
        if value['mode'] not in ('inspect','generate') or (platform is not None and not isinstance(platform,str)):
            raise WorkbenchError('invalid_version_replay')
        selection=await run_in_threadpool(saved_version,store,job,platform)
        record=await run_in_threadpool(version_replays.begin_record,job,actor,value['mode'],
                                      source_revision=selection[3],platform=selection[4])
        request.app.state.background_tasks.start_soon(run_in_threadpool,version_replays.run,record,selection)
        return {'id':record['id'],'status':'queued'}

    @app.get(version_replay_path+'/{replay_id}')
    def version_summary_replay(job_id:str, replay_id:str, request:Request):
        return read_summary_replay(version_replays,version_replay_path,job_id,replay_id,request)

    @app.get(version_replay_path+'/{replay_id}/preview')
    def version_summary_replay_preview(job_id:str, replay_id:str, request:Request):
        return read_summary_replay(version_replays,version_replay_path,job_id,replay_id,request,preview=True)

    @app.get(API+'/jobs/{job_id}/operation-summary-inputs')
    def operation_summary_inputs(job_id:str, request:Request):
        _,job=resource(request,'jobs',job_id,'report.read')
        revision,operations=saved_operations(store,job)
        return {'source_revision':revision,'items':[item[0] for item in operations]}

    @app.post(replay_path,status_code=202)
    async def create_operation_summary_replay(job_id:str, request:Request):
        actor,job=resource(request,'jobs',job_id,'task.submit',True)
        auth.authorize(actor,job['project_id'],'report.read')
        auth.authorize(actor,job['project_id'],'raw_trace.read')
        value=await body(request,('operation_id','mode','platform','phase'),('operation_id','mode'))
        phase=value.get('phase','revised')
        if value['mode'] not in ('inspect','generate') or phase not in ('first','revised'):
            raise WorkbenchError('invalid_operation_replay')
        revision,operations=await run_in_threadpool(saved_operations,store,job)
        matches=[item for item in operations if item[0]['operation_id']==value['operation_id']
                 and ('platform' not in value or item[0]['platform']==value['platform'])]
        if not matches:
            raise WorkbenchError('operation_not_found',404)
        if len(matches)!=1:
            raise WorkbenchError('operation_platform_required',409)
        record=await run_in_threadpool(operation_replays.begin,job,actor,matches[0],revision,value['mode'],phase)
        request.app.state.background_tasks.start_soon(run_in_threadpool,operation_replays.run,record,matches[0])
        return {'id':record['id'],'status':'queued'}

    @app.get(replay_path+'/{replay_id}')
    def operation_summary_replay(job_id:str, replay_id:str, request:Request):
        return read_summary_replay(operation_replays,replay_path,job_id,replay_id,request)

    @app.get(replay_path+'/{replay_id}/preview')
    def operation_summary_replay_preview(job_id:str, replay_id:str, request:Request):
        return read_summary_replay(operation_replays,replay_path,job_id,replay_id,request,preview=True)

    @app.post(API+'/jobs/{job_id}/{action}',status_code=202)
    async def job_action(job_id:str,action:str,request:Request):
        actor,row=resource(request,'jobs',job_id,'task.submit',True,owner_only=action not in shared_job_actions)
        if action=='delete':raise WorkbenchError('action_unavailable',409)
        allowed=await run_in_threadpool(job_actions,row,actions(actor,row['project_id']),actor,requested_action=action)
        if action not in allowed:raise WorkbenchError('action_unavailable',409)
        if action in ('archive','load-results'):
            await body(request,())
            result_archives.submit(row,action,actor)
            return {'id':job_id,'accepted':True}
        rerun=await body(request,('request_key','followup','report_sha256','analysis_sha256'),('request_key',)) if action=='rerun' else None
        if rerun and (not isinstance(rerun['request_key'],str) or not 1<=len(rerun['request_key'])<=128):raise WorkbenchError('invalid_request_key')
        if rerun:
            frozen=json.loads(row['request'])
            if 'followup' in rerun:
                auth.authorize(actor,row['project_id'],'report.read')
                intent=rerun['followup']
                if not isinstance(intent,str) or not intent.strip() or len(intent)>4096 or '\0' in intent:
                    raise WorkbenchError('invalid_analysis_intent',400,'请提供不超过 4096 个字符的补查要求。')
                if (row['kind']!='analysis' or row['status'] not in ('completed','partial') or
                        frozen.get('kind')!='trace' or 'baseline' not in frozen.get('dataset_roles',{}).values()
                        or frozen.get('analysis_intensity')=='low'):
                    raise WorkbenchError('action_unavailable',409,'仅支持已发布的中高强度双版本丢帧分析。')
                from .report_findings import continuation
                parent=await run_in_threadpool(continuation,store,row)
                if any(parent[k]!=rerun.get(k) for k in ('report_sha256','analysis_sha256')):
                    raise WorkbenchError('artifact_changed',409,'报告已更新，请根据最新报告重新确认补查。')
                frozen.update(analysis_parent=parent,analysis_intent=intent.strip(),workbench_agent_policy='version-goal/7')
                frozen.pop('submission_identity',None)
        allow_incomplete_summary=False
        compatible_run=None
        resume_stage=None
        from ..vnext.summary_publication import PUBLISHED_FRAME_RESUME
        if action=='regenerate-version-summary':
            from .analysis_reuse import retryable_version_summary
            if not await run_in_threadpool(retryable_version_summary,store,row):
                raise WorkbenchError('action_unavailable',409,'当前结果没有可重试的版本总结，或保存的证据已变化。')
            allow_incomplete_summary=True
            resume_stage='version_summary_only'
        if action=='resume':
            from .analysis_reuse import compatible_resume_run,incomplete_summary,published_frame_resume_run
            if compatible_run:=await run_in_threadpool(published_frame_resume_run,store,row):
                resume_stage=PUBLISHED_FRAME_RESUME
            elif row['status'] in ('completed','partial'):
                allow_incomplete_summary=await run_in_threadpool(incomplete_summary,store,row)
                if not allow_incomplete_summary:raise WorkbenchError('action_unavailable',409)
            elif row['error_code']=='analysis_engine_changed':
                compatible_run=await run_in_threadpool(compatible_resume_run,store,row)
        with store.db(write=True) as db:
            current=db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
            if current['status']!=row['status']:raise WorkbenchError('state_conflict',409)
            if (allow_incomplete_summary or compatible_run) and (current['attempt']!=row['attempt'] or current['engine_run_id']!=row['engine_run_id']):
                raise WorkbenchError('state_conflict',409)
            if action=='rerun':result=queued(db,actor,row['project_id'],row['kind'],frozen,rerun['request_key'],row['dataset_id'])
            elif action=='cancel':
                from .job_authority import request_cancel
                result=request_cancel(db,job_id,expected_attempt=current['attempt'])
            else:
                from .version_lifecycle import check_job
                frozen=json.loads(row['request'])
                check_job(db,row['kind'],frozen,row['dataset_id'],ignore_job=job_id,
                          allow_missing_inputs=resume_stage==PUBLISHED_FRAME_RESUME,
                          defer_files=row['engine_run_id'] and row['kind']=='analysis' and frozen.get('kind','trace')=='trace')
                from .job_authority import request_resume
                result=request_resume(db,job_id,current['attempt'],current['status'],actor['id'],
                                      compatible_engine_run_id=compatible_run,allow_incomplete_summary=allow_incomplete_summary,resume_stage=resume_stage)
                if result is None:raise WorkbenchError('state_conflict',409)
            audit(db,actor['id'],'job.'+action,job_id,row['project_id'])
        if scheduler:scheduler.notify_revocation()
        return {'id':result['id'],'accepted':True}

    @app.delete(API+'/jobs/{job_id}')
    async def job_delete(job_id:str,request:Request):
        actor,row=resource(request,'jobs',job_id,'task.submit',True,owner_only=True)
        from .job_deletion import delete_job
        result=await run_in_threadpool(delete_job,store,job_id,actor,result_archives)
        if scheduler:scheduler.notify_revocation()
        return result

    @app.get(API+'/jobs/{job_id}/artifacts')
    def artifacts(job_id:str,request:Request):
        actor,row=resource(request,'jobs',job_id,'report.read')
        member=auth.authorize(actor,row['project_id'],'read')
        from .artifacts import public_artifact
        with store.db() as db:
            rows=db.execute("SELECT id,name,media_type,access,sha256 FROM artifacts WHERE job_id=? AND state='published'",(job_id,))
            items=[dict(r,name=artifact_name(db,row,r['name']),
                        allowed_actions=['download']+(['online'] if r['media_type']=='text/html' else []))
                   for r in rows if public_artifact(row,r) and (r['access']!='raw' or member['raw_read'])]
        return {'items':items,'next_cursor':None}

    def linked_report(artifact_id):
        with store.db() as db:
            return db.execute("""SELECT * FROM artifacts WHERE id=? AND state='published'
                                 AND name='report.html' AND media_type='text/html' AND access='report'""",
                              (artifact_id,)).fetchone()

    @app.get(API+'/artifacts/{artifact_id}/{operation}')
    def artifact_get(artifact_id:str,operation:str,request:Request):
        started=time.monotonic()
        row=linked_report(artifact_id) if operation in ('online','download') else None
        if row is None:
            actor,row=resource(request,'artifacts',artifact_id,'report.read')
            if row['access']=='raw':auth.authorize(actor,row['project_id'],'raw_trace.read')
            actor_id=actor['id']
        else:
            actor_id=None
            if request.cookies.get('perfsage_session'):
                try:actor_id=user(request)['id']
                except WorkbenchError as exc:
                    if exc.code!='unauthenticated':raise
        from .artifacts import artifact_response
        authorized=time.monotonic()
        if operation=='online':
            report_audit.record(actor_id,artifact_id,row['project_id'])
        else:
            with store.db(write=True) as db:audit(db,actor_id,'artifact.'+operation,artifact_id,row['project_id'])
        if operation=='online' and request.query_params.get('viewer')=='compact':
            audited=time.monotonic()
            response=artifact_response(store,row,operation,request.query_params.get('load_id'),viewer=request)
            response.headers['Server-Timing']=(
                f'auth;dur={(authorized-started)*1000:.1f}, audit;dur={(audited-authorized)*1000:.1f}, '
                f'prepare;dur={(time.monotonic()-audited)*1000:.1f}')
            return response
        return artifact_response(store,row,operation,request.query_params.get('load_id'))

    @app.get(API+'/jobs/{job_id}/evidence/{evidence_id}')
    def evidence_get(job_id:str,evidence_id:str,request:Request):
        actor,job=resource(request,'jobs',job_id,'evidence.read')
        with store.db() as db:row=db.execute('SELECT * FROM evidence WHERE id=? AND job_id=? AND project_id=?',(evidence_id,job_id,job['project_id'])).fetchone()
        if not row:raise WorkbenchError('not_found',404)
        member=auth.authorize(actor,job['project_id'],'read')
        return {'id':row['id'],'summary':{'name':row['label'],**json.loads(row['scope']),'viewer_status':'unconfigured'},'allowed_actions':['download'] if member['raw_read'] else [],'asset_id':row['asset_id'] if member['raw_read'] else None}

    @app.get(API+'/projects/{project}/assets/{asset}/download')
    def asset_download(project:str,asset:str,request:Request):
        actor=user(request);auth.authorize(actor,project,'raw_trace.read')
        with store.db() as db:row=db.execute('SELECT * FROM assets WHERE id=? AND project_id=?',(asset,project)).fetchone()
        if not row or not row['available']:raise WorkbenchError('not_found',404)
        from .inputs import validate_manifest_entry
        entry=dict(asset_id=row['id'],path=row['storage_path'],sha256=row['sha256'],size=row['size'],root_id=row['root_id'],relative_path=row['relative_path'])
        # Frozen manifest carries authorization revision and identity fingerprint.
        with store.db() as db:dataset=db.execute('SELECT manifest FROM datasets WHERE id=?',(row['dataset_id'],)).fetchone()
        entries=json.loads(dataset['manifest'] or '{}').get('entries',[])
        entry=next((item for item in entries if item['asset_id']==asset),None)
        if not entry:raise WorkbenchError('source_unavailable',404)
        path=validate_manifest_entry(store,project,entry,lambda:False)
        with store.db(write=True) as db:audit(db,actor['id'],'asset.download',asset,project)
        return FileResponse(str(path),media_type='application/octet-stream',filename=row['name'],content_disposition_type='attachment')

    @app.get(API+'/admin/users')
    def users(request:Request):
        actor=user(request)
        auth.require_admin(actor)
        with store.db() as db:
            rows=db.execute('SELECT id,username,enabled,admin,must_change,revision FROM users ORDER BY username').fetchall()
        return {'items':[dict(row) for row in rows],'next_cursor':None}

    @app.post(API+'/admin/users')
    async def user_create(request:Request):
        actor=user(request,True);value=await body(request,('username','password','admin'),('username','password'))
        return await run_in_threadpool(auth.create_user,**value,must_change=True,actor=actor)

    @app.post(API+'/admin/users/{account}/admin')
    async def user_admin(account:str,request:Request):
        actor=user(request,True)
        value=await body(request,('admin','revision'),('admin','revision'))
        return await run_in_threadpool(auth.set_admin,actor,account,**value)

    @app.post(API+'/admin/users/{account}/reset')
    async def user_reset(account:str,request:Request):
        value=await body(request,('password',),('password',))
        return await run_in_threadpool(auth.reset_password,user(request,True),account,value['password'])

    @app.post(API+'/admin/users/{account}/disable')
    async def user_disable(account:str,request:Request):
        value=await body(request,('platform_successor','project_successors'))
        return auth.disable_user(user(request,True),account,**value)

    @app.get(API+'/projects/{project}/members/{member}')
    def member_get(project:str,member:str,request:Request):return auth.get_member(user(request),project,member)

    @app.put(API+'/projects/{project}/members/{member}')
    async def member_set(project:str,member:str,request:Request):
        value=await body(request,('role','raw_read','revision'),('role','raw_read','revision'))
        return auth.set_member(user(request,True),project,member,**value)

    @app.get(API+'/projects/{project}/users')
    def project_users(project:str,request:Request):
        actor=auth.require_admin(user(request))
        auth.authorize(actor,project,'read')
        with store.db() as db:rows=db.execute('SELECT id,username,enabled FROM users ORDER BY username').fetchall()
        return {'items':[dict(row) for row in rows],'next_cursor':None}

    web=Path(__file__).parent/'web'
    @app.get(API+'/templates/windows.xlsx')
    def windows_template(request:Request):
        user(request)
        return FileResponse(str(web/'codrax-windows-template.xlsx'),
                            media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                            filename='Codrax-windows-template.xlsx')
    @app.get('/')
    def index():return HTMLResponse(index_html)
    from . import report_issues

    @app.post(API+'/artifacts/{artifact_id}/issues',status_code=201)
    async def report_feedback(artifact_id:str,request:Request):
        actor,row=resource(request,'artifacts',artifact_id,'report.read',True)
        required=('revision','category','description','submitter')
        data=await body(request,(*required,'frame'),required)
        return await run_in_threadpool(report_issues.create,store,actor,row,data)

    @app.get(API+'/projects/{project}/issues')
    def issues(project:str,request:Request):
        auth.authorize(user(request),project,'report.read')
        limit,cursor=page(request)
        rows=report_issues.listing(store,project,request.query_params,limit,cursor)
        return dict(items=rows[:limit],next_cursor=next_cursor(rows,limit),
                    categories=report_issues.CATEGORIES,states=report_issues.STATES)

    @app.post(API+'/issues/{issue_id}')
    async def handle_issue(issue_id:str,request:Request):
        actor,row=resource(request,'report_issues',issue_id,'analyze',True)
        keys=('status','resolution','updated')
        data=await body(request,keys,keys)
        return await run_in_threadpool(report_issues.update,store,actor,row,data)

    @app.get('/reports/{artifact_id}')
    def report_page(artifact_id:str,request:Request):
        from html import escape
        row=linked_report(artifact_id)
        if row is None:_,row=resource(request,'artifacts',artifact_id,'report.read')
        if row['state']!='published' or row['media_type']!='text/html' or row['access']=='raw':
            raise WorkbenchError('not_found',404)
        return HTMLResponse(ui_assets['report.html'].decode().format(
            release=release,artifact=escape(row['id']),job=escape(row['job_id']),project=escape(row['project_id']),
            revision=escape(row['sha256']),categories=''.join('<option>'+escape(c)+'</option>' for c in report_issues.CATEGORIES)))
    @app.get('/help/user-guide')
    def user_guide():
        return HTMLResponse(ui_assets['user-guide.html'])
    guide_assets=guide_files(ui_assets['user-guide.html'])
    @app.get('/help/guide/{name}')
    def guide_asset(name:str):
        if name not in guide_assets:raise WorkbenchError('not_found',404)
        return FileResponse(web/'guide'/name)
    @app.get('/help/reference/{name}')
    def help_reference(name:str,request:Request):
        user(request)
        from .console_help import reference_document
        return FileResponse(reference_document(name),media_type='text/markdown; charset=utf-8',filename=name)
    @app.get('/web/{name}')
    def asset(name:str,request:Request):
        if name not in ui_assets or name.endswith('.html'):raise WorkbenchError('not_found',404)
        if request.query_params.get('v') not in (None,release):raise WorkbenchError('release_changed',409)
        return Response(ui_assets[name],media_type={'.js':'text/javascript','.css':'text/css','.svg':'image/svg+xml'}[Path(name).suffix])
    return app
