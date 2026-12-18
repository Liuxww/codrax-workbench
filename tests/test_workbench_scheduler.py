"""Synthetic dispatch, crash handoff, authorization and real tree ownership."""
import json
from pathlib import Path
import sys
import time
import pytest
from perfsage.workbench.storage import Store,encode
from perfsage.workbench.scheduler import Scheduler
from perfsage.workbench import worker
from perfsage.vnext import tasks


@pytest.fixture
def store(tmp_path):
    store=Store(tmp_path).initialize()
    with store.db(write=True) as db:
        for user in ('u1','u2'):
            db.execute('INSERT INTO users(id,username,password_hash) VALUES(?,?,?)',(user,user,'unused'))
        for project in ('p1','p2'):
            db.execute('INSERT INTO projects(id,name,created) VALUES(?,?,?)',(project,project,time.time()))
            for user in ('u1','u2'):
                db.execute('INSERT INTO members VALUES(?,?,?,?,?)',(project,user,'analyst',0,1))
            db.execute('INSERT INTO datasets(id,project_id,creator,status,request,manifest,created) VALUES(?,?,?,?,?,?,?)',
                       ('fixture-'+project,project,'u1','ready','{}',encode({'complete':True,'entries':[]}),time.time()))
    return store


def job(store,name,project='p1',creator='u1',kind='analysis',status='queued',**fields):
    request=dict(dataset_ids=['fixture-'+project],configuration={'workers':2},kind='trace')
    row=dict(id=name,project_id=project,creator=creator,kind=kind,request_key=name,request_digest=name,
             request=encode(request),status=status,engine_request_id='request-'+name,created=time.time(),updated=time.time())
    row.update(fields)
    with store.db(write=True) as db:
        db.execute('INSERT INTO jobs('+','.join(row)+') VALUES('+','.join('?' for _ in row)+')',tuple(row.values()))
    return name


def get_job(store,name):
    from perfsage.workbench.job_progress import with_progress
    with store.db() as db:return with_progress(store.root,db.execute('SELECT * FROM jobs WHERE id=?',(name,)).fetchone())


@pytest.mark.parametrize('output_limit,cancelled',[(None,False),(1024,True)])
def test_analysis_output_is_not_subject_to_upload_quota(store,monkeypatch,output_limit,cancelled):
    from unittest.mock import Mock
    timer=Mock()
    monkeypatch.setattr('perfsage.workbench.scheduler.Timer',timer)
    job(store,'large',status='running',attempt=1,engine_run_id='r')
    class Process:
        def poll(self):return None
    class Tree:
        process=Process()
        def sample(self):return dict(uss_bytes=1,peak_uss_bytes=1,rss_bytes=1,peak_rss_bytes=1,cpu_seconds=1,process_count=1,elapsed_seconds=1)
        def terminate(self):pytest.fail('cancellation grace must be preserved')
    scheduler=Scheduler(store,dict(max_tree_rss_bytes=1024,max_project_bytes=1,max_output_bytes=output_limit))
    scheduler.active['large']=dict(tree=Tree(),kind='analysis',project='p1',user='u1',workers=2)
    monkeypatch.setattr('perfsage.workbench.scheduler._output_size',lambda roots:4*1024**3)
    monkeypatch.setattr(tasks,'cancel_task',lambda *args:None)
    try:
        scheduler._poll()
        if output_limit is not None:
            scheduler.output_sampler.pending[('large',1)].result(timeout=5)
            scheduler._poll()
        row=get_job(store,'large')
        assert bool(row['cancel_requested'])==cancelled
        if cancelled:
            assert json.loads(row['projection'])['resource_limit_kind']=='output_size'
            assert timer.call_args.args[0]==scheduler.limits['stop_grace_seconds']
            timer.return_value.start.assert_called_once()
        else:timer.assert_not_called()
    finally:scheduler.output_sampler.close()


def test_single_dispatcher_lock(store):
    first=Scheduler(store).start(background=False)
    try:
        with pytest.raises(RuntimeError,match='already owns'):Scheduler(store).start(background=False)
    finally:first.stop()
    Scheduler(store).start(background=False).stop()


def test_project_and_user_round_robin_fifo(store):
    for name,project,user in [('a','p1','u1'),('b','p1','u1'),('c','p1','u2'),('d','p2','u1')]:
        job(store,name,project,user)
    scheduler=Scheduler(store)
    with store.db() as db:rows=list(db.execute('SELECT * FROM jobs ORDER BY created').fetchall())
    chosen=[]
    while rows:
        row=scheduler._fair(rows);chosen.append(row['id']);rows=[item for item in rows if item['id']!=row['id']]
    assert chosen==['a','d','c','b']


def test_disabled_execution_account_never_launches(store,monkeypatch):
    job(store,'a')
    with store.db(write=True) as db:db.execute("UPDATE users SET enabled=0 WHERE id='u1'")
    scheduler=Scheduler(store).start(background=False)
    monkeypatch.setattr(scheduler,'_launch',lambda _:pytest.fail('revoked job launched'))
    scheduler.tick();scheduler.stop()
    assert get_job(store,'a')['status']=='cancelled'
    assert get_job(store,'a')['cancel_requested']==1


def test_worker_lost_requires_explicit_resume(store):
    job(store,'a',status='running',pid=987654321,start_identity='0')
    scheduler=Scheduler(store).start(background=False)
    assert get_job(store,'a')['status']=='recovery_required'
    assert not scheduler._queue('analysis')
    scheduler.stop()


def test_lease_blocks_resume_and_identity_blocks_reuse(store,monkeypatch):
    job(store,'a',explicit_resume=1)
    monkeypatch.setattr(tasks,'lookup_task',lambda *args:dict(run_id='r',status='running',lease_active=True,cancel_requested=False))
    scheduler=Scheduler(store)
    try:
        assert scheduler._queue('analysis')==[]
        next(iter(scheduler.mapping_sampler.pending.values())).result(timeout=5)
        assert scheduler._queue('analysis')==[]
        assert get_job(store,'a')['engine_run_id'] is None
        monkeypatch.setattr(tasks,'lookup_task',lambda *args:None)
        with store.db(write=True) as db:db.execute("UPDATE jobs SET pid=123,start_identity='old' WHERE id='a'")
        monkeypatch.setattr('perfsage.workbench.scheduler.process_alive',lambda pid,identity:identity=='old')
        assert scheduler._queue('analysis')==[]
    finally:scheduler.mapping_sampler.close()


def test_late_submission_mapping_is_cancelled(store,monkeypatch):
    job(store,'a',status='cancelled',cancel_requested=1)
    status=dict(run_id='late',status='queued',lease_active=False,cancel_requested=False)
    monkeypatch.setattr(tasks,'lookup_task',lambda *args:dict(status))
    called=[]
    monkeypatch.setattr(tasks,'cancel_task',lambda path,run:called.append(run) or dict(status,cancel_requested=True))
    scheduler=Scheduler(store).start(background=False)
    try:
        scheduler.tick()
        scheduler.cancel_sampler.pending['cancel'].result(timeout=5)
    finally:scheduler.stop()
    assert called==['late']
    assert get_job(store,'a')['engine_run_id'] is None
    assert get_job(store,'a')['status']=='cancelled'


@pytest.mark.parametrize('replacement',[
    dict(attempt=2,status='running',cancel_requested=0),
    dict(engine_request_id='replacement-request'),
    dict(projection=encode({'reused_engine_request_id':'replacement-request'})),
])
def test_late_mapping_never_cancels_a_replacement_owner(store,monkeypatch,replacement):
    job(store,'a',attempt=1,status='cancelled',cancel_requested=1)
    with store.db() as db:original=db.execute("SELECT * FROM jobs WHERE id='a'").fetchone()
    def lookup(*args):
        with store.db(write=True) as db:
            db.execute('UPDATE jobs SET '+','.join(key+'=?' for key in replacement)+" WHERE id='a'",
                       tuple(replacement.values()))
        return dict(run_id='late',status='running',lease_active=True,cancel_requested=False)
    monkeypatch.setattr(tasks,'lookup_task',lookup)
    monkeypatch.setattr(tasks,'cancel_task',lambda *args:pytest.fail('cancelled a replacement owner'))
    assert worker.reconcile_mapping(store,original) is None
    with store.db() as db:current=db.execute("SELECT * FROM jobs WHERE id='a'").fetchone()
    assert current['engine_run_id'] is None
    assert all(current[key]==value for key,value in replacement.items())


def test_mapping_recovery_reuses_existing_run(store,monkeypatch):
    job(store,'a',attempt=1)
    status=dict(run_id='existing',status='queued',lease_active=False,cancel_requested=False)
    monkeypatch.setattr(tasks,'lookup_task',lambda *args:status)
    monkeypatch.setattr(worker,'submit_analysis',lambda *args:pytest.fail('duplicate submit'))
    monkeypatch.setattr(tasks,'execute_task',lambda path,run,**kwargs:dict(status,status='cancelled'))
    worker.execute_job(store,'a',1)
    assert get_job(store,'a')['engine_run_id']=='existing'
    assert get_job(store,'a')['status']=='cancelled'


def test_cancel_during_submit_never_executes(store,monkeypatch):
    job(store,'a',attempt=1)
    monkeypatch.setattr(tasks,'lookup_task',lambda *args:None)
    def submit(*args):
        with store.db(write=True) as db:db.execute("UPDATE jobs SET cancel_requested=1 WHERE id='a'")
        return dict(run_id='late',status='queued')
    monkeypatch.setattr(worker,'submit_analysis',submit)
    called=[]
    monkeypatch.setattr(tasks,'cancel_task',lambda path,run:called.append(run))
    monkeypatch.setattr(tasks,'execute_task',lambda *args,**kwargs:pytest.fail('executed cancelled task'))
    worker.execute_job(store,'a',1)
    assert called==['late']
    assert get_job(store,'a')['status']=='cancelled'


def test_superseded_worker_cannot_finish(store):
    job(store,'a',attempt=2)
    worker.finish(store,'a',1,'completed')
    assert get_job(store,'a')['status']=='queued'


def test_admin_resume_does_not_restore_creator_authorization(store):
    job(store,'a',projection=encode({'resume_actor':'u2'}),explicit_resume=1)
    with store.db(write=True) as db:
        db.execute("UPDATE members SET role='viewer' WHERE user_id='u1'")
        row=db.execute("SELECT * FROM jobs WHERE id='a'").fetchone()
        assert worker.authorized(db,row)
        assert db.execute("SELECT role FROM members WHERE user_id='u1' LIMIT 1").fetchone()[0]=='viewer'


def test_old_worker_request_is_preserved_but_not_a_capacity_limit(store):
    request=dict(dataset_ids=['fixture-p1'],kind='trace',configuration={'workers':3})
    job(store,'a',request=encode(request))
    scheduler=Scheduler(store)
    assert scheduler._queue('analysis')
    assert json.loads(get_job(store,'a')['request'])['configuration']['workers']==3
    assert get_job(store,'a')['error_code'] is None


@pytest.mark.parametrize('configured',[1,2,64,None])
def test_worker_demand_uses_deployment_not_profile(store,configured):
    from perfsage.workbench.worker_capacity import worker_demand,allocated_workers
    configuration={} if configured is None else dict(workers=configured)
    request=dict(dataset_ids=['fixture-p1'],kind='trace',configuration=configuration)
    job(store,'a',request=encode(request))
    with store.db(write=True) as db:
        db.execute("UPDATE datasets SET manifest=? WHERE id='fixture-p1'",
            (encode(dict(complete=True,entries=[dict(kind='trace',asset_id=str(i),path='case_01/hitrace/trace%d.sys'%i) for i in range(32)])),))
    row=get_job(store,'a')
    assert worker_demand(store,row,request,16)==16
    assert worker_demand(store,row,dict(request,windows=[{},{}]),16)==2
    assert allocated_workers(row,16)==16


def test_old_small_profile_uses_deployment_width_without_reserving_it(store,monkeypatch):
    request=dict(dataset_ids=['fixture-p1'],kind='trace',configuration=dict(workers=1))
    job(store,'a',request=encode(request))
    with store.db(write=True) as db:
        db.execute("UPDATE datasets SET manifest=? WHERE id='fixture-p1'",
            (encode(dict(complete=True,entries=[dict(kind='trace',asset_id=str(i),path='case_01/hitrace/trace%d.sys'%i) for i in range(32)])),))
    scheduler=Scheduler(store,dict(workers=16));scheduler.started=True
    monkeypatch.setattr(scheduler,'_poll',lambda:None)
    allocations=[]
    def launch(row,workers=None):
        allocations.append(workers)
        scheduler.active[row['id']]=dict(kind='analysis',workers=workers,project='p1',user='u1')
        with store.db(write=True) as db:db.execute("UPDATE jobs SET status='running' WHERE id=?",(row['id'],))
    monkeypatch.setattr(scheduler,'_launch',launch)
    scheduler.tick()
    assert allocations==[16]
    job(store,'b',request=encode(request))
    scheduler.tick()
    assert allocations==[16,16]


@pytest.mark.parametrize('max_tasks',[None,3])
def test_shared_worker_budget_allows_same_user_and_project(store,monkeypatch,max_tasks):
    with store.db(write=True) as db:
        db.execute("UPDATE datasets SET manifest=? WHERE id='fixture-p1'",
                   (encode(dict(complete=True,entries=[dict(kind='trace',asset_id='trace-1',path='case_01/hitrace/trace.sys')])),))
    for index in range(4):
        job(store,'small-'+str(index),request=encode(dict(dataset_ids=['fixture-p1'],kind='trace',configuration={'workers':16})))
    limits=dict(workers=16)
    if max_tasks is not None:limits['max_tasks']=max_tasks
    scheduler=Scheduler(store,limits);scheduler.started=True
    monkeypatch.setattr(scheduler,'_poll',lambda:None)
    allocations=[]
    def launch(row,workers=None):
        allocations.append(workers)
        scheduler.active[row['id']]=dict(kind='analysis',workers=workers,project='p1',user='u1')
        with store.db(write=True) as db:db.execute("UPDATE jobs SET status='running' WHERE id=?",(row['id'],))
    monkeypatch.setattr(scheduler,'_launch',launch)
    for _ in range(4):scheduler.tick()
    if max_tasks is not None:
        assert allocations==[1]*3
        assert get_job(store,'small-3')['status']=='queued'
        scheduler.active.pop('small-0')
        scheduler.tick()
        assert get_job(store,'small-3')['status']=='running'
    assert allocations==[1]*4


def test_recovery_reserves_persisted_allocation(store,monkeypatch):
    job(store,'old',status='recovery_required',pid=123,start_identity='owned',
        projection=encode(dict(allocated_workers=1)))
    job(store,'new')
    monkeypatch.setattr('perfsage.workbench.scheduler.process_alive',lambda *args:True)
    scheduler=Scheduler(store,dict(workers=2,max_tasks=1))
    assert scheduler._queue('analysis')==[]
    monkeypatch.setattr('perfsage.workbench.scheduler.process_alive',lambda *args:False)
    assert [row['id'] for row in scheduler._queue('analysis')]==['new']


def test_window_demand_and_resumed_demand(store):
    from perfsage.workbench.worker_capacity import worker_demand
    request=dict(dataset_ids=['fixture-p1'],configuration=dict(workers=16),windows=[{},{}])
    job(store,'a',request=encode(request))
    assert worker_demand(store,get_job(store,'a'),request)==2
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET engine_run_id='r',projection=? WHERE id='a'",(encode(dict(allocated_workers=4)),))
    assert worker_demand(store,get_job(store,'a'),request)==4


def test_resume_preserves_frozen_plan_even_after_runtime_capacity_is_lowered(store):
    from perfsage.workbench.worker_capacity import allocated_workers,worker_demand
    request=dict(dataset_ids=['fixture-p1'],configuration=dict(workers=24))
    job(store,'old',engine_run_id='r',request=encode(request))
    row=get_job(store,'old')
    assert allocated_workers(row,16)==24
    assert worker_demand(store,row,request,16)==24
    scheduler=Scheduler(store,dict(workers=16))
    try:
        assert scheduler._queue('analysis')==[]
        next(iter(scheduler.mapping_sampler.pending.values())).result(timeout=5)
        assert [row['id'] for row in scheduler._queue('analysis')]==['old']
    finally:scheduler.mapping_sampler.close()


def test_server_default_capacity_and_explicit_override(monkeypatch):
    from perfsage.workbench.contracts import runtime_limits
    monkeypatch.setattr('os.cpu_count',lambda:64)
    assert runtime_limits()['workers']==16
    assert runtime_limits(dict(workers=8))['workers']==8


def test_second_worker_waits_for_bootstrap_headroom_and_resumes(store,monkeypatch,caplog):
    from perfsage.workbench import scheduler as dispatcher
    mib=1024**2
    job(store,'active',status='running',attempt=1,engine_run_id='r')
    job(store,'queued')
    class Tree:
        class process:
            @staticmethod
            def poll():return None
        uss=8*mib
        def sample(self):
            return dict(uss_bytes=self.uss,peak_uss_bytes=self.uss,rss_bytes=self.uss,
                peak_rss_bytes=self.uss,cpu_seconds=1,process_count=1,elapsed_seconds=1)
    scheduler=Scheduler(store,dict(max_tree_rss_bytes=256*mib)).start(background=False)
    tree=Tree()
    scheduler.active['active']=dict(tree=tree,kind='analysis',project='p1',user='u1',workers=1)
    launched=[]
    monkeypatch.setattr(scheduler,'_launch',lambda row,width:launched.append(row['id']))
    free=100*mib
    monkeypatch.setattr(dispatcher,'available_memory',lambda *,parallel:free)
    try:
        scheduler.tick()
        assert not launched and scheduler.starting_bytes==56*mib
        assert 'stage=analysis_start_memory status=blocked' in caplog.text
        free=63*mib
        tree.uss=70*mib
        scheduler.tick()
        assert not launched and scheduler.starting_bytes==0
        free=64*mib
        scheduler.tick()
        assert launched==['queued']
        assert 'stage=analysis_start_memory status=released' in caplog.text
    finally:
        scheduler.active.clear()
        scheduler.stop()


def test_memory_headroom_blocks_new_analysis_only(store):
    job(store,'a')
    scheduler=Scheduler(store,dict(workers=16,max_tree_rss_bytes=100))
    scheduler.observed_memory=100
    assert scheduler._queue('analysis')==[]


def test_allocated_workers_reach_engine_not_only_scheduler(store,monkeypatch):
    request=dict(dataset_ids=['fixture-p1'],kind='trace',configuration={'workers':16})
    job(store,'a',request=encode(request),projection=encode(dict(allocated_workers=1)))
    monkeypatch.setattr(worker,'frozen_inputs',lambda *args:[dict(kind='trace',path='sample.sys',side='target')])
    captured={}
    def submit(*args,**kwargs):captured.update(kwargs);return dict(run_id='r')
    monkeypatch.setattr(tasks,'submit_trace_task',submit)
    worker.submit_analysis(store,get_job(store,'a'),request)
    assert captured['configuration']['workers']==1
    assert request['configuration']['workers']==16


def test_public_request_lookup_idempotence(tmp_path):
    from perfsage.vnext.window_tasks import _submit
    workspace=tmp_path/'engine'
    assert tasks.lookup_task(workspace,'missing') is None
    assert not workspace.exists()
    request=dict(kind='startup',rows=[],configuration={},sources={})
    first=_submit(workspace,'same',request);second=_submit(workspace,'same',request)
    assert tasks.lookup_task(workspace,'same')['run_id']==first['run_id']==second['run_id']
    assert not first['lease_active']
    with pytest.raises(ValueError,match='conflict'):_submit(workspace,'same',dict(request,rows=[{}]))


def test_engine_revision_ignores_hosting_files(monkeypatch):
    from perfsage.vnext import window_tasks
    calls=[]
    monkeypatch.setattr(window_tasks,'digest',lambda path:calls.append(path) or 'hash')
    window_tasks._engine_revision()
    assert calls and any(path.name=='engine.py' for path in calls)
    assert all('workbench' not in path.parts for path in calls)


def test_memory_budget_only_blocks_admission_without_cancelling_active_work(store,monkeypatch,caplog):
    job(store,'active',status='running',attempt=1,engine_run_id='r')
    job(store,'queued')
    class Tree:
        class process:
            @staticmethod
            def poll():return None
        uss=100
        def sample(self):return dict(uss_bytes=self.uss,peak_uss_bytes=100,rss_bytes=120,
            peak_rss_bytes=120,cpu_seconds=1,process_count=1,elapsed_seconds=1)
        def terminate(self):pytest.fail('memory telemetry must not stop active work')
    scheduler=Scheduler(store,dict(max_tree_rss_bytes=50))
    item=dict(tree=Tree(),kind='analysis',project='p1',user='u1',workers=1)
    scheduler.active['active']=item
    called=[];monkeypatch.setattr(tasks,'cancel_task',lambda path,run:called.append(run))
    try:
        scheduler._poll()
        scheduler._poll()
        row=get_job(store,'active')
        projection=json.loads(row['projection'])
        assert row['status']=='running' and row['cancel_requested']==0
        assert not called and 'stop_timer' not in item
        assert projection['resources']['global_tree_uss_bytes']==100
        assert projection['resources']['memory_budget_bytes']==50
        assert 'resource_limit_kind' not in projection
        assert scheduler._queue('analysis')==[]
        assert caplog.text.count('status=blocked uss_bytes=100 budget_bytes=50')==1
        item['tree'].uss=40
        scheduler._poll()
        assert 'status=resumed uss_bytes=40 budget_bytes=50' in caplog.text
    finally:
        if item.get('stop_timer'):item['stop_timer'].cancel()
        scheduler.output_sampler.close();scheduler.result_cleanup.close()


def test_resource_excess_requests_cancel_then_confirms_registered_tree_exit(store,monkeypatch):
    job(store,'a',status='running',attempt=1,engine_run_id='r')
    with store.db(write=True) as db:
        db.execute('INSERT INTO attempts(id,job_id,number,status,started) VALUES(?,?,?,?,?)',
                   ('attempt-a','a',1,'running',time.time()))
    class Process:
        code=None
        def poll(self):return self.code
    class Tree:
        process=Process()
        killed=False
        closed=False
        def sample(self):return dict(uss_bytes=100,peak_uss_bytes=100,rss_bytes=100,peak_rss_bytes=100,cpu_seconds=1,process_count=2,elapsed_seconds=1)
        def terminate(self):self.killed=True;self.process.code=1
        def close(self):self.closed=True
    tree=Tree();scheduler=Scheduler(store,dict(max_tree_rss_bytes=50,task_cpu_seconds=.5,stop_grace_seconds=0))
    scheduler.active['a']=dict(tree=tree,kind='analysis',project='p1',user='u1',workers=2)
    monkeypatch.setattr(tasks,'cancel_task',lambda *args:pytest.fail('engine cancellation ran on the dispatcher'))
    scheduler._poll()
    if scheduler.active:
        scheduler.active['a']['stop_timer'].join(5)
        scheduler._poll()
    assert tree.killed and tree.closed and scheduler.active=={}
    row=get_job(store,'a')
    assert row['cancel_requested']==1 and row['status']=='cancelled'
    assert json.loads(row['projection'])['resources']['peak_rss_bytes']==100
    diagnostic=json.loads(row['projection'])
    assert diagnostic['resource_limit_kind']=='cpu_time'
    assert diagnostic['resource_limit_value']==.5 and diagnostic['resource_observed_value']==1
    with store.db() as db:
        assert db.execute("SELECT status FROM attempts WHERE id='attempt-a'").fetchone()[0]=='cancelled'
        assert db.execute("SELECT action FROM job_intents WHERE job_id='a'").fetchone()[0]=='cancel'


@pytest.mark.parametrize('timeout,cancelled',[(None,False),(3600,True)])
def test_explicit_timeout_override_can_disable_delivery_limit(store,monkeypatch,timeout,cancelled):
    job(store,'long',status='running',attempt=1,engine_run_id='r')
    class Process:
        def poll(self):return None
    class Tree:
        process=Process()
        def sample(self):return dict(uss_bytes=100,peak_uss_bytes=100,rss_bytes=100,peak_rss_bytes=100,cpu_seconds=1,process_count=2,elapsed_seconds=100000)
        def terminate(self):pytest.fail('must allow cancellation grace')
    limits=dict(max_tree_rss_bytes=1000,task_timeout_seconds=timeout)
    scheduler=Scheduler(store,limits)
    scheduler.active['long']=dict(tree=Tree(),kind='analysis',project='p1',user='u1',workers=2)
    monkeypatch.setattr(tasks,'cancel_task',lambda *args:pytest.fail('engine cancellation ran on the dispatcher'))
    scheduler._poll()
    row=get_job(store,'long')
    assert bool(row['cancel_requested'])==cancelled
    with store.db() as db:
        assert bool(db.execute("SELECT 1 FROM job_intents WHERE job_id='long' AND action='cancel'").fetchone())==cancelled
    if cancelled:
        diagnostic=json.loads(row['projection'])
        assert diagnostic['resource_limit_kind']=='wall_time'
        assert diagnostic['time_budget_seconds']==3600 and diagnostic['time_observed_seconds']==100000
    else:assert row['status']=='running'


@pytest.mark.parametrize('stage',['summarizing','summary_finalization'])
def test_summary_and_final_publication_keep_running_past_native_time_budget(store,monkeypatch,stage):
    job(store,'summary',status='running',attempt=1,engine_run_id='r')
    class Process:
        def poll(self):return None
    class Tree:
        process=Process()
        def sample(self):return dict(uss_bytes=100,peak_uss_bytes=100,rss_bytes=100,peak_rss_bytes=100,cpu_seconds=1,process_count=2,elapsed_seconds=100000)
        def terminate(self):pytest.fail('summary must not be killed by the native wall budget')
    scheduler=Scheduler(store,dict(max_tree_rss_bytes=1000,task_timeout_seconds=60))
    scheduler.active['summary']=dict(tree=Tree(),kind='analysis',project='p1',user='u1',workers=2,attempt=1)
    from perfsage.workbench.job_progress import ProgressWriter
    ProgressWriter(store.root,'summary',1)('summarizing',execution_progress=dict(stage=stage,summary_unbounded=True))
    monkeypatch.setattr(tasks,'task_progress',lambda *a:dict(stage=stage,summary_unbounded=True))
    monkeypatch.setattr(tasks,'cancel_task',lambda *a:pytest.fail('unexpected cancellation'))
    scheduler._poll()
    assert not get_job(store,'summary')['cancel_requested']
    assert scheduler.active['summary']['workers']==0
    # The exemption survives the worker's final artifact registration phase.
    ProgressWriter(store.root,'summary',1)('publication')
    scheduler._poll()
    assert not get_job(store,'summary')['cancel_requested']
    assert scheduler.active['summary']['workers']==0
    scheduler.output_sampler.close()


@pytest.mark.parametrize('progress_source',['worker','engine'])
@pytest.mark.parametrize('exit_status',['completed','failed','cancelled','worker_lost'])
def test_slow_summaries_release_single_worker_but_keep_lifecycle(store,monkeypatch,progress_source,exit_status):
    from unittest.mock import Mock
    from perfsage.workbench.job_progress import ProgressWriter
    # These fake trees use 100 bytes per process tree and a 1000-byte budget.
    monkeypatch.setattr('perfsage.workbench.scheduler.ANALYSIS_START_BYTES',100)
    monkeypatch.setattr('perfsage.workbench.scheduler.Timer',Mock())
    class Tree:
        code=None
        closed=False
        @property
        def process(self):return self
        def poll(self):return self.code
        def sample(self):return dict(uss_bytes=100,peak_uss_bytes=100,rss_bytes=100,
            peak_rss_bytes=100,cpu_seconds=1,process_count=2,elapsed_seconds=100)
        def terminate(self):self.code=-15
        def close(self):self.closed=True
    scheduler=Scheduler(store,dict(workers=1,download_workers=1,max_tree_rss_bytes=1000,stop_grace_seconds=0))
    scheduler.started=True
    trees=[]
    for index in range(2):
        name='summary-'+str(index)
        job(store,name,status='running',attempt=1,engine_run_id='r-'+name,
            projection=encode(dict(allocated_workers=1,allocated_download_workers=1)))
        tree=Tree();trees.append(tree)
        scheduler.active[name]=dict(tree=tree,kind='analysis',workers=1,
            project='p1',user='u1',attempt=1)
        if progress_source=='worker':
            ProgressWriter(store.root,name,1)('summarizing',execution_progress=dict(summary_unbounded=True))
    monkeypatch.setattr(tasks,'task_progress',lambda *a:dict(stage='summarizing',summary_unbounded=True))
    job(store,'next',project='p2')
    launched=[]
    def launch(row,workers):
        launched.append((row['id'],workers))
        scheduler.active[row['id']]=dict(kind='analysis',workers=workers)
        with store.db(write=True) as db:db.execute("UPDATE jobs SET status='running' WHERE id=?",(row['id'],))
    monkeypatch.setattr(scheduler,'_launch',launch)
    try:
        if progress_source=='engine':
            scheduler._poll()
            for future in scheduler.progress_sampler.pending.values():future.result(timeout=5)
        scheduler.tick()
        assert launched==[('next',1)]
        assert scheduler.observed_memory==200  # Summary trees still count towards admission memory.
        assert len(scheduler.active)==3
        for index in range(2):
            item=scheduler.active['summary-'+str(index)]
            assert item['workers']==0
            assert not trees[index].closed
            projection=json.loads(get_job(store,'summary-'+str(index))['projection'])
            assert projection['allocated_workers']==projection['allocated_download_workers']==1
        del scheduler.active['next']  # Fake launch has no owned process to poll.
        for index,tree in enumerate(trees):
            name='summary-'+str(index)
            if exit_status=='cancelled':
                with store.db(write=True) as db:db.execute('UPDATE jobs SET cancel_requested=1 WHERE id=?',(name,))
            else:
                if exit_status!='worker_lost':worker.finish(store,name,1,exit_status)
                tree.code=1 if exit_status in ('failed','worker_lost') else 0
        scheduler._poll()
        if exit_status=='cancelled':
            with store.db() as db:
                assert db.execute("SELECT count(*) FROM job_intents WHERE action='cancel'").fetchone()[0]==2
            for tree in trees:tree.terminate()
            scheduler._poll()
        assert not scheduler.active and all(tree.closed for tree in trees)
        expected='recovery_required' if exit_status=='worker_lost' else exit_status
        assert all(get_job(store,'summary-'+str(index))['status']==expected for index in range(2))
    finally:
        scheduler.output_sampler.close();scheduler.progress_sampler.close();scheduler.result_cleanup.close();scheduler.gap_collection.close()
        scheduler.cancel_sampler.close();scheduler.mapping_sampler.close()


def test_unconfirmed_written_report_is_not_published_on_recovery(store,monkeypatch):
    job(store,'a',status='running')
    monkeypatch.setattr(tasks,'lookup_task',lambda *args:dict(run_id='r',status='running',lease_active=False,cancel_requested=False,
                                                            artifacts={'report.html':'already-written'}))
    scheduler=Scheduler(store).start(background=False)
    assert get_job(store,'a')['status']=='recovery_required'
    with store.db() as db:assert db.execute('SELECT COUNT(*) FROM artifacts').fetchone()[0]==0
    scheduler.stop()


@pytest.mark.parametrize('kind',['trace','fence-gap','startup'])
def test_registered_inputs_and_mode_reach_existing_facade(store,monkeypatch,kind):
    job(store,'a',attempt=1)
    entries=[dict(asset_id='asset',path='registered.ftrace',name='x',kind='trace',side='target')]
    monkeypatch.setattr(worker,'frozen_inputs',lambda *args:entries)
    calls=[]
    monkeypatch.setattr(tasks,'submit_trace_task',lambda *args,**kwargs:calls.append((args,kwargs)) or {'run_id':'r'})
    monkeypatch.setattr(tasks,'submit_window_task',lambda *args,**kwargs:calls.append((args,kwargs)) or {'run_id':'r'})
    with store.db() as db:row=db.execute("SELECT * FROM jobs WHERE id='a'").fetchone()
    request=dict(dataset_ids=[],configuration={'workers':2,'history_runs':['must-not-auto-select']},kind=kind,
                 mode='present_fence',windows=[dict(asset_id='asset',application_name='app',start_ms=1,end_ms=2)])
    worker.submit_analysis(store,row,request)
    args,kwargs=calls[0]
    assert kwargs['configuration']['history_runs']==[]
    if kind=='startup':assert 'jank_detection' not in kwargs['configuration']
    else:assert kwargs['configuration']['jank_detection']['mode']=='present_fence'
    assert args[1]=='request-a'
    if kind=='trace':assert args[2]==['registered.ftrace']
    else:
        assert kwargs['kind']==kind
        assert args[2][0]['trace']=='registered.ftrace' and 'asset_id' not in args[2][0]


def test_window_file_references_require_unique_frozen_observation(store,monkeypatch,tmp_path):
    job(store,'a',attempt=1)
    windows=tmp_path/'windows.json'
    windows.write_text(json.dumps([dict(trace='sample.ftrace',application_name='app',start_ms=1,end_ms=2)]),encoding='utf-8')
    entries=[dict(asset_id='one',path='registered.ftrace',name='sample.ftrace',kind='trace',side='target'),
             dict(asset_id='windows',path=str(windows),kind='windows')]
    monkeypatch.setattr(worker,'frozen_inputs',lambda *args:entries)
    calls=[]
    monkeypatch.setattr(tasks,'submit_window_task',lambda *args,**kwargs:calls.append(args) or {'run_id':'r'})
    with store.db() as db:row=db.execute("SELECT * FROM jobs WHERE id='a'").fetchone()
    request=dict(dataset_ids=[],configuration={},kind='fence-gap')
    worker.submit_analysis(store,row,request)
    assert calls[0][2][0]['trace']=='registered.ftrace'
    entries.append(dict(entries[0],asset_id='two',path='another.ftrace'))
    with pytest.raises(ValueError,match='ambiguous_or_unregistered'):worker.submit_analysis(store,row,request)
    assert len(calls)==1


def test_real_gated_tree_terminates_grandchild(tmp_path):
    from perfsage.workbench.processes import ProcessTree,process_alive
    import psutil
    marker=tmp_path/'grandchild.pid'
    program="import sys,json,subprocess,time,pathlib; json.loads(sys.stdin.readline()); p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']); pathlib.Path(sys.argv[1]).write_text(str(p.pid));time.sleep(60)"
    tree=ProcessTree([sys.executable,'-c',program,str(marker)],log_path=tmp_path/'worker.log',memory_bytes=256*1024*1024)
    try:
        time.sleep(.15);assert not marker.exists()
        tree.release('test')
        deadline=time.monotonic()+10
        while not marker.exists() and time.monotonic()<deadline:time.sleep(.05)
        assert marker.exists()
        grandchild=int(marker.read_text());assert psutil.pid_exists(grandchild)
        sample=tree.sample();assert sample['process_count']>=2 and sample['peak_rss_bytes']>0
        tree.terminate()
        deadline=time.monotonic()+5
        while psutil.pid_exists(grandchild) and time.monotonic()<deadline:time.sleep(.05)
        assert not psutil.pid_exists(grandchild)
    finally:
        if tree.process.poll() is None:tree.terminate()
        tree.close()
