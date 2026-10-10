import json
import pytest
from fastapi.testclient import TestClient
from perfsage.workbench.app import create_app
from perfsage.workbench.cli import basic_profile
from perfsage.workbench.storage import Store


@pytest.fixture
def service(tmp_path):
    app=create_app(tmp_path,hosts=('testserver',),origins=('http://testserver',))
    auth=app.state.auth
    admin=auth.create_user('admin','synthetic-password-1234',admin=True)
    analyst=auth.create_user('analyst','synthetic-password-1234',actor=admin)
    outsider=auth.create_user('outsider','synthetic-password-1234',actor=admin)
    project=auth.create_project(admin,'synthetic project',analyst['id'])
    basic_profile(app.state.store)
    client=TestClient(app)
    response=client.post('/api/workbench/v1/login',json={'username':'analyst','password':'synthetic-password-1234'},headers={'Origin':'http://testserver'})
    assert response.status_code==200
    headers={'Origin':'http://testserver','X-CSRF-Token':response.json()['csrf']}
    return app,client,headers,project,outsider


@pytest.mark.parametrize('name,kind,code',[
    ('windows.xlsx','trace','excel_selected_as_trace'),
    ('WINDOWS.XLSX','trace','excel_selected_as_trace'),
    ('capture.ftrace','windows','non_excel_selected_as_windows'),
    ('capture.zip','windows','non_excel_selected_as_windows')])
def test_upload_type_mismatch_rejected_without_creating_data_or_job(service,name,kind,code):
    app,client,headers,project,_=service
    with app.state.store.db() as db:
        before=[db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0]
                for table in ('assets','datasets','jobs')]
    response=client.post('/api/workbench/v1/projects/'+project['id']+'/uploads',
        params={'name':name,'kind':kind},content=b'must not persist',headers=headers)
    assert response.status_code==422 and response.json()['error_code']==code
    with app.state.store.db() as db:
        assert before==[db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0]
                        for table in ('assets','datasets','jobs')]
    assert not list(app.state.store.project_dir(project['id']).glob('uploads/*'))


def test_page_release_and_optional_session_probe(service):
    app,client,headers,_,_=service
    release=client.get('/health').json()['release']
    assert client.get('/api/workbench/v1/status').json()['release']==release
    page=client.get('/')
    assert 'content="'+release+'"' in page.text
    assert '/web/app.js?v='+release in page.text
    assert '/web/style.css?v='+release in page.text
    assert client.get('/web/app.js?v='+release).headers['x-workbench-release']==release
    assert client.get('/web/app.js?v=obsolete').status_code==409
    assert client.get('/api/workbench/v1/bootstrap').json()['user']['username']=='analyst'
    before=client.get('/api/workbench/v1/projects').json()
    response=client.post('/api/workbench/v1/projects',headers=dict(headers,**{'X-Workbench-Release':'obsolete'}),json={'name':'must not create'})
    assert response.status_code==409 and response.json()['error_code']=='release_changed'
    assert response.headers['x-workbench-release']==release
    assert client.get('/api/workbench/v1/projects').json()==before
    client.cookies.clear()
    assert client.get('/api/workbench/v1/bootstrap').json()=={'user':None,'csrf':''}
    assert client.get('/api/workbench/v1/session').status_code==401
    assert client.get('/api/workbench/v1/jobs').status_code==401


@pytest.mark.parametrize('platform',['all','aosp','harmony'])
def test_analysis_platform_is_frozen_and_validated(service,platform):
    app,client,headers,project,_=service
    base='/api/workbench/v1/projects/'+project['id']
    uploaded=client.post(base+'/uploads?name=sample.ftrace',content=b'synthetic',headers=headers).json()
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    request=dict(request_key='platform',dataset_ids=[uploaded['id']],profile_id=profile,kind='trace',frame_platform=platform)
    response=client.post(base+'/jobs',json=request,headers=headers)
    assert response.status_code==202
    with app.state.store.db() as db:
        frozen=json.loads(db.execute('SELECT request FROM jobs WHERE id=?',(response.json()['id'],)).fetchone()[0])
    assert frozen['frame_platform']==platform
    request['frame_platform']='invalid'
    rejected=client.post(base+'/jobs',json=request,headers=headers)
    assert rejected.status_code==422 and rejected.json()['error_code']=='invalid_frame_platform'


def test_ui_is_frozen_until_restart(tmp_path,monkeypatch):
    from perfsage.workbench import ui_assets
    root=tmp_path/'package';web=root/'web';web.mkdir(parents=True)
    (root/'app.py').write_text('old backend')
    (web/'index.html').write_text('<head></head><script src="/web/app.js"></script>')
    (web/'app.js').write_text('old script');(web/'style.css').write_text('old css')
    monkeypatch.setattr(ui_assets,'__file__',str(root/'ui_assets.py'))
    release,html,assets=ui_assets.load_ui()
    (web/'app.js').write_text('new script')
    assert assets['app.js']==b'old script' and '?v='+release in html
    assert ui_assets.load_ui()[0]!=release


def test_security_and_resource_identity(service):
    app,client,headers,project,outsider=service
    assert client.get('/',headers={'Host':'evil.example'}).status_code==400
    assert client.post('/api/workbench/v1/logout').status_code==403
    assert client.get('/api/workbench/v1/projects/other/jobs').status_code==404
    result=client.get('/api/workbench/v1/projects').json()['items']
    assert len(result)==1 and result[0]['id']==project['id']
    assert 'analyze' in result[0]['allowed_actions']
    assert client.get('/api/workbench/v1/admin/users').status_code==200
    assert 'HttpOnly' in client.post('/api/workbench/v1/login',json={'username':'analyst','password':'synthetic-password-1234'},headers={'Origin':'http://testserver'}).headers['set-cookie']


def test_assistant_resource_context_does_not_include_private_configuration(service):
    from perfsage.workbench.assistant_actions import resource_context
    app,client,headers,project,_=service
    with app.state.store.db(write=True) as db:
        db.execute('UPDATE profiles SET config=?', (json.dumps({'api_key':'private-model-key'}),))
        db.execute('INSERT INTO import_roots(id,project_id,path,label) VALUES(?,?,?,?)', ('root-synthetic',project['id'],'/private/source','shared'))
    context=resource_context(app.state.store)
    text=json.dumps(context)
    assert 'private-model-key' not in text and '/private/source' not in text
    assert context['roots']==[{'id':'root-synthetic','label':'shared'}]
    profile=context['profiles'][0]['id']
    response=client.post('/api/workbench/v1/assistant/plan',headers=headers,json={'message':'查看这个任务','profile_id':profile,'selected_job_id':'not-a-job'})
    assert response.status_code==422 and response.json()['error_code']=='invalid_assistant_context'


def test_assistant_chat_history_does_not_execute_tasks(service,monkeypatch):
    app,client,headers,_,_=service
    from perfsage.workbench import assistant
    seen=[]
    def planner(config,message,context=None,history=None):
        seen.append(history);return {'source':'model','plan':{'action':'chat','reply':'你好'}}
    monkeypatch.setattr(assistant,'plan',planner)
    history=[{'role':'user','content':'我有Excel'}]
    profile=client.get('/api/workbench/v1/profiles').json()['items'][0]['id']
    response=client.post('/api/workbench/v1/assistant/plan',headers=headers,
        json={'message':'怎么接入？','profile_id':profile,'history':history})
    assert response.status_code==200 and response.json()['plan']['action']=='chat'
    assert seen==[history]
    with app.state.store.db() as db:assert db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]==0


def test_assistant_plans_do_not_execute_tasks_and_require_session(service,monkeypatch):
    app,client,headers,project,_=service
    profile=client.get('/api/workbench/v1/profiles').json()['items'][0]['id']
    payload={'message':'show running tasks','profile_id':profile}
    assert client.post('/api/workbench/v1/assistant/plan',json=payload).status_code==403
    result=client.post('/api/workbench/v1/assistant/plan',json=payload,headers=headers)
    assert result.json()['source']=='builtin'
    from perfsage.workbench import assistant
    monkeypatch.setattr(assistant,'plan',lambda *args,**kwargs:{'source':'model','plan':{'action':'jobs','status':'running'}})
    assert client.post('/api/workbench/v1/assistant/plan',json=payload,headers=headers).json()['plan']['action']=='jobs'
    with app.state.store.db() as db:assert db.execute('SELECT count(*) FROM jobs').fetchone()[0]==0


def test_assistant_server_file_overrides_profile_without_database_mutation(tmp_path,monkeypatch):
    from perfsage.workbench import assistant
    app=create_app(tmp_path,hosts=('testserver',),origins=('http://testserver',),assistant_model={'enabled':False})
    app.state.auth.create_user('operator','synthetic-password-1234')
    client=TestClient(app)
    session=client.post('/api/workbench/v1/login',json={'username':'operator','password':'synthetic-password-1234'},headers={'Origin':'http://testserver'}).json()
    headers={'Origin':'http://testserver','X-CSRF-Token':session['csrf']}
    seen=[]
    def planner(config,message,context=None):
        seen.append(config)
        assert context is not None and 'jobs' in context
        return {'source':'builtin','plan':{'action':'jobs'}}
    monkeypatch.setattr(assistant,'plan',planner)
    for payload in ({'message':'show tasks'},{'message':'show tasks','profile_id':'ignored-profile'}):
        assert client.post('/api/workbench/v1/assistant/plan',json=payload,headers=headers).status_code==200
    assert seen==[{'llm':{'enabled':False}}]*2
    with app.state.store.db() as db:
        assert db.execute('SELECT count(*) FROM profiles').fetchone()[0]==0
        assert db.execute('SELECT count(*) FROM jobs').fetchone()[0]==0


def test_input_limits_are_effective_server_configuration(service):
    app,client,headers,project,_=service
    assert client.get('/api/workbench/v1/capabilities').json()['input_limits']=={
        'max_upload_bytes':1024**3,'max_project_bytes':2*1024**3,'max_files':10000}
    limited=create_app(app.state.store.root,hosts=('testserver',),origins=('http://testserver',),limits={'max_upload_bytes':7})
    custom=TestClient(limited)
    login=custom.post('/api/workbench/v1/login',json={'username':'analyst','password':'synthetic-password-1234'},headers={'Origin':'http://testserver'}).json()
    headers={'Origin':'http://testserver','X-CSRF-Token':login['csrf']}
    assert custom.get('/api/workbench/v1/capabilities').json()['input_limits']['max_upload_bytes']==7
    response=custom.post('/api/workbench/v1/projects/'+project['id']+'/uploads?name=too-big.ftrace',content=b'12345678',headers=headers)
    assert response.json()['error_code']=='upload_too_large'
    with app.state.store.db() as db:assert db.execute('SELECT count(*) FROM assets').fetchone()[0]==0


def test_upload_and_admission_do_not_execute(service,monkeypatch):
    app,client,headers,project,_=service
    from perfsage.workbench import inputs
    monkeypatch.setattr(inputs,'prepare_dataset',lambda *a:pytest.fail('HTTP must not prepare inputs'))
    base='/api/workbench/v1/projects/'+project['id']
    response=client.post(base+'/uploads?name=sample.trace',content=b'synthetic',headers=headers)
    assert response.status_code==202
    dataset=response.json()['id']
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    request={'request_key':'stable','dataset_ids':[dataset],'profile_id':profile,'kind':'trace','mode':'frame_duration'}
    first=client.post(base+'/jobs',json=request,headers=headers)
    assert first.status_code==202
    assert client.post(base+'/jobs',json=request,headers=headers).json()['id']==first.json()['id']
    assert client.post(base+'/jobs',json=dict(request,mode='present_fence'),headers=headers).status_code==409
    assert client.post(base+'/jobs',json=dict(request,command='arbitrary'),headers=headers).status_code==422
    assert client.post(base+'/jobs',json=dict(request,dataset_ids=['another-project']),headers=headers).status_code==404
    job=client.get('/api/workbench/v1/jobs/'+first.json()['id']).json()
    assert job['status']=='queued' and 'cancel' in job['allowed_actions']
    assert 'engine_run_id' not in job and 'configuration' not in job and 'path' not in json.dumps(job)
    assert client.post('/api/workbench/v1/jobs/'+job['id']+'/cancel',headers=headers).status_code==202


def test_required_default_codrax_admission_and_frozen_configuration(service,tmp_path):
    from perfsage.workbench.default_codrax import connect_defaults
    app,client,headers,project,_=service
    base='/api/workbench/v1/projects/'+project['id']
    uploaded=client.post(base+'/uploads?name=synthetic.ftrace',content=b'synthetic',headers=headers).json()
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    request=dict(request_key='codrax-default',dataset_ids=[uploaded['id']],profile_id=profile,kind='trace')
    connect_defaults(app.state.store,lambda name:None)
    rejected=client.post(base+'/jobs',json=request,headers=headers)
    assert rejected.status_code==503 and rejected.json()['error_code']=='codrax_unavailable'
    assert client.get(base+'/jobs').status_code==200
    tool=tmp_path/'codrax';tool.write_text('synthetic, never invoked')
    connect_defaults(app.state.store,lambda name:str(tool))
    accepted=client.post(base+'/jobs',json=request,headers=headers)
    assert accepted.status_code==202
    with app.state.store.db() as db:
        frozen=json.loads(db.execute('SELECT request FROM jobs WHERE id=?',(accepted.json()['id'],)).fetchone()[0])
    assert frozen['configuration']['codrax']['enabled']
    assert frozen['configuration']['codrax']['executables'][0]['path']==str(tool.resolve())


@pytest.mark.parametrize('status',['accepted','queued','ready','preparing','running'])
def test_cancel_is_available_throughout_input_and_analysis_lifecycle(service,status):
    app,client,headers,project,_=service
    base='/api/workbench/v1/projects/'+project['id']
    uploaded=client.post(base+'/uploads?name=synthetic.trace',content=b'synthetic',headers=headers).json()
    job_id=uploaded['job']['id']
    with app.state.store.db(write=True) as db:
        db.execute('UPDATE jobs SET status=? WHERE id=?',(status,job_id))
    endpoint='/api/workbench/v1/jobs/'+job_id
    assert client.get(endpoint).json()['allowed_actions']==['cancel']
    assert client.post(endpoint+'/cancel',headers=headers).status_code==202
    result=client.get(endpoint).json()
    assert result['status']==status and result['cancel_requested']
    assert result['allowed_actions']==[]
    assert client.post(endpoint+'/resume',headers=headers).status_code==409


def test_preparing_task_operator_stop_and_bounded_attempt_history(service):
    app,client,headers,project,_=service
    base='/api/workbench/v1/projects/'+project['id']
    job_id=client.post(base+'/uploads?name=synthetic.trace',content=b'synthetic',headers=headers).json()['job']['id']
    with app.state.store.db(write=True) as db:
        db.execute("UPDATE jobs SET status='preparing' WHERE id=?",(job_id,))
        for number in range(1,23):
            db.execute('INSERT INTO attempts(id,job_id,number,status,started,finished,phase,reason,pid,start_identity) VALUES(?,?,?,?,?,?,?,?,?,?)',
                       ('attempt-'+str(number),job_id,number,'failed',number,number+.5,'prepare','worker_lost',123,'private-process-identity'))
    detail=client.get('/api/workbench/v1/jobs/'+job_id).json()
    assert [item['number'] for item in detail['attempts']]==list(range(22,2,-1))
    assert detail['attempts_truncated'] and 'private-process-identity' not in json.dumps(detail)
    assert set(detail['attempts'][0])=={'number','phase','status','started','finished','reason'}
    login=client.post('/api/workbench/v1/login',json={'username':'admin','password':'synthetic-password-1234'},headers={'Origin':'http://testserver'}).json()
    headers={'Origin':'http://testserver','X-CSRF-Token':login['csrf']}
    assert job_id in [item['id'] for item in client.get('/api/workbench/v1/admin/resources').json()['active_jobs']]
    assert client.post('/api/workbench/v1/admin/jobs/'+job_id+'/stop',json={'reason':'test preparation stop'},headers=headers).status_code==202


@pytest.mark.parametrize('status',['completed','partial','failed','cancelled','recovery_required'])
def test_rerun_keeps_original_result_and_frozen_request_with_new_identity(service,status):
    app,client,headers,project,_=service
    base='/api/workbench/v1/projects/'+project['id']
    dataset=client.post(base+'/uploads?name=synthetic.trace',content=b'synthetic',headers=headers).json()['id']
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    original=client.post(base+'/jobs',json={'request_key':'original','dataset_ids':[dataset],'profile_id':profile,'kind':'trace'},headers=headers).json()['id']
    with app.state.store.db(write=True) as db:
        db.execute('UPDATE jobs SET status=?,engine_run_id=?,attempt=2 WHERE id=?',(status,'original-engine-run',original))
        before=dict(db.execute('SELECT * FROM jobs WHERE id=?',(original,)).fetchone())
    endpoint='/api/workbench/v1/jobs/'+original+'/rerun'
    response=client.post(endpoint,json={'request_key':'one-new-run'},headers=headers)
    assert response.status_code==202
    new_id=response.json()['id']
    assert client.post(endpoint,json={'request_key':'one-new-run'},headers=headers).json()['id']==new_id
    with app.state.store.db() as db:
        after=dict(db.execute('SELECT * FROM jobs WHERE id=?',(original,)).fetchone())
        rerun=dict(db.execute('SELECT * FROM jobs WHERE id=?',(new_id,)).fetchone())
    assert before==after
    assert new_id!=original and rerun['engine_request_id']!=before['engine_request_id']
    assert rerun['request']==before['request'] and rerun['engine_run_id'] is None
    assert rerun['status']=='queued' and rerun['attempt']==0 and not rerun['explicit_resume']


def test_paginated_projection_never_exposes_paths(service):
    app,client,headers,project,_=service
    base='/api/workbench/v1/projects/'+project['id']
    for name in ('a','b'):
        assert client.post(base+'/uploads?name='+name,content=b'synthetic',headers=headers).status_code==202
    result=client.get(base+'/datasets?limit=1').json()
    assert len(result['items'])==1 and result['next_cursor']
    assert 'storage_path' not in json.dumps(result)
    assert client.get(base+'/datasets?limit=100000').status_code==422


def test_json_id_types_are_rejected_before_sql_or_queue(service):
    app,client,headers,project,_=service
    base='/api/workbench/v1/projects/'+project['id']
    uploaded=client.post(base+'/uploads?name=input.ftrace',content=b'synthetic',headers=headers).json()
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    request=dict(request_key='invalid-identity',dataset_ids=[uploaded['id']],profile_id=profile,kind='trace')
    for change in (dict(profile_id={}),dict(dataset_ids=[{}]),dict(dataset_ids=[uploaded['id'],uploaded['id']]),dict(history_ids=[[]])):
        response=client.post(base+'/jobs',json=dict(request,**change),headers=headers)
        assert response.status_code==422
        assert response.json()['request_id']
    response=client.post(base+'/datasets',json={'sources':[{'root_id':{},'relative_path':'.'}]},headers=headers)
    assert response.status_code==422
    with app.state.store.db() as db:assert db.execute("SELECT count(*) FROM jobs WHERE kind='analysis'").fetchone()[0]==0


def test_all_logged_in_accounts_can_read_and_stop_shared_tasks(service):
    app,client,headers,project,_=service
    base='/api/workbench/v1/projects/'+project['id']
    uploaded=client.post(base+'/uploads?name=input.ftrace',content=b'synthetic',headers=headers).json()
    job=uploaded['job']['id']
    assert client.post('/api/workbench/v1/admin/jobs/'+job+'/stop',json={'reason':'synthetic capacity test'},headers=headers).status_code==202
    login=client.post('/api/workbench/v1/login',json={'username':'admin','password':'synthetic-password-1234'},headers={'Origin':'http://testserver'}).json()
    operator_headers={'Origin':'http://testserver','X-CSRF-Token':login['csrf']}
    assert client.get('/api/workbench/v1/projects').json()['items'][0]['id']==project['id']
    assert client.get('/api/workbench/v1/jobs/'+job).status_code==200
    assert client.get('/api/workbench/v1/jobs/'+job+'/artifacts').status_code==200
    assert client.get('/api/workbench/v1/admin/health').json()['schema']==1
    resources=client.get('/api/workbench/v1/admin/resources').json()
    assert resources['active_jobs'][0]['id']==job
    assert set(resources['active_jobs'][0])=={'id','kind','status','cancel_requested'}
    assert client.post('/api/workbench/v1/admin/jobs/'+job+'/stop',json={'reason':''},headers=operator_headers).status_code==422
    response=client.post('/api/workbench/v1/admin/jobs/'+job+'/stop',json={'reason':'synthetic capacity test'},headers=operator_headers)
    assert response.status_code==202 and response.json()=={'id':job,'cancel_requested':True}
    assert client.get('/api/workbench/v1/jobs/'+job).status_code==200
    with app.state.store.db() as db:
        assert db.execute('SELECT cancel_requested FROM jobs WHERE id=?',(job,)).fetchone()[0]==1
        assert json.loads(db.execute("SELECT details FROM audit WHERE action='admin.task_stop'").fetchone()[0])['reason']=='synthetic capacity test'


def test_engine_changed_job_requires_new_task(service):
    app,client,headers,project,_=service
    base='/api/workbench/v1/projects/'+project['id']
    uploaded=client.post(base+'/uploads?name=input.ftrace',content=b'synthetic',headers=headers).json()
    job_id=uploaded['job']['id']
    with app.state.store.db(write=True) as db:
        db.execute("UPDATE jobs SET kind='analysis',request=?,status='failed',error_code='analysis_engine_changed' WHERE id=?",
                   (json.dumps({'dataset_ids':[uploaded['id']],'kind':'trace'}),job_id))
    endpoint='/api/workbench/v1/jobs/'+job_id
    detail=client.get(endpoint).json()
    assert detail['error_code']=='analysis_engine_changed'
    assert detail['allowed_actions']==['rerun']
    assert client.post(endpoint+'/resume',headers=headers).status_code==409
    result=client.post(endpoint+'/rerun',json={'request_key':'new-engine-run'},headers=headers)
    assert result.status_code==202 and result.json()['id']!=job_id


def test_non_creator_can_cancel_resume_and_rerun_with_own_audit_identity(service):
    app,client,headers,project,outsider=service
    base='/api/workbench/v1/projects/'+project['id']
    uploaded=client.post(base+'/uploads?name=input.ftrace',content=b'synthetic',headers=headers).json()
    job_id=uploaded['job']['id']
    with app.state.store.db() as db:original=dict(db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone())
    login=client.post('/api/workbench/v1/login',json={'username':'outsider','password':'synthetic-password-1234'},headers={'Origin':'http://testserver'}).json()
    headers={'Origin':'http://testserver','X-CSRF-Token':login['csrf']}
    endpoint='/api/workbench/v1/jobs/'+job_id
    assert client.post(endpoint+'/cancel',headers=headers).status_code==202
    with app.state.store.db(write=True) as db:db.execute("UPDATE jobs SET status='cancelled' WHERE id=?",(job_id,))
    assert client.post(endpoint+'/resume',headers=headers).status_code==202
    with app.state.store.db() as db:
        resumed=dict(db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone())
        assert resumed['creator']==original['creator'] and resumed['request']==original['request']
        assert json.loads(resumed['projection'])['resume_actor']==outsider['id']
        assert not resumed['cancel_requested'] and resumed['explicit_resume']
    with app.state.store.db(write=True) as db:db.execute("UPDATE jobs SET status='completed' WHERE id=?",(job_id,))
    result=client.post(endpoint+'/rerun',json={'request_key':'second-account-run'},headers=headers)
    assert result.status_code==202 and result.json()['id']!=job_id
    with app.state.store.db() as db:
        assert db.execute('SELECT creator FROM jobs WHERE id=?',(result.json()['id'],)).fetchone()[0]==outsider['id']
        assert all(row['actor']==outsider['id'] for row in db.execute("SELECT actor FROM audit WHERE action IN ('job.cancel','job.resume','job.rerun')"))


@pytest.mark.parametrize('kind',['fence-gap','startup'])
def test_structured_windows_reuse_validation_without_duplicate_asset(service,kind):
    app,client,headers,project,_=service
    base='/api/workbench/v1/projects/'+project['id']
    uploaded=client.post(base+'/uploads?name=window.ftrace',content=b'synthetic',headers=headers).json()
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    window={'asset_id':uploaded['asset_id'],'start_ms':1,'end_ms':2,'application_name':'app'}
    request={'request_key':kind,'dataset_ids':[uploaded['id']],'profile_id':profile,'kind':kind,'windows':[window]}
    accepted=client.post(base+'/jobs',json=request,headers=headers)
    assert accepted.status_code==202
    with app.state.store.db() as db:frozen=json.loads(db.execute('SELECT request FROM jobs WHERE id=?',(accepted.json()['id'],)).fetchone()[0])
    assert frozen['windows'][0]['asset_id']==window['asset_id']
    assert 'trace' not in frozen['windows'][0] and 'trace_url' not in frozen['windows'][0]
    assert client.post(base+'/jobs',json=dict(request,windows=[dict(window,trace_url='https://unapproved.invalid')]),headers=headers).status_code==422
    assert client.post(base+'/jobs',json=dict(request,windows=[dict(window,start_ms=-1)]),headers=headers).status_code==422


def test_shared_portal_lists_all_projects_without_moving_history(service):
    app,client,headers,project,outsider=service
    other=app.state.auth.create_project(outsider,'another archive')
    for scope in (project,other):
        response=client.post('/api/workbench/v1/projects/'+scope['id']+'/uploads?name=sample.ftrace',content=b'synthetic',headers=headers)
        assert response.status_code==202
    before=client.get('/api/workbench/v1/jobs?limit=1').json()
    assert len(before['items'])==1 and before['next_cursor']
    second=client.get('/api/workbench/v1/jobs?limit=1&cursor='+before['next_cursor']).json()
    assert len(second['items'])==1 and not second['next_cursor']
    assert {before['items'][0]['project_id'],second['items'][0]['project_id']}=={project['id'],other['id']}
    assert before['items'][0]['id']!=second['items'][0]['id']
    assert len(client.get('/api/workbench/v1/datasets').json()['items'])==2
    assert client.get('/api/workbench/v1/workspace').status_code==405
    assert client.post('/api/workbench/v1/workspace',json={}).status_code==403
    for _ in range(2):
        assert client.post('/api/workbench/v1/workspace',json={},headers=headers).json()['id']==project['id']
    assert len(client.get('/api/workbench/v1/projects').json()['items'])==2
    client.post('/api/workbench/v1/logout',headers=headers)
    assert client.get('/api/workbench/v1/jobs').status_code==401
    assert client.get('/api/workbench/v1/datasets').status_code==401


def test_workspace_first_use_is_concurrent_and_persistent(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from perfsage.workbench.auth import Auth
    store=Store(tmp_path).initialize();auth=Auth(store)
    first=auth.create_user('first','synthetic-password-1234',admin=True)
    second=auth.create_user('second','synthetic-password-1234',actor=first)
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows=list(pool.map(auth.ensure_workspace,[first,second]*4))
    assert len({row['id'] for row in rows})==1
    assert Auth(Store(tmp_path).initialize()).ensure_workspace(second)['id']==rows[0]['id']
    with store.db() as db:
        assert db.execute('SELECT COUNT(*) FROM projects').fetchone()[0]==1
        assert db.execute("SELECT COUNT(*) FROM audit WHERE action='workspace.create'").fetchone()[0]==1


def test_codrax_slot_snapshot_requires_login_and_hides_config(service,monkeypatch):
    monkeypatch.setattr("perfsage.workbench.codrax_status.discover_endpoint",lambda:None)
    app,client,headers,project,_=service
    result=client.get('/api/workbench/v1/codrax/slots')
    assert result.status_code==200 and result.json()['items']==[]
    assert result.json()['scope']=='workbench_process_trees'
    client.post('/api/workbench/v1/logout',headers=headers)
    assert client.get('/api/workbench/v1/codrax/slots').status_code==401


def test_run_table_metadata_and_server_side_filters(service):
    app,client,headers,project,_=service
    base='/api/workbench/v1/projects/'+project['id']
    upload=client.post(base+'/uploads?name=music.ftrace',content=b'synthetic',headers=headers).json()
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    submit=client.post(base+'/jobs',json={'request_key':'table-metadata','dataset_ids':[upload['id']],'profile_id':profile,'kind':'trace'},headers=headers).json()
    with app.state.store.db(write=True) as db:
        db.execute("UPDATE jobs SET status='completed',projection=? WHERE id=?",(json.dumps({'resources':{'elapsed_seconds':12.5}}),submit['id']))
        db.execute("INSERT INTO artifacts(id,job_id,project_id,name,path,media_type,access) VALUES('report-table',?,?,'report.html','synthetic','text/html','report')",(submit['id'],project['id']))
    result=client.get('/api/workbench/v1/jobs?q=music&status=completed').json()['items']
    assert len(result)==1
    row=result[0]
    assert row['id']==submit['id'] and row['creator_name']=='analyst'
    assert row['trace_names']==['music.ftrace'] and row['elapsed_seconds']==12.5
    assert row['report_artifact_id']=='report-table'
    assert 'configuration' not in row and 'request' not in row
    assert client.get('/api/workbench/v1/jobs?q=analyst&status=completed').json()['items'][0]['id']==submit['id']
    assert not client.get('/api/workbench/v1/jobs?q=%25').json()['items']
    assert client.get('/api/workbench/v1/jobs?status=unsupported').status_code==422
    assert not client.get('/api/workbench/v1/jobs?q=missing').json()['items']
