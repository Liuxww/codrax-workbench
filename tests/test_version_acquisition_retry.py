"""Synthetic transport failures preserve frozen objects and valid Trace siblings."""
import base64
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from http.client import IncompleteRead
from threading import Lock

import pytest

from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench import version_path_downloads as downloads
from perfsage.workbench.version_provider import HttpVersionProvider
from perfsage.workbench.version_source_lifecycle import VersionSourceLifecycle
from test_workbench_version_flow import internal_tool,service,group,run_prepare,TRACE
from test_workbench_version_paths import download_server
from test_native_source_preparation import prepare_assets


@pytest.fixture(autouse=True)
def io_kernel_identity(monkeypatch):
    """Input IO tests do not load/execute a production analysis artifact.

    Also usable explicitly as a pytest plugin for the related input regressions.
    The native execute/reduce gate remains real unless an individual dispatch
    test supplies its own computation stub.
    """
    from perfsage import native_unit
    monkeypatch.setattr(native_unit,'implementation_identity',
        lambda:dict(abi=1,artifact_sha256='f'*64))


class Sink:
    limits={'max_upload_bytes':1024*1024}
    def __init__(self):self.size=0;self.digest=hashlib.sha256();self.data=b''
    def write(self,data):self.size+=len(data);self.digest.update(data);self.data+=data


def response(monkeypatch,payload,declared=None,error=None):
    closed=[]
    class Response:
        headers={} if declared is None else {'Content-Length':str(declared)}
        def __enter__(self):return self
        def __exit__(self,*args):closed.append(True)
        def read1(self,size):
            if error:raise error
            data=self.data;self.data=b'';return data
        data=payload
    class Opener:
        def open(self,*args,**kwargs):return Response()
    monkeypatch.setattr(downloads,'build_opener',lambda *args:Opener())
    return closed


@pytest.mark.parametrize('payload,declared,expected,digest,retryable',[
    (b'ab',4,4,None,True),
    (b'ab',None,4,None,True),
    (b'ab',4,0,None,True),
    (b'abcdef',4,4,None,False),
    (b'abcd',5,4,None,False),
    (b'abcd','invalid',4,None,False),
])
def test_only_short_body_content_changes_are_retryable(monkeypatch,payload,declared,expected,digest,retryable):
    closed=response(monkeypatch,payload,declared)
    with pytest.raises(WorkbenchError) as caught:
        downloads.download_url('http://synthetic.test/trace',Sink(),lambda:False,5,expected,digest)
    assert caught.value.code=='version_content_changed'
    assert caught.value.retryable is retryable
    assert closed==[True]


def test_chunked_incomplete_read_is_retryable_and_closes_response(monkeypatch):
    closed=response(monkeypatch,b'',error=IncompleteRead(b'partial',100))
    sink=Sink()
    with pytest.raises(WorkbenchError) as caught:
        downloads.download_url('http://synthetic.test/trace',sink,lambda:False,5)
    assert caught.value.code=='version_content_changed' and caught.value.retryable
    assert closed==[True] and sink.size==0


def test_real_http_short_body_is_retryable(download_server):
    state,url=download_server;state['truncated']=True
    with pytest.raises(WorkbenchError) as caught:
        downloads.download_path({'base_url':url},'trace.ftrace',Sink(),lambda:False,5)
    assert caught.value.code=='version_content_changed' and caught.value.retryable


@pytest.mark.parametrize('payload,error,retryable',[(b'ab',None,True),
    (b'',IncompleteRead(b'partial',10),True)])
def test_receipt_transport_distinguishes_short_body_and_digest_change(monkeypatch,payload,error,retryable):
    provider=HttpVersionProvider(dict(id='test',revision='1',metadata_url='http://synthetic.test/meta',
                                    download_url='http://synthetic.test/download'))
    message=dict(candidate_id='item',revision='r',offset=0,expected_size=4,
                 expected_sha256=hashlib.sha256(b'good').hexdigest())
    receipt=dict(schema='perfsage-version-source/1',candidate_id='item',revision='r',offset=0,
                 size=4,sha256=message['expected_sha256'])
    class Response:
        headers={'X-Codrax-Receipt':base64.b64encode(json.dumps(receipt).encode()).decode()}
        data=payload
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self,size):
            if error:raise error
            value=self.data;self.data=b'';return value
    monkeypatch.setattr(provider,'open',lambda *args,**kwargs:Response())
    with pytest.raises(WorkbenchError) as caught:provider.transfer(message,Sink(),lambda:False)
    assert caught.value.code=='version_content_changed' and caught.value.retryable is retryable


def selection(tmp_path,internal_tool,count=1):
    state,config=internal_tool
    if count>1:state['inventory_count']=count
    app,client,headers,base=service(tmp_path,config)
    selected=group(client,headers,base)
    ack=client.post(base+'/version-import',headers=headers,
                    json={'groups':[selected],'request_key':'retry'}).json()
    return state,app,ack


def assert_no_parts(store):
    assert not list(store.root.rglob('*.part'))
    assert not list(store.root.rglob('*.capacity.json'))


def test_retry_uses_fresh_owned_sinks_and_publishes_only_complete_bytes(tmp_path,internal_tool,monkeypatch):
    state,app,ack=selection(tmp_path,internal_tool)
    original=HttpVersionProvider.transfer;sinks=[];messages=[]
    def transfer(self,message,sink,cancelled):
        sinks.append(sink);messages.append(dict(message))
        if len(sinks)<3:
            sink.write(TRACE[:10])
            raise WorkbenchError('version_content_changed',409,retryable=True)
        assert sink.size==0
        return original(self,message,sink,cancelled)
    monkeypatch.setattr(HttpVersionProvider,'transfer',transfer)
    result=run_prepare(app,ack['id'])
    assert result['status']=='completed',result
    assert len(sinks)==3 and len({sink.asset_id for sink in sinks})==3
    assert messages[0]==messages[1]==messages[2]
    assert all(sink.closed for sink in sinks)
    with app.state.store.db() as db:assets=db.execute('SELECT * FROM assets').fetchall()
    assert len(assets)==1 and assets[0]['size']==len(TRACE)
    assert hashlib.sha256(TRACE).hexdigest()==assets[0]['sha256']
    assert_no_parts(app.state.store)


@pytest.mark.parametrize('retryable,attempts',[(True,3),(False,1)])
def test_persistent_failure_has_finite_attempts_and_no_published_asset(tmp_path,internal_tool,monkeypatch,retryable,attempts):
    _,app,ack=selection(tmp_path,internal_tool);calls=[]
    def transfer(self,message,sink,cancelled):
        calls.append(sink);sink.write(TRACE[:10])
        raise WorkbenchError('version_content_changed',409,retryable=retryable)
    monkeypatch.setattr(HttpVersionProvider,'transfer',transfer)
    result=run_prepare(app,ack['id'])
    assert result['status']=='failed' and result['error_code']=='version_content_changed'
    assert len(calls)==attempts
    with app.state.store.db() as db:
        assert db.execute('SELECT COUNT(*) FROM assets').fetchone()[0]==0
        data=db.execute('SELECT manifest,status,error_code FROM datasets WHERE id=?',(ack['id'],)).fetchone()
    manifest=json.loads(data['manifest'])
    assert data['status']=='failed' and data['error_code']=='version_content_changed'
    assert manifest['complete'] and manifest['entries']==[]
    assert len(manifest['errors'])==1
    assert manifest['errors'][0]['retryable'] is retryable
    assert manifest['errors'][0]['acquisition_attempts']==attempts
    assert_no_parts(app.state.store)


def test_cancellation_stops_before_retry_and_clears_partial_bytes(tmp_path,internal_tool,monkeypatch):
    _,app,ack=selection(tmp_path,internal_tool);calls=[]
    def transfer(self,message,sink,cancelled):
        calls.append(sink);sink.write(TRACE[:10])
        with app.state.store.db(write=True) as db:
            db.execute('UPDATE jobs SET cancel_requested=1 WHERE id=?',(ack['id'],))
        raise WorkbenchError('version_content_changed',409,retryable=True)
    monkeypatch.setattr(HttpVersionProvider,'transfer',transfer)
    assert run_prepare(app,ack['id'])['status']=='cancelled'
    assert len(calls)==1
    assert_no_parts(app.state.store)


def test_failed_trace_preparation_retains_valid_sibling_and_failure_manifest(tmp_path,internal_tool):
    state,app,ack=selection(tmp_path,internal_tool,count=2);state['fail_candidate']='object-0'
    result=run_prepare(app,ack['id'])
    assert result['status']=='partial',result
    with app.state.store.db() as db:
        data=db.execute('SELECT * FROM datasets WHERE id=?',(ack['id'],)).fetchone()
    manifest=json.loads(data['manifest'])
    assert data['status']=='ready' and data['error_code']=='partial_inputs'
    assert len([row for row in manifest['entries'] if row['kind']=='trace'])==1
    assert len(manifest['errors'])==1
    assert manifest['errors'][0]['error_code']=='object_unavailable'
    assert manifest['errors'][0]['retryable'] is False
    assert manifest['errors'][0]['acquisition_attempts']==1
    assert_no_parts(app.state.store)
    state.pop('fail_candidate')
    assert run_prepare(app,ack['id'])['status']=='completed'
    with app.state.store.db() as db:
        restored=json.loads(db.execute('SELECT manifest FROM datasets WHERE id=?',(ack['id'],)).fetchone()[0])
    assert not restored['errors'] and len(restored['entries'])==2
    assert len([call for call in state['calls'] if call['action']=='download'])==3


def lifecycle(pool,error):
    owner=object.__new__(VersionSourceLifecycle)
    owner.pool=pool;owner.lock=Lock();owner.done=0;owner.objects={'bad':{},'good':{}};owner.prefetcher=None
    owner.progress=lambda *args,**kwargs:None
    owner.validate=lambda sources:object()
    owner._admit_batch=lambda sources:None
    owner._cancelled=lambda:False
    def acquire(row,provider,check):
        check()
        if row['source_id']=='bad':raise error
        return dict(row,status='observed')
    owner._acquire=acquire
    return owner


def test_acquire_returns_ordered_failed_source_instead_of_aborting_siblings(tmp_path):
    error=WorkbenchError('version_content_changed',409,retryable=True);error.acquisition_attempts=3
    rows=[dict(source_id=name,path=str(tmp_path/name),side='target',status='discovered',
               acquisition_ref=name,plan_identity=name) for name in ('bad','good')]
    with ThreadPoolExecutor(2) as pool:
        results=lifecycle(pool,error).acquire(rows,lambda:None)
    assert [row['source_id'] for row in results]==['bad','good']
    assert results[0]['status']=='failed' and results[1]['status']=='observed'
    assert results[0]['acquisition_attempts']==3 and results[0]['retryable']
    assert rows[0]['status']=='discovered' and results[0]['plan_identity']=='bad'
    from perfsage.vnext.case_working_set import stage_sources
    staged=stage_sources(tmp_path,'case',[results[0]],lambda row:pytest.fail('failed source revalidated'),lambda:None)
    assert staged[0]==results[0]


@pytest.mark.parametrize('code',['cancelled','snapshot_expired','authentication_failed','capacity_exceeded','input_changed'])
def test_acquire_preserves_task_wide_failures(code):
    error=WorkbenchError(code,409,retryable=True)
    with ThreadPoolExecutor(1) as pool:
        owner=lifecycle(pool,error)
        with pytest.raises(WorkbenchError) as caught:
            owner.acquire([dict(source_id='bad',acquisition_ref='bad')],lambda:None)
    assert caught.value is error


def test_native_asset_io_preserves_failed_sources_and_isolates_converter_failure(tmp_path,monkeypatch):
    from perfsage.vnext import native_execution as execution,case_working_set,trace_converter
    sources=[dict(source_id='failed',path='missing',status='failed',format='unverified_trace',
                  error='version_content_changed',error_code='version_content_changed',retryable=True,acquisition_attempts=3),
             dict(source_id='binary',path='bad.pftrace',sha256='binary',status='observed',format='external_binary'),
             dict(source_id='valid',path='good.ftrace',status='observed',format='text_ftrace')]
    monkeypatch.setattr(case_working_set,'stage_sources',lambda run,unit,rows,*args:rows)
    def convert(*args):raise RuntimeError('synthetic converter failure')
    monkeypatch.setattr(trace_converter,'convert',convert)
    assets,acquired=prepare_assets(tmp_path,'unit',sources,{'budgets':{'max_trace_bytes':1024}},lambda:False)
    assert [row['status'] for row in assets]==['failed','failed','observed']
    assert assets[0]['retryable'] and assets[0]['acquisition_attempts']==3
    assert assets[1]['error_code']=='trace_conversion_failed'
    assert len(acquired)==3


def test_staging_file_race_preserves_other_trace(tmp_path):
    from perfsage.vnext.case_working_set import stage_sources
    good=tmp_path/'good.ftrace';good.write_bytes(TRACE)
    rows=[dict(source_id='bad',path=str(tmp_path/'missing.ftrace'),status='observed'),
          dict(source_id='good',path=str(good),status='observed')]
    result=stage_sources(tmp_path,'batch',rows,lambda row:None,lambda:None)
    assert [row['status'] for row in result]==['failed','observed']
    assert result[1]['original_path']==str(good)


def test_converter_cancellation_is_not_downgraded_to_failed_trace(tmp_path,monkeypatch):
    from perfsage.vnext import native_execution as execution,case_working_set,trace_converter
    from perfsage import native_unit
    monkeypatch.setattr(case_working_set,'stage_sources',lambda run,unit,rows,*args:rows)
    def convert(*args):raise native_unit.NativeUnitCancelled('synthetic cancellation')
    monkeypatch.setattr(trace_converter,'convert',convert)
    row=dict(source_id='binary',path='trace.pftrace',sha256='binary',status='observed',format='external_binary')
    with pytest.raises(native_unit.NativeUnitCancelled):
        prepare_assets(tmp_path,'unit',[row],{'budgets':{'max_trace_bytes':1024}},lambda:False)


def test_failed_acquisition_still_dispatches_native_unit_and_next_unit(tmp_path,monkeypatch):
    from perfsage.vnext import native_execution as execution,case_working_set
    from perfsage import native_unit
    config={'budgets':{'max_trace_bytes':1024}}
    jobs=[]
    for index in range(2):
        row=dict(source_id=str(index),path='missing',status='discovered',format='text_ftrace',
                 side='target',acquisition_ref=str(index),size_bytes=1)
        manifest=dict(run_id='test',sources=[row],config=config)
        jobs.append(dict(batch={'sources':[row]},request=execution._request(manifest,str(index),'fp',{})))
    class Owner:
        residency_limit=1024
        def acquire(self,sources,check):
            check();return [dict(sources[0],status='failed',error='version_content_changed',retryable=True)]
        def release(self,sources):pass
    calls=[]
    def execute(request,**kwargs):
        calls.append(request)
        return {'analysis':{'status':'partial'}}
    monkeypatch.setattr(case_working_set,'stage_sources',lambda run,unit,rows,*args:rows)
    monkeypatch.setattr(native_unit,'execute',execute)
    monkeypatch.setattr(execution,'_save_outcome',lambda root,request,*args:{'unit_identity':request['unit_identity']})
    references=execution._execute_jobs(tmp_path,jobs,config,1,nullcontext,lambda:False,
                                       resume=False,lifecycle=Owner(),parallel=False)
    assert [row['unit_identity'] for row in references]==['0','1']
    assert all(row['input_assets'][0]['status']=='failed' for row in calls)


def test_direct_transport_ignores_remote_digest_and_keeps_length_check(monkeypatch):
    closed=response(monkeypatch,b'abcd',4)
    sink=Sink()
    downloads.download_url('http://synthetic.test/trace',sink,lambda:False,5,4,'0'*64)
    assert sink.data==b'abcd' and sink.digest.hexdigest()==hashlib.sha256(b'abcd').hexdigest()
    assert closed==[True]
