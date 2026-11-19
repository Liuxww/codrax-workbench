"""Real HTTP tool, authenticated admission and prepare worker over synthetic traces."""
import base64
import hashlib
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from perfsage.workbench.app import create_app
from perfsage.workbench import worker
from perfsage.workbench.storage import encode
from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.deployment import load_deployment

TRACE=b'     demo-10 (   10) [000] .... 1.000001: tracing_mark_write: B|10|doFrame\n     demo-10 (   10) [000] .... 1.020001: tracing_mark_write: E\n'
SCHEMA='perfsage-version-source/1'


@pytest.fixture
def internal_tool():
    state={'calls':[],'corrupt':False,'invalid_format':False,'pages':False,'loop':False}
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            value=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            state['calls'].append(value)
            assert self.headers['Authorization']=='Bearer synthetic-key'
            action=value['action'];receipt=None
            if action in ('products','versions'):
                items=[dict(id='p',name='产品',revision='r')] if action=='products' else [dict(id='b1',name='版本1',revision='r'),dict(id='b2',name='版本2',revision='r')]
                result=dict(schema=SCHEMA,action=action,status='found',snapshot_id=action+'-s',items=items,next_cursor=None)
                if action=='versions':result['product_id']=value['product_id']
                if action=='versions' and state.get('version_count'):
                    offset=int(value.get('cursor','0'));count=state['version_count']
                    end=min(offset+value['limit'],count)
                    result['items']=[dict(id='b'+str(i),name='版本'+str(i),revision='r')
                                     for i in range(offset,end)]
                    result['next_cursor']=str(end) if end<count else None
            elif action=='lookup':
                payload=b'invalid-format' if state['invalid_format'] else TRACE
                result=dict(schema=SCHEMA,status='found',snapshot_id='files-'+value['version_id'],version_id=value['version_id'],
                            items=[dict(id='o1',name='sample.ftrace',revision='r',kind='trace',size=len(payload),sha256=hashlib.sha256(payload).hexdigest(),labels={'test_case':'music'})],next_cursor=None)
                if state.get('inventory_count'):
                    offset=int(value.get('cursor','0'));count=state['inventory_count']
                    prototype=result['items'][0]
                    result['items']=[dict(prototype,id='object-'+str(i),name='sample-'+str(i)+'.ftrace')
                                     for i in range(offset,min(offset+value['limit'],count))]
                    result['next_cursor']=str(offset+value['limit']) if offset+value['limit']<count else None
                elif state['pages']:
                    if value.get('cursor'):result['items'][0]['id']='o2'
                    else:result['next_cursor']='next'
                    if state['loop']:result['next_cursor']='next'
                if state.get('same_execution'):
                    for item in result['items']:
                        item['trace_path']='capture/music_001/hitrace/'+item['id']+'.ftrace'
            else:
                if state.get('on_download'):state['on_download']()
                payload=b'invalid-format' if state['invalid_format'] else TRACE
                receipt=dict(schema=SCHEMA,candidate_id=value['candidate_id'],revision=value['revision'],offset=0,size=len(payload),sha256=hashlib.sha256(payload).hexdigest())
                if state.get('fail_candidate')==value['candidate_id']:
                    self.send_error(404);return
                if state['corrupt']:payload=payload[:-1]+b'X'
            data=payload if receipt else json.dumps(result).encode()
            self.send_response(200)
            if receipt:self.send_header('X-Codrax-Receipt',base64.b64encode(json.dumps(receipt).encode()).decode())
            self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    url='http://127.0.0.1:'+str(server.server_port)
    try:yield state,dict(id='synthetic',revision='1',metadata_url=url+'/catalog',download_url=url+'/download',api_key='synthetic-key')
    finally:server.shutdown();server.server_close();thread.join()


def service(tmp_path,config):
    app=create_app(tmp_path,hosts=('testserver',),origins=('http://testserver',),version_source=config)
    actor=app.state.auth.create_user('reader','synthetic-password-1234')
    project=app.state.auth.create_project(actor,'data',actor['id'])
    client=TestClient(app)
    session=client.post('/api/workbench/v1/login',json={'username':'reader','password':'synthetic-password-1234'},headers={'Origin':'http://testserver'}).json()
    headers={'Origin':'http://testserver','X-CSRF-Token':session['csrf']}
    return app,client,headers,'/api/workbench/v1/projects/'+project['id']


@pytest.mark.parametrize('action', ['files', 'summary'])
@pytest.mark.parametrize('jank_only', [True, False])
def test_query_forwards_jank_only_to_tool(tmp_path, internal_tool, action, jank_only):
    state, config = internal_tool
    app, client, headers, base = service(tmp_path, config)
    state['pages'] = True
    products = client.post(base+'/version/products', headers=headers, json={}).json()
    versions = client.post(base+'/version/versions', headers=headers,
                           json={'parent_query_id': products['query_id'], 'selected_id': 'p'}).json()
    body = {'parent_query_id': versions['query_id'], 'selected_id': 'b1', 'jank_only': jank_only}
    response = client.post(base+'/version/'+action, headers=headers, json=body)
    assert response.status_code == 200, response.text
    lookups = [call for call in state['calls'] if call['action'] == 'lookup']
    assert len(lookups) == 2
    assert all(call['filters'] == {'jank_only': jank_only} for call in lookups)
    record = app.state.store
    with record.db() as db:
        saved = json.loads(db.execute('SELECT value FROM settings WHERE key=?',
                                     ('version-query:'+response.json()['query_id'],)).fetchone()[0])
    assert saved['request']['filters'] == {'jank_only': jank_only}
    for invalid in (None, 0, 1, 'true', [], {}):
        rejected = client.post(base+'/version/'+action, headers=headers, json=dict(body, jank_only=invalid))
        assert rejected.status_code == 422
    assert len([call for call in state['calls'] if call['action'] == 'lookup']) == 2
    body.pop('jank_only')
    assert client.post(base+'/version/'+action, headers=headers, json=body).status_code == 200
    assert state['calls'][-1]['filters'] == {}


def group(client,headers,base,side='target',number=1):
    def query(action,body):
        r=client.post(base+'/version/'+action,json=body,headers=headers)
        assert r.status_code==200,r.text
        return r.json()
    products=query('products',{})
    versions=query('versions',{'parent_query_id':products['query_id'],'selected_id':'p'})
    files=query('files',{'parent_query_id':versions['query_id'],'selected_id':'b'+str(number)})
    return dict(selection_id=side+'-'+str(number),side=side,product_id='p',version_id='b'+str(number),query_id=files['query_id'],candidate_ids=[x['id'] for x in files['items']])


def run_prepare(app,job_id):
    # Explicit legacy preparation fixture for transfer integrity tests. New
    # version registration itself creates no job; analysis tests use real jobs.
    with app.state.store.db(write=True) as db:
        if not db.execute('SELECT 1 FROM jobs WHERE id=?',(job_id,)).fetchone():
            import time
            from perfsage.workbench.version_lifecycle import adopt_for_cleanup
            data=db.execute('SELECT * FROM datasets WHERE id=?',(job_id,)).fetchone()
            assert data is not None
            adopt_for_cleanup(db,job_id)
            db.execute('INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,dataset_id,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                (job_id,data['project_id'],data['creator'],'prepare','legacy-test-'+job_id,'test','{}','queued',job_id,time.time(),time.time()))
        db.execute("UPDATE jobs SET attempt=attempt+1,status='running',cancel_requested=0 WHERE id=?",(job_id,))
        attempt=db.execute('SELECT attempt FROM jobs WHERE id=?',(job_id,)).fetchone()[0]
    worker.execute_job(app.state.store,job_id,attempt)
    with app.state.store.db() as db:return dict(db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone())


@pytest.mark.parametrize('endpoint', ['files', 'summary'])
def test_select_version_from_catalog_over_500(tmp_path,internal_tool,endpoint):
    state,config=internal_tool;state['version_count']=520
    app,client,headers,base=service(tmp_path,config)
    products=client.post(base+'/version/products',json={},headers=headers).json()
    response=client.post(base+'/version/versions',headers=headers,
                         json={'parent_query_id':products['query_id'],'selected_id':'p'})
    assert response.status_code==200,response.text
    versions=response.json()
    assert len(versions['items'])==520
    response=client.post(base+'/version/'+endpoint,headers=headers,
                         json={'parent_query_id':versions['query_id'],'selected_id':'b519'})
    assert response.status_code==200,response.text
    assert response.json()['version_id']=='b519'
    if endpoint=='summary':assert response.json()['file_count']==1
    else:assert len(response.json()['items'])==1
    lookup=[call for call in state['calls'] if call['action']=='lookup']
    assert len(lookup)==1 and lookup[0]['version_id']=='b519'


def test_version_summary_and_server_owned_inventory_over_500(tmp_path,internal_tool):
    state,config=internal_tool;state['inventory_count']=1201
    app,client,headers,base=service(tmp_path,config)
    def query(action,value):
        response=client.post(base+'/version/'+action,json=value,headers=headers)
        assert response.status_code==200,response.text
        return response.json()
    products=query('products',{})
    versions=query('versions',{'parent_query_id':products['query_id'],'selected_id':'p'})
    summary=query('summary',{'parent_query_id':versions['query_id'],'selected_id':'b1'})
    assert summary['file_count']==summary['trace_count']==1201
    assert summary['test_case_count']==1 and 'items' not in summary
    selection=dict(selection_id='target-1',side='target',product_id='p',version_id='b1',query_id=summary['query_id'])
    response=client.post(base+'/version-import',headers=headers,json={'groups':[selection],'request_key':'all-version'})
    assert response.status_code==202,response.text
    with app.state.store.db() as db:
        request=json.loads(db.execute('SELECT request FROM datasets WHERE id=?',(response.json()['id'],)).fetchone()[0])
    assert len(request['version_groups'][0]['items'])==1201
    assert request['version_groups'][0]['version_name']=='版本1'
    assert request['version_groups'][0]['items'][-1]['id']=='object-1200'
    assert 'candidate_ids' not in request['version_selection'][0]
    assert [call.get('cursor') for call in state['calls'] if call['action']=='lookup']==[None,'500','1000']
    assert not any(call['action']=='download' for call in state['calls'])
    replay=client.post(base+'/version-import',headers=headers,json={'groups':[selection],'request_key':'all-version'})
    assert replay.json()==response.json()
    # A count-only draft still cannot reuse another version's query.
    selection['version_id']='b2'
    bad=client.post(base+'/version-import',headers=headers,json={'groups':[selection],'request_key':'wrong-version'})
    assert bad.status_code==409


def test_version_task_name_is_frozen_and_searchable(tmp_path,internal_tool):
    _,config=internal_tool;app,client,headers,base=service(tmp_path,config)
    selected=group(client,headers,base)
    data=client.post(base+'/version-import',headers=headers,json={'groups':[selected],'request_key':'name-data'}).json()
    with app.state.store.db(write=True) as db:
        db.execute('INSERT INTO profiles(id,name,config) VALUES(?,?,?)',('name-profile','name',json.dumps({'workers':1})))
    response=client.post(base+'/jobs',headers=headers,json={'request_key':'named-task','dataset_ids':[data['id']],
        'profile_id':'name-profile','kind':'trace'})
    assert response.status_code==202,response.text
    job=response.json()['id']
    assert response.json()['display_name']=='版本1'
    with app.state.store.db(write=True) as db:
        db.execute('UPDATE datasets SET request=? WHERE id=?',('{}',data['id']))
    detail=client.get('/api/workbench/v1/jobs/'+job).json()
    assert detail['display_name']=='版本1'
    rows=client.get('/api/workbench/v1/jobs',params={'q':'版本1'}).json()['items']
    assert [row['id'] for row in rows]==[job]
    assert rows[0]['display_name']=='版本1'


def test_separate_baseline_then_target_form_one_comparison_set(tmp_path,internal_tool):
    from perfsage.workbench.version_lifecycle import cleanup_finished
    state,config=internal_tool;app,client,headers,base=service(tmp_path,config)
    def acquire(side,key):
        selected=group(client,headers,base,side)
        response=client.post(base+'/version-import',headers=headers,json={'groups':[selected],'request_key':key})
        assert response.status_code==202,response.text
        ack=response.json();assert run_prepare(app,ack['id'])['status']=='completed'
        return ack
    baseline=acquire('baseline','baseline-only')
    target=acquire('target','target-only')
    ids=[target['id'],baseline['id']]
    with app.state.store.db(write=True) as db:
        db.execute('INSERT INTO profiles(id,name,config) VALUES(?,?,?)',('pair-profile','pair',json.dumps({'workers':1})))
    payload={'request_key':'pair','dataset_ids':ids,
        'dataset_roles':{target['id']:'target',baseline['id']:'baseline'},'profile_id':'pair-profile','kind':'trace'}
    pair=client.post(base+'/jobs',headers=headers,json=payload)
    assert pair.status_code==202,pair.text
    first_id=pair.json()['id']
    with app.state.store.db(write=True) as db:
        db.execute("UPDATE jobs SET status='running' WHERE id=?",(first_id,))
    second=client.post(base+'/jobs',headers=headers,json=dict(payload,request_key='pair-high',analysis_intensity='high'))
    assert second.status_code==202,second.text
    second_id=second.json()['id']
    assert second_id!=first_id and second.json()['status']=='queued'
    release='/api/workbench/v1/datasets/'+baseline['id']+'/release-version'
    with app.state.store.db(write=True) as db:
        paths=[Path(row[0]) for row in db.execute('SELECT storage_path FROM assets')]
        db.execute("UPDATE jobs SET status='completed' WHERE id=?",(first_id,))
    assert client.post(release,headers=headers,json={}).status_code==409
    with app.state.store.db(write=True) as db:
        db.execute("UPDATE jobs SET status='cancelled' WHERE id=?",(second_id,))
    cleanup_finished(app.state.store)
    assert all(path.exists() for path in paths)
    assert not client.get('/api/workbench/v1/version-capacity').json()['active']


def test_many_version_datasets_coexist_and_cleanup_requires_explicit_release(tmp_path,internal_tool):
    from perfsage.workbench.version_lifecycle import cleanup_finished
    state,config=internal_tool;app,client,headers,base=service(tmp_path,config)
    selected=group(client,headers,base)
    body={'groups':[selected],'request_key':'first'}
    ack=client.post(base+'/version-import',headers=headers,json=body).json()
    replay=client.post(base+'/version-import',headers=headers,json=body).json()
    assert replay['id']==ack['id'] and replay['job_id'] is None
    # Registration is no longer workspace-wide: a second, then a third dataset is admitted.
    second=client.post(base+'/version-import',headers=headers,json=dict(body,request_key='second'))
    assert second.status_code==202,second.text
    run_prepare(app,ack['id'])
    third=client.post(base+'/version-import',headers=headers,json=dict(body,request_key='third'))
    assert third.status_code==202,third.text
    with app.state.store.db() as db:
        assert db.execute('SELECT COUNT(*) FROM datasets').fetchone()[0]==3
        assert len(client.get('/api/workbench/v1/version-datasets').json()['datasets'])==3
        paths=[Path(row[0]) for row in db.execute('SELECT storage_path FROM assets WHERE dataset_id=?',(ack['id'],))]
    project=base.rsplit('/',1)[-1]
    with app.state.store.db(write=True) as db:
        db.execute('INSERT INTO profiles(id,name,config) VALUES(?,?,?)',('profile-test','test',json.dumps({'workers':1})))
    analysis={'request_key':'analysis','dataset_ids':[ack['id']],'profile_id':'profile-test','kind':'trace'}
    response=client.post(base+'/jobs',headers=headers,json=analysis)
    assert response.status_code==202,response.text
    job_id=response.json()['id']
    assert client.post(base+'/jobs',headers=headers,json=analysis).json()['id']==job_id
    reused=client.post(base+'/jobs',headers=headers,json=dict(analysis,request_key='analysis-2'))
    assert reused.status_code==202 and reused.json()['id']==job_id  # Same inputs stay one task.
    assert client.post('/api/workbench/v1/datasets/'+ack['id']+'/release-version',headers=headers,json={}).status_code==409
    with app.state.store.db(write=True) as db:db.execute("UPDATE jobs SET status='completed' WHERE id=?",(job_id,))
    cleanup_finished(app.state.store)
    assert all(path.exists() for path in paths)
    retained={row['dataset_id'] for row in client.get('/api/workbench/v1/version-datasets').json()['datasets']}
    assert {ack['id'],second.json()['id'],third.json()['id']} <= retained
    assert client.post('/api/workbench/v1/datasets/'+ack['id']+'/release-version',headers=headers,json={}).status_code==202
    cleanup_finished(app.state.store)
    assert all(not path.exists() for path in paths)
    # Only the analysed dataset was reclaimed; the others keep their inputs.
    remaining={row['dataset_id'] for row in client.get('/api/workbench/v1/version-datasets').json()['datasets']}
    assert ack['id'] not in remaining and {second.json()['id'],third.json()['id']} <= remaining
    assert 'rerun' not in client.get('/api/workbench/v1/jobs/'+job_id).json()['allowed_actions']
    assert client.post(base+'/jobs',headers=headers,json=analysis).json()['id']==job_id
    cleaned=client.post(base+'/jobs',headers=headers,json=dict(analysis,request_key='new-analysis'))
    assert cleaned.status_code==410 and cleaned.json()['error_code']=='version_data_cleaned'


def test_two_users_and_projects_admit_version_data_independently(tmp_path,internal_tool):
    from concurrent.futures import ThreadPoolExecutor
    state,config=internal_tool;app,first,first_headers,first_base=service(tmp_path,config)
    with app.state.store.db() as db:actor=dict(db.execute('SELECT * FROM users').fetchone())
    second_actor=app.state.auth.create_user('second','synthetic-password-1234',actor=actor)
    project=app.state.auth.create_project(actor,'other',second_actor['id'])
    second=TestClient(app)
    session=second.post('/api/workbench/v1/login',headers={'Origin':'http://testserver'},json={'username':'second','password':'synthetic-password-1234'}).json()
    second_headers={'Origin':'http://testserver','X-CSRF-Token':session['csrf']}
    second_base='/api/workbench/v1/projects/'+project['id']
    choices=[group(first,first_headers,first_base),group(second,second_headers,second_base)]
    def submit(index):
        client,headers,base=(first,first_headers,first_base) if index==0 else (second,second_headers,second_base)
        return client.post(base+'/version-import',headers=headers,json={'groups':[choices[index]],'request_key':'concurrent-'+str(index)})
    with ThreadPoolExecutor(2) as pool:results=list(pool.map(submit,[0,1]))
    assert sorted(result.status_code for result in results)==[202,202]
    assert not [value for value in state['calls'] if value['action']=='download']
    with app.state.store.db() as db:assert db.execute('SELECT COUNT(*) FROM datasets').fetchone()[0]==2


def test_explicit_release_of_ready_version_data_frees_capacity(tmp_path,internal_tool):
    from perfsage.workbench.version_lifecycle import cleanup_finished
    state,config=internal_tool;app,client,headers,base=service(tmp_path,config)
    selected=group(client,headers,base)
    ack=client.post(base+'/version-import',headers=headers,json={'groups':[selected],'request_key':'release'}).json()
    run_prepare(app,ack['id'])
    url='/api/workbench/v1/datasets/'+ack['id']+'/release-version'
    assert client.post(url,json={}).status_code==403
    assert client.post(url,headers=headers,json={}).status_code==202
    assert client.get('/api/workbench/v1/version-capacity').json()['status']=='cleanup_pending'
    datasets=client.get(base+'/datasets').json()['items']
    assert next(row for row in datasets if row['id']==ack['id'])['status']=='cleanup_pending'
    cleanup_finished(app.state.store)
    assert client.get('/api/workbench/v1/version-capacity').json()['dataset_id'] is None
    assert client.post(url,headers=headers,json={}).status_code==202


@pytest.mark.parametrize('removal', ['release', 'delete', 'legacy'])
def test_same_version_can_queue_analysis_after_removal(tmp_path,internal_tool,removal):
    state,config=internal_tool;app,client,headers,base=service(tmp_path,config)
    body={'groups':[group(client,headers,base)],'request_key':'original'}
    original=client.post(base+'/version-import',headers=headers,json=body)
    assert original.status_code==202,original.text
    original_id=original.json()['id']
    dataset_url='/api/workbench/v1/datasets/'+original_id
    if removal=='legacy':
        with app.state.store.db(write=True) as db:
            db.execute("UPDATE datasets SET request=json_remove(request,'$.version_import_key') WHERE id=?",(original_id,))
            db.execute("INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,dataset_id,created,updated) "
                       "SELECT 'legacy',project_id,creator,'prepare',?,'legacy',?,'completed',id,created,created FROM datasets WHERE id=?",
                       (body['request_key'],encode({'version_selection':body['groups']}),original_id))
        legacy=client.post(base+'/version-import',headers=headers,json=body)
        assert legacy.json()['job_id']=='legacy'
    if removal=='release':
        assert client.post(dataset_url+'/release-version',headers=headers,json={}).status_code==202
    else:
        assert client.delete(dataset_url,headers=headers).status_code==200

    replacement=client.post(base+'/version-import',headers=headers,json=body)
    assert replacement.status_code==202,replacement.text
    replacement_id=replacement.json()['id']
    assert replacement_id!=original_id
    assert client.post(base+'/version-import',headers=headers,json=body).json()==replacement.json()
    with app.state.store.db(write=True) as db:
        db.execute('INSERT INTO profiles(id,name,config) VALUES(?,?,?)',('profile-test','test',json.dumps({'workers':1})))
    analysis=client.post(base+'/jobs',headers=headers,json=dict(request_key='analysis',dataset_ids=[replacement_id],
        profile_id='profile-test',kind='trace'))
    assert analysis.status_code==202,analysis.text
    with app.state.store.db() as db:
        job=db.execute('SELECT status,request FROM jobs WHERE id=?',(analysis.json()['id'],)).fetchone()
        assert job['status']=='queued' and json.loads(job['request'])['dataset_ids']==[replacement_id]
    assert not any(call['action']=='download' for call in state['calls'])


def test_four_groups_real_http_download_prepare_and_idempotent_replay(tmp_path,internal_tool):
    state,config=internal_tool;app,client,headers,base=service(tmp_path,config)
    groups=[group(client,headers,base,side,n) for side in ('target','baseline') for n in (1,2)]
    result=client.post(base+'/version-import',headers=headers,json={'groups':groups,'request_key':'stable'})
    assert result.status_code==202,result.text
    assert 'synthetic-key' not in result.text
    ack=result.json();job=run_prepare(app,ack['id']);assert job['status']=='completed',job
    with app.state.store.db() as db:
        data=dict(db.execute('SELECT * FROM datasets WHERE id=?',(ack['id'],)).fetchone())
        assets=db.execute('SELECT * FROM assets WHERE dataset_id=?',(ack['id'],)).fetchall()
    assert data['status']=='ready' and len(assets)==4
    assert sorted(x['side'] for x in assets)==['baseline','baseline','target','target']
    assert all(Path(x['storage_path']).read_bytes()==TRACE for x in assets)
    assert len(json.loads(data['request'])['version_groups'])==4
    assert len([x for x in state['calls'] if x['action']=='download'])==4
    replay=client.post(base+'/version-import',headers=headers,json={'groups':groups,'request_key':'stable'})
    assert replay.json()['id']==ack['id'] and replay.json()['job_id']==job['id']
    # Replays expose the historical preparation job without redownloading.
    run_prepare(app,ack['id'])
    assert len([x for x in state['calls'] if x['action']=='download'])==4
    bad=dict(groups[0],version_id='b2')
    assert client.post(base+'/version-import',headers=headers,json={'groups':[bad],'request_key':'wrong'}).status_code==409


def test_http_download_keeps_observed_hash_without_checking_remote_content(tmp_path,internal_tool):
    state,config=internal_tool;app,client,headers,base=service(tmp_path,config)
    selected=group(client,headers,base)
    ack=client.post(base+'/version-import',headers=headers,json={'groups':[selected],'request_key':'changed'}).json()
    state['corrupt']=True
    assert run_prepare(app,ack['id'])['status']=='completed'
    with app.state.store.db() as db:asset=db.execute('SELECT * FROM assets').fetchone()
    assert Path(asset['storage_path']).read_bytes()==TRACE[:-1]+b'X'
    assert asset['sha256']==hashlib.sha256(TRACE[:-1]+b'X').hexdigest()
    assert not list(app.state.store.root.rglob('*.part'))


def test_hash_verified_input_is_not_promoted_to_valid_trace_by_preparation(tmp_path,internal_tool):
    state,config=internal_tool;state['invalid_format']=True
    app,client,headers,base=service(tmp_path,config)
    selected=group(client,headers,base)
    ack=client.post(base+'/version-import',headers=headers,json={'groups':[selected],'request_key':'format'}).json()
    job=run_prepare(app,ack['id'])
    assert job['status']=='completed' and job['error_code'] is None
    # Fast registration classifies extensions; the kernel owns actual parsing.
    # Integrity verification cannot establish facts or a normal result.
    from perfsage.vnext import tasks
    from test_workbench_execution import explicit_configuration
    with app.state.store.db() as db:
        manifest=json.loads(db.execute('SELECT manifest FROM datasets WHERE id=?',(ack['id'],)).fetchone()[0])
    workspace=tmp_path/'analysis'
    task=tasks.submit_trace_task(workspace,'invalid-content',[manifest['entries'][0]['path']],configuration=explicit_configuration())
    result=tasks.execute_task(workspace,task['run_id'])
    payload=json.loads(Path(result['artifacts']['analysis.json']).read_text(encoding='utf-8'))
    assert payload['metrics']==[] and payload['findings']==[]
    assert not any(source.get('status')=='observed' for source in payload['sources'])
    assert result['input_notice']['invalid_traces']==1


def test_catalog_pages_are_combined_and_cursor_loops_rejected(tmp_path,internal_tool):
    state,config=internal_tool;state['pages']=True
    app,client,headers,base=service(tmp_path,config)
    selected=group(client,headers,base)
    assert selected['candidate_ids']==['o1','o2']
    state['loop']=True
    products=client.post(base+'/version/products',headers=headers,json={}).json()
    versions=client.post(base+'/version/versions',headers=headers,json={'parent_query_id':products['query_id'],'selected_id':'p'}).json()
    assert client.post(base+'/version/files',headers=headers,json={'parent_query_id':versions['query_id'],'selected_id':'b1'}).status_code==422


def test_configuration_file_and_missing_provider(tmp_path,internal_tool):
    _,config=internal_tool
    settings=dict(schema='workbench-deployment/1',allowed_hosts=['127.0.0.1:8765'],allowed_origins=['http://127.0.0.1:8765'],secure_cookies=False,version_source=config)
    path=tmp_path/'deployment.json';path.write_text(json.dumps(settings))
    assert load_deployment(path,8765)['version_source']['id']=='synthetic'
    app,client,headers,base=service(tmp_path/'missing',None)
    assert client.post(base+'/version/products',headers=headers,json={}).status_code==503
    assert client.post(base+'/version/products',json={}).status_code==403


def test_partial_download_checkpoint_resumes_without_redownloading_finished_file(tmp_path,internal_tool):
    state,config=internal_tool;state['pages']=True
    app,client,headers,base=service(tmp_path,config)
    selected=group(client,headers,base)
    ack=client.post(base+'/version-import',headers=headers,json={'groups':[selected],'request_key':'partial'}).json()
    state['fail_candidate']='o2'
    assert run_prepare(app,ack['id'])['status']=='partial'
    with app.state.store.db() as db:
        data=db.execute('SELECT * FROM datasets WHERE id=?',(ack['id'],)).fetchone()
        assert data['status']=='ready' and data['error_code']=='partial_inputs'
        assert len(json.loads(data['request'])['version_completed'])==1
        manifest=json.loads(data['manifest'])
        assert len(manifest['entries'])==1 and len(manifest['errors'])==1
        assert manifest['errors'][0]['error_code']=='object_unavailable'
    state['fail_candidate']=None
    assert run_prepare(app,ack['id'])['status']=='completed'
    downloads=[x['candidate_id'] for x in state['calls'] if x['action']=='download']
    assert sorted(downloads)==['o1','o2','o2'] and downloads[-1]=='o2'


@pytest.mark.parametrize('late_attempt',[False,True])
def test_cancel_or_late_attempt_never_publishes_download(tmp_path,internal_tool,late_attempt):
    state,config=internal_tool;app,client,headers,base=service(tmp_path,config)
    selected=group(client,headers,base)
    ack=client.post(base+'/version-import',headers=headers,json={'groups':[selected],'request_key':'cancel'}).json()
    def interrupt():
        with app.state.store.db(write=True) as db:
            db.execute('UPDATE jobs SET '+('attempt=attempt+1' if late_attempt else 'cancel_requested=1')+' WHERE id=?',(ack['id'],))
    state['on_download']=interrupt
    result=run_prepare(app,ack['id'])
    if not late_attempt:assert result['status']=='cancelled'
    with app.state.store.db() as db:
        assert db.execute('SELECT COUNT(*) FROM assets WHERE dataset_id=?',(ack['id'],)).fetchone()[0]==0
        assert db.execute('SELECT status FROM datasets WHERE id=?',(ack['id'],)).fetchone()[0]!='ready'
    state['on_download']=None
    assert run_prepare(app,ack['id'])['status']=='completed'
