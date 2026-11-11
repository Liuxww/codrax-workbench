"""Input changes are accepted; first identities and output checks stay intact."""
from dataclasses import asdict
from io import BytesIO
from pathlib import Path
import hashlib
import sys

import pytest

from test_workbench_inputs import environment,TRACE
from test_workbench_app import service as api_service
from test_workbench_link_inputs import link_server
from test_window_digest_reuse import url_trace


@pytest.mark.parametrize('schema',['codrax-trace-source/1','codrax-trace-source/2'])
def test_runtime_input_availability_and_materialization_keep_saved_identity(tmp_path,monkeypatch,schema):
    from perfsage.runtime.artifacts import LocalArtifactStore
    from perfsage.runtime.source_materialization import materialize
    objects=LocalArtifactStore(tmp_path/'objects')
    ref=objects.put(BytesIO(TRACE),schema_version=schema,access_domain='project')
    objects._path(ref).write_bytes(b'changed input')
    # Availability does not invoke the object's content-hash primitive.
    import perfsage.runtime.artifacts as artifacts
    original=artifacts.hashlib.sha256
    def no_content(value=b''):
        assert value==b'project','registered input content hash restarted'
        return original(value)
    with monkeypatch.context() as patch:
        patch.setattr(artifacts.hashlib,'sha256',no_content)
        assert objects.verify(ref)==ref
        request=dict(configuration={},inputs=[dict(side='target',name='trace.ftrace',ref=asdict(ref),source_id='source-one')])
        owned=materialize(objects,request,tmp_path/'inputs',access_domain='project',require_bindings=True)
    assert Path(owned.targets[0]).read_bytes()==b'changed input'
    assert owned.source_bindings[owned.targets[0]]['sha256']==ref.checksum
    if schema=='codrax-trace-source/2':
        assert objects.put(BytesIO(TRACE),schema_version=schema,access_domain='project')==ref
        assert objects._path(ref).read_bytes()==b'changed input'
    objects._path(ref).unlink()
    with pytest.raises(FileNotFoundError):objects.verify(ref)


def test_runtime_output_corruption_still_rejected(tmp_path):
    from perfsage.runtime.artifacts import LocalArtifactStore
    objects=LocalArtifactStore(tmp_path/'objects')
    ref=objects.put(BytesIO(b'output'),schema_version='result/1',access_domain='project')
    objects._path(ref).write_bytes(b'changed')
    with pytest.raises(ValueError,match='checksum'):objects.verify(ref)


def test_link_resume_reuses_changed_finished_input(api_service,link_server):
    from test_workbench_link_inputs import admit
    from test_workbench_version_flow import run_prepare
    app,_,_,_,_=api_service;state,url=link_server
    state['errors']['/b.ftrace']=503
    ack=admit(api_service,[dict(url=url+'/a.ftrace'),dict(url=url+'/b.ftrace')]).json()
    assert run_prepare(app,ack['job']['id'])['status']=='failed'
    with app.state.store.db() as db:
        asset=db.execute('SELECT storage_path FROM assets WHERE dataset_id=?',(ack['id'],)).fetchone()
    Path(asset['storage_path']).write_bytes(TRACE+b'\n')
    state['errors'].clear()
    assert run_prepare(app,ack['job']['id'])['status']=='completed'
    assert state['calls']==['/a.ftrace','/b.ftrace','/b.ftrace']


def test_url_cache_ignores_historical_size_but_enforces_current_budget(tmp_path,url_trace):
    from perfsage.vnext.window_inputs import acquire_traces
    content,calls=url_trace
    rows=[dict(trace='https://example.invalid/trace.ftrace',application_name='app',start_ms=1,end_ms=2)]
    first=acquire_traces(rows,tmp_path/'cache')
    Path(first[0]['local_trace']).write_bytes(content+b'changed')
    reused=acquire_traces(rows,tmp_path/'cache')
    assert reused[0]['download_cache_hit'] and reused[0]['trace_sha256']==first[0]['trace_sha256']
    assert len(calls)==1
    with pytest.raises(ValueError,match='exceeds max_bytes'):
        acquire_traces(rows,tmp_path/'cache',max_bytes=len(content)+1)


@pytest.mark.parametrize('kind',['metrics','windows'])
def test_excel_and_metrics_prepare_reuse_registration_and_ignore_later_changes(environment,tmp_path,monkeypatch,kind):
    from perfsage.workbench import inputs
    from perfsage.vnext import importer
    store,_=environment
    if kind=='windows':
        from test_workbench_excel_windows import filled_template
        source=tmp_path/'windows.xlsx';filled_template(source,[['one.ftrace','demo',1,20,'','']])
        content=source.read_bytes();name='windows.xlsx'
    else:content=b'[]';name='metrics.json'
    sink=inputs.UploadSink(store,'project','user',name,kind=kind);sink.write(content);accepted=sink.finish()
    sink.destination.write_bytes(content+b'\n')
    monkeypatch.setattr(importer,'digest',lambda *a,**k:pytest.fail('registered original input rehashed'))
    manifest=inputs.prepare_dataset(store,accepted['id'])
    assert manifest['complete'] and not manifest['errors']
    entry=manifest['entries'][0]
    path=Path(entry['path']);path.write_bytes(content+b'\n\n')
    assert inputs.prepare_dataset(store,accepted['id'])==manifest
    assert inputs.validate_manifest_entry(store,'project',entry)==path


def test_metric_task_submission_and_execution_gate_use_saved_digest(tmp_path,monkeypatch):
    from perfsage.vnext import window_tasks
    from test_workbench_execution import explicit_configuration
    trace=tmp_path/'trace.ftrace';trace.write_bytes(TRACE)
    metrics=tmp_path/'metrics.json';metrics.write_text('[]')
    known={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in (trace,metrics)}
    original=window_tasks.digest
    def code_only(path,*args,**kwargs):
        assert Path(path).suffix=='.py','registered metrics or Trace rehashed'
        return original(path,*args,**kwargs)
    monkeypatch.setattr(window_tasks,'digest',code_only)
    task=window_tasks.submit_trace_task(tmp_path/'tasks','metrics',[str(trace)],metrics=str(metrics),
        configuration=explicit_configuration(),registered_digests=known)
    assert task['status']=='queued'
    metrics.write_text('[1]')
    window_tasks._verify_task_inputs(dict(inputs=[str(trace)],metrics=str(metrics),configuration={},sources=known))


def converter(tmp_path,content=TRACE):
    script=tmp_path/'convert.py';calls=tmp_path/'calls'
    script.write_text("import sys\nfrom pathlib import Path\np=Path(sys.argv[3]);p.write_text(p.read_text()+'1' if p.exists() else '1')\nPath(sys.argv[2]).write_bytes("+repr(content)+")\n")
    source=tmp_path/'source.pftrace';source.write_bytes(b'\x00binary')
    config=dict(enabled=True,semantic_version='test/1',executable=sys.executable,
        args=[str(script),'{input_path}','{output_path}',str(calls)],extensions=['.pftrace'])
    return source,config,calls


def test_converted_cache_reuses_first_digest_and_legacy_cache_registers_once(tmp_path,monkeypatch):
    from perfsage.vnext import trace_converter
    source,config,calls=converter(tmp_path);root=tmp_path/'converted'
    first=trace_converter.convert(source,'a'*64,config,root,1024*1024)
    path=Path(first['path']);receipt=path.with_name(path.name+'.metadata.json')
    checksum=first['sha256'];receipt.unlink()
    registered=trace_converter.convert(source,'a'*64,config,root,1024*1024)
    assert registered['sha256']==checksum and receipt.is_file()
    path.write_bytes(b'changed output input')
    monkeypatch.setattr(trace_converter,'_validated',lambda *a,**k:pytest.fail('converted cache reread/hashed'))
    cached=trace_converter.convert(source,'a'*64,config,root,1024*1024)
    assert cached['cache_hit'] and cached['sha256']==checksum and calls.read_text()=='1'
    path.unlink()
    monkeypatch.undo()
    assert not trace_converter.convert(source,'a'*64,config,root,1024*1024)['cache_hit']
    assert calls.read_text()=='11'


def test_converted_trace_runs_actual_native_task_and_resume(tmp_path):
    from perfsage.vnext import window_tasks
    from test_workbench_execution import explicit_configuration,synthetic_trace
    source,conversion,calls=converter(tmp_path,synthetic_trace())
    config=explicit_configuration();config.update(trace_conversion=conversion,analysis_intensity='low')
    workspace=tmp_path/'tasks'
    task=window_tasks.submit_trace_task(workspace,'converted',[str(source)],configuration=config)
    for resume in (False,True):
        result=window_tasks.execute_window_task(workspace,task['run_id'],resume=resume,defer_retention=True)
        assert result['status']=='completed',result
    assert calls.read_text()=='1'
