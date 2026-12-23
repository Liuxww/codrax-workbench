"""Original-file handoff reuses admission identity and never dispatches jobs."""
import json

import pytest

from perfsage.workbench.agent_trace_sources import get_trace_source, list_trace_files
from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.inputs import UploadSink, _fingerprint
from test_workbench_app import service


def admitted_trace(service, content=b'synthetic original trace bytes\n', *, name='source.ftrace'):
    app, _, _, project, _ = service
    store = app.state.store
    with store.db() as db:
        actor = db.execute("SELECT id FROM users WHERE username='analyst'").fetchone()[0]
    sink = UploadSink(store, project['id'], actor, name)
    sink.write(content)
    accepted = sink.finish()
    with store.db(write=True) as db:
        row = dict(db.execute('SELECT * FROM assets WHERE id=?', (accepted['asset_id'],)).fetchone())
        entry = dict(asset_id=row['id'], path=row['storage_path'], size=row['size'], sha256=row['sha256'],
                     kind='trace', side=row['side'], root_id=None, relative_path=row['relative_path'],
                     fingerprint=_fingerprint(sink.destination.stat()))
        db.execute('UPDATE datasets SET manifest=?,status=? WHERE id=?',
                   (json.dumps(dict(complete=True,entries=[entry])), 'ready', accepted['id']))
    return store, accepted, sink.destination, content


def test_trace_source_requires_raw_permission_and_returns_original_not_report(service):
    store, accepted, path, content = admitted_trace(service)
    checks = []
    def authorize(project, capability):
        checks.append((project, capability))
    listed = list_trace_files(store, authorize, accepted['id'])
    assert listed['files'][0]['asset_id'] == accepted['asset_id']
    assert 'path' not in listed['files'][0]
    source = get_trace_source(store, authorize, accepted['asset_id'])
    assert source['path'] == str(path.absolute())
    assert source['size'] == len(content) and source['sha256'] == listed['files'][0]['identity_key']
    assert source['source_identity']['kind']=='content_sha256'
    assert all(capability == 'raw_trace.read' for _, capability in checks)
    assert path.read_bytes() == content
    with store.db() as db:
        assert db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0] == 0


def test_grant_uses_current_fingerprint_after_legacy_windows_hash_validation(service):
    import os
    store, accepted, path, _ = admitted_trace(service)
    current = _fingerprint(path.stat())
    if os.name != 'nt' or current[0] <= 0xffffffff:
        pytest.skip('requires a 64-bit Windows volume serial')
    with store.db(write=True) as db:
        manifest = json.loads(db.execute('SELECT manifest FROM datasets WHERE id=?', (accepted['id'],)).fetchone()[0])
        manifest['entries'][0]['fingerprint'][0] &= 0xffffffff
        db.execute('UPDATE datasets SET manifest=? WHERE id=?', (json.dumps(manifest), accepted['id']))
    source = get_trace_source(store, lambda *a: None, accepted['asset_id'], grant=True)
    assert source['fingerprint'] == current
    assert source['source_identity']['key'] == manifest['entries'][0]['sha256']


def test_grant_rejects_file_changed_during_validation(service, monkeypatch):
    from perfsage.workbench import inputs
    from perfsage.workbench.contracts import WorkbenchError
    store, accepted, path, _ = admitted_trace(service)
    original = inputs.validate_manifest_entry
    def change_after_validation(*args, **kwargs):
        validated = original(*args, **kwargs)
        path.write_bytes(path.read_bytes() + b'changed')
        return validated
    monkeypatch.setattr(inputs, 'validate_manifest_entry', change_after_validation)
    with pytest.raises(WorkbenchError) as error:
        get_trace_source(store, lambda *a: None, accepted['asset_id'], grant=True)
    assert error.value.code == 'source_changed'


def test_trace_source_denies_unregistered_paths_revoked_access_and_changed_bytes(service):
    store, accepted, path, _ = admitted_trace(service)
    with pytest.raises(WorkbenchError):
        get_trace_source(store, lambda *a: None, '../../private-file')
    def denied(*args):raise WorkbenchError('forbidden',403)
    with pytest.raises(WorkbenchError) as error:
        get_trace_source(store, denied, accepted['asset_id'])
    assert error.value.status == 403
    path.write_bytes(path.read_bytes() + b'changed')
    with pytest.raises(WorkbenchError) as error:
        get_trace_source(store, lambda *a: None, accepted['asset_id'])
    assert error.value.code == 'input_changed'


def test_trace_source_honors_cancellation(service):
    store, accepted, _, _ = admitted_trace(service)
    with pytest.raises(WorkbenchError):
        get_trace_source(store, lambda *a: None, accepted['asset_id'], lambda: True)


def legacy_windows_manifest(store,dataset_id,path,monkeypatch):
    import os
    from types import SimpleNamespace
    from perfsage.workbench import inputs
    original=inputs._fingerprint
    def full_fingerprint(info):
        value=original(info)
        value[0]=(value[0]&0xffffffff)|(1<<48)
        return value
    monkeypatch.setattr(inputs,'os',SimpleNamespace(**{**vars(os),'name':'nt'}))
    monkeypatch.setattr(inputs,'_fingerprint',full_fingerprint)
    with store.db(write=True) as db:
        manifest=json.loads(db.execute('SELECT manifest FROM datasets WHERE id=?',(dataset_id,)).fetchone()[0])
        manifest['entries'][0]['fingerprint']=full_fingerprint(path.stat())
        manifest['entries'][0]['fingerprint'][0]&=0xffffffff
        db.execute('UPDATE datasets SET manifest=? WHERE id=?',(json.dumps(manifest),dataset_id))


def test_old_windows_volume_serial_still_requires_same_content(service,monkeypatch):
    store,accepted,path,content=admitted_trace(service)
    legacy_windows_manifest(store,accepted['id'],path,monkeypatch)
    with store.db() as db:before=db.execute('SELECT manifest FROM datasets WHERE id=?',(accepted['id'],)).fetchone()[0]
    source=get_trace_source(store,lambda *a:None,accepted['asset_id'])
    assert source['size']==len(content)
    with store.db() as db:assert db.execute('SELECT manifest FROM datasets WHERE id=?',(accepted['id'],)).fetchone()[0]==before
    path.write_bytes(b'x'*len(content))
    # Even with current metadata, a legacy serial cannot make changed bytes valid.
    legacy_windows_manifest(store,accepted['id'],path,monkeypatch)
    with pytest.raises(WorkbenchError) as error:get_trace_source(store,lambda *a:None,accepted['asset_id'])
    assert error.value.code=='input_changed'


@pytest.mark.parametrize('field',[0,1,2,3,4])
def test_legacy_windows_serial_does_not_allow_other_identity_changes(service,monkeypatch,field):
    store,accepted,path,_=admitted_trace(service)
    legacy_windows_manifest(store,accepted['id'],path,monkeypatch)
    with store.db(write=True) as db:
        manifest=json.loads(db.execute('SELECT manifest FROM datasets WHERE id=?',(accepted['id'],)).fetchone()[0])
        manifest['entries'][0]['fingerprint'][field]+=1
        db.execute('UPDATE datasets SET manifest=? WHERE id=?',(json.dumps(manifest),accepted['id']))
    with pytest.raises(WorkbenchError) as error:get_trace_source(store,lambda *a:None,accepted['asset_id'])
    assert error.value.code=='input_changed'
