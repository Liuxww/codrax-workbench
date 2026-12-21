import json
import sys
import time

import psutil
import pytest

from perfsage.workbench.scheduler import Scheduler
from perfsage.workbench.processes import ProcessTree
from test_workbench_scheduler import store, job, get_job


@pytest.mark.parametrize('configured,expected',[(None,0),(0,0),(10,10)])
def test_process_budget_is_explicit_and_shared_by_launch_and_monitor(store,monkeypatch,configured,expected):
    options=dict(workers=2)
    if configured is not None:options['max_task_processes']=configured
    scheduler=Scheduler(store,options)
    sample=dict(process_count=12,elapsed_seconds=1,cpu_seconds=1)
    diagnostic=scheduler._resource_diagnostic({},sample,0)
    assert scheduler.process_limit==expected
    if expected:
        assert diagnostic==dict(resource_limit_kind='process_count',resource_limit_value=10,resource_observed_value=12)
    else:
        assert diagnostic=={}
    launched=[]
    class Tree:
        pid=12345;identity='owned-test'
        def __init__(self,command,**kwargs):launched.append(kwargs)
        def release(self,token):pass
    monkeypatch.setattr('perfsage.workbench.scheduler.ProcessTree',Tree)
    job(store,'process-budget')
    with store.db() as db:row=db.execute("SELECT * FROM jobs WHERE id='process-budget'").fetchone()
    scheduler._launch(row)
    assert launched[0]['process_limit']==expected


def test_default_budget_allows_real_agent_sized_tree_and_user_cancel_reaps_it(store,tmp_path):
    scheduler=Scheduler(store,dict(workers=2,stop_grace_seconds=.01))
    marker=tmp_path/'children.json'
    executable=getattr(sys,'_base_executable',None) or sys.executable
    program=("import json,subprocess,sys,time;from pathlib import Path;"
        "json.loads(sys.stdin.readline());"
        "children=[subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']) for _ in range(11)];"
        "Path(sys.argv[1]).write_text(json.dumps([p.pid for p in children]));time.sleep(60)")
    tree=ProcessTree([executable,'-c',program,str(marker)],log_path=tmp_path/'owned.log',
        process_limit=scheduler.process_limit)
    job(store,'agent-tree',status='running',attempt=1,engine_request_id=None)
    scheduler.active['agent-tree']=dict(tree=tree,attempt=1,kind='analysis',project='p1',user='u1',workers=1,
        summary_unbounded=True)
    try:
        tree.release('test')
        deadline=time.monotonic()+20
        while not marker.exists() and time.monotonic()<deadline:
            assert tree.process.poll() is None
            time.sleep(.02)
        assert marker.exists()
        descendants=json.loads(marker.read_text())
        # Windows can add an interpreter launcher to the owned tree.
        assert len(descendants)==11 and tree.sample()['process_count']>=12
        owned_descendants={child.pid for child in psutil.Process(tree.pid).children(recursive=True)}
        assert set(descendants)<=owned_descendants
        scheduler._poll()
        assert not get_job(store,'agent-tree')['cancel_requested']
        assert 'cancel_begin' not in scheduler.active['agent-tree']
        with store.db(write=True) as db:
            db.execute("UPDATE jobs SET cancel_requested=1 WHERE id='agent-tree'")
        scheduler._poll()
        tree.process.wait(timeout=10)
        deadline=time.monotonic()+10
        # Windows job accounting and the OS process list can observe exit at
        # different instants. Require both within the same cleanup deadline.
        while time.monotonic()<deadline:
            if tree.stopped() and not any(psutil.pid_exists(pid) for pid in owned_descendants):break
            time.sleep(.02)
        assert tree.stopped()
        assert all(not psutil.pid_exists(pid) for pid in owned_descendants)
    finally:
        if 'agent-tree' in scheduler.active and scheduler.active['agent-tree'].get('stop_timer'):
            scheduler.active['agent-tree']['stop_timer'].cancel()
        tree.terminate();tree.close()
