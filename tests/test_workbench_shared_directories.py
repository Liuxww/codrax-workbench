import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from perfsage.workbench.app import create_app
from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.shared_directories import configure, browse, validate_directories, public_roots
from perfsage.workbench.inputs import prepare_dataset, validate_manifest_entry
from perfsage.workbench.storage import Store
from test_workbench_version_flow import TRACE


@pytest.mark.parametrize('max_files',[1,10001])
def test_shared_dataset_freezes_server_quota_for_background_prepare(tmp_path,max_files):
    from perfsage.workbench.contracts import runtime_limits
    mount=tmp_path/'mount'/'hitrace';mount.mkdir(parents=True)
    for name in ('a.ftrace','b.ftrace'):(mount/name).write_bytes(TRACE)
    limits=dict(max_files=max_files,max_upload_bytes=5*1024**3,max_project_bytes=1024**4,
                workers=16,max_tree_rss_bytes=128*1024**3)
    app=create_app(tmp_path/'workspace',hosts=('testserver',),origins=('http://testserver',),
                   limits=limits,shared_directories=[dict(id='lab',label='Lab',path=str(mount))])
    client=TestClient(app)
    app.state.auth.create_user('tester','synthetic-password-1234')
    session=client.post('/api/workbench/v1/login',headers={'Origin':'http://testserver'},
        json=dict(username='tester',password='synthetic-password-1234')).json()
    headers={'Origin':'http://testserver','X-CSRF-Token':session['csrf']}
    root=client.get('/api/workbench/v1/roots').json()['items'][0]
    endpoint='/api/workbench/v1/projects/'+root['project_id']+'/datasets'
    value=dict(sources=[dict(root_id=root['id'],relative_path='.',kind='trace',side='target')])
    # Quota is server-owned, not a client request option.
    assert client.post(endpoint,headers=headers,json=dict(value,limits={'max_files':999999})).status_code==422
    response=client.post(endpoint,headers=headers,json=value)
    assert response.status_code==202,response.text
    dataset=response.json()['id']
    with app.state.store.db() as db:
        frozen=json.loads(db.execute('SELECT request FROM datasets WHERE id=?',(dataset,)).fetchone()[0])
    assert frozen==dict(value,limits=runtime_limits(limits),sources=[dict(value['sources'][0],root_revision=1)])
    # Same call as the prepare worker: no out-of-band limits argument.
    if max_files==1:
        with pytest.raises(WorkbenchError,match='file_limit_exceeded'):
            prepare_dataset(app.state.store,dataset)
    else:
        manifest=prepare_dataset(app.state.store,dataset)
        assert manifest['complete'] and len(manifest['entries'])==2 and not manifest['errors']
    assert all((mount/name).read_bytes()==TRACE for name in ('a.ftrace','b.ftrace'))


def test_configured_mount_catalog_browse_and_prepare(tmp_path):
    mount=tmp_path/'mount';folder=mount/'music_01'/'device'/'hitrace';folder.mkdir(parents=True)
    (folder/'a.ftrace').write_bytes(TRACE);(mount/'ignored.txt').write_text('not trace')
    rows=[dict(id='lab',label='Lab host',path=str(mount))]
    app=create_app(tmp_path/'workspace',hosts=('testserver',),origins=('http://testserver',),shared_directories=rows)
    client=TestClient(app);assert client.get('/api/workbench/v1/roots').status_code==401
    app.state.auth.create_user('tester','synthetic-password-1234')
    session=client.post('/api/workbench/v1/login',headers={'Origin':'http://testserver'},json=dict(username='tester',password='synthetic-password-1234')).json()
    roots=client.get('/api/workbench/v1/roots').json()['items'];assert len(roots)==1
    root=roots[0];assert root['available'] and 'path' not in root
    endpoint='/api/workbench/v1/roots/'+root['id']+'/browse'
    assert client.get(endpoint).json()['items']==[dict(name='music_01',relative_path='music_01',kind='directory')]
    assert client.get(endpoint,params={'relative_path':'../'}).status_code==422
    denied=client.post('/api/workbench/v1/projects/'+root['project_id']+'/datasets',headers={'Origin':'http://testserver','X-CSRF-Token':session['csrf']},json=dict(sources=[dict(root_id=root['id'],relative_path='\\global\\trace')]))
    assert denied.status_code==422 and denied.json()['error_code']=='invalid_relative_path'
    listing=client.get(endpoint,params={'relative_path':'music_01/device/hitrace'}).json()
    assert listing['items'][0]['relative_path']=='music_01/device/hitrace/a.ftrace'
    response=client.post('/api/workbench/v1/projects/'+root['project_id']+'/datasets',headers={'Origin':'http://testserver','X-CSRF-Token':session['csrf']},json=dict(sources=[dict(root_id=root['id'],relative_path='music_01',kind='trace',side='target')]))
    assert response.status_code==202
    data=client.get('/api/workbench/v1/datasets').json()['items'][0]
    assert data['id']==response.json()['id'] and data['name']=='Lab host · music_01 · 全量'
    assert data['sides']==['target'] and data['prepare_job_id']==response.json()['job']['id']
    assert data['has_excel_windows'] is False
    assert 'request' not in data and str(mount) not in json.dumps(data)
    manifest=prepare_dataset(app.state.store,response.json()['id'])
    assert manifest['complete'] and not manifest['errors'] and len(manifest['entries'])==1
    configure(app.state.store,rows)
    assert validate_manifest_entry(app.state.store,root['project_id'],manifest['entries'][0]).is_file()
    configure(app.state.store,[])
    assert public_roots(app.state.store)==[]
    from perfsage.workbench.assistant_actions import resource_context
    assert resource_context(app.state.store)['roots']==[]
    with pytest.raises(WorkbenchError,match='import_root_disabled'):
        validate_manifest_entry(app.state.store,root['project_id'],manifest['entries'][0])
    assert client.get(endpoint).status_code==409
    assert client.post('/api/workbench/v1/projects/'+root['project_id']+'/datasets',headers={'Origin':'http://testserver','X-CSRF-Token':session['csrf']},json=dict(sources=[dict(root_id=root['id'],relative_path='.')])).status_code==409


def test_path_change_invalidates_old_frozen_observation(tmp_path):
    store=Store(tmp_path/'workspace').initialize()
    mount=tmp_path/'one';mount.mkdir();other=tmp_path/'two';other.mkdir()
    row=dict(id='lab',label='lab',path=str(mount));configure(store,[row])
    root=public_roots(store)[0]
    configure(store,[dict(row,path=str(other))])
    assert public_roots(store)[0]['revision']==root['revision']+1


def test_missing_mount_does_not_break_service_and_empty_config_hides_legacy(tmp_path):
    store=Store(tmp_path/'workspace').initialize()
    configure(store,[dict(id='offline',label='offline',path=str(tmp_path/'missing'))])
    assert public_roots(store)[0]['available'] is False
    with pytest.raises(WorkbenchError,match='input_unavailable'):browse(store,'mounted-offline')
    configure(store,[]);assert public_roots(store)==[]
    with store.db(write=True) as db:
        db.execute("INSERT INTO import_roots(id,project_id,path,label) SELECT 'root-cli',project_id,path,'cli' FROM import_roots")
    configure(store,None);assert [item['id'] for item in public_roots(store)]==['root-cli']


def test_large_directory_paginates_without_duplicates(tmp_path):
    store=Store(tmp_path/'workspace').initialize();mount=tmp_path/'mount';mount.mkdir()
    for index in range(405):(mount/('case_%04d'%index)).mkdir()
    configure(store,[dict(id='lab',label='lab',path=str(mount))])
    names=[];cursor=''
    while True:
        page=browse(store,'mounted-lab',after=cursor);assert len(page['items'])<=200
        names.extend(row['name'] for row in page['items'])
        if page['next_cursor'] is None:break
        cursor=page['next_cursor']
    assert len(names)==405 and len(set(names))==405 and names==sorted(names)


@pytest.mark.parametrize('value',[None,{},[{}],[dict(id='bad/id',label='lab',path='/mnt/lab')],
    [dict(id='lab',label='lab',path='relative')],[dict(id='lab',label='lab',path=str(Path('/').absolute()))],
    [dict(id='lab',label='lab',path='/mnt/../private')]])
def test_invalid_configuration_rejected(value):
    with pytest.raises(WorkbenchError):validate_directories(value)


def test_deployment_configuration_reaches_catalog(tmp_path):
    from perfsage.workbench.deployment import load_deployment
    path=tmp_path/'deployment.json'
    row=dict(id='lab',label='lab',path=str(tmp_path/'offline'))
    path.write_text(json.dumps(dict(schema='workbench-deployment/1',allowed_hosts=['testserver'],
                                   allowed_origins=['https://testserver'],secure_cookies=True,
                                   shared_directories=[row])))
    settings=load_deployment(path,8765)
    app=create_app(tmp_path/'workspace',**settings)
    assert public_roots(app.state.store)[0]['id']=='mounted-lab'


def test_symbolic_link_cannot_be_browsed_or_selected(tmp_path,monkeypatch):
    from perfsage.workbench import inputs
    store=Store(tmp_path/'workspace').initialize();mount=tmp_path/'mount';mount.mkdir()
    linked=mount/'alias';linked.mkdir()
    original=inputs._linked
    monkeypatch.setattr(inputs,'_linked',lambda path: path==linked or original(path))
    configure(store,[dict(id='lab',label='lab',path=str(mount))])
    assert browse(store,'mounted-lab')['items']==[]
    with pytest.raises(WorkbenchError,match='path_alias_forbidden'):
        browse(store,'mounted-lab','alias')


def test_mount_container_is_not_a_catalog_and_unlisted_siblings_cannot_be_read(tmp_path):
    store=Store(tmp_path/'workspace').initialize();container=tmp_path/'mnt'
    allowed=container/'one';hidden=container/'two';allowed.mkdir(parents=True);hidden.mkdir()
    (allowed/'case_01').mkdir();(hidden/'private_01').mkdir()
    configure(store,[dict(id='one',label='one',path=str(allowed))])
    assert [row['label'] for row in public_roots(store)]==['one']
    assert [row['name'] for row in browse(store,'mounted-one')['items']]==['case_01']
    with pytest.raises(WorkbenchError):browse(store,'mounted-one','../two')
    with pytest.raises(WorkbenchError):browse(store,'mounted-two')
