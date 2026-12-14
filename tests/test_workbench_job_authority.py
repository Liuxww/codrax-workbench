import json

import pytest

from test_workbench_scheduler import store,job,get_job
from perfsage.workbench.job_authority import (request_cancel,record_worker_outcome,
    begin_attempt,bind_process,record_process_exit,record_launch_failure,reject_queued,recover_attempt,
    request_resume,prepare_recovery_publication)
from perfsage.workbench.worker import authorized


def running(store,name='task',**overrides):
    job(store,name,status='running',attempt=1,**overrides)
    with store.db(write=True) as db:
        db.execute('INSERT INTO attempts(id,job_id,number,status,started) VALUES(?,?,1,?,1)',('attempt-'+name,name,'running'))


def complete(store,status='completed',attempt=1,now=10):
    with store.db(write=True) as db:
        return record_worker_outcome(db,'task',attempt,status,{'phase':'publication'},authorized=authorized,now=now)


def test_late_cancel_cannot_change_completed_task(store):
    running(store);assert complete(store)
    with store.db(write=True) as db:
        row=request_cancel(db,'task',stop_running=True,error_code='resource_limit',now=11)
    assert row['status']=='completed' and not row['cancel_requested'] and row['error_code'] is None


@pytest.mark.parametrize('allow',[False,True])
def test_completed_resume_requires_explicit_internal_summary_proof(store,allow):
    running(store);assert complete(store)
    with store.db(write=True) as db:
        resumed=request_resume(db,'task',1,'completed','u1',allow_incomplete_summary=allow)
    assert (resumed is not None)==allow
    assert get_job(store,'task')['status']==('queued' if allow else 'completed')


@pytest.mark.parametrize('goal_gap,proof,allowed',[(False,True,False),(True,False,False),(True,True,True)])
def test_partial_summary_retry_requires_receipt_and_proof(store,goal_gap,proof,allowed):
    running(store)
    with store.db(write=True) as db:
        projection='{"goal_outcome":{"status":"open"}}' if goal_gap else '{}'
        db.execute("UPDATE jobs SET status='partial',projection=? WHERE id='task'",(projection,))
        resumed=request_resume(db,'task',1,'partial','u1',allow_incomplete_summary=proof,resume_stage='version_summary_only')
    assert (resumed is not None)==allowed


def test_version_only_retry_uses_fenced_queue_and_preserves_frozen_request(store):
    running(store);assert complete(store)
    before=get_job(store,'task')
    with store.db(write=True) as db:
        assert request_resume(db,'task',0,'completed','u1',allow_incomplete_summary=True,resume_stage='version_summary_only') is None
        resumed=request_resume(db,'task',1,'completed','u1',allow_incomplete_summary=True,resume_stage='version_summary_only')
        assert request_resume(db,'task',1,'completed','u1',allow_incomplete_summary=True,resume_stage='version_summary_only') is None
        intent=db.execute("SELECT * FROM job_intents WHERE job_id='task'").fetchall()
    assert resumed['request']==before['request'] and resumed['engine_run_id']==before['engine_run_id']
    assert json.loads(resumed['projection'])['resume_stage']=='version_summary_only'
    assert resumed['status']=='queued' and len(intent)==1


def test_cancelled_version_retry_resumes_the_same_narrow_stage(store):
    running(store);assert complete(store)
    with store.db(write=True) as db:
        assert request_resume(db,'task',1,'completed','u1',allow_incomplete_summary=True,resume_stage='version_summary_only')
        assert begin_attempt(db,'task',1,authorized=authorized,workers=1,parse_admission={})==2
        request_cancel(db,'task',expected_attempt=2)
        assert record_worker_outcome(db,'task',2,'cancelled',{},authorized=authorized)
        resumed=request_resume(db,'task',2,'cancelled','u1')
    assert resumed['status']=='queued'
    assert json.loads(resumed['projection'])['resume_stage']=='version_summary_only'


def test_terminal_outcome_is_idempotent_and_rejects_stale_failure(store):
    running(store);assert complete(store)
    assert complete(store,now=20)
    assert not complete(store,status='failed',now=21)
    assert get_job(store,'task')['updated']==10
    with store.db() as db:assert db.execute('SELECT finished FROM attempts WHERE job_id=?',('task',)).fetchone()[0]==10


def test_cancel_wins_before_completion(store):
    running(store)
    with store.db(write=True) as db:request_cancel(db,'task',expected_attempt=1,stop_running=True)
    assert complete(store)
    assert get_job(store,'task')['status']=='cancelled'


def test_old_attempt_cannot_cancel_or_finish_new_owner(store):
    running(store)
    with store.db(write=True) as db:
        db.execute('UPDATE jobs SET attempt=2 WHERE id=?',('task',))
        assert request_cancel(db,'task',expected_attempt=1) is None
    assert not complete(store,attempt=1)
    assert get_job(store,'task')['status']=='running'


def test_nonterminal_engine_ack_requires_recovery_not_false_completion(store):
    running(store);assert complete(store,status='running')
    assert get_job(store,'task')['status']=='recovery_required'
    with store.db() as db:assert db.execute('SELECT status FROM attempts WHERE job_id=?',('task',)).fetchone()[0]=='worker_lost'


def test_revoked_account_cannot_publish_success(store):
    running(store)
    with store.db(write=True) as db:db.execute('UPDATE users SET enabled=0 WHERE id=?',('u1',))
    assert complete(store)
    assert get_job(store,'task')['status']=='cancelled'


def test_late_resource_sample_cannot_cancel_just_completed_worker(store,monkeypatch):
    from perfsage.workbench.scheduler import Scheduler
    running(store)
    class Process:
        def poll(self):return None
    class Tree:
        process=Process()
        def sample(self):
            complete(store)
            return dict(uss_bytes=2000,peak_uss_bytes=2000,rss_bytes=2000,peak_rss_bytes=2000,
                cpu_seconds=0,process_count=1,elapsed_seconds=0)
    scheduler=Scheduler(store,dict(workers=1,max_tree_rss_bytes=1000))
    scheduler.active['task']=dict(tree=Tree(),kind='analysis',project='p1',user='u1',workers=1)
    monkeypatch.setattr(scheduler,'_cancel_engine',lambda *args:pytest.fail('late sample cancelled completed engine'))
    try:scheduler._poll()
    finally:scheduler.output_sampler.close();scheduler.result_cleanup.close()
    assert get_job(store,'task')['status']=='completed'
    assert not get_job(store,'task')['cancel_requested']


def test_begin_attempt_is_fenced_and_registers_once(store):
    job(store,'task')
    with store.db(write=True) as db:
        assert begin_attempt(db,'task',0,authorized=authorized,workers=4,parse_admission={},now=10)==1
        assert begin_attempt(db,'task',0,authorized=authorized,workers=4,parse_admission={},now=10) is None
    assert get_job(store,'task')['attempt']==1
    with store.db() as db:assert db.execute("SELECT COUNT(*) FROM attempts WHERE job_id='task'").fetchone()[0]==1


def test_new_attempt_clears_previous_diagnostics_but_preserves_frozen_results(store,tmp_path):
    previous=dict(analysis_error_code='analysis_budget_exhausted',analysis_coverage=dict(failed=1),
        resource_limit_kind='process_count',resource_limit_value=10,resource_observed_value=12,
        memory_metric='uss',memory_budget_bytes=100,memory_observed_bytes=101,
        time_budget_seconds=60,time_observed_seconds=61)
    retained=dict(runtime_storage=dict(control='saved'),input_limits=dict(max_files=100),
        delivery_policy=dict(deadline=123),frozen_entries=24,input_error_count=1,
        input_errors=[dict(code='unsupported_trace')],resources=dict(cpu_seconds=5),
        stage_resources=dict(analysis=dict(cpu_seconds=5)))
    job(store,'task',status='failed',attempt=1,error_code='analysis_budget_exhausted',
        projection=json.dumps(dict(previous,**retained)))
    facts=tmp_path/'analysis.json';payload='{"coverage":{"analyzed":12},"findings":[{"count":37}]}'
    facts.write_text(payload,'utf8')
    with store.db(write=True) as db:
        db.execute('INSERT INTO artifacts(id,job_id,project_id,name,path,media_type,access) VALUES(?,?,?,?,?,?,?)',
            ('facts','task','p1','analysis.json',str(facts),'application/json','internal'))
        assert request_resume(db,'task',1,'failed','u1')
        assert begin_attempt(db,'task',1,authorized=authorized,workers=2,parse_admission=dict(slots=2))==2
        row=db.execute("SELECT * FROM jobs WHERE id='task'").fetchone()
        projection=json.loads(row['projection'])
        assert row['error_code'] is None
        assert not set(previous)&set(projection)
        assert {key:projection[key] for key in retained}==retained
        assert projection['allocated_workers']==2 and projection['parse_admission']==dict(slots=2)
        assert db.execute("SELECT path FROM artifacts WHERE id='facts'").fetchone()[0]==str(facts)
    assert facts.read_text('utf8')==payload


def test_cancel_during_launch_prevents_process_gate_binding(store):
    running(store)
    with store.db(write=True) as db:
        request_cancel(db,'task',expected_attempt=1)
        assert not bind_process(db,'task',1,123,'owned',authorized=authorized)
        assert record_launch_failure(db,'task',1,now=11)
    assert get_job(store,'task')['status']=='cancelled'


def test_old_exit_and_launch_failure_cannot_touch_new_attempt(store):
    running(store)
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET attempt=2,projection='{}' WHERE id='task'")
        assert not record_process_exit(db,'task',1,1,{'phase':'old'},now=10)
        assert not record_launch_failure(db,'task',1,now=10)
    assert get_job(store,'task')['status']=='running'
    assert json.loads(get_job(store,'task')['projection'])=={}


def test_exit_preserves_published_terminal_timestamp(store):
    running(store);complete(store,now=10)
    with store.db(write=True) as db:assert record_process_exit(db,'task',1,0,{},now=20)
    assert get_job(store,'task')['status']=='completed' and get_job(store,'task')['updated']==10


def test_stale_active_tree_is_closed_without_projecting_new_owner(store):
    from perfsage.workbench.scheduler import Scheduler
    running(store)
    with store.db(write=True) as db:db.execute("UPDATE jobs SET attempt=2 WHERE id='task'")
    class Process:
        def poll(self):return 0
    class Tree:
        process=Process();closed=False;terminated=False
        def sample(self):return dict(uss_bytes=0,rss_bytes=0,elapsed_seconds=0,process_count=0,cpu_seconds=0)
        def terminate(self):self.terminated=True
        def stopped(self):return self.terminated
        def close(self):self.closed=True
    tree=Tree();scheduler=Scheduler(store,dict(workers=1))
    scheduler.active['task']=dict(tree=tree,attempt=1)
    try:
        scheduler._poll()
        if scheduler.active:
            scheduler.active['task']['stop_timer'].join(5)
            scheduler._poll()
    finally:scheduler.output_sampler.close();scheduler.result_cleanup.close()
    assert tree.closed and tree.terminated and not scheduler.active
    assert get_job(store,'task')['status']=='running'


def test_queue_rejection_cannot_overwrite_started_attempt(store):
    running(store)
    with store.db(write=True) as db:assert not reject_queued(db,'task',1,'failed','old_snapshot')
    assert get_job(store,'task')['status']=='running'


def test_recovery_cannot_overwrite_terminal_or_new_attempt(store):
    running(store);complete(store)
    with store.db(write=True) as db:
        assert not recover_attempt(db,'task',1,'recovery_required',{},owner_alive=False)
        assert not recover_attempt(db,'task',0,'recovery_required',{},owner_alive=False)
    assert get_job(store,'task')['status']=='completed'


def test_resume_is_explicit_and_old_outcome_cannot_finish_it(store):
    running(store);complete(store,status='cancelled')
    with store.db(write=True) as db:
        row=request_resume(db,'task',1,'cancelled','u2',now=20)
    assert row['status']=='queued' and row['explicit_resume']==1 and not row['cancel_requested']
    assert json.loads(row['projection'])['resume_actor']=='u2'
    assert not complete(store,status='completed',attempt=1)


def test_changed_engine_is_not_resumable(store):
    running(store);complete(store,status='failed')
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET error_code='analysis_engine_changed' WHERE id='task'")
        assert request_resume(db,'task',1,'failed','u1') is None


def test_resume_compatibility_proof_is_bound_to_exact_engine_run(store):
    running(store,engine_run_id='frozen-run');complete(store,status='failed')
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET error_code='analysis_engine_changed' WHERE id='task'")
        assert request_resume(db,'task',1,'failed','u1',compatible_engine_run_id='other-run') is None
        assert request_resume(db,'task',1,'failed','u1',compatible_engine_run_id='frozen-run')['explicit_resume']==1


def test_recovery_publication_cannot_reopen_cancelled_or_completed_owner(store):
    running(store);complete(store)
    with store.db(write=True) as db:
        assert not prepare_recovery_publication(db,'task',1,authorized=authorized)
    assert get_job(store,'task')['status']=='completed'
