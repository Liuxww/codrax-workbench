"""Shared preparation is metadata-only, observable and retryable after I/O errors."""
import errno
import hashlib
import json
from pathlib import Path
import pytest
from test_workbench_inputs import environment,admit,TRACE
from perfsage.workbench import inputs
from perfsage.workbench.contracts import WorkbenchError,public_job


def test_legacy_registered_shared_raw_uses_identity_without_hash_or_format_read(environment,monkeypatch):
    store,root=environment;(root/'one.ftrace').write_bytes(TRACE)
    dataset=admit(store,[dict(root_id='root',relative_path='one.ftrace')])
    def forbidden(*args,**kwargs):raise AssertionError('shared raw preparation must not read contents')
    monkeypatch.setattr(inputs,'_hash',forbidden);monkeypatch.setattr(inputs,'_format',forbidden)
    manifest=inputs.prepare_dataset(store,dataset)
    entry=manifest['entries'][0]
    assert entry['file_identity']['kind']=='immutable_shared/1'
    assert entry['sha256']==entry['file_identity']['key']!=hashlib.sha256(TRACE).hexdigest()
    assert entry['format']=='unverified_trace'
    assert inputs.validate_manifest_entry(store,'project',entry)==root/'one.ftrace'
    assert inputs.prepare_dataset(store,dataset)==manifest
    (root/'one.ftrace').write_bytes(TRACE+b'changed')
    with pytest.raises(WorkbenchError,match='input_changed'):inputs.validate_manifest_entry(store,'project',entry)


def test_cifs_discovery_error_is_retryable_and_does_not_publish_incomplete_inventory(environment,monkeypatch):
    store,root=environment
    (root/'hitrace').mkdir();root=root/'hitrace';(root/'one.sys').write_bytes(TRACE)
    dataset=admit(store,[dict(root_id='root',relative_path='.')])
    original=inputs.os.scandir
    def disconnected(path):
        if Path(path)==root:raise OSError(errno.EIO,'synthetic CIFS disconnect')
        return original(path)
    monkeypatch.setattr(inputs.os,'scandir',disconnected)
    with pytest.raises(WorkbenchError) as caught:inputs.prepare_dataset(store,dataset)
    assert caught.value.code=='input_unavailable' and caught.value.retryable
    with store.db() as db:assert db.execute('SELECT manifest FROM datasets WHERE id=?',(dataset,)).fetchone()[0] is None
    monkeypatch.setattr(inputs.os,'scandir',original)
    assert len(inputs.prepare_dataset(store,dataset)['entries'])==1


def test_cifs_identity_error_retains_frozen_selection_for_retry(environment,monkeypatch):
    from perfsage import source_identity
    store,root=environment
    (root/'hitrace').mkdir();root=root/'hitrace';(root/'one.sys').write_bytes(TRACE)
    dataset=admit(store,[dict(root_id='root',relative_path='.')])
    original=source_identity.validate_identity
    def disconnected(*args):raise OSError(errno.EIO,'synthetic CIFS disconnect')
    monkeypatch.setattr(source_identity,'validate_identity',disconnected)
    with pytest.raises(WorkbenchError) as caught:inputs.prepare_dataset(store,dataset)
    assert caught.value.code=='input_unavailable' and caught.value.retryable
    with store.db() as db:
        frozen=json.loads(db.execute('SELECT manifest FROM datasets WHERE id=?',(dataset,)).fetchone()[0])
    assert frozen['frozen'] and not frozen['complete'] and len(frozen['candidates'])==1
    (root/'later.sys').write_bytes(TRACE)
    monkeypatch.setattr(source_identity,'validate_identity',original)
    assert [row['name'] for row in inputs.prepare_dataset(store,dataset)['entries']]==['one.sys']


def test_authorized_path_io_error_is_not_a_partial_success(environment,monkeypatch):
    store,root=environment;(root/'one.ftrace').write_bytes(TRACE)
    dataset=admit(store,[dict(root_id='root',relative_path='.')])
    def disconnected(*args):raise WorkbenchError('input_unavailable')
    monkeypatch.setattr(inputs,'_authorized_path',disconnected)
    with pytest.raises(WorkbenchError) as caught:inputs.prepare_dataset(store,dataset)
    assert caught.value.code=='input_unavailable' and caught.value.retryable and caught.value.status==503
    with store.db() as db:assert db.execute('SELECT manifest FROM datasets WHERE id=?',(dataset,)).fetchone()[0] is None


def test_upload_hash_reports_current_file_before_read_and_reaches_public_job(environment,monkeypatch):
    from perfsage.workbench.worker import save_projection
    store,_=environment;sink=inputs.UploadSink(store,'project','user','upload.ftrace')
    sink.write(TRACE);dataset=sink.finish()['id']
    with store.db(write=True) as db:
        db.execute("INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,attempt,created,updated) VALUES('job','project','user','prepare','key','digest','{}','running',1,0,0)")
    events=[]
    def progress(phase,**values):
        events.append(values);save_projection(store,'job',1,phase,**values)
    original=inputs._hash
    def observed(path,expected,cancelled):
        event=events[-1]
        assert event['execution_progress']==dict(stage='input_hash',finished=0,total=1,unit='files')
        assert event['current_file']=='upload.ftrace'
        with store.db() as db:job=dict(db.execute("SELECT * FROM jobs WHERE id='job'").fetchone())
        from perfsage.workbench.job_progress import with_progress
        assert public_job(with_progress(store.root,job))['progress']['current_file']=='upload.ftrace'
        return original(path,expected,cancelled)
    monkeypatch.setattr(inputs,'_hash',observed)
    inputs.prepare_dataset(store,dataset,progress=progress)
    assert any(event['execution_progress']['stage']=='input_discovery' for event in events)
    assert events[-1]['execution_progress']['finished']==1


def test_scan_counts_reach_preparation_progress_and_worker_limit(environment,monkeypatch):
    from perfsage.workbench import input_scan
    store,root=environment
    (root/'hitrace').mkdir()
    (root/'hitrace'/'one.sys').write_bytes(TRACE)
    (root/'hitrace'/'notes.txt').write_text('not a trace')
    dataset=admit(store,[dict(root_id='root',relative_path='.')])
    events=[]
    original=input_scan.scan_input
    observed=[]
    def scan(path,workers,*args,**kwargs):
        observed.append(workers)
        return original(path,workers,*args,**kwargs)
    monkeypatch.setattr(input_scan,'scan_input',scan)
    manifest=inputs.prepare_dataset(store,dataset,workers=3,
        progress=lambda phase,**values:events.append(values))
    assert observed==[3] and len(manifest['entries'])==1
    last=[event['execution_progress'] for event in events
        if event.get('execution_progress',{}).get('stage')=='input_discovery'][-1]
    assert (last['found_operations'],last['found_inode'],last['found_sys'])==(0,0,1)
    assert 'scanned_files' not in last and 'scanned_directories' not in last
