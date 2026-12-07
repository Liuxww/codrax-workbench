import pytest

from test_workbench_scheduler import store,job,get_job
from perfsage.workbench.job_intents import enqueue,pending,ControlIntentDelivery
from perfsage.workbench.job_authority import request_cancel,request_resume,begin_attempt
from perfsage.workbench.worker import authorized


def test_job_and_submission_intent_roll_back_together(store):
    job(store,'task')
    with pytest.raises(RuntimeError),store.db(write=True) as db:
        db.execute("UPDATE jobs SET status='ready' WHERE id='task'")
        enqueue(db,'task',1,'start')
        raise RuntimeError('interrupted submission')
    with store.db() as db:assert not pending(db,'start')
    assert get_job(store,'task')['status']=='queued'


def test_start_is_claimed_with_exactly_one_attempt(store):
    job(store,'task')
    with store.db(write=True) as db:
        enqueue(db,'task',1,'start');enqueue(db,'task',1,'start')
        assert begin_attempt(db,'task',0,authorized=authorized,workers=1,parse_admission={})==1
        assert not pending(db,'start')
        assert begin_attempt(db,'task',0,authorized=authorized,workers=1,parse_admission={}) is None


def test_cancel_ack_loss_retries_same_identity(store):
    job(store,'task',status='running',attempt=1)
    with store.db(write=True) as db:
        request_cancel(db,'task');request_cancel(db,'task')
        first=pending(db,'cancel');assert len(first)==1
    calls=[]
    def send(row):
        calls.append(row['id'])
        return len(calls)>1
    delivery=ControlIntentDelivery(store.db,send)
    assert delivery.deliver_cancellations()==0
    assert delivery.deliver_cancellations()==1
    assert delivery.deliver_cancellations()==0 and calls==['task','task']


def test_old_cancel_cannot_cancel_resumed_generation(store):
    job(store,'task',status='running',attempt=1)
    with store.db(write=True) as db:
        request_cancel(db,'task')
        db.execute("UPDATE jobs SET status='cancelled' WHERE id='task'")
        row=request_resume(db,'task',1,'cancelled','u1')
        assert row['control_revision']==3
    delivery=ControlIntentDelivery(store.db,lambda row:pytest.fail('old cancel reached resumed task'))
    assert delivery.deliver_cancellations()==1
    with store.db() as db:assert len(pending(db,'start'))==1


def test_cancel_delivery_is_bounded_and_outside_sql_writer(store):
    for index in range(5):
        job(store,'task-'+str(index),status='running',attempt=1)
        with store.db(write=True) as db:request_cancel(db,'task-'+str(index))
    def send(row):
        with store.db(write=True) as db:db.execute("INSERT OR REPLACE INTO settings VALUES('transport-proof','ok')")
        return True
    delivery=ControlIntentDelivery(store.db,send)
    assert delivery.deliver_cancellations(2)==2
    with store.db() as db:assert len(pending(db,'cancel'))==3


def test_schema_upgrade_seeds_legacy_queue_and_cancellation(store):
    job(store,'queued');job(store,'cancelled',status='running',attempt=1,cancel_requested=1)
    with store.db(write=True) as db:
        db.execute('DROP TABLE job_intents')
        db.execute('DROP TABLE dataset_manifest_summaries')
        db.execute('PRAGMA user_version=4')
    store.initialize()
    with store.db() as db:
        assert len(pending(db,'start'))==1 and len(pending(db,'cancel'))==1
    store.initialize()
    with store.db() as db:assert len(pending(db,'start'))==1


def test_failed_transport_does_not_starve_later_cancellation(store):
    for name in ('locked','available'):
        job(store,name,status='running',attempt=1)
        with store.db(write=True) as db:request_cancel(db,name)
    delivery=ControlIntentDelivery(store.db,lambda row:row['id']=='available')
    assert delivery.deliver_cancellations(1)==0
    assert delivery.deliver_cancellations(1)==1
    with store.db() as db:assert [row['job_id'] for row in pending(db,'cancel')]==['locked']
