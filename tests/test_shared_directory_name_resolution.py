import pytest
from fastapi.testclient import TestClient

from perfsage.workbench.app import create_app
from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.inputs import prepare_dataset
from perfsage.workbench.shared_directories import resolve_directory_name, configure
from perfsage.workbench.storage import Store
from test_workbench_version_flow import TRACE


def configured(tmp_path):
    mount=tmp_path/'mount';mount.mkdir()
    store=Store(tmp_path/'workspace').initialize()
    configure(store,[dict(id='server',label='1.0.0.2',path=str(mount))])
    return store,mount


@pytest.mark.parametrize('label',['1.0.0.2','lab1.0.0.2'])
def test_server_sentence_resolves_nested_directory_and_prepares_real_inputs(tmp_path,label):
    mount=tmp_path/'mount'
    relative='global/trace/DH_ADB123/ABC123_20261009005342'
    folder=mount/relative/'hitrace';folder.mkdir(parents=True)
    (folder/'one.sys').write_bytes(TRACE)
    app=create_app(tmp_path/'workspace',hosts=('testserver',),origins=('http://testserver',),
                   assistant_model={'enabled':False},
                   shared_directories=[dict(id='server',label=label,path=str(mount))])
    app.state.auth.create_user('tester','synthetic-password-1234')
    with TestClient(app) as client:
        login=client.post('/api/workbench/v1/login',headers={'Origin':'http://testserver'},
            json=dict(username='tester',password='synthetic-password-1234')).json()
        headers={'Origin':'http://testserver','X-CSRF-Token':login['csrf']}
        response=client.post('/api/workbench/v1/assistant/plan',headers=headers,
            json={'message':'帮我分析1.0.0.2服务器的ABC123_20261009005342的丢帧问题'})
        assert response.status_code==200,response.text
        plan=response.json()['plan']
        assert plan['action']=='import_directory'
        parameters=plan['parameters']
        assert parameters['relative_path']==relative and 'application_name' not in parameters
        root=client.get('/api/workbench/v1/roots').json()['items'][0]
        response=client.post('/api/workbench/v1/projects/'+root['project_id']+'/datasets',headers=headers,
            json=dict(sources=[dict(root_id=parameters['root_id'],relative_path=relative,kind='trace',side='target')]))
        assert response.status_code==202,response.text
        manifest=prepare_dataset(app.state.store,response.json()['id'])
        assert manifest['complete'] and len(manifest['entries'])==1 and not manifest['errors']
        # Adding a second match must stop the request before a new attachment is created.
        (mount/'other'/'ABC123_20261009005342').mkdir(parents=True)
        response=client.post('/api/workbench/v1/assistant/plan',headers=headers,
            json={'message':'帮我分析1.0.0.2服务器的ABC123_20261009005342的丢帧问题'})
        assert response.status_code==422
        assert response.json()['error_code']=='directory_name_ambiguous'


def test_lookup_requires_complete_unique_search_and_preserves_allowlist(tmp_path):
    store,mount=configured(tmp_path)
    (mount/'one'/'case').mkdir(parents=True)
    assert resolve_directory_name(store,'mounted-server','case')=='one/case'
    for options in ({'max_directories':1},{'max_entries':1},{'timeout_seconds':0}):
        with pytest.raises(WorkbenchError) as error:
            resolve_directory_name(store,'mounted-server','case',**options)
        assert error.value.code=='directory_lookup_limit'
    with pytest.raises(WorkbenchError) as error:
        resolve_directory_name(store,'mounted-server','missing')
    assert error.value.code=='directory_name_not_found'
    configure(store,[])
    with pytest.raises(WorkbenchError,match='import_root_disabled'):
        resolve_directory_name(store,'mounted-server','case')


@pytest.mark.parametrize('name',['..','../case','one/case',r'one\case','C:case','.',''])
def test_lookup_rejects_non_leaf_input(tmp_path,name):
    store,_=configured(tmp_path)
    with pytest.raises(WorkbenchError,match='invalid_relative_path'):
        resolve_directory_name(store,'mounted-server',name)


def test_partial_scan_does_not_turn_one_match_into_a_unique_result(tmp_path,monkeypatch):
    store,mount=configured(tmp_path)
    (mount/'case').mkdir()
    original=__import__('os').scandir
    def disconnected(path):
        if str(path)==str(mount/'case'):raise PermissionError('disconnected')
        return original(path)
    monkeypatch.setattr('perfsage.workbench.shared_directories.os.scandir',disconnected)
    with pytest.raises(WorkbenchError) as error:
        resolve_directory_name(store,'mounted-server','case')
    assert error.value.code=='input_unavailable'
