"""Database paths become bounded platform GET downloads and scoped tool inputs."""
import io
import json
import time
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from threading import Thread
from zipfile import ZipFile
import pytest
from test_workbench_version_flow import service,group,run_prepare,TRACE
from test_workbench_version_local import local_tool
from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.version_path_downloads import logical_path,validate_download
from perfsage.workbench import worker


@pytest.mark.parametrize('status,retryable,code',[
    (429,True,'provider_unavailable'),(500,True,'provider_unavailable'),
    (502,True,'provider_unavailable'),(503,True,'provider_unavailable'),
    (504,True,'provider_unavailable'),(400,False,'provider_unavailable'),
    (401,False,'authentication_failed'),(403,False,'authentication_failed'),
    (404,False,'object_unavailable'),(302,False,'provider_unavailable'),
    (501,False,'provider_unavailable'),
])
def test_download_http_error_retryability(monkeypatch,status,retryable,code):
    from urllib.error import HTTPError
    from perfsage.workbench import version_path_downloads
    class Opener:
        def open(self,*args,**kwargs):
            raise HTTPError('http://example.test/trace.sys',status,'synthetic',{},None)
    monkeypatch.setattr(version_path_downloads,'build_opener',lambda *args:Opener())
    with pytest.raises(WorkbenchError) as caught:
        version_path_downloads.download_path({'base_url':'http://example.test'},'trace.sys',None,lambda:False,10)
    assert caught.value.code==code
    assert caught.value.status==503
    assert caught.value.retryable is retryable
    assert 'trace.sys' in caught.value.message and 'HTTP %d'%status in caught.value.message
    assert isinstance(caught.value.__cause__,HTTPError)
    assert caught.value.__cause__.code==status
    assert caught.value.http_status==status
    assert 'example.test' not in caught.value.message


@pytest.fixture
def download_server():
    zipped=io.BytesIO()
    with ZipFile(zipped,'w') as archive:
        for name in ('case1.json','case2.json'):
            archive.writestr(name,json.dumps([dict(test_case_name=name,execution_id='once',operation_name='scroll',start_us=1000000,end_us=1020000)]))
    state={'calls':[],'failure':None,'payload':zipped.getvalue()}
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_GET(self):
            state['calls'].append(self.path)
            if state.get('header_delay'):time.sleep(state['header_delay'])
            failures=state['failure']
            if failures and self.path.endswith(tuple(failures) if isinstance(failures,list) else failures):
                self.send_error(state.get('failure_statuses',{}).get(self.path.rsplit('/',1)[-1],state.get('failure_status',404)));return
            data=(state['payload'] if self.path.endswith('operations.zip') else
                  json.dumps({'8:1':{'42':'/data/music'}}).encode() if self.path.endswith(('io-map.json','inode.txt')) else TRACE)
            self.send_response(200);self.send_header('Content-Length',str(len(data)+(20 if state.get('truncated') else 0)));self.end_headers()
            if state.get('body_delay'):time.sleep(state['body_delay'])
            try:self.wfile.write(data)
            except (BrokenPipeError,ConnectionResetError):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    try:yield state,'http://127.0.0.1:'+str(server.server_port)+'/files'
    finally:server.shutdown();server.server_close();thread.join()


@pytest.mark.parametrize('budget,expected',[(3600,60),(10,10)])
def test_response_wait_allows_slow_auxiliary_generation_without_exceeding_budget(monkeypatch,budget,expected):
    from perfsage.workbench import version_path_downloads as downloads
    class Opener:
        def open(self,*args,**kwargs):
            assert kwargs['timeout']==expected
            raise TimeoutError('synthetic header wait')
    monkeypatch.setattr(downloads,'build_opener',lambda *args:Opener())
    with pytest.raises(WorkbenchError) as caught:
        downloads.download_path({'base_url':'http://example.test'},'inode.json',None,lambda:False,budget)
    assert caught.value.code=='timeout' and caught.value.retryable


def test_wrapped_socket_timeout_is_reported_as_timeout(monkeypatch):
    from urllib.error import URLError
    from perfsage.workbench import version_path_downloads as downloads
    class Opener:
        def open(self,*args,**kwargs):raise URLError(TimeoutError('synthetic connect wait'))
    monkeypatch.setattr(downloads,'build_opener',lambda *args:Opener())
    with pytest.raises(WorkbenchError) as caught:
        downloads.download_path({'base_url':'http://example.test'},'inode.json',None,lambda:False,3600)
    assert caught.value.code=='timeout' and caught.value.status==504 and caught.value.retryable


def test_auxiliary_endpoint_can_wait_longer_than_old_five_second_limit(download_server):
    from perfsage.workbench.version_path_downloads import download_path
    state,url=download_server;state['header_delay']=5.2
    class Sink:
        limits={'max_upload_bytes':1024*1024}
        size=0
        def __init__(self):self.data=bytearray()
        def write(self,data):self.data.extend(data);self.size+=len(data)
    sink=Sink()
    download_path({'base_url':url},'capture/io-map.json',sink,lambda:False,60)
    assert json.loads(sink.data)=={'8:1':{'42':'/data/music'}}


def configure_paths(local_tool,url):
    script=Path(local_tool['script'])
    text=script.read_text()
    text=text.replace("if c.get('error'):r=", "if action=='lookup':r['items']=[dict(file_path='capture/a.ftrace',path_prefix='capture/'),dict(file_path='capture/b.ftrace',path_prefix='capture/')]\nif c.get('error'):r=")
    script.write_text(text)
    local_tool['download']=dict(base_url=url,operations_suffix='operations.zip',io_map_suffix='io-map.json')
    script.parent.joinpath('scope_catalog.py').write_text("import sys,json\nfrom pathlib import Path\nr=json.loads(Path(sys.argv[2]).read_text());rows=[]\nfor p in r['operation_files']:rows.extend(json.loads(Path(p).read_text()))\nPath(sys.argv[4]).write_text(json.dumps(rows))\n")
    script.parent.joinpath('io_file_map.py').write_text("import sys,json\nfrom pathlib import Path\nr=json.loads(Path(sys.argv[2]).read_text());Path(sys.argv[4]).write_text(Path(r['io_map_file']).read_text())\n")


def test_platform_downloads_auxiliary_once_and_passes_actual_tools(tmp_path,local_tool,download_server,monkeypatch):
    state,url=download_server;configure_paths(local_tool,url)
    app,client,headers,base=service(tmp_path/'workspace',local_tool)
    selected=group(client,headers,base)
    with app.state.store.db() as db:
        rows=db.execute("SELECT value FROM settings WHERE key LIKE 'version-query:%'").fetchall()
    assert any('file_path' in row[0] for row in rows)
    response=client.post(base+'/version-import',json={'groups':[selected],'request_key':'paths'},headers=headers).json()
    with app.state.store.db() as db:
        frozen=json.loads(db.execute('SELECT request FROM datasets WHERE id=?',(response['id'],)).fetchone()[0])
    units=frozen['version_execution_units']['units']
    assert len(units)==2 and all(unit['correspondence']=='unknown' for unit in units)
    job=run_prepare(app,response['id']);assert job['status']=='completed'
    assert sorted(state['calls'])==sorted(['/files/capture/operations.zip','/files/capture/io-map.json','/files/capture/a.ftrace','/files/capture/b.ftrace'])
    captured={}
    def submit(*args,**kwargs):captured.update(kwargs);return {'run_id':'synthetic'}
    monkeypatch.setattr(worker.tasks,'submit_trace_task',submit)
    worker.submit_analysis(app.state.store,job,{'configuration':{},'dataset_ids':[response['id']]})
    contexts=captured['configuration']['source_contexts'];assert len(contexts)==2
    assert {value['capture_name'] for value in contexts.values()}=={'a.ftrace','b.ftrace'}
    assert len({value['data_directory'] for value in contexts.values()})==1
    from perfsage.vnext.local_tools import collect
    sources=[dict(source_id=str(i),path=path,side='target',**context) for i,(path,context) in enumerate(contexts.items())]
    facts=collect(tmp_path/'analysis',sources,'frame_duration',Path(local_tool['script']).parent)
    assert facts['status']['scope_catalog']['status']=='succeeded'
    assert facts['status']['scope_catalog']['records']==0  # capture/ is not a case_execution directory.
    with app.state.store.db() as db:
        frozen=json.loads(db.execute('SELECT request FROM datasets WHERE id=?',(response['id'],)).fetchone()[0])
    assert set(frozen['version_verification'].values())=={'download_observed_only'}
    from perfsage.vnext.io_converter import _directory_map_records
    from perfsage.vnext.local_tools import io_converter_config
    context=next(iter(contexts.values()))
    from perfsage.vnext.io_converter import _request
    observations=[dict(source_id='0',observation_id='o',result={'kernel_wait_context':{'io_requests':[{'dev':'8:1','ino':42}]}})]
    request=_request(observations,sources)
    records,status=_directory_map_records(tmp_path/'analysis',request,io_converter_config(Path(local_tool['script']).parent))
    assert next(iter(records.values()))['status']=='mapped'
    # Repeating prepare validates completed files without downloading them again.
    run_prepare(app,response['id']);assert len(state['calls'])==4


def test_version_preparation_downloads_only_auxiliary_and_reuses_generated_facts(tmp_path,local_tool,download_server,monkeypatch):
    state,url=download_server;configure_paths(local_tool,url)
    app,client,headers,base=service(tmp_path/'workspace',local_tool)
    selected=group(client,headers,base)
    ack=client.post(base+'/version-import',json={'groups':[selected],'request_key':'metadata'},headers=headers).json()
    assert ack['job_id'] and ack['status']=='queued'
    replay=client.post(base+'/version-import',json={'groups':[selected],'request_key':'metadata'},headers=headers).json()
    assert replay==ack
    assert run_prepare(app,ack['job_id'])['status']=='completed'
    assert sorted(state['calls'])==sorted(['/files/capture/operations.zip','/files/capture/io-map.json'])
    with app.state.store.db() as db:
        manifest=json.loads(db.execute('SELECT manifest FROM datasets WHERE id=?',(ack['id'],)).fetchone()[0])
    assert not any(row['kind']=='trace' for row in manifest['entries'])
    assert len(manifest['prepared_metadata']['scopes'])==0
    assert not manifest['prepared_metadata']['comparison_capabilities']['formal_version_data']
    assert len(manifest['prepared_metadata']['maps'])==1
    identity=manifest['prepared_metadata']['identity']
    from perfsage.vnext import local_tools,io_converter
    monkeypatch.setattr(local_tools,'_collect_scope_job',lambda *a:pytest.fail('scope tool ran again'))
    monkeypatch.setattr(io_converter,'_execute',lambda *a,**kw:pytest.fail('inode tool ran again'))
    # Trace materialization occurs later, not during the preparation job.
    assert run_prepare(app,ack['id'])['status']=='completed'
    assert sorted(state['calls'][-2:])==['/files/capture/a.ftrace','/files/capture/b.ftrace']
    with app.state.store.db() as db:
        result=json.loads(db.execute('SELECT manifest FROM datasets WHERE id=?',(ack['id'],)).fetchone()[0])
    assert result['prepared_metadata']['identity']==identity
    assert all(row['prepared_context']['io_map_deferred'] for row in result['entries'] if row['kind']=='trace')


def test_version_import_and_dispatch_ignore_unrelated_cleaned_dataset(tmp_path,local_tool,download_server):
    from perfsage.workbench.scheduler import Scheduler
    state,url=download_server;configure_paths(local_tool,url)
    app,client,headers,base=service(tmp_path/'workspace',local_tool)
    body={'groups':[group(client,headers,base)],'request_key':'old'}
    original=client.post(base+'/version-import',json=body,headers=headers)
    assert original.status_code==202,original.text
    old=original.json()
    # Deletion preserves a stopped job in the recovery-required state.
    with app.state.store.db(write=True) as db:
        db.execute("UPDATE jobs SET status='recovery_required' WHERE id=?",(old['job_id'],))
    removed=client.delete('/api/workbench/v1/datasets/'+old['id'],headers=headers)
    assert removed.status_code==200,removed.text

    response=client.post(base+'/version-import',json=body,headers=headers)
    assert response.status_code==202,response.text
    new=response.json()
    assert new['id']!=old['id']
    assert new['job_id']!=old['job_id']
    assert client.post(base+'/version-import',json=body,headers=headers).json()==new
    scheduler=Scheduler(app.state.store)
    assert [row['id'] for row in scheduler._queue('prepare')]==[new['job_id']]
    assert run_prepare(app,new['job_id'])['status']=='completed'
    assert sorted(state['calls'])==['/files/capture/io-map.json','/files/capture/operations.zip']
    with app.state.store.db(write=True) as db:
        db.execute('INSERT INTO profiles(id,name,config) VALUES(?,?,?)',('profile-test','test',json.dumps({'workers':1})))
    analysis=client.post(base+'/jobs',headers=headers,json=dict(request_key='new-analysis',dataset_ids=[new['id']],
        profile_id='profile-test',kind='trace'))
    assert analysis.status_code==202,analysis.text
    assert [row['id'] for row in scheduler._queue('analysis')]==[analysis.json()['id']]


@pytest.mark.parametrize('failure',('operations.zip','io-map.json',['operations.zip','io-map.json']))
def test_missing_auxiliary_keeps_data_ready(tmp_path,local_tool,download_server,failure):
    state,url=download_server;state['failure']=failure;configure_paths(local_tool,url)
    app,client,headers,base=service(tmp_path/'workspace',local_tool)
    selected=group(client,headers,base)
    ack=client.post(base+'/version-import',json={'groups':[selected],'request_key':'paths'},headers=headers).json()
    job=run_prepare(app,ack['id'])
    assert job['status']=='completed'
    with app.state.store.db() as db:
        data=db.execute('SELECT status,manifest FROM datasets WHERE id=?',(ack['id'],)).fetchone()
    assert data['status']=='ready'
    metadata=json.loads(data['manifest'])['prepared_metadata']
    if failure=='operations.zip':
        assert metadata['scopes']==[]
        assert metadata['warnings'][0]['code']=='operation_list_unavailable'
    else:
        assert metadata['maps']==[]
        assert any(row['code']=='inode_mapping_unavailable' for row in metadata['warnings'])


@pytest.mark.parametrize('both_missing',[False,True])
def test_missing_inode_metadata_is_reused_by_analysis_lifecycle(tmp_path,local_tool,download_server,monkeypatch,both_missing):
    from perfsage.workbench.version_source_lifecycle import VersionSourceLifecycle
    from perfsage.vnext import io_converter
    state,url=download_server;state['failure']=['operations.zip','io-map.json'] if both_missing else 'io-map.json'
    configure_paths(local_tool,url)
    app,client,headers,base=service(tmp_path/'workspace',local_tool)
    groups=[group(client,headers,base,side) for side in ('target','baseline')]
    ack=client.post(base+'/version-import',json=dict(groups=groups,request_key='missing'),headers=headers).json()
    assert run_prepare(app,ack['job_id'])['status']=='completed'
    before=list(state['calls'])
    with app.state.store.db() as db:
        job=dict(db.execute('SELECT * FROM jobs WHERE id=?',(ack['job_id'],)).fetchone())
    request=dict(dataset_ids=[ack['id']],configuration={},dataset_roles={})
    lifecycle=VersionSourceLifecycle(app.state.store,job,request,lambda:False,lambda *a,**k:None)
    try:
        sources=lifecycle.sources
        assert len(sources)==4
        assert len({row['data_directory'] for row in sources})==2
        assert all(row['io_map_files']==[] and not row.get('io_map_file') for row in sources)
        monkeypatch.setattr(io_converter,'_execute',lambda *a,**k:pytest.fail('missing inode invoked converter'))
        config=io_converter.prepared_directory_config(None,sources,enable=True)
        assert config['enabled'] and config['mode']=='directory_map'
        maps=io_converter.DirectoryMaps(tmp_path/'analysis',sources,config,cancelled=lambda:False)
        replies=maps.resolve(dict(records=[dict(conversion_id=str(i),data_directory=row['data_directory'],
            raw_identity=dict(dev='8:1',ino=42)) for i,row in enumerate(sources)]))
        assert all(row['status']=='unresolved' for row in replies.values())
        acquired=lifecycle.acquire(sources,lambda:None)
        assert all(row['status']!='failed' for row in acquired)
    finally:lifecycle.close()
    assert [path for path in state['calls'][len(before):] if not path.endswith('.ftrace')]==[]


@pytest.mark.parametrize('failure,status',[('io-map.json',401),('io-map.json',403),('operations.zip',500)])
def test_required_or_authenticated_download_errors_still_fail_preparation(tmp_path,local_tool,download_server,failure,status):
    state,url=download_server;state.update(failure=failure,failure_status=status)
    configure_paths(local_tool,url)
    app,client,headers,base=service(tmp_path/'workspace',local_tool)
    ack=client.post(base+'/version-import',json=dict(groups=[group(client,headers,base)],request_key='failed'),headers=headers).json()
    job=run_prepare(app,ack['job_id'])
    assert job['status']=='failed'
    assert job['error_code']==('authentication_failed' if status in (401,403) else 'provider_unavailable')


@pytest.mark.parametrize('missing_operations',[False,True])
def test_inode_http_500_keeps_metadata_ready_and_rerun_recovers(tmp_path,local_tool,download_server,missing_operations):
    state,url=download_server;configure_paths(local_tool,url)
    local_tool['download']['io_map_suffix']='inode.txt'
    state.update(failure=['inode.txt','operations.zip'] if missing_operations else 'inode.txt',
                 failure_statuses={'inode.txt':500,'operations.zip':404})
    app,client,headers,base=service(tmp_path/'workspace',local_tool)
    ack=client.post(base+'/version-import',json=dict(groups=[group(client,headers,base)],request_key='map500'),headers=headers).json()
    first=run_prepare(app,ack['job_id']);assert first['status']=='completed'
    with app.state.store.db() as db:
        data=db.execute('SELECT status,error_code,manifest,request FROM datasets WHERE id=?',(ack['id'],)).fetchone()
    assert data['status']=='ready' and data['error_code'] is None
    manifest=json.loads(data['manifest']);metadata=manifest['prepared_metadata']
    assert metadata['maps']==[] and not any(row['kind']=='trace' for row in manifest['entries'])
    warning=next(row for row in metadata['warnings'] if row['code']=='inode_download_failed')
    assert warning['errors'][0]['http_status']==500
    assert warning['errors'][0]['error_code']=='provider_unavailable'
    assert not any('io_map' in key for key in json.loads(data['request']).get('version_unavailable_auxiliary',{}))
    repeated=client.post('/api/workbench/v1/jobs/'+ack['job_id']+'/rerun',json=dict(request_key='map500-still-missing'),headers=headers)
    assert repeated.status_code==202,repeated.text
    assert run_prepare(app,repeated.json()['id'])['status']=='completed'
    with app.state.store.db() as db:
        data=db.execute('SELECT status,error_code FROM datasets WHERE id=?',(ack['id'],)).fetchone()
    assert data['status']=='ready' and data['error_code'] is None
    before=state['calls'].count('/files/capture/inode.txt')
    state['failure']='operations.zip' if missing_operations else None
    rerun=client.post('/api/workbench/v1/jobs/'+ack['job_id']+'/rerun',json=dict(request_key='map500-retry'),headers=headers)
    assert rerun.status_code==202,rerun.text
    second=run_prepare(app,rerun.json()['id']);assert second['status']=='completed'
    with app.state.store.db() as db:
        data=db.execute('SELECT status,error_code,manifest FROM datasets WHERE id=?',(ack['id'],)).fetchone()
    assert data['status']=='ready' and data['error_code'] is None
    metadata=json.loads(data['manifest'])['prepared_metadata']
    assert len(metadata['maps'])==1
    assert not any(row['code']=='inode_download_failed' for row in metadata['warnings'])
    assert state['calls'].count('/files/capture/inode.txt')>before
    assert not any(path.endswith('.ftrace') for path in state['calls'])


@pytest.mark.parametrize('path',('../a','a/../b','a/%252e%252e/b','http://evil/a','a\\b','a?x'))
def test_bad_database_paths_rejected(path):
    with pytest.raises(WorkbenchError):logical_path(path)


def test_fixed_prefix_join_and_config():
    assert logical_path('/capture/path/')=='capture/path'
    assert validate_download(dict(base_url='http://10.1.2.3/files',operations_suffix='ops.zip',io_map_suffix='io.json'))['operations_suffix']=='ops.zip'


@pytest.mark.parametrize('missing_operations',[False,True])
def test_target_baseline_auxiliary_contexts_are_separate(tmp_path,local_tool,download_server,monkeypatch,missing_operations):
    state,url=download_server;configure_paths(local_tool,url)
    if missing_operations:state['failure']='operations.zip'
    app,client,headers,base=service(tmp_path/'workspace',local_tool)
    groups=[group(client,headers,base,'target'),group(client,headers,base,'baseline')]
    ack=client.post(base+'/version-import',json={'groups':groups,'request_key':'both'},headers=headers).json()
    job=run_prepare(app,ack['id']);assert job['status']=='completed'
    captured={}
    monkeypatch.setattr(worker.tasks,'submit_trace_task',lambda *a,**kw:captured.update(kw))
    worker.submit_analysis(app.state.store,job,{'configuration':{},'dataset_ids':[ack['id']]})
    contexts=captured['configuration']['source_contexts']
    baseline_roots={contexts[path]['data_directory'] for path in captured.get('baseline',[]) or []}
    assert len(contexts)==4 and len(baseline_roots)==1
    assert len({row['data_directory'] for row in contexts.values()})==2
    assert len({tuple(row['io_map_files']) for row in contexts.values()})==2
    assert len(state['calls'])==8


def test_unsafe_operations_zip_never_publishes_ready(tmp_path,local_tool,download_server):
    state,url=download_server;bad=io.BytesIO()
    with ZipFile(bad,'w') as archive:archive.writestr('../escape.json','[]')
    state['payload']=bad.getvalue();configure_paths(local_tool,url)
    app,client,headers,base=service(tmp_path/'workspace',local_tool)
    selected=group(client,headers,base)
    ack=client.post(base+'/version-import',json={'groups':[selected],'request_key':'bad-zip'},headers=headers).json()
    assert run_prepare(app,ack['id'])['status']=='failed'
    assert not list((tmp_path/'workspace').rglob('escape.json'))


def test_truncated_download_blocks_ready(tmp_path,local_tool,download_server):
    state,url=download_server;state['truncated']=True;configure_paths(local_tool,url)
    app,client,headers,base=service(tmp_path/'workspace',local_tool)
    selected=group(client,headers,base)
    ack=client.post(base+'/version-import',json={'groups':[selected],'request_key':'truncated'},headers=headers).json()
    assert run_prepare(app,ack['id'])['status']=='failed'


def test_changed_download_settings_do_not_retarget_frozen_job(tmp_path,local_tool,download_server):
    state,url=download_server;configure_paths(local_tool,url)
    app,client,headers,base=service(tmp_path/'workspace',local_tool)
    selected=group(client,headers,base)
    ack=client.post(base+'/version-import',json={'groups':[selected],'request_key':'frozen'},headers=headers).json()
    with app.state.store.db(write=True) as db:
        settings=json.loads(db.execute("SELECT value FROM settings WHERE key='version-provider'").fetchone()[0])
        settings['download']['base_url']+='/other'
        db.execute("UPDATE settings SET value=? WHERE key='version-provider'",(json.dumps(settings),))
    job=run_prepare(app,ack['id'])
    assert job['status']=='failed' and job['error_code']=='snapshot_expired'
    assert state['calls']==[]


def test_preparation_filters_nontrace_version_paths_before_transfer(tmp_path,local_tool,download_server):
    state,url=download_server;configure_paths(local_tool,url)
    app,client,headers,base=service(tmp_path/'workspace',local_tool)
    selected=group(client,headers,base)
    ack=client.post(base+'/version-import',json={'groups':[selected],'request_key':'filtered'},headers=headers).json()
    with app.state.store.db(write=True) as db:
        request=json.loads(db.execute('SELECT request FROM datasets WHERE id=?',(ack['id'],)).fetchone()[0])
        item=dict(request['version_groups'][0]['items'][0],id='junk',name='debug.log',file_path='capture/debug.log')
        request['version_groups'][0]['items'].append(item)
        db.execute('UPDATE datasets SET request=? WHERE id=?',(json.dumps(request),ack['id']))
    assert run_prepare(app,ack['id'])['status']=='completed'
    assert not any(path.endswith('debug.log') for path in state['calls'])
