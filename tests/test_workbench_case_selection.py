import json
from pathlib import Path
from copy import deepcopy
import pytest
from test_workbench_version_paths import local_tool,download_server,configure_paths
from test_workbench_version_flow import service,group,run_prepare
from perfsage.workbench.case_selection import choices,select_entries,validate
from perfsage.workbench import worker
from perfsage.workbench.contracts import WorkbenchError
from test_workbench_inputs import environment,admit,TRACE
from perfsage.workbench.case_selection import selected_cases


def test_selection_keeps_all_executions_of_one_case_without_mutating_inventory():
    entries=[dict(asset_id=str(i),kind='trace',path=path) for i,path in enumerate([
        '/capture/music_01/hitrace/a.ftrace','/capture/music_02/hitrace/a.ftrace',
        '/capture/camera_01/hitrace/a.ftrace'])]
    entries.append(dict(asset_id='io',kind='io_map',path='map.json'))
    before=deepcopy(entries)
    assert choices({},dict(entries=entries))==['camera','music']
    assert [entry['asset_id'] for entry in select_entries(entries,{},'music')]==['0','1','io']
    assert entries==before
    with pytest.raises(WorkbenchError) as caught:select_entries(entries,{},'unknown')
    assert caught.value.code=='test_case_unavailable'


@pytest.mark.parametrize('value',[None,[],1,'',' '*3,'x'*257])
def test_invalid_scope_is_rejected(value):
    with pytest.raises(WorkbenchError,match='invalid_test_case'):validate(value)


@pytest.mark.parametrize('selection',[{'test_case_names':[]},{'test_case_names':'music'},
    {'test_case_names':['music','music']},{'test_case_names':['music',None]},
    {'test_case_names':['music'],'test_case_name':'camera'}])
def test_invalid_multi_selection(selection):
    with pytest.raises(WorkbenchError,match='invalid_test_case'):selected_cases(selection)


def test_multi_shared_inventory_filters_traces_and_capacity(environment,monkeypatch):
    from perfsage.workbench.inputs import prepare_dataset
    from perfsage.workbench.worker_capacity import worker_demand
    store,root=environment
    for case in ('music_01','music_02','camera_01','gallery_01'):
        folder=root/case/'hitrace';folder.mkdir(parents=True)
        (folder/'a.ftrace').write_bytes(TRACE)
    dataset=admit(store,[dict(root_id='root',relative_path='.')])
    manifest=prepare_dataset(store,dataset,workers=2)
    request=dict(dataset_ids=[dataset],test_case_names=['music','camera'])
    job=dict(project_id='project',id='synthetic',attempt=1,engine_run_id=None)
    with store.db(write=True) as db:
        db.execute("INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,attempt,created,updated) VALUES('synthetic','project','user','analysis','multi','digest','{}','running',1,0,0)")
    selected=worker.frozen_inputs(store,job,request)
    assert len([entry for entry in selected if entry['kind']=='trace'])==3
    assert not any('gallery' in entry['path'] for entry in selected)
    assert worker_demand(store,job,request,8)==3
    assert len(manifest['entries'])==4
    # All task types share the same source and prepared-operation filtering.
    from perfsage.workbench import prepared_metadata
    from perfsage.vnext.configuration import load_configuration
    monkeypatch.setattr(prepared_metadata,'for_analysis',lambda *args:dict(scopes=[
        dict(test_case_name=name) for name in ('music','camera','gallery')]))
    captured=[]
    def submit(*args,**kwargs):
        captured.append((args[2],kwargs['configuration']['prepared_local_tools']['scopes']))
        return {}
    monkeypatch.setattr(worker.tasks,'submit_trace_task',submit)
    monkeypatch.setattr(worker.tasks,'submit_startup_task',submit)
    job['engine_request_id']='multi-shared'
    for kind in ('trace','startup'):
        worker.submit_analysis(store,job,dict(request,kind=kind,configuration=load_configuration()))
        assert len(captured[-1][0])==3
        assert {scope['test_case_name'] for scope in captured[-1][1]}=={'music','camera'}
    monkeypatch.setattr(worker.tasks,'submit_window_task',submit)
    windows=[dict(asset_id=entry['asset_id'],start_ms=1000,end_ms=1020,application_name='demo')
        for entry in manifest['entries']]
    worker.submit_analysis(store,job,dict(request,kind='fence-gap',windows=windows,configuration=load_configuration()))
    assert len(captured[-1][0])==3 and not any('gallery' in row['trace'] for row in captured[-1][0])
    assert selected_cases({})==() and selected_cases({'test_case_name':'music'})==('music',)
    with pytest.raises(WorkbenchError) as caught:
        select_entries(manifest['entries'],{},['music','unknown'])
    assert caught.value.code=='test_case_unavailable'


def test_multi_version_admission_acquisition_and_plan(tmp_path,local_tool,download_server):
    from perfsage.workbench.version_source_lifecycle import VersionSourceLifecycle
    from perfsage.workbench.version_downloads import acquire_analysis_inputs
    from perfsage.workbench.worker_capacity import worker_demand
    from perfsage.vnext.configuration import load_configuration
    state,url=download_server;configure_paths(local_tool,url)
    script=Path(local_tool['script'])
    text=script.read_text().replace('capture/a.ftrace','capture/music_01/hitrace/a.ftrace')
    text=text.replace("dict(file_path='capture/b.ftrace',path_prefix='capture/')",
        "dict(file_path='capture/camera_01/hitrace/b.ftrace',path_prefix='capture/'),dict(file_path='capture/gallery_01/hitrace/c.ftrace',path_prefix='capture/')")
    script.write_text(text)
    app,client,headers,base=service(tmp_path.parent/'multi-case',local_tool)
    ack=client.post(base+'/version-import',headers=headers,json=dict(groups=[group(client,headers,base)],request_key='multi')).json()
    assert run_prepare(app,ack['job_id'])['status']=='completed'
    configuration=load_configuration();configuration['workers']=1
    with app.state.store.db(write=True) as db:
        db.execute('INSERT INTO profiles(id,name,config) VALUES(?,?,?)',('multi-profile','test',json.dumps(configuration)))
    payload=dict(dataset_ids=[ack['id']],profile_id='multi-profile',kind='trace',mode='frame_duration',
        test_case_names=['music','camera'],request_key='multi-analysis')
    reply=client.post(base+'/jobs',headers=headers,json=payload)
    assert reply.status_code==202,reply.text
    assert client.post(base+'/jobs',headers=headers,json=dict(payload,test_case_names=['camera','music'])).json()['id']==reply.json()['id']
    bad=client.post(base+'/jobs',headers=headers,json=dict(payload,request_key='unknown',test_case_names=['music','unknown']))
    assert bad.status_code==409
    with app.state.store.db(write=True) as db:
        db.execute("UPDATE jobs SET attempt=1,status='running',projection=? WHERE id=?",(json.dumps({'allocated_workers':1}),reply.json()['id']))
        job=dict(db.execute('SELECT * FROM jobs WHERE id=?',(reply.json()['id'],)).fetchone())
    request=json.loads(job['request'])
    assert request['test_case_names']==['camera','music']
    assert worker_demand(app.state.store,job,request,8)==2
    lifecycle=VersionSourceLifecycle(app.state.store,job,request,lambda:False,lambda *args,**kwargs:None)
    try:assert {source['test_case_name'] for source in lifecycle.sources}=={'camera','music'}
    finally:lifecycle.close()
    acquire_analysis_inputs(app.state.store,job,request,lambda:False,lambda *args,**kwargs:None)
    assert len([entry for entry in worker.frozen_inputs(app.state.store,job,request) if entry['kind']=='trace'])==2
    assert not any('gallery' in path for path in state['calls'])
    with app.state.store.db() as db:
        frozen=json.loads(db.execute('SELECT request FROM datasets WHERE id=?',(ack['id'],)).fetchone()[0])
    assert frozen['version_materialized_cases']==['camera','music']
    subset=dict(request,test_case_names=['music'])
    calls=list(state['calls'])
    acquire_analysis_inputs(app.state.store,dict(job,request=json.dumps(subset)),subset,lambda:False,lambda *args,**kwargs:None)
    assert state['calls']==calls  # Already materialized superset covers this request.
    accepted=worker.submit_analysis(app.state.store,job,request)
    executed=worker.tasks.execute_task(worker.execution_workspace(app.state.store,job),accepted['run_id'])
    assert executed['status']=='completed',executed
    from perfsage.vnext.result_store import read_result
    assert read_result(Path(executed['artifacts']['analysis.json']),('coverage',))['coverage']['sources']==2


def test_version_case_scope_is_admitted_downloaded_and_submitted_exactly(tmp_path,local_tool,download_server,monkeypatch):
    state,url=download_server;configure_paths(local_tool,url)
    script=Path(local_tool['script'])
    script.write_text(script.read_text().replace('capture/a.ftrace','capture/music_01/hitrace/a.ftrace')
        .replace('capture/b.ftrace','capture/camera_01/hitrace/b.ftrace'))
    app,client,headers,base=service(tmp_path.parent/'case-scope',local_tool)
    ack=client.post(base+'/version-import',headers=headers,json=dict(groups=[group(client,headers,base)],request_key='cases')).json()
    assert run_prepare(app,ack['job_id'])['status']=='completed'
    data=client.get('/api/workbench/v1/datasets').json()['items'][0]
    assert data['test_cases']==['camera','music']
    from perfsage.vnext.configuration import load_configuration
    configuration=load_configuration();configuration['workers']=1
    with app.state.store.db(write=True) as db:
        db.execute('INSERT INTO profiles(id,name,config) VALUES(?,?,?)',('case-profile','test',json.dumps(configuration)))
    payload=dict(dataset_ids=[ack['id']],profile_id='case-profile',kind='trace',mode='frame_duration',analysis_intensity='low',test_case_name='unknown',request_key='bad-case')
    bad=client.post(base+'/jobs',headers=headers,json=payload)
    assert bad.status_code==409 and bad.json()['error_code']=='test_case_unavailable'
    payload.update(test_case_name='music',request_key='music')
    reply=client.post(base+'/jobs',headers=headers,json=payload)
    assert reply.status_code==202,reply.text
    identity=reply.json()['id']
    detail=client.get('/api/workbench/v1/jobs/'+identity).json()
    assert any(choice['label']=='测试用例' and choice['value']=='music' for choice in detail['creation_choices'])
    with app.state.store.db(write=True) as db:
        db.execute("UPDATE jobs SET attempt=1,status='running',projection=? WHERE id=?",(json.dumps({'allocated_workers':1}),identity))
        job=dict(db.execute('SELECT * FROM jobs WHERE id=?',(identity,)).fetchone())
    request=json.loads(job['request'])
    from perfsage.workbench.worker_capacity import worker_demand
    assert worker_demand(app.state.store,job,request,8)==1
    conflict=client.post(base+'/jobs',headers=headers,json=dict(payload,test_case_name='camera'))
    assert conflict.status_code==409 and conflict.json()['error_code']=='idempotency_conflict'
    from perfsage.workbench.version_downloads import acquire_analysis_inputs
    acquire_analysis_inputs(app.state.store,job,request,lambda:False,lambda *args,**kwargs:None)
    assert state['calls'][-1]=='/files/capture/music_01/hitrace/a.ftrace'
    assert not any('camera' in path for path in state['calls'])
    captured={}
    original_submit=worker.tasks.submit_trace_task
    def submit(*args,**kwargs):captured['paths']=args[2];return original_submit(*args,**kwargs)
    monkeypatch.setattr(worker.tasks,'submit_trace_task',submit)
    accepted=worker.submit_analysis(app.state.store,job,request)
    assert len(captured['paths'])==1
    executed=worker.tasks.execute_task(worker.execution_workspace(app.state.store,job),accepted['run_id'])
    assert executed['status']=='completed',executed
    from perfsage.vnext.result_store import read_result
    result=read_result(Path(executed['artifacts']['analysis.json']),('coverage',))
    assert result['coverage']['sources']==1
    assert Path(executed['artifacts']['report.html']).is_file()
    with app.state.store.db() as db:
        full=json.loads(db.execute('SELECT request FROM datasets WHERE id=?',(ack['id'],)).fetchone()[0])
    assert full['version_materialized_cases']==['music']
    # A later all-case analysis must not mistake the subset manifest for full acquisition.
    all_request=dict(request);all_request.pop('test_case_name')
    all_job=dict(job,request=json.dumps(all_request))
    acquire_analysis_inputs(app.state.store,all_job,all_request,lambda:False,lambda *args,**kwargs:None)
    assert any('camera' in path for path in state['calls'])
    assert len([entry for entry in worker.frozen_inputs(app.state.store,job,all_request) if entry['kind']=='trace'])==2
    assert worker_demand(app.state.store,job,all_request,8)==2
