"""Shared-input policy across deployment, HTTP admission and mapped execution."""
import json

import pytest

from perfsage.workbench import worker
from perfsage.workbench.cli import basic_profile, main
from perfsage.workbench.job_authority import begin_attempt
from perfsage.workbench.shared_directories import configure, public_roots
from test_workbench_deployment import config
from test_workbench_trace_selection import admit, shared
from test_workbench_version_flow import run_prepare


API='/api/workbench/v1'


def test_prepare_cannot_follow_redirected_root(shared,tmp_path):
    app,client,h,root,base,mount=shared
    saved=admit(shared)
    other=tmp_path/'other'
    (other/'hitrace').mkdir(parents=True)
    (other/'hitrace'/'different.ftrace').write_bytes(b'unrelated')
    configure(app.state.store,[dict(id='lab',label='Lab',path=str(other))])
    result=run_prepare(app,saved['job']['id'])
    assert result['status']=='failed' and result['error_code']=='import_root_changed'
    with app.state.store.db() as db:
        assert db.execute('SELECT count(*) FROM assets').fetchone()[0]==0


@pytest.fixture
def ready(shared):
    app,client,headers,root,base,mount=shared
    store=app.state.store
    basic_profile(store)
    saved=admit(shared)
    assert run_prepare(app,saved['job']['id'])['status']=='completed'
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    payload=dict(kind='trace',profile_id=profile,analysis_intensity='low',
                 dataset_ids=[saved['id']],test_case_names=['music'],request_key='initial')
    reply=client.post(base+'/jobs',headers=headers,json=payload)
    assert reply.status_code==202,reply.text
    return store,client,headers,base,payload,reply.json()['id'],dict(id='lab',label='Lab',path=str(mount))


def begin(store,key,expected=0):
    with store.db(write=True) as db:
        attempt=begin_attempt(db,key,expected,authorized=worker.authorized,workers=1,parse_admission=1)
        assert attempt==expected+1
        return dict(db.execute('SELECT * FROM jobs WHERE id=?',(key,)).fetchone())


@pytest.mark.parametrize('change',['disabled','omitted','moved','moved_back'])
def test_admission_and_actions(ready,tmp_path,change):
    store,client,h,base,payload,key,row=ready
    begin(store,key)
    worker.finish(store,key,1,'failed','fixture_interruption')
    if change.startswith('moved'):
        configure(store,[dict(row,path=str(tmp_path/'other'))])
        if change=='moved_back':configure(store,[row])
        reason='import_root_changed'
    else:
        configure(store,[] if change=='disabled' else None)
        reason='import_root_disabled'
    data=client.get(API+'/datasets').json()['items'][0]
    assert data['status']=='ready' and data['input_availability']==reason
    assert row['path'] not in json.dumps(data)
    job_url=API+'/jobs/'+key
    assert not {'rerun','resume'}.intersection(client.get(job_url).json()['allowed_actions'])
    for url,body in [(base+'/jobs',dict(payload,request_key='new')),
                     (job_url+'/rerun',dict(request_key='again')),(job_url+'/resume',{}),
                     (API+'/analysis-requests',dict(request_key='request',analysis={'kind':'trace'},
                         source=dict(type='dataset',dataset_ids=payload['dataset_ids'])))]:
        response=client.post(url,json=body,headers=h)
        assert response.status_code==409 and response.json()['error_code']==reason,response.text
    if change=='disabled':
        for platform in ('harmony','guest','aosp'):
            response=client.post(base+'/jobs',json=dict(payload,request_key=platform,frame_platform=platform),headers=h)
            assert response.status_code==409 and response.json()['error_code']==reason
    with store.db() as db:
        assert db.execute("SELECT count(*) FROM jobs WHERE kind='analysis'").fetchone()[0]==1
        assert db.execute('SELECT COUNT(*) FROM analysis_requests').fetchone()[0]==0
    if change=='disabled':
        configure(store,[row])
        assert client.get(API+'/datasets').json()['items'][0]['input_availability']=='registered'
        assert client.post(job_url+'/resume',json={},headers=h).status_code==202
        assert client.post(base+'/jobs',json=dict(payload,request_key='new'),headers=h).status_code==202


def test_mapped_resume_skips_ordinary_side_of_version_plan(ready,monkeypatch):
    from perfsage.workbench.version_source_lifecycle import VersionSourceLifecycle
    store,client,h,_,payload,key,_=ready
    job=begin(store,key)
    request=json.loads(job['request'])
    ack=worker.submit_analysis(store,job,request)
    assert worker.reconcile_mapping(store,job)['run_id']==ack['run_id']
    worker.finish(store,key,1,'failed','fixture_interruption')
    with store.db(write=True) as db:
        db.execute("UPDATE datasets SET request=json_set(request,'$.input_reconciliation',json(?)) WHERE id=?",
                   (json.dumps(dict(missing_asset_ids=['offline'])),payload['dataset_ids'][0]))
    assert client.post(API+'/jobs/'+key+'/resume',headers=h,json={}).status_code==202
    resumed=begin(store,key,1)
    monkeypatch.setattr(worker,'frozen_inputs',lambda *a,**k:pytest.fail('mapped ordinary Trace re-scanned'))
    owner=VersionSourceLifecycle(store,resumed,request,lambda:False,lambda *a,**k:None,mapped=True)
    try:assert not owner.sources
    finally:owner.close()
    calls=[]
    def execute(workspace,run_id,**options):
        calls.append((run_id,options['resume']))
        return dict(run_id=run_id,status='cancelled')
    monkeypatch.setattr(worker.tasks,'execute_task',execute)
    worker.execute_job(store,key,2)
    assert calls==[(ack['run_id'],True)]


def test_revocation_after_resume_admission_stops_mapped_engine(ready,monkeypatch):
    store,client,h,_,_,key,row=ready
    job=begin(store,key)
    ack=worker.submit_analysis(store,job,json.loads(job['request']))
    assert worker.reconcile_mapping(store,job)['run_id']==ack['run_id']
    worker.finish(store,key,1,'failed','fixture_interruption')
    assert client.post(API+'/jobs/'+key+'/resume',headers=h,json={}).status_code==202
    configure(store,[])
    def forbidden(*args,**kwargs):pytest.fail('revoked input reached engine')
    monkeypatch.setattr(worker.tasks,'execute_task',forbidden)
    begin(store,key,1)
    worker.execute_job(store,key,2)
    with store.db() as db:
        assert tuple(db.execute('SELECT status,error_code,engine_run_id FROM jobs WHERE id=?',(key,)).fetchone())==(
            'failed','import_root_disabled',ack['run_id'])


def test_published_only_resume_keeps_evidence_and_cancel(ready,monkeypatch):
    from perfsage.workbench import analysis_reuse
    from perfsage.vnext.summary_publication import PUBLISHED_FRAME_RESUME
    store,client,h,_,_,key,_=ready
    url=API+'/jobs/'+key
    job=begin(store,key)
    ack=worker.submit_analysis(store,job,json.loads(job['request']))
    worker.reconcile_mapping(store,job)
    worker.finish(store,key,1,'failed','fixture_interruption')
    configure(store,[])
    monkeypatch.setattr(analysis_reuse,'published_frame_resume_run',lambda *a,**kw:ack['run_id'])
    assert client.get(url).json()['allowed_actions'][0]=='resume'
    assert client.post(url+'/resume',json={},headers=h).status_code==202
    assert 'cancel' in client.get(url).json()['allowed_actions']
    seen=[]
    def evidence_only(workspace,run_id,**kwargs):
        seen.append((run_id,kwargs['resume_stage']))
        return dict(status='cancelled')
    monkeypatch.setattr(worker.tasks,'execute_task',evidence_only)
    begin(store,key,1)
    worker.execute_job(store,key,2)
    assert seen==[(ack['run_id'],PUBLISHED_FRAME_RESUME)]


def test_candidate_checks_old_receipts_read_only(ready,tmp_path,capsys):
    store,_,_,_,payload,key,row=ready
    dataset=payload['dataset_ids'][0]
    with store.db(write=True) as db:
        db.execute("UPDATE dataset_manifest_summaries SET summary=json_remove(summary,'$.root_revisions')")
    def check(rows):
        path=config(tmp_path,shared_directories=rows)
        main(['--workspace',str(store.root),'check-deployment','--deployment',str(path)])
    capsys.readouterr()
    for rows,reason in [([],'import_root_disabled'),([dict(row,path=str(tmp_path/'other'))],'import_root_changed')]:
        with pytest.raises(SystemExit):check(rows)
        result=json.loads(capsys.readouterr().out)
        assert result['datasets']=={dataset:{'mounted-lab':reason}}
        assert key in result['jobs']
        assert row['path'] not in json.dumps(result)
    assert public_roots(store)[0]['revision']==1
    check([dict(row,label='Renamed')])
    assert json.loads(capsys.readouterr().out)==dict(datasets={},jobs=[])
    with store.db() as db:
        assert db.execute('SELECT status FROM jobs WHERE id=?',(key,)).fetchone()[0]=='queued'
        assert 'root_revisions' not in db.execute('SELECT summary FROM dataset_manifest_summaries').fetchone()[0]
    configure(store,[row])
    with store.db() as db:
        assert json.loads(db.execute('SELECT summary FROM dataset_manifest_summaries').fetchone()[0])['root_revisions']=={'mounted-lab':1}


@pytest.mark.parametrize('change',['disabled','moved'])
def test_update_warns_and_continues_for_stale_registrations(shared,tmp_path,capsys,change):
    import sqlite3
    from contextlib import closing
    import update
    from test_release_runtime import installation,commands

    app,_,_,_,_,mount=shared
    saved=admit(shared)
    assert run_prepare(app,saved['job']['id'])['status']=='completed'
    project,venv,workspace,unit=installation(tmp_path)
    with app.state.store.db() as source,closing(sqlite3.connect(workspace/'service.sqlite')) as target:
        source.backup(target)
    rows=[] if change=='disabled' else [dict(id='lab',label='Lab',path=str(tmp_path/'other'))]
    config(unit.parent,shared_directories=rows)
    calls=[];run=commands(calls)
    def runner(args,env):
        if 'check-deployment' in args:
            main(list(map(str,args[args.index('--workspace'):])))
        run(args,env)
    capsys.readouterr()
    update.perform(project,project/'runtime/build/v1',venv,workspace,project/'runtime/backups',
                   runner,ready=lambda _:None,backup_enabled=False,full=True)
    output=capsys.readouterr()
    impact=json.loads(next(line for line in output.out.splitlines() if line.startswith('{"datasets"')))
    reason='import_root_disabled' if change=='disabled' else 'import_root_changed'
    assert impact['datasets']=={saved['id']:{'mounted-lab':reason}}
    assert saved['job']['id'] in impact['jobs']
    assert '告警' in output.err and str(mount) not in output.err
    assert ['systemctl','start','perfsage'] in calls


def test_start_installs_policy_under_lock_before_recovery(ready,tmp_path,monkeypatch):
    from perfsage.workbench.scheduler import Scheduler
    store,*_=ready
    class StopBeforeDispatch(Exception):pass
    def inspect(self):
        assert self.lock.file and public_roots(self.store)==[]
        raise StopBeforeDispatch
    monkeypatch.setattr(Scheduler,'_recover',inspect)
    with pytest.raises(StopBeforeDispatch):
        main(['--workspace',str(store.root),'serve','--deployment',str(config(tmp_path,shared_directories=[]))])
