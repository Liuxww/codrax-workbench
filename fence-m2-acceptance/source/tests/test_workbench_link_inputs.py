import io
import json
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from threading import Thread
from zipfile import ZipFile
import pytest
from test_workbench_app import service
from test_workbench_version_flow import TRACE,run_prepare
from perfsage.workbench.link_inputs import validate_links
from perfsage.workbench.contracts import WorkbenchError

API='/api/workbench/v1'


@pytest.fixture
def link_server():
    archive=io.BytesIO()
    with ZipFile(archive,'w') as zipfile:zipfile.writestr('case/a.ftrace',TRACE)
    state=dict(calls=[],errors={})
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_GET(self):
            state['calls'].append(self.path)
            code=state['errors'].get(self.path)
            if code:
                self.send_response(code)
                if code==302:self.send_header('Location','/a.ftrace')
                self.end_headers();return
            data=archive.getvalue() if self.path=='/traces.zip' else TRACE
            self.send_response(200);self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    try:yield state,'http://127.0.0.1:'+str(server.server_port)
    finally:server.shutdown();server.server_close();thread.join()


def admit(service,links,key='links'):
    app,client,headers,project,_=service
    return client.post(API+'/projects/'+project['id']+'/download-links',json=dict(links=links,request_key=key),headers=headers)


def test_admission_is_async_idempotent_and_prepares_trace_zip(service,link_server):
    app,client,headers,project,_=service;state,url=link_server
    links=[dict(url=url+'/a.ftrace?token=synthetic',side='target'),dict(url=url+'/traces.zip',side='baseline')]
    result=admit(service,links);assert result.status_code==202,result.text
    ack=result.json();assert state['calls']==[]
    replay=admit(service,links).json();assert replay['id']==ack['id'] and replay['job']['id']==ack['job']['id']
    assert admit(service,[dict(url=url+'/b.ftrace')]).status_code==409
    public=next(item for item in client.get(API+'/datasets').json()['items'] if item['id']==ack['id'])
    assert public['source_type']=='link' and public['name']=='a.ftrace；traces.zip'
    assert public['sides']==['baseline','target'] and 'token=' not in json.dumps(public)
    job=run_prepare(app,ack['job']['id']);assert job['status']=='completed',job
    assert state['calls']==['/a.ftrace?token=synthetic','/traces.zip']
    with app.state.store.db() as db:
        manifest=json.loads(db.execute('SELECT manifest FROM datasets WHERE id=?',(ack['id'],)).fetchone()[0])
        paths=[Path(row[0]) for row in db.execute('SELECT storage_path FROM assets WHERE dataset_id=?',(ack['id'],))]
    assert {entry['side'] for entry in manifest['entries']}=={'target','baseline'}
    run_prepare(app,ack['job']['id']);assert len(state['calls'])==2
    assert client.delete(API+'/datasets/'+ack['id'],headers=headers).status_code==200
    assert all(not path.exists() for path in paths)


def test_resume_reuses_finished_links_and_aborts_failed_parts(service,link_server):
    app,_,_,_,_=service;state,url=link_server;state['errors']['/b.ftrace']=503
    ack=admit(service,[dict(url=url+'/a.ftrace'),dict(url=url+'/b.ftrace')]).json()
    failed=run_prepare(app,ack['job']['id']);assert failed['status']=='failed' and failed['error_code']=='provider_unavailable'
    assert not list(app.state.store.root.rglob('*.part'))
    state['errors'].clear()
    assert run_prepare(app,ack['job']['id'])['status']=='completed'
    assert state['calls']==['/a.ftrace','/b.ftrace','/b.ftrace']
    with app.state.store.db() as db:assert db.execute('SELECT COUNT(*) FROM assets WHERE dataset_id=?',(ack['id'],)).fetchone()[0]==2


def test_cancelled_download_is_unpublished_and_resumable(service,link_server,monkeypatch):
    app,_,_,_,_=service;_,url=link_server
    ack=admit(service,[dict(url=url+'/a.ftrace')]).json();job_id=ack['job']['id']
    from perfsage.workbench import link_inputs
    original=link_inputs.download_url
    def cancel(url,sink,*args,**kwargs):
        sink.write(TRACE)
        with app.state.store.db(write=True) as db:db.execute('UPDATE jobs SET cancel_requested=1 WHERE id=?',(job_id,))
    monkeypatch.setattr(link_inputs,'download_url',cancel)
    assert run_prepare(app,job_id)['status']=='cancelled'
    with app.state.store.db() as db:assert not db.execute('SELECT 1 FROM assets WHERE dataset_id=?',(ack['id'],)).fetchone()
    assert not list(app.state.store.root.rglob('*.part'))
    monkeypatch.setattr(link_inputs,'download_url',original)
    assert run_prepare(app,job_id)['status']=='completed'


def test_no_redirects_and_csrf_required(service,link_server):
    app,client,_,project,_=service;state,url=link_server
    route=API+'/projects/'+project['id']+'/download-links'
    assert client.post(route,json=dict(links=[dict(url=url+'/a.ftrace')],request_key='no-csrf')).status_code==403
    state['errors']['/redirect.sys']=302
    ack=admit(service,[dict(url=url+'/redirect.sys')]).json()
    assert run_prepare(app,ack['job']['id'])['status']=='failed'
    assert state['calls']==['/redirect.sys']


@pytest.mark.parametrize('link',[
    {'url':'file:///tmp/a.ftrace'},{'url':'ftp://server/a.ftrace'},
    {'url':'http://user:secret@server/a.ftrace'},{'url':'http://server/a.ftrace#fragment'},
    {'url':'http://server:invalid/a.ftrace'},{'url':'http://server/a.ftrace\n'},
    {'url':'http://server/a.xlsx'},{'url':'http://server/a.exe'},
    {'url':'http://server/','name':'../a.ftrace'},
])
def test_bad_links_rejected_before_download(link):
    with pytest.raises(WorkbenchError):validate_links([link],10)


def test_download_endpoint_can_use_explicit_filename():
    assert validate_links([dict(url='https://server/download?id=1',name='capture.ftrace')],10)[0]['name']=='capture.ftrace'


def test_duplicate_links_rejected():
    with pytest.raises(WorkbenchError,match='duplicate_download_url'):
        validate_links([dict(url='http://server/a.sys')]*2,10)


def test_late_download_cannot_publish_into_new_attempt(service,link_server,monkeypatch):
    app,_,_,_,_=service;_,url=link_server
    ack=admit(service,[dict(url=url+'/a.ftrace')]).json();job_id=ack['job']['id']
    from perfsage.workbench import link_inputs
    def stale(url,sink,*args,**kwargs):
        sink.write(TRACE)
        with app.state.store.db(write=True) as db:db.execute('UPDATE jobs SET attempt=attempt+1 WHERE id=?',(job_id,))
    monkeypatch.setattr(link_inputs,'download_url',stale)
    job=run_prepare(app,job_id);assert job['status']=='running' and job['attempt']==2
    with app.state.store.db() as db:assert not db.execute('SELECT 1 FROM assets WHERE dataset_id=?',(ack['id'],)).fetchone()
    assert not list(app.state.store.root.rglob('*.part'))


def test_download_enforces_frozen_size_budget(service,link_server):
    app,_,_,_,_=service;_,url=link_server
    ack=admit(service,[dict(url=url+'/a.ftrace')]).json()
    with app.state.store.db(write=True) as db:
        data=db.execute('SELECT request FROM datasets WHERE id=?',(ack['id'],)).fetchone()
        request=json.loads(data[0]);request['limits']['max_upload_bytes']=1
        db.execute('UPDATE datasets SET request=? WHERE id=?',(json.dumps(request),ack['id']))
    job=run_prepare(app,ack['job']['id']);assert job['status']=='failed' and job['error_code']=='upload_too_large'
    assert not list(app.state.store.root.rglob('*.part'))
