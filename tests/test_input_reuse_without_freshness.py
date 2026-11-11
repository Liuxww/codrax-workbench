"""Registered analysis inputs are reused without content-change detection."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from test_workbench_inputs import environment


def test_prepared_inputs_reuse_and_submission_do_not_hash(environment,monkeypatch):
    from test_prepared_metadata import shared,install_tools
    from perfsage.workbench import inputs
    store,root=environment
    install_tools(store,root.parent/'tools')
    dataset=shared(store,root)
    first=inputs.prepare_dataset(store,dataset)
    assert {row['kind'] for row in first['entries']}=={'trace','operations','io_map'}
    for row in first['entries']:
        path=Path(row['path']);path.write_bytes(path.read_bytes()+b' ')
    monkeypatch.setattr(inputs,'_entry_identity',lambda *a,**k:pytest.fail('repeat input hash/identity'))
    assert inputs.prepare_dataset(store,dataset)==first
    for row in first['entries']:
        assert inputs.validate_manifest_entry(store,'project',row)==Path(row['path'])
    Path(first['entries'][0]['path']).unlink()
    with pytest.raises(inputs.WorkbenchError):inputs.prepare_dataset(store,dataset)


@pytest.mark.parametrize('identity_field',[None,'file_identity','local_copy_identity'])
def test_execution_snapshot_only_checks_availability(tmp_path,monkeypatch,identity_field):
    from perfsage.vnext import source_snapshot,importer
    from perfsage import source_identity
    path=tmp_path/'trace.ftrace';path.write_text('new content')
    row=dict(path=str(path),status='observed',sha256='old-content')
    if identity_field:row[identity_field]=dict(key='old-content')
    monkeypatch.setattr(importer,'digest',lambda *a,**k:pytest.fail('repeat hash'))
    monkeypatch.setattr(source_identity,'validate_identity',lambda *a,**k:pytest.fail('freshness stat'))
    assert source_snapshot._source_snapshot_error(row) is None
    path.unlink()
    assert source_snapshot._source_snapshot_error(row)


def test_copy_keeps_registered_identity_without_hashing_bytes(tmp_path,monkeypatch):
    from perfsage.vnext import case_working_set as copies
    source=tmp_path/'source.ftrace';source.write_bytes(b'current contents')
    row=dict(source_id='s',path=str(source),sha256='registered',status='observed')
    monkeypatch.setattr(copies,'hashlib',SimpleNamespace(sha256=lambda *a:pytest.fail('copy checksum')))
    run=tmp_path/'run';run.mkdir()
    result=copies.stage_sources(run,'unit',[row],lambda row:None,lambda:None)[0]
    assert result['status']=='observed' and result['sha256']=='registered'
    assert Path(result['path']).read_bytes()==source.read_bytes()


def test_trace_download_ignores_remote_hash_but_rejects_short_body(tmp_path):
    from perfsage.workbench.version_trace_files import TraceFileSink
    from perfsage.workbench.contracts import WorkbenchError
    item=dict(name='trace.ftrace',size=4,sha256='0'*64)
    sink=TraceFileSink(tmp_path/'ok',item,{})
    sink.write(b'data')
    result=sink.finish()
    assert result['sha256']!='0'*64 and Path(result['storage_path']).read_bytes()==b'data'
    short=TraceFileSink(tmp_path/'short',item,{})
    short.write(b'dat')
    try:
        with pytest.raises(WorkbenchError):short.finish()
    finally:short.abort()


def test_operation_archive_reuses_members_without_rehashing_or_reading_payload(environment,monkeypatch):
    import io,json
    from zipfile import ZipFile
    from perfsage.workbench import inputs,zip_uploads
    store,_=environment
    buffer=io.BytesIO()
    with ZipFile(buffer,'w') as archive:archive.writestr('stepinfo.json','[]')
    sink=inputs.UploadSink(store,'project','user','operations.zip',kind='operations')
    sink.write(buffer.getvalue());ack=sink.finish()
    with store.db() as db:dataset=dict(db.execute('SELECT * FROM datasets WHERE id=?',(ack['id'],)).fetchone())
    sources=json.loads(dataset['request'])['sources']
    first=zip_uploads.expand(store,dataset,sources,inputs._limits(None),lambda:False)
    monkeypatch.setattr(inputs,'_hash',lambda *a:pytest.fail('archive repeat hash'))
    monkeypatch.setattr(ZipFile,'open',lambda *a,**k:pytest.fail('reused archive payload read'))
    assert zip_uploads.expand(store,dataset,sources,inputs._limits(None),lambda:False)==first


def test_task_execution_skips_analysis_hashes_but_still_checks_tools(tmp_path,monkeypatch):
    from perfsage.vnext import window_tasks
    paths={name:str(tmp_path/name) for name in ('trace.ftrace','inode.json','operations.txt','scope_catalog.py')}
    for path in paths.values():Path(path).write_text('content')
    request=dict(inputs=[paths['trace.ftrace']],sources={path:'registered' for path in paths.values()},
        configuration=dict(source_contexts={paths['trace.ftrace']:dict(
            io_map_files=[paths['inode.json']],operation_files=[paths['operations.txt']])}))
    calls=[]
    def digest(path):
        calls.append(path)
        assert path==paths['scope_catalog.py'],'analysis input was rehashed'
        return 'registered'
    monkeypatch.setattr(window_tasks,'digest',digest)
    window_tasks._verify_task_inputs(request)
    assert calls==[paths['scope_catalog.py']]
    Path(paths['inode.json']).unlink()
    with pytest.raises(FileNotFoundError):window_tasks._verify_task_inputs(request)
