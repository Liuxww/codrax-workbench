"""Optional telemetry and summary errors must not fail successful analysis."""
import json
import sqlite3
from types import SimpleNamespace

from test_workbench_version_deferred import (internal_tool,fake_engine,service,group,
    register,submit,run_prepare)
from test_workbench_scheduler import store,job,get_job
from perfsage.workbench import worker


def test_optional_input_statistics_lock_failure_does_not_fail_analysis(tmp_path,internal_tool,fake_engine,monkeypatch):
    _,config=internal_tool;app,client,headers,base=service(tmp_path,config)
    dataset=register(client,headers,base,[group(client,headers,base)])
    selected=submit(app,client,headers,base,[dataset])
    def locked(*args):raise sqlite3.OperationalError('database is locked')
    monkeypatch.setattr(worker,'input_summary',locked)
    result=run_prepare(app,selected)
    assert result['status']=='completed' and fake_engine
    with app.state.store.db() as db:
        projection=json.loads(db.execute('SELECT projection FROM jobs WHERE id=?',(selected,)).fetchone()[0])
    assert projection['input_notice']['statistics_unavailable'] is True


def test_failed_engine_progress_read_keeps_cancellation_working(store,monkeypatch):
    from perfsage.workbench.scheduler import Scheduler
    job(store,'live',status='running',attempt=1,engine_run_id='run',cancel_requested=1)
    class Tree:
        process=SimpleNamespace(poll=lambda:None)
        def sample(self):return dict(uss_bytes=1,rss_bytes=1,cpu_seconds=1,process_count=1,elapsed_seconds=1)
        def terminate(self):raise AssertionError('cancellation grace must be preserved')
    scheduler=Scheduler(store,{'max_tree_rss_bytes':100})
    scheduler.active['live']=dict(tree=Tree(),kind='analysis',workers=1)
    def failed(*args):raise sqlite3.OperationalError('database is locked')
    cancelled=[]
    monkeypatch.setattr(worker.tasks,'task_progress',failed)
    monkeypatch.setattr(worker.tasks,'cancel_task',lambda workspace,run:cancelled.append(run))
    scheduler._poll()
    assert cancelled==['run'] and get_job(store,'live')['status']=='stopping'
