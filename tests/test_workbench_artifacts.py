"""Artifact authorization/publication boundary, independent of engine tests."""
import hashlib
import json
import time
from test_workbench_app import service
from perfsage.workbench.storage import encode
from perfsage.workbench.artifacts import publish_job,_scopes


def registered(service):
    app,client,headers,project,_=service
    store=app.state.store
    with store.db() as db:creator=db.execute("SELECT id FROM users WHERE username='analyst'").fetchone()[0]
    root=store.project_dir(project['id'])/'safe';root.mkdir()
    report=root/'report.html';report.write_text('<script>untrusted()</script>',encoding='utf-8')
    analysis=root/'analysis.json';analysis.write_text(encode({'findings':[],'groups':[],'ledgers':{},'limitations':['<img src=x onerror=alert(1)>']}),encoding='utf-8')
    with store.db(write=True) as db:
        db.execute('INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,engine_run_id,attempt,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                   ('job',project['id'],creator,'analysis','r','d',encode({'kind':'trace'}),'running','run',1,time.time(),time.time()))
    result={'status':'completed','run_id':'run','artifacts':{'report.html':str(report),'analysis.json':str(analysis)}}
    return store,result


def test_only_confirmed_current_authorized_attempt_publishes(service):
    store,result=registered(service)
    publish_job(store,'job',dict(result,status='running'),attempt=1)
    publish_job(store,'job',result,attempt=0)
    with store.db() as db:assert db.execute('SELECT COUNT(*) FROM artifacts').fetchone()[0]==0
    with store.db(write=True) as db:db.execute('UPDATE jobs SET cancel_requested=1')
    publish_job(store,'job',result,attempt=1)
    with store.db() as db:assert db.execute('SELECT COUNT(*) FROM artifacts').fetchone()[0]==0
    with store.db(write=True) as db:db.execute('UPDATE jobs SET cancel_requested=0')
    publish_job(store,'job',result,attempt=1);publish_job(store,'job',result,attempt=1)
    with store.db() as db:assert db.execute('SELECT COUNT(*) FROM artifacts').fetchone()[0]==2


def test_direct_online_sandbox_and_download_is_attachment(service):
    store,result=registered(service);publish_job(store,'job',result,attempt=1)
    app,client,headers,project,_=service
    items=client.get('/api/workbench/v1/jobs/job/artifacts').json()['items']
    artifact=next(row for row in items if row['name']=='report.html')
    url='/api/workbench/v1/artifacts/'+artifact['id']
    online=client.get(url+'/online?load_id=not-a-script')
    assert online.status_code==200
    assert 'sandbox allow-scripts' in online.headers['content-security-policy']
    assert 'allow-same-origin' not in online.headers['content-security-policy']
    assert 'no-store' in online.headers['cache-control']
    assert 'untrusted()' not in online.text and 'file://' not in online.text
    assert 'attachment' in client.get(url+'/download').headers['content-disposition']
    assert client.get(url+'/../../service.sqlite').status_code==404
    assert client.get('/api/workbench/v1/jobs/job/evidence/unregistered').status_code==404
    # Hash mutation never silently replaces a published revision.
    from pathlib import Path
    Path(result['artifacts']['report.html']).write_text('changed',encoding='utf-8')
    assert client.get(url+'/download').status_code==409


def test_saved_scope_requires_matching_registered_observation():
    entry={'path':'one.ftrace'}
    row={'evidence_refs':['one.ftrace'],'source_id':'source','thread_id':42,'start_ns':100,'end_ns':200}
    scope=list(_scopes(row,entry))
    assert scope==[{'source_id':'source','thread_id':42,'start_ns':100,'end_ns':200,'range_status':'registered','interval':'half_open'}]
    assert list(_scopes(row,{'path':'two.ftrace'}))==[]


def test_startup_json_is_internal_even_for_direct_download(service):
    store,result=registered(service)
    with store.db(write=True) as db:db.execute('UPDATE jobs SET request=? WHERE id=?',(encode({'kind':'startup'}),'job'))
    publish_job(store,'job',result,attempt=1)
    _,client,_,_,_=service
    assert [row['name'] for row in client.get('/api/workbench/v1/jobs/job/artifacts').json()['items']]==['report.html']
    with store.db() as db:internal=db.execute("SELECT id FROM artifacts WHERE name='analysis.json'").fetchone()[0]
    assert client.get('/api/workbench/v1/artifacts/'+internal+'/download').status_code==404


def test_job_progress_is_shared_by_list_and_detail(service):
    store,_=registered(service)
    progress=dict(stage='parse',finished=2,total=5,unit='traces')
    with store.db(write=True) as db:
        db.execute('UPDATE jobs SET projection=? WHERE id=?',(encode(dict(phase='analysis',execution_progress=progress)),'job'))
    _,client,_,_,_=service
    listed=client.get('/api/workbench/v1/jobs').json()['items'][0]
    detail=client.get('/api/workbench/v1/jobs/job').json()
    assert listed['progress']['execution_progress']==detail['progress']['execution_progress']==progress


def test_json_download_preserves_path_like_root_labels_and_order(service):
    store,result=registered(service)
    from pathlib import Path
    import json
    roots=[{'name':'/system/example#work 高负载','function_name':'C:/literal/function','duration_ns':100},
           {'name':'second cause','duration_ns':50}]
    payload={'root_causes':roots,'root_cause_names':['/first/name','second'],
             'trace_path':'C:/controlled/private.trace','evidence_refs':['C:/controlled/private.trace']}
    Path(result['artifacts']['analysis.json']).write_text(json.dumps(payload),encoding='utf-8')
    publish_job(store,'job',result,attempt=1)
    _,client,_,_,_=service
    items=client.get('/api/workbench/v1/jobs/job/artifacts').json()['items']
    asset=next(row for row in items if row['name']=='analysis.json')
    response=client.get('/api/workbench/v1/artifacts/'+asset['id']+'/download')
    assert response.status_code==200
    projected=response.json()
    assert projected['root_causes']==roots and projected['root_cause_names']==payload['root_cause_names']
    assert projected['trace_path']=='' and projected['evidence_refs']==[]
    assert json.loads(Path(result['artifacts']['analysis.json']).read_text(encoding='utf-8'))==payload
