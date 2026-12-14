from datetime import datetime, timedelta, timezone
import time

import pytest

from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.reservations import execution_time, requested_schedule, CHINA
from perfsage.workbench.scheduler import Scheduler
from test_workbench_app import service
from test_workbench_scheduler import store, job, get_job


def test_explicit_time_and_trace_time_are_separate():
    now=datetime(2026,10,11,22,0,tzinfo=CHINA)
    assert requested_schedule('明天上午9点分析1.2s到3.4s',now)=='2026-10-12T09:00:00+08:00'
    assert requested_schedule('预约后天下午3点半分析',now)=='2026-10-13T15:30:00+08:00'
    assert requested_schedule('分析1.2s到3.4s',now) is None
    with pytest.raises(WorkbenchError):requested_schedule('预约凌晨分析',now)
    with pytest.raises(WorkbenchError):requested_schedule('预约2026-99-99 25:00',now)


@pytest.mark.parametrize('value',[123, '2026-10-12T09:00:00', 'broken', '2000-01-01T00:00:00Z'])
def test_time_validation(value):
    with pytest.raises(WorkbenchError):execution_time(value)


def test_api_persists_reservation_replay_conflict_and_cancel(service):
    app,client,headers,project,_=service
    base='/api/workbench/v1/projects/'+project['id']
    data=client.post(base+'/uploads',params={'name':'sample.ftrace'},content=b'synthetic',headers=headers).json()
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    stamp=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat()
    payload=dict(request_key='reserved',dataset_ids=[data['id']],profile_id=profile,kind='startup',analysis_intensity='low',scheduled_at=stamp)
    response=client.post(base+'/jobs',json=payload,headers=headers)
    assert response.status_code==202,response.text
    result=response.json()
    assert result['scheduled_at']>time.time() and result['status']=='queued'
    assert client.post(base+'/jobs',json=payload,headers=headers).json()['id']==result['id']
    altered=dict(payload,scheduled_at=(datetime.now(timezone.utc)+timedelta(hours=2)).isoformat())
    assert client.post(base+'/jobs',json=altered,headers=headers).status_code==409
    with app.state.store.db() as db:
        row=db.execute('SELECT request FROM jobs WHERE id=?',(result['id'],)).fetchone()
        assert 'scheduled_at' not in row['request']
    assert client.post('/api/workbench/v1/jobs/'+result['id']+'/cancel',json={},headers=headers).status_code==202


def test_schema_three_migration_keeps_existing_jobs(store):
    from perfsage.workbench.storage import Store
    job(store,'legacy')
    # Simulate the pre-reservation schema without rebuilding a frozen output.
    with store.db(write=True) as db:
        db.execute('ALTER TABLE jobs RENAME COLUMN scheduled_at TO previous_field')
        db.execute('DROP TABLE dataset_manifest_summaries')
        db.execute('PRAGMA user_version=3')
    Store(store.root).initialize()
    assert get_job(store,'legacy')['scheduled_at'] is None
    from perfsage.workbench.storage import SCHEMA_VERSION
    with store.db() as db:assert db.execute('PRAGMA user_version').fetchone()[0]==SCHEMA_VERSION


def test_natural_language_reservation_requires_confirmation():
    from perfsage.workbench.assistant import common_plan
    plan=common_plan('明天上午9点分析这份Trace',{'attachments':[{'id':'dataset-one'}],'datasets':[{'id':'dataset-one'}]})
    assert plan['action']=='submit_analysis'
    assert plan['parameters']['scheduled_at'].endswith('T09:00:00+08:00')
    assert plan['parameters']['dataset_ids']==['dataset-one']


def test_launch_rechecks_time_before_creating_attempt(store):
    job(store,'future',scheduled_at=time.time()+3600)
    Scheduler(store)._launch(get_job(store,'future'))
    assert get_job(store,'future')['status']=='queued'
    with store.db() as db:assert db.execute('SELECT COUNT(*) FROM attempts').fetchone()[0]==0


def test_future_queue_survives_restart_and_becomes_due(store,monkeypatch):
    job(store,'future',scheduled_at=time.time()+3600)
    scheduler=Scheduler(store).start(background=False)
    assert scheduler._queue('analysis')==[]
    scheduler.stop()
    scheduler=Scheduler(store).start(background=False)
    assert scheduler._queue('analysis')==[]
    with store.db(write=True) as db:db.execute("UPDATE jobs SET scheduled_at=? WHERE id='future'",(time.time()-1,))
    assert [row['id'] for row in scheduler._queue('analysis')]==['future']
    scheduler.stop()


def test_future_cancel_and_permission_checks_do_not_wait_until_due(store):
    job(store,'cancel',scheduled_at=time.time()+3600,cancel_requested=1)
    job(store,'revoked',scheduled_at=time.time()+3600,creator='u2')
    with store.db(write=True) as db:db.execute("UPDATE users SET enabled=0 WHERE id='u2'")
    assert Scheduler(store)._queue('analysis')==[]
    assert get_job(store,'cancel')['status']=='cancelled'
    assert get_job(store,'revoked')['status']=='cancelled'
