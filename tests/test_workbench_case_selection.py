import json
from pathlib import Path
from copy import deepcopy
import pytest
from test_workbench_version_paths import local_tool,download_server,configure_paths
from test_workbench_version_flow import service,group,run_prepare
from perfsage.workbench.case_selection import choices,select_entries,validate
from perfsage.workbench import worker
from perfsage.workbench.contracts import WorkbenchError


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
    with app.state.store.db(write=True) as db:
        db.execute('INSERT INTO profiles(id,name,config) VALUES(?,?,?)',('case-profile','test',json.dumps(load_configuration())))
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
        db.execute("UPDATE jobs SET attempt=1,status='running' WHERE id=?",(identity,))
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
