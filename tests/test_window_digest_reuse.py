"""Saved window/startup identities survive dispatch, import and URL reuse."""
import hashlib
import json
from email.message import Message
from io import BytesIO
from pathlib import Path

import pytest

from test_workbench_execution import explicit_configuration,synthetic_trace
from test_workbench_execution import service as execution_service


@pytest.fixture
def url_trace(monkeypatch):
    from perfsage.vnext import window_inputs
    content=synthetic_trace('fence-gap');calls=[]
    class Response:
        def __init__(self):
            self.stream=BytesIO(content);self.headers=Message()
            self.headers.add_header('Content-Disposition','attachment; filename="trace.ftrace"')
        def __enter__(self):return self
        def __exit__(self,*args):self.stream.close()
        def read(self,size):return self.stream.read(size)
    def fetch(request,timeout):calls.append(request.full_url);return Response()
    monkeypatch.setattr(window_inputs,'urlopen',fetch)
    return content,calls


def row(path):
    return dict(trace=str(path),application_name='com.example.app',start_ms=1000,end_ms=1185)


def test_url_cache_reuses_saved_digest_without_opening_trace(tmp_path,monkeypatch,url_trace):
    from perfsage.vnext.window_inputs import acquire_traces
    content,calls=url_trace;rows=[row('https://example.invalid/trace.ftrace')]
    first=acquire_traces(rows,tmp_path/'cache');path=Path(first[0]['local_trace'])
    checksum=hashlib.sha256(content).hexdigest()
    assert first[0]['trace_sha256']==checksum
    path.write_bytes(b'x'*len(content))
    original=Path.open
    def no_cached_read(self,*args,**kwargs):
        if self==path:pytest.fail('cached URL Trace was reopened for hashing')
        return original(self,*args,**kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(Path,'open',no_cached_read)
        reused=acquire_traces(rows,tmp_path/'cache')
    assert reused[0]['trace_sha256']==checksum and reused[0]['download_cache_hit']
    assert len(calls)==1
    path.unlink()
    assert not acquire_traces(rows,tmp_path/'cache')[0]['download_cache_hit']
    assert len(calls)==2


@pytest.mark.parametrize('kind,automatic',[('fence-gap',False),('startup',False),('startup',True)])
@pytest.mark.parametrize('registered',[False,True])
def test_real_native_dispatch_and_resume_do_not_rehash_trace(tmp_path,monkeypatch,kind,automatic,registered):
    from perfsage.vnext import window_tasks,importer
    content=((Path(__file__).parent/'fixtures/native_parallel/1/startup-aosp.ftrace').read_bytes()
             if automatic else synthetic_trace(kind))
    path=tmp_path/'trace.ftrace';path.write_bytes(content)
    config=explicit_configuration();config['analysis_intensity']='low'
    calls=[];original=importer.digest
    def observed(path,*args,**kwargs):
        if Path(path).suffix!='.py':
            calls.append(str(path))
            assert not registered and len(calls)==1,'registered Trace was rehashed'
        return original(path,*args,**kwargs)
    monkeypatch.setattr(importer,'digest',observed)
    monkeypatch.setattr(window_tasks,'digest',observed)
    known={str(path):hashlib.sha256(content).hexdigest()} if registered else None
    workspace=tmp_path/'tasks'
    if automatic:
        task=window_tasks.submit_startup_task(workspace,'reuse',[str(path)],configuration=config,registered_digests=known)
    else:
        task=window_tasks.submit_window_task(workspace,'reuse',[row(path)],kind=kind,configuration=config,registered_digests=known)
    for resume in (False,True):
        result=window_tasks.execute_window_task(workspace,task['run_id'],resume=resume,defer_retention=True)
        assert result['status']=='completed',result
    assert len(calls)==(0 if registered else 1)


def test_url_download_digest_reaches_real_window_import(tmp_path,monkeypatch,url_trace):
    from perfsage.vnext import mode_execution,importer
    content,calls=url_trace
    config=explicit_configuration();config['analysis_intensity']='low'
    monkeypatch.setattr(importer,'digest',lambda *a,**k:pytest.fail('downloaded Trace was rehashed'))
    run=tmp_path/'run'
    mode_execution.run_rows([row('https://example.invalid/trace.ftrace')],run,kind='fence-gap',configuration=config,workers=1)
    manifest=json.loads((run/'native-mode-import.json').read_text(encoding='utf8'))['manifest']
    assert manifest['sources'][0]['sha256']==hashlib.sha256(content).hexdigest()
    assert 'trace_sha256' not in manifest['window_rows'][0]
    assert len(calls)==1


def test_workbench_excel_preserves_download_digest_until_dispatch(execution_service,tmp_path,monkeypatch,url_trace):
    from test_workbench_excel_windows import filled_template
    from test_workbench_execution import create_job
    from perfsage.workbench.inputs import UploadSink,prepare_dataset
    from perfsage.workbench import worker
    from perfsage.vnext import window_tasks,importer
    path=tmp_path/'windows.xlsx'
    filled_template(path,[['https://example.invalid/trace.ftrace','com.example.app',1000,1185,'','']])
    sink=UploadSink(execution_service,'p','u','windows.xlsx',kind='windows');sink.write(path.read_bytes())
    dataset=sink.finish()['id'];prepare_dataset(execution_service,dataset)
    config=explicit_configuration()
    request=dict(dataset_ids=[dataset],kind='fence-gap',configuration=config,analysis_intensity='low')
    original=importer.digest
    def code_only(path,*args,**kwargs):
        assert Path(path).suffix=='.py','Excel URL Trace was rehashed'
        return original(path,*args,**kwargs)
    monkeypatch.setattr(importer,'digest',code_only);monkeypatch.setattr(window_tasks,'digest',code_only)
    job=create_job(execution_service,'excel-digest',request)
    task=worker.submit_analysis(execution_service,job,request)
    workspace=worker.execution_workspace(execution_service,job)
    for resume in (False,True):
        result=window_tasks.execute_window_task(workspace,task['run_id'],resume=resume,defer_retention=True)
        assert result['status']=='completed',result


def test_existing_window_import_keeps_frozen_digest_on_resume(tmp_path,monkeypatch):
    from perfsage.vnext import mode_execution,importer
    content=synthetic_trace('fence-gap');path=tmp_path/'trace.ftrace';path.write_bytes(content)
    config=explicit_configuration();config['analysis_intensity']='low';run=tmp_path/'run'
    mode_execution.run_rows([row(path)],run,kind='fence-gap',configuration=config,workers=1)
    before=(run/'native-mode-import.json').read_bytes()
    monkeypatch.setattr(importer,'digest',lambda *a,**k:pytest.fail('frozen window input was rehashed'))
    mode_execution.run_rows([row(path)],run,kind='fence-gap',configuration=config,workers=1,
        registered_digests={str(path):'a'*64})
    assert (run/'native-mode-import.json').read_bytes()==before
