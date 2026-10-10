"""HTTP composition: authorization and admission, never analysis in a request."""
import json
import base64
import secrets
import sqlite3
import time
from threading import BoundedSemaphore
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, HTMLResponse, Response
from starlette.concurrency import run_in_threadpool
from .auth import Auth
from .contracts import API_PREFIX as API, LIMITS, MODES, TASK_KINDS, WorkbenchError, fields, public_job, request_digest, runtime_limits
from .storage import Store, audit, encode, identity


def create_app(workspace, *, hosts=('127.0.0.1:8765',), origins=('http://127.0.0.1:8765',), secure=False, scheduler=None, limits=None, assistant_model=None, version_source=None, shared_directories=None):
    store=Store(workspace).initialize(); quota=runtime_limits(limits)
    auth=Auth(store,on_revoke=scheduler.notify_revocation if scheduler else None)
    from .shared_directories import configure,public_roots,browse,require_allowed
    configure(store,shared_directories)
    app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
    from .ui_assets import load_ui
    release, index_html, ui_assets = load_ui()
    app.state.store=store;app.state.auth=auth
    assistant_capacity=BoundedSemaphore(2)
    from .version_provider import create_provider,VersionCatalog
    version_provider=create_provider(version_source,store.root) if version_source else None
    version_catalog=VersionCatalog(store,version_provider) if version_provider else None
    version_capacity=BoundedSemaphore(2)
    with store.db(write=True) as db:
        from .version_lifecycle import initialize
        initialize(db)
        if version_provider:db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('version-provider',?)",(encode(version_provider.settings),))
        else:db.execute("DELETE FROM settings WHERE key='version-provider'")
    if assistant_model is not None:
        from .assistant import validate_model_settings
        assistant_model=validate_model_settings(assistant_model)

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
            response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'self'"
        return response

    @app.exception_handler(WorkbenchError)
    async def error(request,exc):
        return JSONResponse({'error_code':exc.code,'message':exc.message,'retryable':exc.retryable,'request_id':request.state.request_id},status_code=exc.status)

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

    def resource(request,table,key,capability='read',mutation=False):
        actor=user(request,mutation)
        with store.db() as db:row=db.execute('SELECT * FROM '+table+' WHERE id=?',(key,)).fetchone()
        if not row:raise WorkbenchError('not_found',404)
        auth.authorize(actor,row['project_id'],capability)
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

    def queued(db,actor,project,kind,request,key,dataset=None):
        digest=request_digest(request)
        old=db.execute('SELECT * FROM jobs WHERE project_id=? AND creator=? AND request_key=?',(project,actor['id'],key)).fetchone()
        if old:
            if old['request_digest']!=digest:raise WorkbenchError('idempotency_conflict',409)
            return dict(old)
        from .version_lifecycle import check_job
        check_job(db,kind,request,dataset)
        job=identity('job');now=time.time()
        db.execute('INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,dataset_id,engine_request_id,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                   (job,project,actor['id'],kind,key,digest,encode(request),'queued',dataset,identity('eng') if kind=='analysis' else None,now,now))
        audit(db,actor['id'],'job.submit',job,project)
        return dict(db.execute('SELECT * FROM jobs WHERE id=?',(job,)).fetchone())

    @app.post(API+'/projects/{project}/version/{action}')
    async def version_query(project:str,action:str,request:Request):
        actor=user(request,True);auth.authorize(actor,project,'dataset.write')
        if not version_catalog:raise WorkbenchError('provider_unavailable',503)
        if action not in ('products','versions','files','summary'):raise WorkbenchError('not_found',404)
        value=await body(request,('parent_query_id','selected_id'))
        if not version_capacity.acquire(blocking=False):raise WorkbenchError('rate_limited',429,retryable=True)
        try:
            result=await run_in_threadpool(version_catalog.query,project,'lookup' if action in ('files','summary') else action,
                                          value.get('parent_query_id'),value.get('selected_id'))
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
        # Replay acknowledged submissions even after their catalog snapshots expire.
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
                item=by_id[candidate_id];identity_key=(group['side'],group['version_id'],item['id'],item['revision'])
                if identity_key in objects:raise WorkbenchError('duplicate_version_candidate')
                objects.add(identity_key);items.append(item)
            if not items:raise WorkbenchError('version_selection_unresolved',409)
            frozen.append(dict(group,items=items,snapshot_id=record['result']['snapshot_id'],
                               product_revision=source['product_revision'],version_revision=source['version_revision']))
        if len(objects)>quota['max_files'] or sum(item['size'] for group in frozen for item in group['items'])>quota['max_project_bytes']:
            raise WorkbenchError('capacity_exceeded',507)
        if any(item['size']>quota['max_upload_bytes'] for group in frozen for item in group['items']):
            raise WorkbenchError('upload_too_large',507)
        frozen_request=dict(sources=[],limits=quota,version_groups=frozen,
                            version_provider=[version_provider.settings['id'],version_provider.settings['revision']],
                            version_download_mode='on_analysis',version_import_key=key,version_selection=groups)
        from .version_units import plan_execution_units
        frozen_request['version_execution_units']=plan_execution_units(frozen)
        if version_provider.settings.get('download'):
            frozen_request['version_download_fingerprint']=request_digest(version_provider.settings['download'])
        with store.db(write=True) as db:
            old=replay_registration(db,project,actor['id'],key,groups)
            if old:return old
            from .version_lifecycle import require_import_capacity
            require_import_capacity(db,project,groups)
            dataset=identity('dataset')
            db.execute('INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES(?,?,?,?,?,?)',
                       (dataset,project,actor['id'],'registered',encode(frozen_request),time.time()))
            from .version_lifecycle import claim
            claim(db,dataset)
            audit(db,actor['id'],'version.selection_registered',dataset,project)
        return dict(id=dataset,job_id=None,status='registered')

    @app.get(API+'/version-capacity')
    def version_capacity_status(request:Request):
        user(request)
        from .version_lifecycle import snapshot
        with store.db() as db:return snapshot(db)

    @app.post(API+'/datasets/{dataset_id}/release-version',status_code=202)
    async def release_version(dataset_id:str,request:Request):
        actor,data=resource(request,'datasets',dataset_id,'dataset.write',True)
        await body(request,())
        with store.db(write=True) as db:
            data=db.execute('SELECT * FROM datasets WHERE id=?',(dataset_id,)).fetchone()
            frozen=json.loads(data['request'])
            if not frozen.get('version_groups'):raise WorkbenchError('action_unavailable',409)
            if frozen.get('version_cleanup',{}).get('status')=='released':return {'accepted':True}
            for job in db.execute("SELECT * FROM jobs WHERE status NOT IN ('completed','partial','failed','cancelled')"):
                if job['dataset_id']==dataset_id or dataset_id in json.loads(job['request']).get('dataset_ids',[]):
                    raise WorkbenchError('version_capacity_busy',409)
            frozen['version_abandoned']=True
            db.execute('UPDATE datasets SET request=? WHERE id=?',(encode(frozen),dataset_id))
            audit(db,actor['id'],'version.inputs_release_requested',dataset_id,data['project_id'])
        if scheduler:scheduler.notify_revocation()
        return {'accepted':True}

    @app.post(API+'/register',status_code=201)
    async def register(request:Request):
        if request.headers.get('origin') not in origins:raise WorkbenchError('origin_rejected',403)
        value=await body(request,('username','password'),('username','password'))
        account=await run_in_threadpool(auth.register,value['username'],value['password'],request.client.host if request.client else 'local')
        return {'user':account}

    @app.post(API+'/login')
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
                'input_limits':{key:quota[key] for key in ('max_upload_bytes','max_project_bytes','max_files')}}

    @app.get('/health')
    @app.get(API+'/status')
    def health():return {'status':'ok','release':release}

    @app.get(API+'/codrax/slots')
    def codrax_slots(request:Request):
        user(request)
        from .codrax_status import snapshot
        return snapshot(store)

    @app.post(API+'/assistant/plan')
    async def assistant_plan(request:Request):
        user(request,True)
        value=await body(request,('message','profile_id','selected_job_id','history'),('message',))
        if assistant_model is not None:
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
            context=resource_context(store,value.get('selected_job_id'))
            return await run_in_threadpool(plan,model_config,value['message'],context=context,
                                          **({'history':value['history']} if 'history' in value else {}))
        finally:assistant_capacity.release()

    @app.get(API+'/admin/resources')
    def resources(request:Request):
        auth.require_account(user(request))
        with store.db() as db:
            rows=db.execute('SELECT status,COUNT(*) AS count FROM jobs GROUP BY status').fetchall()
            active=db.execute("SELECT id,kind,status,cancel_requested FROM jobs WHERE status IN ('accepted','queued','ready','preparing','running','stopping') ORDER BY created,id LIMIT 100").fetchall()
        return {'limits':quota,'jobs':{row['status']:row['count'] for row in rows},'active_jobs':[dict(row) for row in active],'memory_measurement':'sampled_process_tree_peak'}

    @app.get(API+'/admin/health')
    def admin_health(request:Request):
        auth.require_account(user(request))
        return {'status':'ok','scheduler_started':bool(scheduler and scheduler.started),'schema':1}

    @app.post(API+'/admin/jobs/{job_id}/stop',status_code=202)
    async def operational_stop(job_id:str,request:Request):
        actor=user(request,True);auth.require_account(actor)
        value=await body(request,('reason',),('reason',))
        if not isinstance(value['reason'],str) or not 1<=len(value['reason'].strip())<=256:raise WorkbenchError('invalid_stop_reason')
        with store.db(write=True) as db:
            row=db.execute('SELECT project_id,status FROM jobs WHERE id=?',(job_id,)).fetchone()
            if not row:raise WorkbenchError('not_found',404)
            if row['status'] not in ('accepted','queued','ready','preparing','running','stopping'):raise WorkbenchError('task_not_active',409)
            db.execute('UPDATE jobs SET cancel_requested=1,updated=? WHERE id=?',(time.time(),job_id))
            audit(db,actor['id'],'admin.task_stop',job_id,row['project_id'],{'reason':value['reason'].strip()})
        if scheduler:scheduler.notify_revocation()
        return {'id':job_id,'cancel_requested':True}

    @app.get(API+'/admin/audit')
    def audit_get(request:Request):
        auth.require_account(user(request))
        try:cursor=int(request.query_params.get('cursor','0'));limit=int(request.query_params.get('limit','50'))
        except ValueError:raise WorkbenchError('invalid_pagination') from None
        if cursor<0 or not 1<=limit<=100:raise WorkbenchError('invalid_pagination')
        with store.db() as db:rows=db.execute('SELECT id,actor,project_id,action,object_id,created FROM audit WHERE id>? ORDER BY id LIMIT ?',(cursor,limit+1)).fetchall()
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

    @app.post(API+'/workspace')
    async def workspace_open(request:Request):
        actor=user(request,True)
        await body(request,())
        row=auth.ensure_workspace(actor)
        return dict(row,allowed_actions=actions(actor,row['id']))

    @app.get(API+'/datasets')
    def shared_datasets(request:Request):
        user(request);limit,cursor=page(request)
        with store.db() as db:
            rows=db.execute('SELECT id,project_id,status,error_code,created,revision,request FROM datasets WHERE (created<? OR (created=? AND id<?)) ORDER BY created DESC,id DESC LIMIT ?', (cursor[0],cursor[0],cursor[1],limit+1)).fetchall()
            from .dataset_views import public_dataset
            result=[public_dataset(db,row) for row in rows[:limit]]
        return {'items':result,'next_cursor':next_cursor(rows,limit)}

    @app.get(API+'/profiles')
    def shared_profiles(request:Request):
        user(request)
        with store.db() as db:rows=db.execute('SELECT id,project_id,name,revision FROM profiles ORDER BY name,id').fetchall()
        return {'items':[dict(row) for row in rows]}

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
        where='(j.created<? OR (j.created=? AND j.id<?))';args=[cursor[0],cursor[0],cursor[1]]
        from .job_filters import query_filter
        extra, parameters=query_filter(request.query_params)
        where+=extra;args.extend(parameters)
        if status:where+=' AND j.status=?';args.append(status)
        if query:
            match='%'+query.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%'
            where+=" AND (j.id LIKE ? ESCAPE '\\' OR u.username LIKE ? ESCAPE '\\' OR EXISTS (SELECT 1 FROM assets a WHERE a.project_id=j.project_id AND a.name LIKE ? ESCAPE '\\' AND (a.dataset_id=j.dataset_id OR a.dataset_id IN (SELECT value FROM json_each(CASE WHEN json_valid(j.request) THEN j.request ELSE '{}' END,'$.dataset_ids')))))"
            args.extend([match]*3)
        with store.db() as db:
            rows=db.execute('SELECT j.*,u.username AS creator_name FROM jobs j LEFT JOIN users u ON u.id=j.creator WHERE '+where+' ORDER BY j.created DESC,j.id DESC LIMIT ?',args+[limit+1]).fetchall()
            result=[]
            for row in rows[:limit]:
                item=public_job(row,job_actions(row,['read','analyze'],actor));item['creator_name']=row['creator_name']
                try:frozen=json.loads(row['request']);projection=json.loads(row['projection'] or '{}')
                except (ValueError,TypeError):frozen={};projection={}
                datasets=frozen.get('dataset_ids',[]) if isinstance(frozen,dict) else []
                datasets=[value for value in datasets[:100] if isinstance(value,str)] if isinstance(datasets,list) else []
                if row['dataset_id']:datasets.append(row['dataset_id'])
                item['trace_names']=[]
                if datasets:
                    names=db.execute('SELECT DISTINCT name FROM assets WHERE project_id=? AND dataset_id IN ('+','.join('?' for _ in datasets)+') ORDER BY name LIMIT 3',[row['project_id']]+datasets).fetchall()
                    item['trace_names']=[name['name'] for name in names]
                resources=projection.get('resources',{}) if isinstance(projection,dict) else {}
                elapsed=resources.get('elapsed_seconds') if isinstance(resources,dict) else None
                item['elapsed_seconds']=elapsed if isinstance(elapsed,(int,float)) and not isinstance(elapsed,bool) and 0<=elapsed<1e12 else None
                report=db.execute("SELECT id FROM artifacts WHERE job_id=? AND state='published' AND access!='raw' AND media_type='text/html' ORDER BY name,id LIMIT 1",(row['id'],)).fetchone()
                item['report_artifact_id']=report['id'] if report else None
                result.append(item)
        return {'items':result,'next_cursor':next_cursor(rows,limit)}

    @app.get(API+'/projects/{project}/roots')
    def roots(project:str,request:Request):
        auth.authorize(user(request),project,'read')
        return {'items':public_roots(store,project),'next_cursor':None}

    @app.get(API+'/projects/{project}/profiles')
    def profiles(project:str,request:Request):
        auth.authorize(user(request),project,'read')
        with store.db() as db:rows=db.execute('SELECT id,name,revision FROM profiles WHERE project_id=? OR project_id IS NULL',(project,)).fetchall()
        return {'items':[dict(row) for row in rows],'next_cursor':None}

    @app.get(API+'/projects/{project}/datasets')
    def datasets(project:str,request:Request):
        auth.authorize(user(request),project,'read');limit,cursor=page(request)
        with store.db() as db:
            rows=db.execute('SELECT id,project_id,status,error_code,created,revision,request FROM datasets WHERE project_id=? AND (created<? OR (created=? AND id<?)) ORDER BY created DESC,id DESC LIMIT ?',(project,cursor[0],cursor[0],cursor[1],limit+1)).fetchall()
            from .dataset_views import public_dataset
            result=[public_dataset(db,row) for row in rows[:limit]]
        return {'items':result,'next_cursor':next_cursor(rows,limit)}

    @app.post(API+'/projects/{project}/datasets',status_code=202)
    async def dataset_create(project:str,request:Request):
        actor=user(request,True);auth.authorize(actor,project,'dataset.write')
        value=await body(request,('sources',),('sources',))
        if not isinstance(value['sources'],list) or not 1<=len(value['sources'])<=quota['max_files']:raise WorkbenchError('invalid_sources')
        with store.db(write=True) as db:
            for source in value['sources']:
                fields(source,('root_id','relative_path','side','kind'),('root_id','relative_path'))
                if not isinstance(source['root_id'],str) or not source['root_id']:raise WorkbenchError('invalid_source_id')
                if not isinstance(source['relative_path'],str):raise WorkbenchError('invalid_path')
                from .inputs import relative_parts
                relative_parts(source['relative_path'])
                require_allowed(db,source['root_id'])
                if not db.execute('SELECT 1 FROM import_roots WHERE id=? AND project_id=?',(source['root_id'],project)).fetchone():raise WorkbenchError('not_found',404)
            dataset=identity('data');now=time.time()
            db.execute('INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES(?,?,?,?,?,?)',(dataset,project,actor['id'],'accepted',encode(value),now))
            job=queued(db,actor,project,'prepare',{},identity('request'),dataset)
        return {'id':dataset,'status':'accepted','job':public_job(job)}

    @app.post(API+'/projects/{project}/uploads',status_code=202)
    async def upload(project:str,request:Request):
        actor=user(request,True);auth.authorize(actor,project,'dataset.write')
        from .inputs import UploadSink,validate_portal_upload_type
        name=request.query_params.get('name','upload');kind=request.query_params.get('kind','trace')
        validate_portal_upload_type(name,kind)
        sink=UploadSink(store,project,actor['id'],name,request.query_params.get('side','target'),kind,quota)
        try:
            async for part in request.stream():
                auth.authorize(user(request),project,'dataset.write');await run_in_threadpool(sink.write,part)
            result=await run_in_threadpool(sink.finish)
        except BaseException:sink.abort();raise
        with store.db(write=True) as db:job=queued(db,actor,project,'prepare',{},identity('request'),result['id'])
        return dict(result,job=public_job(job))

    @app.get(API+'/projects/{project}/jobs')
    def jobs(project:str,request:Request):
        actor=user(request);allowed=actions(actor,project);limit,cursor=page(request)
        with store.db() as db:rows=db.execute('SELECT * FROM jobs WHERE project_id=? AND (created<? OR (created=? AND id<?)) ORDER BY created DESC,id DESC LIMIT ?',(project,cursor[0],cursor[0],cursor[1],limit+1)).fetchall()
        return {'items':[public_job(row,job_actions(row,allowed,actor)) for row in rows[:limit]],'next_cursor':next_cursor(rows,limit)}

    def job_actions(row,allowed,actor):
        if 'analyze' not in allowed:return []
        from .version_lifecycle import version_datasets
        with store.db() as db:
            try:version_datasets(db,row['kind'],json.loads(row['request']),row['dataset_id'])
            except WorkbenchError:return []
        if row['status'] in ('accepted','queued','ready','preparing','running'):
            return [] if row['cancel_requested'] else ['cancel']
        if row['status'] in ('failed','cancelled','recovery_required'):
            return ['rerun'] if row['error_code']=='analysis_engine_changed' else ['resume','rerun']
        if row['status'] in ('completed','partial'):return ['rerun']
        return []

    @app.post(API+'/projects/{project}/jobs',status_code=202)
    async def submit(project:str,request:Request):
        actor=user(request,True);auth.authorize(actor,project,'task.submit')
        value=await body(request,('request_key','dataset_ids','profile_id','kind','mode','windows','history_ids','application_name','frame_platform'),('request_key','dataset_ids','profile_id','kind'))
        if value.get('frame_platform','all') not in ('all','aosp','harmony'):raise WorkbenchError('invalid_frame_platform')
        if value['kind'] not in TASK_KINDS or value.get('mode','frame_duration') not in MODES:raise WorkbenchError('invalid_analysis_kind')
        if value['kind']=='startup':value.pop('mode',None)
        if not isinstance(value['request_key'],str) or not 1<=len(value['request_key'])<=128:raise WorkbenchError('invalid_request_key')
        if not isinstance(value['dataset_ids'],list) or not value['dataset_ids'] or len(value['dataset_ids'])>100:raise WorkbenchError('invalid_datasets')
        if any(not isinstance(item,str) or not item for item in value['dataset_ids']):raise WorkbenchError('invalid_datasets')
        if len(set(value['dataset_ids']))!=len(value['dataset_ids']):raise WorkbenchError('invalid_datasets')
        if not isinstance(value['profile_id'],str) or not value['profile_id']:raise WorkbenchError('invalid_profile')
        if not isinstance(value.get('history_ids',[]),list) or len(value.get('history_ids',[]))>100:raise WorkbenchError('invalid_history_selection')
        if any(not isinstance(item,str) or not item for item in value.get('history_ids',[])):raise WorkbenchError('invalid_history_selection')
        if not isinstance(value.get('windows',[]),list) or len(value.get('windows',[]))>quota['max_files']:raise WorkbenchError('invalid_windows')
        for window in value.get('windows',[]):
            fields(window,('asset_id','start_ms','end_ms','application_name','test_case_name','operation_name','row','unit','clock_domain'),('asset_id','start_ms','end_ms','application_name'))
            if not isinstance(window['asset_id'],str):raise WorkbenchError('invalid_windows')
        if value.get('windows'):
            from ..vnext.window_inputs import validate_window_rows
            try:normalized=validate_window_rows([dict(window,trace=window['asset_id']) for window in value['windows']])
            except ValueError:raise WorkbenchError('invalid_windows') from None
            value['windows']=[dict(asset_id=original['asset_id'],**{key:item for key,item in row.items() if key not in ('trace','trace_url','asset_id')}) for original,row in zip(value['windows'],normalized)]
        with store.db(write=True) as db:
            profile=db.execute('SELECT * FROM profiles WHERE id=? AND (project_id=? OR project_id IS NULL)',(value['profile_id'],project)).fetchone()
            if not profile:raise WorkbenchError('not_found',404)
            from .default_codrax import require_default_tool
            require_default_tool(db,profile)
            frozen=dict(value);key=frozen.pop('request_key');frozen['configuration']=json.loads(profile['config']);frozen['profile_revision']=profile['revision']
            old=db.execute('SELECT * FROM jobs WHERE project_id=? AND creator=? AND request_key=?',(project,actor['id'],key)).fetchone()
            if old and old['request_digest']==request_digest(frozen):
                return public_job(old,job_actions(old,actions(actor,project),actor))
            for dataset in value['dataset_ids']:
                if not db.execute('SELECT 1 FROM datasets WHERE id=? AND project_id=?',(dataset,project)).fetchone():raise WorkbenchError('not_found',404)
                data=db.execute('SELECT status,request,error_code FROM datasets WHERE id=?',(dataset,)).fetchone()
                dataset_request=json.loads(data['request'])
                from .version_registration import is_deferred_version
                deferred=is_deferred_version(dataset_request)
                if dataset_request.get('version_groups') and not deferred and (data['status']!='ready' or data['error_code']):
                    raise WorkbenchError('version_data_not_ready',409)
                if dataset_request.get('version_groups') and not deferred and not db.execute("SELECT 1 FROM jobs WHERE dataset_id=? AND kind='prepare' AND status='completed' AND cancel_requested=0",(dataset,)).fetchone():
                    raise WorkbenchError('version_data_not_ready',409)
            for prior in value.get('history_ids',[]):
                if not db.execute("SELECT 1 FROM jobs WHERE id=? AND project_id=? AND status IN ('completed','partial')",(prior,project)).fetchone():raise WorkbenchError('not_found',404)
            job=queued(db,actor,project,'analysis',frozen,key)
        return public_job(job,job_actions(job,actions(actor,project),actor))

    @app.get(API+'/jobs/{job_id}')
    def job_get(job_id:str,request:Request):
        actor,row=resource(request,'jobs',job_id)
        result=public_job(row,job_actions(row,actions(actor,row['project_id']),actor))
        projection=json.loads(row['projection'] or '{}')
        if row['kind']=='analysis' and row['status'] in ('failed','partial') and not projection.get('analysis_error_code'):
            # Older jobs did not persist the engine's failure classification.
            # Read-only compatibility projection leaves their judgments intact.
            from .worker import execution_workspace,analysis_failure_summary
            from ..vnext import tasks
            workspace=execution_workspace(store,row)
            engine_status=tasks.lookup_task(workspace,row['engine_request_id']) if row['engine_request_id'] else None
            if engine_status:projection.update(analysis_failure_summary(workspace,engine_status))
        result['progress'].update({k:v for k,v in projection.items() if k in ('checked_at','frozen_entries','input_error_count')})
        numeric=('rss_bytes','peak_rss_bytes','cpu_seconds','output_bytes','elapsed_seconds','global_tree_rss_bytes','disk_free_bytes','memory_budget_bytes')
        result['progress']['resources']={key:value for key,value in projection.get('resources',{}).items() if key in numeric}
        result['progress']['stage_resources']={phase:{key:value for key,value in values.items() if key in ('peak_rss_bytes','sampled_seconds','cpu_seconds')} for phase,values in projection.get('stage_resources',{}).items()}
        result['analysis_diagnostic']={key:value for key,value in projection.items()
                                      if key in ('analysis_error_code','analysis_coverage','resource_limit_kind','memory_budget_bytes','memory_observed_bytes','time_budget_seconds','time_observed_seconds')}
        # Bounded service history: no worker paths, command lines or engine owners.
        with store.db() as db:
            attempts=db.execute('SELECT number,phase,status,started,finished,reason FROM attempts WHERE job_id=? ORDER BY number DESC LIMIT 21',(job_id,)).fetchall()
        result['attempts']=[dict(item) for item in attempts[:20]]
        result['attempts_truncated']=len(attempts)>20
        return result

    @app.post(API+'/jobs/{job_id}/{action}',status_code=202)
    async def job_action(job_id:str,action:str,request:Request):
        actor,row=resource(request,'jobs',job_id,'task.submit',True)
        if action not in job_actions(row,actions(actor,row['project_id']),actor):raise WorkbenchError('action_unavailable',409)
        rerun=await body(request,('request_key',),('request_key',)) if action=='rerun' else None
        if rerun and (not isinstance(rerun['request_key'],str) or not 1<=len(rerun['request_key'])<=128):raise WorkbenchError('invalid_request_key')
        with store.db(write=True) as db:
            current=db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
            if current['status']!=row['status']:raise WorkbenchError('state_conflict',409)
            if action=='rerun':result=queued(db,actor,row['project_id'],row['kind'],json.loads(row['request']),rerun['request_key'],row['dataset_id'])
            elif action=='cancel':
                db.execute('UPDATE jobs SET cancel_requested=1,updated=? WHERE id=?',(time.time(),job_id));result=dict(current)
            else:
                from .version_lifecycle import check_job
                check_job(db,row['kind'],json.loads(row['request']),row['dataset_id'],ignore_job=job_id)
                projection=json.loads(row['projection'] or '{}');projection['resume_actor']=actor['id']
                db.execute("UPDATE jobs SET status='queued',cancel_requested=0,explicit_resume=1,projection=?,updated=? WHERE id=?",(encode(projection),time.time(),job_id));result=dict(current)
            audit(db,actor['id'],'job.'+action,job_id,row['project_id'])
        if scheduler:scheduler.notify_revocation()
        return {'id':result['id'],'accepted':True}

    @app.get(API+'/jobs/{job_id}/artifacts')
    def artifacts(job_id:str,request:Request):
        actor,row=resource(request,'jobs',job_id,'report.read')
        member=auth.authorize(actor,row['project_id'],'read')
        with store.db() as db:rows=db.execute("SELECT id,name,media_type,access FROM artifacts WHERE job_id=? AND state='published'",(job_id,)).fetchall()
        from .artifacts import public_artifact
        return {'items':[dict(r,allowed_actions=['download']+(['online'] if r['media_type']=='text/html' else [])) for r in rows if public_artifact(row,r) and (r['access']!='raw' or member['raw_read'])],'next_cursor':None}

    @app.get(API+'/artifacts/{artifact_id}/{operation}')
    def artifact_get(artifact_id:str,operation:str,request:Request):
        actor,row=resource(request,'artifacts',artifact_id,'report.read')
        from .artifacts import artifact_response
        if row['access']=='raw':auth.authorize(actor,row['project_id'],'raw_trace.read')
        with store.db(write=True) as db:audit(db,actor['id'],'artifact.'+operation,artifact_id,row['project_id'])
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
        auth.require_account(actor)
        with store.db() as db:
            rows=db.execute('SELECT id,username,enabled,admin,must_change,revision FROM users ORDER BY username LIMIT 100').fetchall()
        return {'items':[dict(row) for row in rows],'next_cursor':None}

    @app.post(API+'/admin/users')
    async def user_create(request:Request):
        actor=user(request,True);value=await body(request,('username','password','admin'),('username','password'))
        return await run_in_threadpool(auth.create_user,**value,must_change=True,actor=actor)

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
        auth.authorize(user(request),project,'read')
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
    @app.get('/web/{name}')
    def asset(name:str,request:Request):
        if name not in ('app.js','style.css'):raise WorkbenchError('not_found',404)
        if request.query_params.get('v') not in (None,release):raise WorkbenchError('release_changed',409)
        return Response(ui_assets[name],media_type='text/javascript' if name=='app.js' else 'text/css')
    return app
