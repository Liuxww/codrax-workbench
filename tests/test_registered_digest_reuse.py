"""Reuse saved input identities without rereading registered file contents."""
import hashlib
import json
from pathlib import Path

import pytest

from test_workbench_inputs import environment,TRACE
from test_workbench_execution import service as execution_service


def test_auxiliary_snapshot_uses_registered_digests_once(tmp_path,monkeypatch):
    from perfsage.vnext import window_tasks
    paths=[tmp_path/'inode.json',tmp_path/'operations.txt']
    known={str(path):hashlib.sha256(path.name.encode()).hexdigest() for path in paths}
    for path in paths:path.write_bytes(b'input')
    monkeypatch.setattr(window_tasks,'digest',lambda *a,**k:pytest.fail('registered auxiliary rehashed'))
    snapshots={}
    window_tasks._snapshot_files(snapshots,paths+paths,registered_digests=known)
    assert snapshots==known


def test_trace_registration_and_import_reuse_same_digest(tmp_path,monkeypatch):
    from perfsage.vnext import window_tasks,engine,importer
    from test_workbench_execution import explicit_configuration
    path=tmp_path/'trace.ftrace';path.write_bytes(TRACE)
    checksum=hashlib.sha256(TRACE).hexdigest();known={str(path):checksum}
    original=window_tasks.digest
    def allowed(path,*args,**kwargs):
        assert Path(path).suffix=='.py','registered input was rehashed'
        return original(path,*args,**kwargs)
    monkeypatch.setattr(window_tasks,'digest',allowed)
    monkeypatch.setattr(importer,'digest',allowed)
    monkeypatch.setattr(engine,'analyze_run',lambda *a,**k:dict(status='succeeded'))
    workspace=tmp_path/'tasks'
    task=window_tasks.submit_trace_task(workspace,'registered',[str(path)],
        configuration=explicit_configuration(),registered_digests=known)
    window_tasks.execute_window_task(workspace,task['run_id'],defer_retention=True)
    manifest=json.loads((workspace/'e'/task['run_id']/'import.json').read_text(encoding='utf8'))
    assert manifest['sources'][0]['sha256']==checksum
    assert window_tasks.window_task_status(workspace,task['run_id'])['status']=='completed'


def test_source_binding_digest_is_reused_without_a_second_read(tmp_path,monkeypatch):
    from perfsage.vnext import window_tasks
    from test_workbench_execution import explicit_configuration
    path=tmp_path/'bound.ftrace';path.write_bytes(TRACE)
    checksum=hashlib.sha256(TRACE).hexdigest()
    bindings={str(path):dict(source_id='source-registered',sha256=checksum,side='target')}
    monkeypatch.setattr(window_tasks,'_engine_revision',lambda:'fixed-test-engine')
    monkeypatch.setattr(window_tasks,'digest',lambda *a:pytest.fail('registered binding rehashed'))
    task=window_tasks.submit_trace_task(tmp_path/'tasks','bound',[str(path)],
        configuration=explicit_configuration(),source_bindings=bindings)
    assert task['status']=='queued'


def test_unknown_input_is_hashed_once_and_bad_saved_digest_is_rejected(tmp_path,monkeypatch):
    from perfsage.vnext import window_tasks
    path=tmp_path/'new.ftrace';path.write_bytes(TRACE)
    calls=[];original=window_tasks.digest
    def observed(path):calls.append(path);return original(path)
    monkeypatch.setattr(window_tasks,'digest',observed)
    assert window_tasks._input_identity(path,{})==hashlib.sha256(TRACE).hexdigest()
    assert calls==[path]
    with pytest.raises(ValueError,match='registered input digest'):
        window_tasks._input_identity(path,{},registered_digests={str(path):'invalid'})
    assert calls==[path]


def test_upload_reuse_keeps_content_identity_without_reading_bytes(environment,monkeypatch):
    from perfsage.workbench import inputs
    store,_=environment
    sink=inputs.UploadSink(store,'project','user','trace.ftrace')
    sink.write(TRACE);first=sink.finish()
    checksum=hashlib.sha256(TRACE).hexdigest()
    monkeypatch.setattr(inputs,'_hash',lambda *a,**k:pytest.fail('stored upload rehashed'))
    reused=inputs.reuse_upload(store,'project','user','trace.ftrace',checksum,len(TRACE))
    assert reused['reused'] and reused['asset_id']!=first['asset_id']
    with store.db() as db:
        row=db.execute('SELECT storage_path,sha256 FROM assets WHERE id=?',(reused['asset_id'],)).fetchone()
    assert row['storage_path']==str(sink.destination) and row['sha256']==checksum
    sink.destination.unlink()
    assert inputs.reuse_upload(store,'project','user','trace.ftrace',checksum,len(TRACE))==dict(reused=False)


@pytest.mark.parametrize('kind,automatic',[('trace',False),('fence-gap',False),('startup',False),('startup',True)])
def test_workbench_passes_saved_digest_to_each_task_entry(execution_service,monkeypatch,kind,automatic):
    from test_workbench_execution import prepared_request,create_job
    from perfsage.workbench import worker
    from perfsage.vnext import window_tasks
    request,_=prepared_request(execution_service,kind)
    if automatic:request.pop('windows',None)
    original=window_tasks.digest
    def code_only(path,*args,**kwargs):
        assert Path(path).suffix=='.py','workbench registered input was rehashed'
        return original(path,*args,**kwargs)
    monkeypatch.setattr(window_tasks,'digest',code_only)
    task=worker.submit_analysis(execution_service,create_job(execution_service,'saved-'+kind,request),request)
    assert task['status']=='queued'
