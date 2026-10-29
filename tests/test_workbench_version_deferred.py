import json
from pathlib import Path
import pytest
from test_workbench_version_flow import service,group,internal_tool,run_prepare,TRACE
from perfsage.workbench import worker
from perfsage.workbench.version_lifecycle import cleanup_finished


def register(client,headers,base,selected,key='selection'):
    reply=client.post(base+'/version-import',headers=headers,json={'groups':selected,'request_key':key})
    assert reply.status_code==202,reply.text
    assert reply.json()['job_id'] is None and reply.json()['status']=='registered'
    return reply.json()['id']


def submit(app,client,headers,base,ids,key='analysis'):
    with app.state.store.db(write=True) as db:
        db.execute('INSERT OR IGNORE INTO profiles(id,name,config) VALUES(?,?,?)',('test-profile','test',json.dumps({'workers':1})))
    # A multi-dataset submission always states each dataset's role.
    roles={dataset:'target' for dataset in ids}
    if len(ids)>1:roles[ids[1]]='baseline'
    reply=client.post(base+'/jobs',headers=headers,json=dict(
        request_key=key,dataset_ids=ids,dataset_roles=roles,profile_id='test-profile',kind='trace'))
    assert reply.status_code==202,reply.text
    return reply.json()['id']


@pytest.fixture
def fake_engine(monkeypatch):
    submitted=[]
    terminal=['completed']
    monkeypatch.setattr(worker,'reconcile_mapping',lambda *args:None)
    def handoff(store,job,request,*,planned_sources=None):
        if planned_sources is None:submitted.extend(worker.frozen_inputs(store,job,request))
        return dict(run_id='synthetic-engine')
    monkeypatch.setattr(worker,'submit_analysis',handoff)
    def execute(*args,source_lifecycle=None,**kwargs):
        if source_lifecycle is not None:
            sources=source_lifecycle.acquire(source_lifecycle.sources,lambda:None)
            submitted.extend(row for row in sources if row.get('status')!='failed')
            terminal[0]='partial' if any(row.get('status')=='failed' for row in sources) else 'completed'
            if terminal[0]=='completed':source_lifecycle.release(sources)
        return dict(run_id='synthetic-engine',status=terminal[0])
    monkeypatch.setattr(worker.tasks,'execute_task',execute)
    monkeypatch.setattr(worker.tasks,'task_status',lambda *args,**kwargs:dict(run_id='synthetic-engine',status=terminal[0]))
    from perfsage.workbench import artifacts
    # This fixture isolates acquisition, but publication must explicitly ack
    # acceptance under the atomic terminal-state publication contract.
    monkeypatch.setattr(artifacts,'publish_job',lambda *args,**kwargs:True)
    return submitted


def test_registration_and_queue_do_not_download_analysis_materializes_both_sides(tmp_path,internal_tool,fake_engine):
    state,config=internal_tool;app,client,headers,base=service(tmp_path,config)
    target=register(client,headers,base,[group(client,headers,base)],'target')
    baseline=register(client,headers,base,[group(client,headers,base,'baseline')],'baseline')
    with app.state.store.db() as db:
        assert db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]==0
        assert db.execute('SELECT COUNT(*) FROM assets').fetchone()[0]==0
        from perfsage.workbench.dataset_views import public_dataset
        assert public_dataset(db,db.execute('SELECT * FROM datasets WHERE id=?',(target,)).fetchone())['download_on_analysis']
    assert not any(call['action']=='download' for call in state['calls'])
    job=submit(app,client,headers,base,[target,baseline])
    assert not any(call['action']=='download' for call in state['calls'])
    from perfsage.workbench.scheduler import Scheduler
    assert job in [row['id'] for row in Scheduler(app.state.store)._queue('analysis')]
    assert run_prepare(app,job)['status']=='completed'
    assert len([call for call in state['calls'] if call['action']=='download'])==2
    assert sorted(entry['side'] for entry in fake_engine)==['baseline','target']
    with app.state.store.db() as db:paths=[Path(row[0]) for row in db.execute('SELECT storage_path FROM assets')]
    cleanup_finished(app.state.store)
    assert all(path.exists() for path in paths)


def test_registration_replay_conflict_and_release_without_any_job(tmp_path,internal_tool):
    state,config=internal_tool;app,client,headers,base=service(tmp_path,config)
    selected=[group(client,headers,base)]
    dataset=register(client,headers,base,selected)
    assert client.post(base+'/version-import',headers=headers,json=dict(groups=selected,request_key='selection')).json()['id']==dataset
    changed=[dict(selected[0],side='baseline')]
    assert client.post(base+'/version-import',headers=headers,json=dict(groups=changed,request_key='selection')).status_code==409
    assert client.post('/api/workbench/v1/datasets/'+dataset+'/release-version',headers=headers,json={}).status_code==202
    cleanup_finished(app.state.store)
    assert client.get('/api/workbench/v1/version-capacity').json()['status']=='idle'
    assert not any(call['action']=='download' for call in state['calls'])


def test_selection_total_is_not_resident_quota_but_oversized_case_is_rejected(tmp_path,internal_tool,monkeypatch):
    from perfsage.workbench import app as api
    from perfsage.vnext.configuration import load_configuration
    state,config=internal_tool;state.update(pages=True,same_execution=True)
    quota=api.runtime_limits();quota.update(max_upload_bytes=len(TRACE)+1,max_project_bytes=len(TRACE)+1)
    monkeypatch.setattr(api,'runtime_limits',lambda _:quota)
    app,client,headers,base=service(tmp_path,config)
    dataset=register(client,headers,base,[group(client,headers,base)])
    profile=load_configuration();profile.update(workers=1,backend='python')
    with app.state.store.db(write=True) as db:
        db.execute('INSERT INTO profiles(id,name,config) VALUES(?,?,?)',('test-profile','test',json.dumps(profile)))
    job=submit(app,client,headers,base,[dataset])
    result=run_prepare(app,job)
    assert result['status']=='failed' and result['error_code']=='capacity_exceeded',result
    assert not any(call['action']=='download' for call in state['calls'])


def test_failed_analysis_download_resumes_completed_files(tmp_path,internal_tool,fake_engine):
    state,config=internal_tool;state['pages']=True
    app,client,headers,base=service(tmp_path,config)
    dataset=register(client,headers,base,[group(client,headers,base)])
    job=submit(app,client,headers,base,[dataset])
    state['fail_candidate']='o2'
    assert run_prepare(app,job)['status']=='partial'
    assert len(fake_engine)==1
    with app.state.store.db() as db:
        data=db.execute('SELECT status,request FROM datasets WHERE id=?',(dataset,)).fetchone()
        completed=db.execute('SELECT COUNT(*) FROM version_trace_receipts WHERE dataset_id=?',(dataset,)).fetchone()[0]
    assert data['status']=='registered' and completed==1
    assert not json.loads(data['request']).get('version_completed')
    state['fail_candidate']=None
    assert run_prepare(app,job)['status']=='completed'
    downloads=[call['candidate_id'] for call in state['calls'] if call['action']=='download']
    # Parallel HTTP arrival order is not the ordered returned source list.
    assert sorted(downloads)==['o1','o2','o2'] and downloads[-1]=='o2'


def test_cancel_during_analysis_download_does_not_publish_or_start_engine(tmp_path,internal_tool,fake_engine):
    state,config=internal_tool;app,client,headers,base=service(tmp_path,config)
    dataset=register(client,headers,base,[group(client,headers,base)])
    job=submit(app,client,headers,base,[dataset])
    def cancel():
        with app.state.store.db(write=True) as db:db.execute('UPDATE jobs SET cancel_requested=1 WHERE id=?',(job,))
    state['on_download']=cancel
    assert run_prepare(app,job)['status']=='cancelled'
    assert not fake_engine and not list(tmp_path.rglob('*.part'))
    with app.state.store.db() as db:assert db.execute('SELECT COUNT(*) FROM assets').fetchone()[0]==0
