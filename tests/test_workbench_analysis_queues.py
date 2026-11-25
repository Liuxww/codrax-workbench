"""Analysis admission before runtime compute starts."""
from unittest.mock import Mock

import pytest

from perfsage.workbench.scheduler import Scheduler
from perfsage.workbench.storage import encode
from perfsage.workbench.worker_capacity import analysis_trace_count,worker_demand
from test_workbench_scheduler import store,job


@pytest.mark.parametrize('version',[False,True])
def test_frozen_trace_count_includes_only_trace_inputs(store,version):
    entries=[dict(kind='trace',asset_id='trace',path='synthetic.ftrace'),dict(kind='operations',asset_id='operations')]
    manifest=dict(complete=True,entries=entries)
    request={}
    if version:
        request=dict(version_groups=[dict(selection_id='target',items=[
            dict(kind=entry['kind'],id=entry['asset_id']) for entry in entries])])
        manifest={}
    with store.db(write=True) as db:
        db.execute("UPDATE datasets SET request=?,manifest=? WHERE id='fixture-p1'",(encode(request),encode(manifest)))
    request=dict(dataset_ids=['fixture-p1'])
    assert analysis_trace_count(store,request)==1
    assert worker_demand(store,dict(engine_run_id=None),request,32)==1


def test_launch_order_uses_submission_across_projects_and_task_kinds(store,monkeypatch):
    for key,kind,project in [('first','fence-gap','p2'),('second','startup','p1'),('third','trace','p1')]:
        job(store,key,project=project,request=encode(dict(dataset_ids=['fixture-'+project],
            configuration=dict(workers=4),kind=kind)))
    scheduler=Scheduler(store,dict(workers=1));scheduler.started=True
    monkeypatch.setattr(scheduler,'_poll',lambda:None)
    monkeypatch.setattr(scheduler.result_cleanup,'tick',lambda:None)
    launched=[]
    def launch(row,workers):
        launched.append(row['id'])
        with store.db(write=True) as db:
            db.execute("UPDATE jobs SET status='running' WHERE id=?",(row['id'],))
    monkeypatch.setattr(scheduler,'_launch',launch)
    for _ in range(3):scheduler.tick()
    assert launched==['first','second','third']


@pytest.mark.parametrize('capacity', [4, 80])
def test_launch_registers_attempt_priority_without_reserving_plan_width(store,monkeypatch,capacity):
    job(store,'launch',created=3)
    tree=Mock(pid=123,identity='synthetic-owned')
    monkeypatch.setattr('perfsage.workbench.scheduler.ProcessTree',lambda *a,**kw:tree)
    scheduler=Scheduler(store,dict(workers=capacity))
    scheduler.compute_pool=Mock(address=('127.0.0.1',12345),capacity=capacity)
    with store.db() as db:
        row=db.execute("SELECT * FROM jobs WHERE id='launch'").fetchone()
    scheduler._launch(row,3)
    active=scheduler.active['launch']
    assert active['workers']==0
    scheduler.compute_pool.register.assert_called_once_with(active['compute_token'],(3,'launch'))
    tree.release.assert_called_once_with(active['compute_token'],compute_pool=(('127.0.0.1',12345),capacity))
