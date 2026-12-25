import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from perfsage.workbench.app import create_app
from perfsage.workbench.cli import basic_profile
from perfsage.workbench.storage import Store


def test_brand_icon_is_public_svg_and_release_versioned(service):
    app,client,_,_,_=service
    response=client.get('/web/codrax.svg')
    assert response.status_code==200
    assert response.headers['content-type'].startswith('image/svg+xml')
    from xml.etree import ElementTree
    svg=ElementTree.fromstring(response.content)
    assert svg.attrib['viewBox']=='0 0 64 64'
    page=client.get('/').text
    assert 'rel="icon" type="image/svg+xml"' in page
    assert '/web/codrax.svg?v=' in page
    assert '<strong>Codrax</strong>' in page
    assert 'class="sidebar-brand"' in page and '>Codrax</strong><button id="assistant-new"' in page
    assert 'id="workbench-version"' in page and 'id="agent-version"' in page
    assert client.get('/web/codrax.svg?v=old').status_code==409
    assert client.get('/web/private.svg').status_code==404


def test_upload_reuse_skips_bytes_across_users_and_preserves_new_side(service):
    import hashlib
    from pathlib import Path
    from perfsage.workbench.inputs import prepare_dataset
    app,client,headers,project,outsider=service
    base='/api/workbench/v1/projects/'+project['id']
    content=b'     demo-10 (   10) [000] .... 1.000001: tracing_mark_write: B|10|doFrame\n     demo-10 (   10) [000] .... 1.020001: tracing_mark_write: E\n'
    original=client.post(base+'/uploads',params={'name':'one.ftrace'},content=content,headers=headers).json()
    store=app.state.store
    prepare_dataset(store,original['id'])
    payload=dict(name='renamed.ftrace',sha256=hashlib.sha256(content).hexdigest(),size=len(content),side='baseline',kind='trace')
    assert client.post(base+'/uploads/reuse',json=payload).status_code==403
    reused=client.post(base+'/uploads/reuse',json=payload,headers=headers)
    assert reused.status_code==200 and reused.json()['reused']
    assert reused.json()['id']!=original['id']
    manifest=prepare_dataset(store,reused.json()['id'])
    assert manifest['entries'][0]['side']=='baseline'
    assert manifest['entries'][0]['name']=='renamed.ftrace'
    login=client.post('/api/workbench/v1/login',json={'username':'outsider','password':'synthetic-password-1234'},headers={'Origin':'http://testserver'}).json()
    another_headers={'Origin':'http://testserver','X-CSRF-Token':login['csrf']}
    payload['side']='target'
    another=client.post(base+'/uploads/reuse',json=payload,headers=another_headers)
    assert another.json()['reused']
    with store.db() as db:
        paths={row[0] for row in db.execute('SELECT storage_path FROM assets WHERE project_id=?',(project['id'],))}
        assert db.execute('SELECT creator FROM datasets WHERE id=?',(another.json()['id'],)).fetchone()[0]==outsider['id']
    assert len(paths)==1 and Path(next(iter(paths))).read_bytes()==content
    with store.db(write=True) as db:
        db.execute("INSERT INTO projects(id,name,created) VALUES('other-project','other',0)")
    assert client.post('/api/workbench/v1/projects/other-project/uploads/reuse',json=payload,headers=another_headers).json()=={'reused':False}
    # Registered content identity is reused; later byte changes are not checked.
    Path(next(iter(paths))).write_bytes(b'x'*len(content))
    assert client.post(base+'/uploads/reuse',json=payload,headers=another_headers).json()['reused']
    Path(next(iter(paths))).unlink()
    assert client.post(base+'/uploads/reuse',json=payload,headers=another_headers).json()=={'reused':False}


def test_analysis_reuses_completed_result_across_users_and_active_submission(service,tmp_path,monkeypatch):
    from perfsage.workbench.inputs import prepare_dataset
    app,client,headers,project,_=service
    base='/api/workbench/v1/projects/'+project['id']
    content=b'     demo-10 (   10) [000] .... 1.000001: tracing_mark_write: B|10|doFrame\n     demo-10 (   10) [000] .... 1.020001: tracing_mark_write: E\n'
    datasets=[]
    for name in ('one.ftrace','two.ftrace'):
        item=client.post(base+'/uploads',params={'name':name},content=content,headers=headers).json()
        prepare_dataset(app.state.store,item['id']);datasets.append(item['id'])
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    payload=dict(request_key='first',dataset_ids=[datasets[0]],profile_id=profile,kind='trace',frame_platform='aosp')
    first=client.post(base+'/jobs',json=payload,headers=headers)
    assert first.status_code==202,first.text
    first=first.json();assert not first['reused']
    payload.update(request_key='second',dataset_ids=[datasets[1]])
    active=client.post(base+'/jobs',json=payload,headers=headers).json()
    assert active['id']==first['id'] and active['reused']
    report=tmp_path/'report.html';report.write_text('<html>synthetic</html>')
    with app.state.store.db(write=True) as db:
        db.execute("UPDATE jobs SET status='completed' WHERE id=?",(first['id'],))
        db.execute("INSERT INTO artifacts(id,job_id,project_id,name,path,media_type,access) VALUES(?,?,?,?,?,?,?)",
                   ('report',first['id'],project['id'],'report.html',str(report),'text/html','report'))
        # Historical tasks predate the reuse index, but frozen engine identity
        # still permits safe backfill without executing another analysis.
        db.execute("DELETE FROM settings WHERE key LIKE 'analysis-reuse:%'")
        db.execute("UPDATE jobs SET engine_run_id='historical-run' WHERE id=?",(first['id'],))
        original=dict(db.execute('SELECT * FROM jobs WHERE id=?',(first['id'],)).fetchone())
    import sqlite3
    from perfsage.workbench.worker import execution_workspace
    from perfsage.vnext.window_tasks import _engine_revision
    workspace=execution_workspace(app.state.store,original);workspace.mkdir(parents=True,exist_ok=True)
    with sqlite3.connect(str(workspace/'catalog.sqlite')) as db:
        db.execute('CREATE TABLE window_task(run_id TEXT,payload TEXT)')
        db.execute('INSERT INTO window_task VALUES(?,?)',('historical-run',json.dumps({'engine_revision':_engine_revision()})))
    login=client.post('/api/workbench/v1/login',json={'username':'outsider','password':'synthetic-password-1234'},headers={'Origin':'http://testserver'}).json()
    other={'Origin':'http://testserver','X-CSRF-Token':login['csrf']}
    payload['request_key']='third'
    with monkeypatch.context() as patch:
        def forbidden(*args,**kwargs):pytest.fail('submission response tried to inspect a saved result')
        patch.setattr('perfsage.workbench.analysis_reuse.published_frame_resume_run',forbidden)
        completed=client.post(base+'/jobs',json=payload,headers=other).json()
        assert client.post(base+'/jobs',json=payload,headers=other).json()==completed
    assert completed['id']==first['id'] and completed['reused'] and completed['status']=='completed'
    # Aliased request keys preserve the original idempotency conflict contract.
    payload['frame_platform']='harmony'
    assert client.post(base+'/jobs',json=payload,headers=other).status_code==409
    payload.update(request_key='different',frame_platform='aosp',duration_threshold_ms=40)
    different=client.post(base+'/jobs',json=payload,headers=other).json()
    assert different['id']!=first['id'] and not different['reused']
    report.unlink();payload.pop('duration_threshold_ms');payload['request_key']='missing'
    missing=client.post(base+'/jobs',json=payload,headers=other).json()
    assert missing['id']!=first['id'] and not missing['reused']
    with app.state.store.db(write=True) as db:
        db.execute("UPDATE jobs SET status='failed' WHERE id=?",(missing['id'],))
    payload['request_key']='after-failure'
    retry=client.post(base+'/jobs',json=payload,headers=other).json()
    assert retry['id']!=missing['id'] and not retry['reused']
    independent=client.post('/api/workbench/v1/jobs/'+first['id']+'/rerun',json={'request_key':'force'},headers=other)
    assert independent.status_code==202 and independent.json()['id']!=retry['id']


@pytest.mark.parametrize('change',[{'sha256':'invalid'},{'size':True},{'size':-1},{'name':'../one.ftrace'},{'side':'other'},{'kind':'other'}])
def test_upload_reuse_validates_identity_before_admission(service,change):
    _,client,headers,project,_=service
    payload=dict(name='one.ftrace',sha256='a'*64,size=100,side='target',kind='trace');payload.update(change)
    response=client.post('/api/workbench/v1/projects/'+project['id']+'/uploads/reuse',json=payload,headers=headers)
    assert response.status_code==422


@pytest.mark.parametrize('status',['accepted','preparing','failed','ready'])
def test_upload_reuse_is_independent_of_engine_and_preparation_status(service,monkeypatch,status):
    import hashlib
    from pathlib import Path
    from perfsage.vnext import window_tasks
    app,client,headers,project,_=service
    base='/api/workbench/v1/projects/'+project['id']
    content=b'synthetic upload bytes'
    original=client.post(base+'/uploads',params={'name':'one.ftrace'},content=content,headers=headers).json()
    with app.state.store.db(write=True) as db:
        db.execute('UPDATE datasets SET status=?,error_code=? WHERE id=?',
                   (status,'analysis_engine_changed' if status=='failed' else None,original['id']))
        before=db.execute('SELECT storage_path FROM assets WHERE dataset_id=?',(original['id'],)).fetchone()[0]
    def no_engine_dependency():
        raise AssertionError('Upload reuse must not query an analysis engine version')
    monkeypatch.setattr(window_tasks,'_engine_revision',no_engine_dependency)
    reused=client.post(base+'/uploads/reuse',json=dict(name='one.ftrace',sha256=hashlib.sha256(content).hexdigest(),size=len(content)),headers=headers)
    assert reused.status_code==200 and reused.json()['reused']
    with app.state.store.db() as db:
        after=db.execute('SELECT storage_path FROM assets WHERE dataset_id=?',(reused.json()['id'],)).fetchone()[0]
    assert before==after and Path(after).read_bytes()==content
    assert len(list(Path(after).parent.iterdir()))==1


def test_assistant_attachment_context_is_server_verified(service, monkeypatch):
    from perfsage.workbench import assistant
    app,client,headers,project,_=service
    base='/api/workbench/v1/projects/'+project['id']
    ids=[]
    for name,side in [('target.ftrace','target'),('baseline.ftrace','baseline')]:
        ids.append(client.post(base+'/uploads',params={'name':name,'side':side},content=b'synthetic',headers=headers).json()['id'])
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    captured=[]
    def mock_plan(config,message,context=None,**kwargs):
        captured.append(context)
        return {'plan':{'action':'help'}}
    monkeypatch.setattr(assistant,'plan',mock_plan)
    response=client.post('/api/workbench/v1/assistant/plan',json={'message':'对比这两份','profile_id':profile,'attachment_ids':ids},headers=headers)
    assert response.status_code==200
    assert [x['side'] for x in captured[0]['attachments']]==['target','baseline']
    assert [x['files'] for x in captured[0]['attachments']]==[['target.ftrace'],['baseline.ftrace']]
    response=client.post('/api/workbench/v1/assistant/plan',json={'message':'分析','profile_id':profile,'attachment_ids':['invented']},headers=headers)
    assert response.status_code==422 and len(captured)==1


def test_explicit_trace_problem_request_is_not_routed_to_old_report(service):
    app,client,headers,project,_=service
    base='/api/workbench/v1/projects/'+project['id']
    dataset=client.post(base+'/uploads',params={'name':'target.ftrace'},content=b'synthetic',headers=headers).json()['id']
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    response=client.post('/api/workbench/v1/assistant/plan',json=dict(message='分析这个Trace的核心问题',profile_id=profile,attachment_ids=[dataset]),headers=headers)
    assert response.status_code==200
    result=response.json()
    assert result['plan']['action']=='submit_analysis' and result['execution']=='review'  # Analysis options are unstated.
    assert result['plan']['parameters']['dataset_ids']==[dataset]


def test_rerun_clarification_offers_known_readable_jobs(service, monkeypatch):
    from perfsage.workbench.chat_intent import Decision
    from test_report_followups import publish

    app,client,headers,project,_=service
    store=app.state.store
    selected,_=publish(store,project,'a','<p>已完成</p>')
    previous,_=publish(store,project,'b','<p>已有任务</p>')
    unknown='job-'+'c'*32
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET status='failed' WHERE id=?",(previous,))
    async def classify(*args):
        return Decision('clarify','',clarification=f'要重新分析 {selected}、{previous} 还是 {unknown}？')
    monkeypatch.setattr('perfsage.workbench.chat_intent.classify',classify)
    result=client.post('/api/workbench/v1/chat?stream=false',headers=headers,json=dict(
        message='重新分析刚才的任务',selected_job_id=selected,
        history=[dict(role='user',content=f'查看任务 {previous}')]))
    assert result.status_code==200,result.text
    assert result.json()['job_choices']==[
        dict(id=selected,status='completed',selected=True),
        dict(id=previous,status='failed',selected=False),
    ]
    with store.db() as db:
        assert db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]==2


@pytest.fixture
def service(tmp_path,request,monkeypatch):
    app=create_app(tmp_path,hosts=('testserver',),origins=('http://testserver',),limits=getattr(request,'param',None))
    auth=app.state.auth
    admin=auth.create_user('admin','synthetic-password-1234',admin=True)
    analyst=auth.create_user('analyst','synthetic-password-1234',actor=admin)
    outsider=auth.create_user('outsider','synthetic-password-1234',actor=admin)
    project=auth.create_project(admin,'synthetic project',analyst['id'])
    basic_profile(app.state.store)
    # Existing handler tests use an explicit legacy-intent oracle instead of a
    # network model. Structured-protocol and semantic-authority tests override
    # this dependency; production has no rule fallback for model failure.
    async def intent_oracle(model,message,history,context):
        from perfsage.workbench.chat_intent import Decision
        from perfsage.workbench.chat_router import route
        from perfsage.workbench.assistant_actions import resolve_job
        from perfsage.workbench import performance_inquiry,codrax_inquiry,agent_chat
        target=resolve_job('',message,context) or context.get('selected_job_id')
        if route(message,history,context.get('selected_job_id'),[],context,inquiry_available=bool(model))=='platform':
            return Decision('operation',message,target)
        if performance_inquiry.requested(message):return Decision('performance',message,target)
        if codrax_inquiry.stop_requested(message):
            return Decision('clarify','',clarification='请点击当前调查的“停止等待”按钮；不会取消原分析任务。')
        with app.state.store.db() as db:
            enabled=any(json.loads(row[0]).get('codrax',{}).get('enabled') for row in db.execute('SELECT config FROM profiles'))
        if codrax_inquiry.requested(message,history) and (enabled or 'codrax agent' in message):
            return Decision('saved_trace',message,target)
        if agent_chat.needs_investigation(message):return Decision('mcp',message,target)
        return Decision('report',message,target)
    monkeypatch.setattr('perfsage.workbench.chat_intent.classify',intent_oracle)
    client=TestClient(app)
    response=client.post('/api/workbench/v1/login',json={'username':'analyst','password':'synthetic-password-1234'},headers={'Origin':'http://testserver'})
    assert response.status_code==200
    headers={'Origin':'http://testserver','X-CSRF-Token':response.json()['csrf']}
    return app,client,headers,project,outsider


def test_conversation_http_privacy_csrf_and_reference_admission(service):
    app,client,headers,project,outsider=service
    route='/api/workbench/v1/conversations/private-chat'
    payload={'revision':0,'snapshot':{'title':'分析会话','messages':[{'role':'user','content':'分析'}]}}
    assert client.put(route,json=payload).status_code==403
    assert client.put(route,json=payload,headers=headers).json()['revision']==1
    assert client.get(route).json()['snapshot']['title']=='分析会话'
    assert client.get('/api/workbench/v1/conversations',params={'query':'分析'}).json()['items'][0]['id']=='private-chat'
    assert client.put(route,json=payload,headers=headers).status_code==409
    assert client.patch(route,json={'revision':1,'archived':True},headers=headers).status_code==200
    assert client.get('/api/workbench/v1/conversations').json()['items']==[]
    response=client.post('/api/workbench/v1/login',json={'username':'outsider','password':'synthetic-password-1234'},headers={'Origin':'http://testserver'})
    other={'Origin':'http://testserver','X-CSRF-Token':response.json()['csrf']}
    assert client.get(route).status_code==404
    assert client.request('DELETE',route,json={'revision':2},headers=other).status_code==404
    assert client.put('/api/workbench/v1/conversations/invalid-reference',json={'revision':0,'snapshot':{'attachments':[{'dataset_id':'not-owned','name':'x','side':'target','kind':'trace'}]}},headers=other).status_code==404


def test_performance_mechanism_and_followup_do_not_require_report(service,monkeypatch):
    from perfsage.workbench import assistant
    app,client,headers,project,_=service
    profile=client.get('/api/workbench/v1/profiles').json()['items'][0]['id']
    captured=[]
    def reply(config,message,context=None,**kwargs):
        captured.append(context)
        return dict(plan=dict(action='chat',reply='机制解释，不代表实测结论。'))
    monkeypatch.setattr(assistant,'plan',reply)
    question='为什么 AOSP Runnable 很长，如何判断调度延迟？'
    for payload in (dict(message=question,profile_id=profile),
                    dict(message='如何优化？',profile_id=profile,history=[dict(role='user',content=question)])):
        response=client.post('/api/workbench/v1/assistant/plan',json=payload,headers=headers)
        assert response.status_code==200
        assert response.json()['plan']['action']=='chat'
        assert 'report' not in captured[-1]
    with app.state.store.db() as db:assert db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]==0


def test_report_question_context_uses_selected_published_report(service,monkeypatch):
    import hashlib
    from perfsage.workbench import assistant
    app,client,headers,project,_=service
    base='/api/workbench/v1/projects/'+project['id']
    data=client.post(base+'/uploads',params={'name':'sample.ftrace'},content=b'synthetic',headers=headers).json()
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    job=client.post(base+'/jobs',json={'request_key':'report-question','dataset_ids':[data['id']],'profile_id':profile,'kind':'trace'},headers=headers).json()
    root=app.state.store.project_dir(project['id'])
    path=root/'report.html';path.write_text('<h2>根因</h2><p>measure高负载，Running 138ms。</p>',encoding='utf-8')
    with app.state.store.db(write=True) as db:
        db.execute("INSERT INTO artifacts(id,job_id,project_id,name,path,media_type,access,sha256) VALUES(?,?,?,?,?,?,?,?)",('art-question',job['id'],project['id'],'report.html',str(path),'text/html','report',hashlib.sha256(path.read_bytes()).hexdigest()))
    captured=[]
    def mock_plan(config,message,context=None,**kwargs):
        captured.append(context);return {'plan':{'action':'chat','reply':'测试'}}
    monkeypatch.setattr(assistant,'plan',mock_plan)
    response=client.post('/api/workbench/v1/assistant/plan',json={'message':'为什么measure高负载','profile_id':profile,'selected_job_id':job['id']},headers=headers)
    assert response.status_code==200
    assert captured[-1]['report']['status']=='ready'
    assert response.json()['plan']['report_job_id']==job['id']
    assert any('138ms' in item['text'] for item in captured[-1]['report']['excerpts'])
    path.write_text('changed',encoding='utf-8')
    rejected=client.post('/api/workbench/v1/assistant/plan',json={'message':'为什么measure高负载','profile_id':profile,'selected_job_id':job['id']},headers=headers)
    assert rejected.status_code==409 and len(captured)==1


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


def test_versions_follow_default_cli_once_per_executable(service, tmp_path, monkeypatch):
    import subprocess
    from perfsage.workbench import ui_assets
    from perfsage.workbench.default_codrax import connect_defaults
    app, client, *_ = service
    route = '/api/workbench/v1/capabilities'
    build = ui_assets.workbench_version(Path(ui_assets.__file__).resolve().parents[3])
    assert client.get(route).json()['versions'] == {**build, 'codrax_agent': []}
    monkeypatch.setattr(ui_assets, 'workbench_version', lambda root: build)
    paths = [tmp_path / name for name in ('first', 'second', 'slow', 'other')]
    for path in paths:
        path.touch()
    endpoints = [{'path': str(p)} for p in [paths[0], *paths]]
    connect_defaults(app.state.store, configuration={'enabled': True, 'executables': endpoints})
    probes = []
    def probe(args, **options):
        assert args[1:] == ['--version']
        probes.append(args[0])
        if args[0] == str(paths[2]):
            raise subprocess.TimeoutExpired(args, options['timeout'])
        output = {str(paths[0]): b'codrax 0.1.20261224-dirty (built today; revision abc123456789-dirty)\n',
                  str(paths[1]): b'codrax dev (built unknown; revision unknown)\n'}
        return subprocess.CompletedProcess(args, 0, stdout=output.get(args[0], b'private diagnostic'))
    monkeypatch.setattr(subprocess, 'run', probe)
    restarted = TestClient(create_app(tmp_path, hosts=('testserver',), origins=('http://testserver',)))
    assert restarted.get(route).status_code == 401
    restarted.cookies.update(client.cookies)
    for _ in range(2):
        assert restarted.get(route).json()['versions'] == {
            **build, 'codrax_agent': [
                {'version': '0.1.20261224-dirty', 'revision': 'abc123456789-dirty'},
                {'version': 'dev', 'revision': None}, None]}
    assert probes == list(map(str, paths))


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


def test_upload_chunk_permission_wait_does_not_block_health(service, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    app, client, headers, project, _ = service
    entered, release = Event(), Event()
    authorize = app.state.auth.authorize
    calls = [0]
    def slow_authorize(*args):
        calls[0] += 1
        if calls[0] == 2:
            entered.set()
            assert release.wait(5), 'permission check was not released'
        return authorize(*args)
    monkeypatch.setattr(app.state.auth, 'authorize', slow_authorize)
    with client, ThreadPoolExecutor(max_workers=2) as pool:
        uploaded = pool.submit(client.post,
            '/api/workbench/v1/projects/'+project['id']+'/uploads?name=responsive.ftrace',
            content=b'synthetic trace', headers=headers)
        try:
            assert entered.wait(3), 'upload did not reach its chunk permission check'
            health = pool.submit(client.get, '/health')
            assert health.result(timeout=1).status_code == 200
        finally:
            release.set()
        assert uploaded.result(timeout=5).status_code == 202


def streamed_upload(service, parts, before_receive=lambda index:None):
    """Exercise the real endpoint with controlled ASGI request-body boundaries."""
    import asyncio
    from starlette.requests import Request
    app,client,headers,project,_=service
    route=next(route for route in app.routes if getattr(route,'path','')==
               '/api/workbench/v1/projects/{project}/uploads')
    index=0
    async def receive():
        nonlocal index
        before_receive(index)
        if index==len(parts):return {'type':'http.request','body':b'','more_body':False}
        part=parts[index];index+=1
        if part is None:return {'type':'http.disconnect'}
        return {'type':'http.request','body':part,'more_body':True}
    values={**headers,'cookie':'perfsage_session='+client.cookies.get('perfsage_session')}
    request=Request({'type':'http','method':'POST','path':'/synthetic-upload',
                     'query_string':b'name=synthetic.ftrace','headers':[
                         (key.lower().encode(),value.encode()) for key,value in values.items()]},receive)
    request.state.request_id='synthetic-stream-request'
    return asyncio.run(route.endpoint(project['id'],request))


@pytest.mark.parametrize('sizes',[
    [7168]*300+[29],
    [1024*1024],
    [2*1024*1024+31],
    [0,13,0,17],
])
def test_upload_coalesces_parts_and_preserves_bytes_digest_and_publication(service,monkeypatch,sizes):
    import hashlib
    from pathlib import Path
    from perfsage.workbench.inputs import UploadSink
    app,_,_,_,_=service
    parts=[bytes([index%251])*size for index,size in enumerate(sizes)]
    content=b''.join(parts);writes=[];write=UploadSink.write
    def observe(sink,part):
        writes.append(len(part));return write(sink,part)
    monkeypatch.setattr(UploadSink,'write',observe)
    result=streamed_upload(service,parts)
    expected=[1024*1024]*(len(content)//(1024*1024))
    if len(content)%(1024*1024):expected.append(len(content)%(1024*1024))
    assert writes==expected
    with app.state.store.db() as db:
        asset=db.execute('SELECT * FROM assets WHERE id=?',(result['asset_id'],)).fetchone()
        assert asset['size']==len(content)
        assert asset['sha256']==hashlib.sha256(content).hexdigest()
        assert Path(asset['storage_path']).read_bytes()==content
        assert db.execute('SELECT COUNT(*) FROM datasets').fetchone()[0]==1
        assert db.execute("SELECT COUNT(*) FROM jobs WHERE kind='prepare'").fetchone()[0]==1


@pytest.mark.parametrize('size',[7168,1024*1024+17])
def test_upload_disconnect_discards_buffer_and_partial_file(service,size):
    from starlette.requests import ClientDisconnect
    app,_,_,project,_=service
    with pytest.raises(ClientDisconnect):streamed_upload(service,[b'x'*size,None])
    with app.state.store.db() as db:
        for table in ('assets','datasets','jobs'):
            assert db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0]==0
    assert not list((app.state.store.project_dir(project['id'])/'uploads').iterdir())


@pytest.mark.parametrize('service',[{'max_upload_bytes':100}],indirect=True)
def test_upload_buffer_counts_toward_limit_before_sink_write(service,monkeypatch):
    from perfsage.workbench.contracts import WorkbenchError
    from perfsage.workbench.inputs import UploadSink
    app,_,_,project,_=service
    writes=[];monkeypatch.setattr(UploadSink,'write',lambda sink,part:writes.append(part))
    with pytest.raises(WorkbenchError,match='upload_too_large'):
        streamed_upload(service,[b'x'*60,b'y'*41])
    assert writes==[]
    assert not list((app.state.store.project_dir(project['id'])/'uploads').iterdir())


@pytest.mark.parametrize('service',[{'max_project_bytes':100}],indirect=True)
def test_upload_buffered_tail_still_enforces_project_capacity(service):
    from perfsage.workbench.contracts import WorkbenchError
    app,_,_,project,_=service
    with pytest.raises(WorkbenchError,match='capacity_exceeded'):
        streamed_upload(service,[b'x'*60,b'y'*41])
    with app.state.store.db() as db:
        for table in ('assets','datasets','jobs'):
            assert db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0]==0
    assert not list((app.state.store.project_dir(project['id'])/'uploads').iterdir())


def test_upload_empty_stream_has_no_records_or_temporary_file(service):
    from perfsage.workbench.contracts import WorkbenchError
    app,_,_,project,_=service
    with pytest.raises(WorkbenchError,match='empty_upload'):streamed_upload(service,[])
    with app.state.store.db() as db:
        for table in ('assets','datasets','jobs'):
            assert db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0]==0
    assert not list((app.state.store.project_dir(project['id'])/'uploads').iterdir())


def test_upload_revocation_while_buffered_is_checked_before_next_part(service):
    from perfsage.workbench.contracts import WorkbenchError
    app,_,_,project,_=service
    def revoke(index):
        if index==1:
            with app.state.store.db(write=True) as db:db.execute("UPDATE users SET enabled=0 WHERE username='analyst'")
    with pytest.raises(WorkbenchError,match='unauthenticated'):
        streamed_upload(service,[b'x'*7,b'y'*7],revoke)
    with app.state.store.db() as db:
        for table in ('assets','datasets','jobs'):
            assert db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0]==0
    assert not list((app.state.store.project_dir(project['id'])/'uploads').iterdir())


def test_upload_rechecks_revocation_and_logs_interrupted_bytes(service, monkeypatch, caplog):
    from perfsage.workbench.inputs import UploadSink
    app, client, headers, project, _ = service
    write = UploadSink.write
    def revoke_after_write(sink, part):
        write(sink, part)
        with app.state.store.db(write=True) as db:
            db.execute('UPDATE users SET enabled=0 WHERE id=?', (sink.creator,))
    monkeypatch.setattr(UploadSink, 'write', revoke_after_write)
    content = b'synthetic chunk before revocation'
    response = client.post('/api/workbench/v1/projects/'+project['id']+'/uploads?name=private-name.ftrace',
                           content=content, headers=headers)
    assert response.status_code == 401
    with app.state.store.db() as db:
        assert db.execute('SELECT count(*) FROM assets').fetchone()[0] == 0
        assert db.execute('SELECT count(*) FROM datasets').fetchone()[0] == 0
        assert db.execute('SELECT count(*) FROM jobs').fetchone()[0] == 0
    assert not list(app.state.store.project_dir(project['id']).glob('uploads/*.part'))
    assert 'stage=upload_stream status=interrupted' in caplog.text
    assert 'received_bytes='+str(len(content)) in caplog.text
    assert 'error_code=unauthenticated' in caplog.text
    assert 'private-name' not in caplog.text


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


def test_duration_threshold_is_validated_and_frozen(service):
    app,client,headers,project,_=service
    base='/api/workbench/v1/projects/'+project['id']
    uploaded=client.post(base+'/uploads?name=threshold.ftrace',content=b'synthetic',headers=headers).json()
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    value=dict(request_key='duration',dataset_ids=[uploaded['id']],profile_id=profile,kind='trace',mode='frame_duration',duration_threshold_ms=50)
    response=client.post(base+'/jobs',json=value,headers=headers)
    assert response.status_code==202
    with app.state.store.db() as db:
        frozen=json.loads(db.execute('SELECT request FROM jobs WHERE id=?',(response.json()['id'],)).fetchone()[0])
    assert frozen['duration_threshold_ms']==50
    from perfsage.workbench.worker import validate_request
    assert validate_request(dict(kind='analysis',request=json.dumps(frozen)))['duration_threshold_ms']==50
    for threshold in (True,0,33.2,'50'):
        rejected=client.post(base+'/jobs',json=dict(value,duration_threshold_ms=threshold),headers=headers)
        assert rejected.status_code==422 and rejected.json()['error_code']=='invalid_duration_threshold'
    # User-provided thresholds have no upper bound; a new request identity is
    # needed because reusing the previous key with changed settings conflicts.
    large=client.post(base+'/jobs',json=dict(value,request_key='duration-large',duration_threshold_ms=501),headers=headers)
    assert large.status_code==202
    with app.state.store.db() as db:
        frozen_large=json.loads(db.execute('SELECT request FROM jobs WHERE id=?',(large.json()['id'],)).fetchone()[0])
    assert frozen_large['duration_threshold_ms']==501
    for kind,mode in (('startup','frame_duration'),('fence-gap','frame_duration'),('trace','jank_event_sync')):
        assert client.post(base+'/jobs',json=dict(value,kind=kind,mode=mode),headers=headers).status_code==422


def test_ui_is_frozen_until_restart(tmp_path,monkeypatch):
    from perfsage.workbench import ui_assets
    root=tmp_path/'package';web=root/'web';web.mkdir(parents=True)
    (root/'app.py').write_text('old backend')
    (web/'index.html').write_text('<head></head><script src="/web/app.js"></script>')
    (web/'app.js').write_text('old script');(web/'style.css').write_text('old css')
    (web/'codrax.svg').write_text('<svg/>');(web/'watermark.js').write_text('old watermark')
    (web/'upload-hash.js').write_text('old hash worker')
    (web/'user-guide.html').write_text('old user guide')
    (web/'report.html').write_text('old report page')
    (web/'report.js').write_text('old report script')
    (web/'chat-text.js').write_text('old chat renderer')
    monkeypatch.setattr(ui_assets,'__file__',str(root/'ui_assets.py'))
    release,html,assets=ui_assets.load_ui()
    (web/'app.js').write_text('new script')
    assert assets['app.js']==b'old script' and '?v='+release in html
    assert assets['upload-hash.js']==b'old hash worker'
    assert ui_assets.load_ui()[0]!=release


def test_security_and_resource_identity(service):
    app,client,headers,project,outsider=service
    assert client.get('/',headers={'Host':'evil.example'}).status_code==400
    assert client.post('/api/workbench/v1/logout').status_code==403
    assert client.get('/api/workbench/v1/projects/other/jobs').status_code==404
    result=client.get('/api/workbench/v1/projects').json()['items']
    assert len(result)==1 and result[0]['id']==project['id']
    assert 'analyze' in result[0]['allowed_actions']
    assert client.get('/api/workbench/v1/admin/users').status_code==403
    assert 'HttpOnly' in client.post('/api/workbench/v1/login',json={'username':'analyst','password':'synthetic-password-1234'},headers={'Origin':'http://testserver'}).headers['set-cookie']


def test_assistant_resource_context_does_not_include_private_configuration(service):
    from perfsage.workbench.assistant_actions import resource_context
    app,client,headers,project,_=service
    with app.state.store.db(write=True) as db:
        db.execute('UPDATE profiles SET config=?', (json.dumps({'api_key':'private-model-key'}),))
        db.execute('INSERT INTO import_roots(id,project_id,path,label) VALUES(?,?,?,?)', ('root-synthetic',project['id'],'/private/source','shared'))
    context=resource_context(app.state.store)
    assert context['accounts']==[]
    assert {account['username'] for account in resource_context(app.state.store,admin=True)['accounts']}=={'admin','analyst','outsider'}
    text=json.dumps(context)
    assert 'private-model-key' not in text and '/private/source' not in text
    assert context['roots']==[{'id':'root-synthetic','label':'shared'}]
    profile=context['profiles'][0]['id']
    response=client.post('/api/workbench/v1/assistant/plan',headers=headers,json={'message':'查看这个任务','profile_id':profile,'selected_job_id':'not-a-job'})
    assert response.status_code==422 and response.json()['error_code']=='invalid_assistant_context'


def test_assistant_stream_reuses_permissions_and_never_executes_tasks(service,monkeypatch):
    import json
    app,client,headers,_,_=service
    from perfsage.workbench import assistant
    def planner(config,message,context=None,emit=None,**kwargs):
        assert context is not None
        emit(dict(type='text',text='hello',provisional=True))
        return {'source':'model','plan':{'action':'chat','reply':'hello'}}
    monkeypatch.setattr(assistant,'plan',planner)
    profile=client.get('/api/workbench/v1/profiles').json()['items'][0]['id']
    payload={'message':'你好','profile_id':profile}
    assert client.post('/api/workbench/v1/assistant/stream',json=payload).status_code==403
    response=client.post('/api/workbench/v1/assistant/stream',headers=headers,json=payload)
    assert response.status_code==200 and response.headers['x-accel-buffering']=='no'
    events=[json.loads(line) for line in response.text.splitlines()]
    assert any(row['type']=='text' for row in events),events
    assert events[-1]['type']=='result' and events[-1]['result']['plan']['reply']=='hello'
    with app.state.store.db() as db:assert db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]==0
    # A second request verifies capacity was released after the first stream.
    assert client.post('/api/workbench/v1/assistant/stream',headers=headers,json=payload).status_code==200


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
    monkeypatch.setattr(assistant,'plan',lambda *args,**kwargs:{'source':'model','plan':{'action':'create_account'}})
    assert client.post('/api/workbench/v1/assistant/plan',json=payload,headers=headers).status_code==403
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
        'max_upload_bytes':1024**3,'max_project_bytes':2*1024**3,'max_files':100000}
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


def test_default_codrax_does_not_gate_deterministic_admission_or_mutate_profile(service,tmp_path):
    from perfsage.workbench.default_codrax import connect_defaults
    app,client,headers,project,_=service
    base='/api/workbench/v1/projects/'+project['id']
    uploaded=client.post(base+'/uploads?name=synthetic.ftrace',content=b'synthetic',headers=headers).json()
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    request=dict(request_key='codrax-default',dataset_ids=[uploaded['id']],profile_id=profile,
                 kind='trace',analysis_intensity='low')
    connect_defaults(app.state.store,lambda name:None)
    accepted_without_tool=client.post(base+'/jobs',json=request,headers=headers)
    assert accepted_without_tool.status_code==202
    assert client.get(base+'/jobs').status_code==200
    tool=tmp_path/'codrax';tool.write_text('synthetic, never invoked')
    connect_defaults(app.state.store,lambda name:str(tool))
    accepted=client.post(base+'/jobs',json=dict(request,request_key='configured-tool'),headers=headers)
    assert accepted.status_code==202
    with app.state.store.db() as db:
        frozen=json.loads(db.execute('SELECT request FROM jobs WHERE id=?',(accepted.json()['id'],)).fetchone()[0])
        profile_config=json.loads(db.execute('SELECT config FROM profiles WHERE id=?',(profile,)).fetchone()[0])
    assert frozen['execution_policy']=='deterministic-native/1'
    assert frozen['configuration']['codrax']['enabled'] is False
    assert profile_config['codrax']['enabled'] is True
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


def test_shared_tasks_only_admin_can_operationally_stop(service):
    app,client,headers,project,_=service
    base='/api/workbench/v1/projects/'+project['id']
    uploaded=client.post(base+'/uploads?name=input.ftrace',content=b'synthetic',headers=headers).json()
    job=uploaded['job']['id']
    assert client.post('/api/workbench/v1/admin/jobs/'+job+'/stop',json={'reason':'synthetic capacity test'},headers=headers).status_code==403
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
    assert detail['allowed_actions']==['rerun','delete']
    assert client.post(endpoint+'/resume',headers=headers).status_code==409
    result=client.post(endpoint+'/rerun',json={'request_key':'new-engine-run'},headers=headers)
    assert result.status_code==202 and result.json()['id']!=job_id


def test_resumed_attempt_drops_old_failure_and_reports_its_own_new_resource_failure(service):
    from test_workbench_artifacts import registered
    from perfsage.workbench.job_authority import begin_attempt,record_worker_outcome
    from perfsage.workbench.worker import authorized
    _,client,headers,_,_=service
    store,_=registered(service)
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET status='failed',error_code='analysis_budget_exhausted',projection=? WHERE id='job'",
            (json.dumps(dict(resource_limit_kind='process_count',resource_limit_value=10,resource_observed_value=12,
                analysis_error_code='analysis_budget_exhausted',analysis_coverage=dict(failed=1))),))
    route='/api/workbench/v1/jobs/job'
    assert client.get(route).json()['analysis_diagnostic']['resource_limit_kind']=='process_count'
    assert client.post(route+'/resume',headers=headers).status_code==202
    with store.db(write=True) as db:
        assert begin_attempt(db,'job',1,authorized=authorized,workers=1,parse_admission={})==2
    detail=client.get(route).json()
    assert detail['status']=='running' and detail['error_code'] is None and detail['analysis_diagnostic']=={}
    current=dict(resource_limit_kind='cpu_time',resource_limit_value=5,resource_observed_value=9)
    with store.db(write=True) as db:
        assert record_worker_outcome(db,'job',2,'failed',current,authorized=authorized,error_code='resource_limit')
    detail=client.get(route).json()
    assert detail['error_code']=='resource_limit' and detail['analysis_diagnostic']==current


def saved_completed_summary(service,marker='missing'):
    from perfsage.workbench.worker import execution_run
    from test_workbench_artifacts import registered
    from perfsage.vnext.result_store import write_result
    from perfsage.vnext.frame_card_records import SCHEMA
    store,result=registered(service)
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET status='completed' WHERE id='job'")
        row=db.execute("SELECT * FROM jobs WHERE id='job'").fetchone()
    run=execution_run(store,row);run.mkdir(parents=True,exist_ok=True)
    (run/'import.json').write_text(json.dumps(dict(run_id='run',config=dict(
        summary_architecture='langchain-framewise-codrax/1',analysis_intensity='high'))),'utf8')
    write_result(run/'analysis.json',dict(run_id='run',kind='trace',frame_card_schema=SCHEMA,
        overview=dict(operation_comparison=dict(status='available',rows=[])),findings=[]))
    if marker!='missing':
        data=('{broken' if marker=='damaged' else json.dumps(dict(
            run_id='other' if marker=='wrong-run' else 'run',terminal_published=True)))
        (run/'summary-progress.json').write_text(data,'utf8')
    return store,run,result


@pytest.mark.parametrize('marker',['missing','damaged','wrong-run','terminal'])
def test_completed_job_can_resume_only_proven_unfinished_summary(service,marker):
    app,client,headers,_,_=service
    store,run,_=saved_completed_summary(service,marker)
    route='/api/workbench/v1/jobs/job'
    pending=marker!='terminal'
    detail=client.get(route).json()
    assert ('resume' in detail['allowed_actions'])==pending
    with store.db() as db:before=dict(db.execute("SELECT * FROM jobs WHERE id='job'").fetchone())
    response=client.post(route+'/resume',headers=headers)
    assert response.status_code==(202 if pending else 409),response.text
    with store.db() as db:after=dict(db.execute("SELECT * FROM jobs WHERE id='job'").fetchone())
    assert after['status']==('queued' if pending else 'completed')
    assert after['request']==before['request'] and after['engine_run_id']=='run' and after['attempt']==1
    assert bool(after['explicit_resume'])==pending


@pytest.mark.parametrize('status,error',[('completed',None),('partial',None),('failed','analysis_engine_changed')])
def test_published_report_enables_agent_only_resume(service,status,error):
    from perfsage.vnext.frame_card_records import SCHEMA
    from perfsage.vnext.result_store import write_result
    from perfsage.vnext.summary_publication import PUBLISHED_FRAME_RESUME
    from perfsage.workbench.artifacts import publish_job
    _,client,headers,_,_=service
    store,run,result=saved_completed_summary(service,marker='terminal')
    write_result(run/'analysis.json',dict(run_id=run.name,kind='trace',frame_card_schema=SCHEMA,
        status='partial' if status=='partial' else 'succeeded',analysis_fingerprint='frozen',findings=[]))
    (run/'report.html').write_text('saved report',encoding='utf8')
    with store.db(write=True) as db:db.execute("UPDATE jobs SET status='running' WHERE id='job'")
    publish_job(store,'job',result,attempt=1)
    with store.db(write=True) as db:db.execute("UPDATE jobs SET status=?,error_code=? WHERE id='job'",(status,error))
    route='/api/workbench/v1/jobs/job'
    assert 'resume' in client.get(route).json()['allowed_actions']
    response=client.post(route+'/resume',headers=headers)
    assert response.status_code==202,response.text
    with store.db() as db:row=db.execute("SELECT * FROM jobs WHERE id='job'").fetchone()
    assert row['status']=='queued' and row['engine_run_id']==run.name
    assert json.loads(row['projection'])['resume_stage']==PUBLISHED_FRAME_RESUME


@pytest.mark.parametrize('layout',['header','legacy'])
def test_task_list_and_detail_skip_full_saved_frame_result(service, monkeypatch, layout):
    from perfsage.vnext.frame_card_records import SCHEMA
    from perfsage.vnext.result_store import ResultReader
    from perfsage.workbench.artifacts import publish_job
    _,client,_,_,_=service
    store,run,result=saved_completed_summary(service,marker='terminal')
    saved=dict(schema='perfsage-vnext-analysis/1',frame_card_schema=SCHEMA,status='succeeded',
               run_id=run.name,analysis_fingerprint='frozen',findings=[])
    if layout=='legacy':saved=dict(kind='trace',**saved)
    (run/'analysis.json').write_text(json.dumps(saved),'utf8')
    (run/'report.html').write_text('saved report','utf8')
    with store.db(write=True) as db:db.execute("UPDATE jobs SET status='running' WHERE id='job'")
    publish_job(store,'job',result,attempt=1)
    with store.db(write=True) as db:db.execute("UPDATE jobs SET status='completed' WHERE id='job'")
    def forbidden(*args,**kwargs):
        pytest.fail('task management scanned the complete saved result')
    monkeypatch.setattr(ResultReader,'_skeleton',forbidden)
    route='/api/workbench/v1/jobs'
    listing=client.get(route)
    assert 'resume' not in listing.json()['items'][0]['allowed_actions']
    assert client.get(route,headers={'If-None-Match':listing.headers['ETag']}).status_code==304
    assert 'resume' in client.get(route+'/job').json()['allowed_actions']


def test_version_summary_regeneration_is_explicit_and_preserves_frozen_job(service,monkeypatch):
    from perfsage.workbench import analysis_reuse
    _,client,headers,_,_=service
    store,_,_=saved_completed_summary(service,marker='terminal')
    monkeypatch.setattr(analysis_reuse,'retryable_version_summary',lambda *a,**kw:True)
    route='/api/workbench/v1/jobs/job'
    assert 'regenerate-version-summary' in client.get(route).json()['allowed_actions']
    with store.db() as db:before=dict(db.execute("SELECT * FROM jobs WHERE id='job'").fetchone())
    assert client.post(route+'/regenerate-version-summary',headers=headers).status_code==202
    assert client.post(route+'/regenerate-version-summary',headers=headers).status_code==409
    with store.db() as db:after=dict(db.execute("SELECT * FROM jobs WHERE id='job'").fetchone())
    assert after['request']==before['request'] and after['engine_run_id']==before['engine_run_id']
    assert after['attempt']==before['attempt'] and after['status']=='queued'
    assert json.loads(after['projection'])['resume_stage']=='version_summary_only'


@pytest.mark.parametrize('layout',['header','legacy','rejected-header'])
def test_job_reads_defer_version_summary_overview_and_packet_proof(service,monkeypatch,layout):
    from perfsage.vnext.frame_card_records import SCHEMA
    from perfsage.vnext.result_store import ResultReader
    _,client,headers,project,_=service
    _,run,_=saved_completed_summary(service,marker='terminal')
    (run/'import.json').write_text(json.dumps(dict(run_id=run.name,config=dict(
        report_summary_scope='version',summary_architecture='langchain-framewise-codrax/1'))),'utf8')
    data=dict(schema='perfsage-vnext-analysis/1',frame_card_schema=SCHEMA,
              status='partial' if layout=='rejected-header' else 'succeeded',
              run_id=run.name,analysis_fingerprint='frozen',overview=dict(payload='a'*262144))
    if layout=='legacy':data=dict(kind='trace',**data)
    (run/'analysis.json').write_text(json.dumps(data),'utf8')
    packet=run/'operation-summaries'/'version-retry-last'/'version-investigation-saved'
    packet.mkdir(parents=True)
    (packet/'request.json').write_text('{}','utf8')
    (packet/'input.jsonl').write_text('{}\n','utf8')
    reads=[]
    read=ResultReader.read
    def capture(self,keys=None):
        if self.path==run/'analysis.json' and (keys is None or 'overview' in keys):reads.append(keys)
        return read(self,keys)
    monkeypatch.setattr(ResultReader,'read',capture)
    route='/api/workbench/v1/jobs'
    action='regenerate-version-summary'
    expected=layout!='rejected-header'
    first=client.get(route)
    assert action not in first.json()['items'][0]['allowed_actions']
    assert client.get(route,headers={'If-None-Match':first.headers['ETag']}).status_code==304
    project_jobs=client.get('/api/workbench/v1/projects/'+project['id']+'/jobs').json()['items']
    assert action not in project_jobs[0]['allowed_actions']
    assert (action in client.get(route+'/job').json()['allowed_actions']) is expected
    assert reads==[]
    assert client.post(route+'/job/'+action,headers=headers).status_code==409
    assert len(reads)==int(expected)


def test_completed_job_pages_do_not_probe_result_actions(service,monkeypatch):
    from perfsage.workbench import analysis_reuse
    _,client,_,project,_=service
    store,_,_=saved_completed_summary(service,marker='terminal')
    with store.db(write=True) as db:
        db.executemany("""INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,
            status,engine_run_id,created,updated)
            SELECT ?,project_id,creator,kind,?,request_digest,request,status,engine_run_id,created,updated
            FROM jobs WHERE id='job'""",(('job-'+str(index),str(index)) for index in range(49)))
        db.execute("UPDATE jobs SET status='failed',error_code='analysis_engine_changed' WHERE id!='job'")
    def forbidden(*args,**kwargs):
        pytest.fail('task list attempted to inspect a saved result')
    for method in ('published_frame_resume_run','compatible_resume_run','incomplete_summary','retryable_version_summary'):
        monkeypatch.setattr(analysis_reuse,method,forbidden)
    base='/api/workbench/v1'
    for path in ('/jobs','/projects/'+project['id']+'/jobs'):
        url=base+path+'?limit=50'
        response=client.get(url)
        assert response.status_code==200
        items=response.json()['items']
        assert len(items)==50
        assert all(row['allowed_actions']==['rerun','delete'] for row in items)
        assert client.get(url,headers={'If-None-Match':response.headers['ETag']}).status_code==304


def test_version_summary_regeneration_revalidates_before_queue(service,monkeypatch):
    from perfsage.workbench import analysis_reuse
    _,client,headers,_,_=service
    store,_,_=saved_completed_summary(service,marker='terminal');calls=[]
    def proof(*args,**kwargs):calls.append(1);return len(calls)==1
    monkeypatch.setattr(analysis_reuse,'retryable_version_summary',proof)
    assert client.post('/api/workbench/v1/jobs/job/regenerate-version-summary',headers=headers).status_code==409
    with store.db() as db:assert db.execute("SELECT status FROM jobs WHERE id='job'").fetchone()[0]=='completed'


@pytest.mark.parametrize('changed',['attempt','engine_run_id'])
def test_version_summary_regeneration_proof_cannot_reopen_another_owner(service,monkeypatch,changed):
    from perfsage.workbench import analysis_reuse
    _,client,headers,_,_=service
    store,_,_=saved_completed_summary(service,marker='terminal');calls=[]
    def proof(*args,**kwargs):
        calls.append(1)
        if len(calls)==2:
            with store.db(write=True) as db:
                if changed=='attempt':db.execute("UPDATE jobs SET attempt=2 WHERE id='job'")
                else:db.execute("UPDATE jobs SET engine_run_id='another-run' WHERE id='job'")
        return True
    monkeypatch.setattr(analysis_reuse,'retryable_version_summary',proof)
    assert client.post('/api/workbench/v1/jobs/job/regenerate-version-summary',headers=headers).status_code==409
    with store.db() as db:assert db.execute("SELECT status FROM jobs WHERE id='job'").fetchone()[0]=='completed'


def test_completed_summary_resume_revalidates_terminal_receipt_after_action_offer(service,monkeypatch):
    from perfsage.workbench import analysis_reuse
    _,client,headers,_,_=service
    store,run,_=saved_completed_summary(service)
    original=analysis_reuse.incomplete_summary;calls=[]
    def became_terminal(store,job,**kwargs):
        value=original(store,job,**kwargs);calls.append(value)
        if len(calls)==1:
            (run/'summary-progress.json').write_text(json.dumps(dict(run_id='run',terminal_published=True)),'utf8')
        return value
    monkeypatch.setattr(analysis_reuse,'incomplete_summary',became_terminal)
    assert client.post('/api/workbench/v1/jobs/job/resume',headers=headers).status_code==409
    assert calls==[True,False]
    with store.db() as db:assert db.execute("SELECT status FROM jobs WHERE id='job'").fetchone()[0]=='completed'


@pytest.mark.parametrize('changed',['attempt','engine_run_id'])
def test_completed_summary_resume_cannot_target_a_changed_attempt_or_run(service,monkeypatch,changed):
    from perfsage.workbench import analysis_reuse
    _,client,headers,_,_=service
    store,_,_=saved_completed_summary(service)
    original=analysis_reuse.incomplete_summary;calls=[]
    def changed_owner(store,job,**kwargs):
        value=original(store,job,**kwargs);calls.append(value)
        if len(calls)==2:
            with store.db(write=True) as db:
                if changed=='attempt':db.execute("UPDATE jobs SET attempt=2 WHERE id='job'")
                else:db.execute("UPDATE jobs SET engine_run_id='other-run' WHERE id='job'")
        return value
    monkeypatch.setattr(analysis_reuse,'incomplete_summary',changed_owner)
    assert client.post('/api/workbench/v1/jobs/job/resume',headers=headers).status_code==409
    assert calls==[True,True]
    with store.db() as db:assert db.execute("SELECT status FROM jobs WHERE id='job'").fetchone()[0]=='completed'


def test_incomplete_completed_report_is_not_reused_or_backfilled(service,monkeypatch):
    from perfsage.workbench import analysis_reuse as reuse
    store,run,result=saved_completed_summary(service)
    report=result['artifacts']['report.html']
    with store.db(write=True) as db:
        row=db.execute("SELECT * FROM jobs WHERE id='job'").fetchone()
        db.execute("INSERT INTO artifacts(id,job_id,project_id,name,path,media_type,access) VALUES(?,?,?,?,?,?,?)",
            ('report','job',row['project_id'],'report.html',report,'text/html','report'))
        reuse.remember_job(db,'summary-reuse',row)
        previous=dict(row)
    assert reuse.verified_report_paths(store,'summary-reuse',None)==frozenset()
    with store.db() as db:
        assert reuse.reusable_job_id(db,'job',store=store) is None
        assert reuse.reusable_job(db,'summary-reuse',store=store) is None
    monkeypatch.setattr(reuse,'analysis_identity',lambda *args,**kwargs:'summary-reuse')
    assert reuse.background_shared_identity(store,dict(previous,id='new-job'),dict(dataset_ids=[]),'engine') is None
    (run/'summary-progress.json').write_text(json.dumps(dict(run_id='run',terminal_published=True)),'utf8')
    with store.db(write=True) as db:reuse.remember_job(db,'summary-reuse',previous)
    verified=reuse.verified_report_paths(store,'summary-reuse',None)
    assert verified==frozenset([report])
    with store.db() as db:
        assert reuse.reusable_job_id(db,'job',store=store)['id']=='job'
        assert reuse.reusable_job(db,'summary-reuse',verified_paths=verified,store=store)['id']=='job'


def test_incomplete_summary_is_rejected_by_legacy_reuse_backfill(service,monkeypatch):
    import sqlite3
    from perfsage.workbench import analysis_reuse as reuse
    from perfsage.analysis_execution_policy import deterministic_configuration
    from perfsage.workbench.worker import execution_workspace
    store,_,_=saved_completed_summary(service)
    with store.db(write=True) as db:
        profile=db.execute('SELECT * FROM profiles LIMIT 1').fetchone()
        config=deterministic_configuration(json.loads(profile['config']),kind='trace',analysis_intensity='medium')
        value=dict(profile_id=profile['id'],dataset_ids=[],kind='trace',analysis_intensity='medium')
        db.execute("UPDATE jobs SET request=? WHERE id='job'",(json.dumps(dict(value,configuration=config)),))
        row=dict(db.execute("SELECT * FROM jobs WHERE id='job'").fetchone())
        reuse.remember_job(db,'legacy-reuse',row)
    catalog=execution_workspace(store,row)/'catalog.sqlite'
    with sqlite3.connect(catalog) as db:
        db.execute('CREATE TABLE window_task(run_id TEXT,payload TEXT)')
        db.execute('INSERT INTO window_task VALUES(?,?)',('run',json.dumps(dict(engine_revision='engine'))))
    checked=[];original=reuse.incomplete_summary
    def check(store,job):checked.append(job['id']);return original(store,job)
    monkeypatch.setattr(reuse,'incomplete_summary',check)
    monkeypatch.setattr(reuse,'analysis_identity',lambda *args,**kwargs:'legacy-reuse')
    monkeypatch.setattr(reuse,'defer_shared_identity',lambda *args:False)
    _,key,historical=reuse.submission_identity(store,row['project_id'],value,'engine')
    assert key=='legacy-reuse' and historical is None
    assert checked==['job','job']


def test_non_creator_can_only_rerun_with_own_audit_identity(service):
    app,client,headers,project,outsider=service
    base='/api/workbench/v1/projects/'+project['id']
    uploaded=client.post(base+'/uploads?name=input.ftrace',content=b'synthetic',headers=headers).json()
    job_id=uploaded['job']['id']
    with app.state.store.db() as db:original=dict(db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone())
    login=client.post('/api/workbench/v1/login',json={'username':'outsider','password':'synthetic-password-1234'},headers={'Origin':'http://testserver'}).json()
    headers={'Origin':'http://testserver','X-CSRF-Token':login['csrf']}
    endpoint='/api/workbench/v1/jobs/'+job_id
    assert client.post(endpoint+'/cancel',headers=headers).status_code==403
    with app.state.store.db(write=True) as db:db.execute("UPDATE jobs SET status='cancelled' WHERE id=?",(job_id,))
    assert client.post(endpoint+'/resume',headers=headers).status_code==403
    with app.state.store.db() as db:
        current=dict(db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone())
        assert current==dict(original,status='cancelled')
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
    if kind=='startup':
        rejected=client.post(base+'/jobs',json=request,headers=headers)
        assert rejected.status_code==422 and rejected.json()['error_code']=='invalid_startup_codrax_profile'
        request['analysis_intensity']='low'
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
    assert row['display_name']=='music.ftrace'
    assert client.get('/api/workbench/v1/jobs/'+submit['id']).json()['display_name']=='music.ftrace'
    assert row['report_artifact_id']=='report-table'
    assert 'configuration' not in row and 'request' not in row
    assert client.get('/api/workbench/v1/jobs?q=analyst&status=completed').json()['items'][0]['id']==submit['id']
    assert not client.get('/api/workbench/v1/jobs?q=%25').json()['items']
    assert client.get('/api/workbench/v1/jobs?status=unsupported').status_code==422
    assert not client.get('/api/workbench/v1/jobs?q=missing').json()['items']
    with app.state.store.db(write=True) as db:
        db.execute("UPDATE jobs SET status='partial' WHERE id=?", (submit['id'],))
    [row]=client.get('/api/workbench/v1/jobs?q=music&status=completed').json()['items']
    assert row['status']=='completed' and row['id']==submit['id']
    detail=client.get('/api/workbench/v1/jobs/'+submit['id']).json()
    assert detail['status']=='completed' and detail['progress']['incomplete_coverage']


def test_job_search_paginates_literal_trace_names_and_refreshes_selected_ids(service):
    app,client,headers,project,_=service
    jobs='/api/workbench/v1/jobs'
    base='/api/workbench/v1/projects/'+project['id']
    uploads=[client.post(base+'/uploads',params={'name':name},content=name.encode(),headers=headers).json()
             for name in ('节目%_回放.ftrace','节目AB回放.ftrace')]
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    dataset_ids=[item['id'] for item in uploads]
    submitted=client.post(base+'/jobs',json={'request_key':'search-datasets','dataset_ids':dataset_ids,
        'dataset_roles':dict.fromkeys(dataset_ids,'target'),'profile_id':profile,'kind':'trace'},headers=headers)
    assert submitted.status_code==202,submitted.text
    analysis=submitted.json()['id']
    prepare=uploads[0]['job']['id']
    with app.state.store.db(write=True) as db:
        db.execute("UPDATE jobs SET created=10,status='completed',projection='{}' WHERE id IN (?,?)",(prepare,analysis))

    filters={'q':'节目%_','status':'completed','limit':1}
    first=client.get(jobs,params=filters).json()
    second=client.get(jobs,params={**filters,'cursor':first['next_cursor']}).json()
    assert [row['id'] for row in first['items']+second['items']]==sorted([prepare,analysis],reverse=True)
    assert second['next_cursor'] is None
    assert len(client.get(jobs,params={'q':'节目'}).json()['items'])==3
    assert [row['id'] for row in client.get(jobs,params={'q':'节目AB','status':'completed'}).json()['items']]==[analysis]

    params=[('job_id',prepare),('job_id',analysis),('job_id','missing'),('status','completed')]
    refresh=client.get(jobs,params=params)
    assert [row['id'] for row in refresh.json()['items']]==sorted([prepare,analysis],reverse=True)
    assert client.get(jobs,params=params,headers={'If-None-Match':refresh.headers['ETag']}).status_code==304
    assert client.get(jobs,params=[('job_id',prepare)]*101).status_code==422


def test_shared_read_owner_mutation_and_admin_boundary(service):
    app,client,headers,project,outsider=service
    api='/api/workbench/v1'
    for name in ('users','health','resources','audit'):
        assert client.get(api+'/admin/'+name).status_code==403
    assert client.get(api+'/projects/'+project['id']+'/users').status_code==403
    assert client.post(api+'/admin/users',headers=headers,json=dict(username='extra',password='x',admin=True)).status_code==403
    for action,value in [('reset',dict(password='x')),('disable',{}),('admin',dict(admin=True,revision=1))]:
        assert client.post(api+'/admin/users/'+outsider['id']+'/'+action,headers=headers,json=value).status_code==403
    upload=client.post(api+'/projects/'+project['id']+'/uploads?name=test.trace',headers=headers,content=b'test').json()
    job=api+'/jobs/'+upload['job']['id']
    data=api+'/datasets/'+upload['id']
    assert 'cancel' in client.get(job).json()['allowed_actions']
    session=client.post(api+'/login',json=dict(username='outsider',password='synthetic-password-1234'),headers={'Origin':'http://testserver'}).json()
    headers={'Origin':'http://testserver','X-CSRF-Token':session['csrf']}
    assert client.get(api+'/datasets').json()['items'][0]['creator_name']=='analyst'
    assert 'cancel' not in client.get(job).json()['allowed_actions']
    for url in (job,data):
        assert client.delete(url,headers=headers).status_code==403
    for url in (job+'/cancel',data+'/release-version'):
        assert client.post(url,headers=headers,json={}).status_code==403


def test_admin_role_audit_and_empty_project(service):
    app,client,headers,project,outsider=service
    api='/api/workbench/v1'
    path=api+'/projects/'+project['id']
    assert client.delete(path,headers=headers).status_code==403
    client.post(api+'/workspace',headers=headers,json={}).raise_for_status()
    session=client.post(api+'/login',json=dict(username='admin',password='synthetic-password-1234'),headers={'Origin':'http://testserver'}).json()
    headers={'Origin':'http://testserver','X-CSRF-Token':session['csrf']}
    assert client.delete(path,headers=headers).status_code==409
    assert client.get(path+'/users').status_code==200
    empty=client.post(api+'/projects',headers=headers,json={'name':'empty'}).json()
    assert client.delete(api+'/projects/'+empty['id'],headers=headers).status_code==200
    occupied=client.post(api+'/projects',headers=headers,json={'name':'occupied'}).json()
    path=api+'/projects/'+occupied['id']
    client.post(path+'/uploads?name=test.trace',headers=headers,content=b'test').raise_for_status()
    assert client.delete(path,headers=headers).status_code==409
    with app.state.store.db() as db:
        assert db.execute('SELECT 1 FROM input_capacity_projects WHERE project_id=?',(occupied['id'],)).fetchone()
    promoted=client.post(api+'/admin/users/'+outsider['id']+'/admin',headers=headers,
                         json=dict(admin=True,revision=outsider['revision']))
    assert promoted.json()['admin'] is True
    assert client.get(api+'/admin/audit?latest=true&limit=1').json()['items'][0]['action']=='user.admin'
