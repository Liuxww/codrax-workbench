import hashlib
import json
import time
import pytest
from fastapi.testclient import TestClient
from perfsage.source_identity import fingerprint
from perfsage.workbench.app import create_app
from perfsage.workbench.cli import basic_profile
from perfsage.workbench.storage import Store,encode
from perfsage.workbench.scheduler import Scheduler


@pytest.mark.parametrize('custom',[False,True])
@pytest.mark.parametrize('level',['low','medium','high',None])
def test_deployment_is_only_worker_setting_for_submission_reuse_and_dispatch(tmp_path,monkeypatch,custom,level):
    store=Store(tmp_path).initialize();basic_profile(store)
    app=create_app(tmp_path,hosts=('testserver',),origins=('http://testserver',),limits=dict(workers=32))
    actor=app.state.auth.create_user('tester','synthetic-password-1234')
    project=app.state.auth.create_project(actor,'test')
    with store.db(write=True) as db:
        selected=dict(db.execute('SELECT * FROM profiles').fetchone())
        if custom:
            config=json.loads(selected['config']);config['workers']=1
            db.execute("INSERT INTO profiles(id,name,config) VALUES('custom','custom',?)",(encode(config),))
            selected=dict(db.execute("SELECT * FROM profiles WHERE id='custom'").fetchone())
    entries=[]
    content=b'main-10 [000] .... 1.000000: tracing_mark_write: B|10|draw\n'
    for index in range(40):
        path=tmp_path/('%d.ftrace'%index);path.write_bytes(content)
        entries.append(dict(asset_id=str(index),kind='trace',side='target',path=str(path),name=path.name,
                            sha256=hashlib.sha256(content).hexdigest(),size=len(content),fingerprint=fingerprint(path.stat()),format='text_ftrace'))
    with store.db(write=True) as db:
        db.execute('INSERT INTO datasets(id,project_id,creator,status,request,manifest,created) VALUES(?,?,?,?,?,?,?)',
                   ('data',project['id'],actor['id'],'ready','{}',encode(dict(complete=True,entries=entries)),time.time()))
    with TestClient(app) as client:
        login=client.post('/api/workbench/v1/login',json=dict(username='tester',password='synthetic-password-1234'),headers={'Origin':'http://testserver'}).json()
        headers={'Origin':'http://testserver','X-CSRF-Token':login['csrf']}
        payload=dict(request_key='one',profile_id=selected['id'],dataset_ids=['data'],kind='trace',analysis_intensity=level)
        if level is None:payload.pop('analysis_intensity');level='medium'
        endpoint='/api/workbench/v1/projects/'+project['id']+'/jobs'
        response=client.post(endpoint,json=payload,headers=headers)
        assert response.status_code==202,response.text
        job_id=response.json()['id']
        with store.db() as db:old=dict(db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone())
        assert json.loads(old['request'])['configuration']['workers']==32
        frozen=json.loads(old['request'])
        assert frozen['configuration']['codrax']['enabled'] is False
        assert frozen['configuration']['analysis_intensity']==level
        assert frozen['execution_policy']=={'low':'deterministic-native/1','medium':'selected-operations-codrax/1','high':'all-regressed-operations-codrax/1'}[level]
        reused=client.post(endpoint,json=dict(payload,request_key='two'),headers=headers)
        assert reused.status_code==202,reused.text
        assert reused.json()['id']==job_id and reused.json()['reused']
        scheduler=Scheduler(store,dict(workers=32));scheduler.started=True
        monkeypatch.setattr(scheduler,'_poll',lambda:None)
        allocated=[]
        def launch(job,workers=None):
            allocated.append(workers)
            scheduler.active[job['id']]=dict(kind='analysis',workers=workers,project=job['project_id'],user=job['creator'])
            with store.db(write=True) as db:db.execute("UPDATE jobs SET status='running' WHERE id=?",(job['id'],))
        monkeypatch.setattr(scheduler,'_launch',launch)
        scheduler.tick()
        assert allocated==[31]  # 40 < 2*32: small lane leaves one bulk worker.
    with TestClient(create_app(tmp_path,hosts=('testserver',),origins=('http://testserver',),limits=dict(workers=8))):
        with store.db() as db:
            assert db.execute('SELECT request FROM jobs WHERE id=?',(job_id,)).fetchone()[0]==old['request']
            assert db.execute('SELECT config FROM profiles WHERE id=?',(selected['id'],)).fetchone()[0]==selected['config']
