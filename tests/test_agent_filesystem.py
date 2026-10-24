"""Application path/authorization checks; no claim of OS-level MCP isolation."""
import json
from pathlib import Path

import pytest
from perfsage.workbench import agent_filesystem as fs
from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.agent_trace_sources import get_trace_source,trace_grants
from test_agent_trace_sources import admitted_trace
from test_workbench_app import service


def test_code_disguised_as_registered_trace_is_denied_before_hashing(service,monkeypatch):
    store,accepted,_,_=admitted_trace(service)
    with store.db(write=True) as db:
        manifest=json.loads(db.execute('SELECT manifest FROM datasets WHERE id=?',(accepted['id'],)).fetchone()[0])
        manifest['entries'][0]['path']=str(Path(fs.__file__))
        db.execute('UPDATE datasets SET manifest=? WHERE id=?',(json.dumps(manifest),accepted['id']))
    monkeypatch.setattr('perfsage.workbench.inputs.validate_manifest_entry',lambda *args:pytest.fail('source file reached the reader'))
    with pytest.raises(WorkbenchError) as caught:get_trace_source(store,lambda *args:None,accepted['asset_id'])
    assert caught.value.code=='agent_source_forbidden'



def test_grants_are_request_selected_files_not_model_paths(service):
    store,accepted,path,_=admitted_trace(service)
    assert trace_grants(store,lambda *args:None,[])=={}
    grants=trace_grants(store,lambda *args:None,[accepted['id']])
    assert set(grants)=={accepted['asset_id']}
    assert grants[accepted['asset_id']]['path']==str(path.absolute())
    assert grants[accepted['asset_id']]['fingerprint']



def test_grant_budget_rejects_before_reading_any_files(service,monkeypatch):
    store,accepted,_,_=admitted_trace(service)
    with store.db(write=True) as db:
        for index in range(32):
            db.execute('INSERT INTO assets(id,dataset_id,project_id,name,storage_path,sha256,size,side,kind) '
                       'SELECT ?,dataset_id,project_id,name,storage_path,sha256,size,side,kind FROM assets WHERE id=?',
                       ('extra-'+str(index),accepted['asset_id']))
    monkeypatch.setattr('perfsage.workbench.agent_trace_sources.get_trace_source',lambda *args,**kwargs:pytest.fail('over-budget grant read a file'))
    with pytest.raises(WorkbenchError) as caught:trace_grants(store,lambda *args:None,[accepted['id']])
    assert caught.value.code=='agent_trace_scope_exceeded'



def test_client_cannot_supply_host_file_grants(service):
    from fastapi.testclient import TestClient
    app,*_=service
    with TestClient(app) as client:
        login=client.post('/api/workbench/v1/login',json={'username':'analyst','password':'synthetic-password-1234'},headers={'Origin':'http://testserver'}).json()
        response=client.post('/api/workbench/v1/agent/chat',json={'message':'你好','trace_paths':['/etc/shadow']},
            headers={'Origin':'http://testserver','X-CSRF-Token':login['csrf']})
        assert response.status_code==422



def test_source_roots_are_not_assistant_directory_capabilities(service):
    from perfsage.workbench.assistant_actions import resource_context
    app,_,_,project,_=service
    with app.state.store.db(write=True) as db:
        db.execute('INSERT INTO import_roots(id,project_id,path,label) VALUES(?,?,?,?)',
            ('source-private',project['id'],str(fs.source_roots()[0]),'source'))
    assert 'source-private' not in {row['id'] for row in resource_context(app.state.store)['roots']}
