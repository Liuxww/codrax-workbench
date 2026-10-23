"""Delivery time is persisted per attempt, including explicit resume."""
import json
import time
import pytest
from test_workbench_scheduler import store,job,get_job
from perfsage.workbench.scheduler import Scheduler


@pytest.mark.parametrize('resume',[False,True])
@pytest.mark.parametrize('budget,reserve',[(24,12),(100,30),(28800,1800)])
def test_launch_freezes_acceptance_deadline_and_reserve(store,monkeypatch,resume,budget,reserve):
    now=time.time()
    job(store,'delivery',created=now-100000,updated=now-10,explicit_resume=int(resume))
    class Tree:
        pid=123456;identity='controlled'
        def __init__(self,*a,**k):pass
        def release(self,token):pass
        def close(self):pass
        def terminate(self):pass
    monkeypatch.setattr('perfsage.workbench.scheduler.ProcessTree',Tree)
    scheduler=Scheduler(store,dict(task_timeout_seconds=budget,max_tree_rss_bytes=1024**3))
    with store.db() as db:row=db.execute("SELECT * FROM jobs WHERE id='delivery'").fetchone()
    scheduler._launch(row,1)
    projection=json.loads(get_job(store,'delivery')['projection'])
    accepted=now-10 if resume else now-100000
    assert projection['delivery_policy']==dict(deadline=accepted+budget,accepted_at=accepted,reserve_seconds=reserve)


def test_service_default_matches_single_machine_delivery_target():
    from perfsage.workbench.contracts import runtime_limits
    assert runtime_limits()['task_timeout_seconds']==8*60*60
    assert runtime_limits({'task_timeout_seconds':None})['task_timeout_seconds'] is None
