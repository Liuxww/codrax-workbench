"""Synthetic chunk protocol: retries, quota, ownership, restart and publication."""
import hashlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from test_workbench_app import service


@pytest.fixture
def chunks(service,monkeypatch):
    import perfsage.workbench.upload_sessions as module
    monkeypatch.setattr(module,'CHUNK_SIZE',8)
    app,client,headers,project,_=service
    return app,client,headers,'/api/workbench/v1/projects/'+project['id']+'/uploads/sessions'


def begin(chunks,content=b'abcdefghijklmnopqrstuvwxyz',name='sample.ftrace',digest=None):
    _,client,headers,base=chunks
    return client.post(base,headers=headers,json=dict(name=name,size=len(content),
                       sha256=digest or hashlib.sha256(content).hexdigest()))


def send(chunks,session,index,content):
    _,client,headers,base=chunks
    return client.post(base+'/'+session+'/chunks/'+str(index),content=content,
                       headers={**headers,'X-Chunk-SHA256':hashlib.sha256(content).hexdigest()})


def assert_unpublished(app):
    with app.state.store.db() as db:
        for table in ('assets','datasets','jobs'):
            assert db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0]==0


def test_out_of_order_parallel_retry_resume_and_idempotent_complete(chunks):
    from perfsage.workbench.upload_sessions import UploadSessions
    app,client,headers,base=chunks;content=b'abcdefghijklmnopqrstuvwxyz'
    session=begin(chunks).json()['session_id']
    assert send(chunks,session,3,content[24:]).status_code==200
    with ThreadPoolExecutor(max_workers=3) as pool:
        replies=list(pool.map(lambda index:send(chunks,session,index,content[index*8:(index+1)*8]),[2,0,1]))
    assert all(reply.status_code==200 for reply in replies)
    assert send(chunks,session,0,content[:8]).status_code==200
    assert send(chunks,session,0,b'wrong!!!').status_code==409
    resumed=begin(chunks).json();assert resumed['session_id']==session
    assert resumed['received']==[0,1,2,3]
    with app.state.store.db() as db:
        actor=db.execute("SELECT id FROM users WHERE username='analyst'").fetchone()[0]
        project=db.execute('SELECT id FROM projects').fetchone()[0]
    restarted=UploadSessions(app.state.store,{'max_upload_bytes':1024**3,'max_project_bytes':2*1024**3,'max_files':10000})
    assert restarted.status(session,project,actor)['received']==[0,1,2,3]
    assert len(list((app.state.store.project_dir(project)/'uploads').glob('*.part')))==1
    first=client.post(base+'/'+session+'/complete',headers=headers)
    assert first.status_code==202,first.text
    second=client.post(base+'/'+session+'/complete',headers=headers)
    assert second.status_code==202 and first.json()['id']==second.json()['id']
    assert first.json()['job']['id']==second.json()['job']['id']
    with app.state.store.db() as db:
        asset=db.execute('SELECT * FROM assets').fetchone()
        assert asset['size']==len(content) and asset['sha256']==hashlib.sha256(content).hexdigest()
        assert Path(asset['storage_path']).read_bytes()==content
        assert db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]==1
    assert not list((app.state.store.project_dir(project)/'uploads').glob('*.part*'))


def test_chunk_validation_missing_chunks_and_whole_checksum(chunks):
    app,client,headers,base=chunks
    session=begin(chunks,b'abcdefghi',digest='0'*64).json()['session_id']
    assert client.post(base+'/'+session+'/complete',headers=headers).status_code==409
    assert send(chunks,session,0,b'abcdefghi').status_code==422
    assert send(chunks,session,0,b'abc').status_code==422
    assert send(chunks,session,-1,b'abc').status_code==422
    bad=client.post(base+'/'+session+'/chunks/0',content=b'abcdefgh',headers={**headers,'X-Chunk-SHA256':'0'*64})
    assert bad.status_code==422
    assert send(chunks,session,0,b'abcdefgh').status_code==200
    assert send(chunks,session,1,b'i').status_code==200
    result=client.post(base+'/'+session+'/complete',headers=headers)
    assert result.status_code==409 and result.json()['error_code']=='upload_checksum_mismatch'
    assert_unpublished(app)
    assert client.delete(base+'/'+session,headers=headers).status_code==200
    assert client.delete(base+'/'+session,headers=headers).status_code==200
    assert client.get(base,headers=headers).json()['items']==[]
    assert send(chunks,session,0,b'abcdefgh').status_code==409


@pytest.mark.parametrize('service',[{'max_project_bytes':20}],indirect=True)
def test_sessions_reserve_quota_once_and_cancel_releases_it(chunks):
    _,client,headers,base=chunks
    first=begin(chunks,b'x'*16).json()
    assert begin(chunks,b'x'*16).json()['session_id']==first['session_id']
    assert begin(chunks,b'y'*8).status_code==507
    legacy=client.post(base[:-len('/sessions')],params={'name':'legacy.ftrace'},content=b'z'*5,headers=headers)
    assert legacy.status_code==507
    assert client.delete(base+'/'+first['session_id'],headers=headers).status_code==200
    assert begin(chunks,b'y'*8).status_code==200


def test_missing_reservation_cannot_bypass_project_admission(chunks):
    app,client,headers,base=chunks
    session=begin(chunks,b'abcdefgh').json()['session_id']
    with app.state.store.db(write=True) as db:
        assert db.execute('SELECT COUNT(*) FROM input_capacity_reservations').fetchone()[0]==1
        db.execute('DELETE FROM input_capacity_reservations')
    assert send(chunks,session,0,b'abcdefgh').status_code==409
    assert_unpublished(app)
    assert client.delete(base+'/'+session,headers=headers).status_code==200


def test_sessions_owner_and_csrf_are_checked(chunks):
    _,client,headers,base=chunks
    session=begin(chunks).json()['session_id']
    assert client.post(base,json={}).status_code==403
    other=client.post('/api/workbench/v1/login',json={'username':'outsider','password':'synthetic-password-1234'},
                      headers={'Origin':'http://testserver'}).json()
    other_headers={'Origin':'http://testserver','X-CSRF-Token':other['csrf']}
    assert client.get(base+'/'+session).status_code==404
    assert client.get(base).json()['items']==[]
    assert client.delete(base+'/'+session,headers=other_headers).status_code==404


def test_complete_recovers_after_asset_commit_before_session_receipt(chunks,monkeypatch):
    from perfsage.workbench.upload_sessions import UploadSessions
    app,client,headers,base=chunks
    session=begin(chunks,b'abcdefgh').json()['session_id']
    assert send(chunks,session,0,b'abcdefgh').status_code==200
    original=UploadSessions._save;fail=[True]
    def fail_once(self,value):
        if value['status']=='completed' and fail[0]:
            fail[0]=False;raise RuntimeError('synthetic interrupted completion receipt')
        return original(self,value)
    monkeypatch.setattr(UploadSessions,'_save',fail_once)
    with pytest.raises(RuntimeError,match='synthetic interrupted'):client.post(base+'/'+session+'/complete',headers=headers)
    assert client.post(base+'/'+session+'/complete',headers=headers).status_code==202
    with app.state.store.db() as db:
        for table in ('assets','datasets','jobs'):assert db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0]==1


def test_interrupted_chunk_has_no_receipt_and_releases_request_capacity(chunks):
    import asyncio
    from starlette.requests import Request,ClientDisconnect
    from perfsage.workbench.upload_sessions import MAX_ACTIVE_CHUNKS
    app,client,headers,base=chunks
    session=begin(chunks,b'abcdefgh').json()['session_id']
    endpoint=next(route.endpoint for route in app.routes if getattr(route,'path','').endswith('/chunks/{index}'))
    project=base.split('/')[5]
    for _ in range(MAX_ACTIVE_CHUNKS+1):
        messages=iter([{'type':'http.request','body':b'abc','more_body':True},{'type':'http.disconnect'}])
        async def receive():return next(messages)
        values={**headers,'cookie':'perfsage_session='+client.cookies.get('perfsage_session')}
        request=Request({'type':'http','method':'POST','path':'/synthetic','query_string':b'',
                         'headers':[(key.lower().encode(),value.encode()) for key,value in values.items()]},receive)
        with pytest.raises(ClientDisconnect):asyncio.run(endpoint(project,session,0,request))
    assert client.get(base+'/'+session).json()['received']==[]
    assert_unpublished(app)
    assert send(chunks,session,0,b'abcdefgh').status_code==200


def test_real_uvicorn_http_parallel_chunks(chunks,monkeypatch):
    import socket
    import threading
    import time
    import httpx
    import uvicorn
    import perfsage.workbench.upload_sessions as module
    chunk_size=4*1024*1024
    monkeypatch.setattr(module,'CHUNK_SIZE',chunk_size)
    app,_,_,_=chunks
    listener=socket.socket();listener.bind(('127.0.0.1',0));listener.listen(128)
    port=listener.getsockname()[1]
    server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=port,log_level='error',access_log=False))
    thread=threading.Thread(target=server.run,kwargs={'sockets':[listener]},daemon=True);thread.start()
    try:
        deadline=time.monotonic()+10
        while not server.started and thread.is_alive() and time.monotonic()<deadline:time.sleep(.01)
        assert server.started
        with httpx.Client(base_url=f'http://127.0.0.1:{port}',headers={'Host':'testserver','Origin':'http://testserver'},timeout=10,trust_env=False) as client:
            login=client.post('/api/workbench/v1/login',json={'username':'analyst','password':'synthetic-password-1234'})
            assert login.status_code==200,login.text
            client.headers['X-CSRF-Token']=login.json()['csrf']
            with app.state.store.db() as db:project=db.execute('SELECT id FROM projects').fetchone()[0]
            base='/api/workbench/v1/projects/'+project+'/uploads/sessions'
            content=b's'*(4*chunk_size)+b'synthetic tail'
            session=client.post(base,json=dict(name='socket.ftrace',size=len(content),sha256=hashlib.sha256(content).hexdigest())).json()['session_id']
            def upload(index):
                block=content[index*chunk_size:(index+1)*chunk_size]
                return client.post(base+'/'+session+'/chunks/'+str(index),content=block,
                                   headers={'X-Chunk-SHA256':hashlib.sha256(block).hexdigest()})
            with ThreadPoolExecutor(max_workers=4) as pool:
                replies=list(pool.map(upload,range((len(content)+chunk_size-1)//chunk_size)))
            assert all(reply.status_code==200 for reply in replies)
            assert client.get('/health').status_code==200
            assert client.post(base+'/'+session+'/complete').status_code==202
            with app.state.store.db() as db:asset=db.execute('SELECT * FROM assets').fetchone()
            assert Path(asset['storage_path']).read_bytes()==content
    finally:
        server.should_exit=True;thread.join(10);listener.close()
    assert not thread.is_alive()
