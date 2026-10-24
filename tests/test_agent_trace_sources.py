"""Original-file handoff reuses admission identity and never dispatches jobs."""
import json

import pytest

from perfsage.workbench.agent_trace_sources import get_trace_source, list_trace_files
from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.inputs import UploadSink, _fingerprint
from test_workbench_app import service


def admitted_trace(service):
    app, _, _, project, _ = service
    store = app.state.store
    with store.db() as db:
        actor = db.execute("SELECT id FROM users WHERE username='analyst'").fetchone()[0]
    sink = UploadSink(store, project['id'], actor, 'source.ftrace')
    content = b'synthetic original trace bytes\n'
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
