"""The first failure and current attempt remain authoritative during recovery."""
from contextlib import contextmanager
import sqlite3

import pytest

from perfsage.workbench import worker
from perfsage.vnext import window_tasks,mode_execution
from test_workbench_execution import service,create_job
from test_window_task_protocol import request


def test_stale_mapping_cannot_overwrite_or_cancel_replacement_attempt(service,monkeypatch):
    old=create_job(service,'mapping',{})
    with service.db(write=True) as db:
        db.execute("UPDATE jobs SET attempt=2,engine_run_id='new-run' WHERE id='mapping'")
    calls=[]
    monkeypatch.setattr(worker.tasks,'lookup_task',lambda *a:dict(run_id='old-run',status='running'))
    monkeypatch.setattr(worker.tasks,'cancel_task',lambda *a:calls.append(a))
    worker.reconcile_mapping(service,old)
    with service.db() as db:assert db.execute("SELECT engine_run_id FROM jobs WHERE id='mapping'").fetchone()[0]=='new-run'
    assert calls==[]


def test_worker_keeps_retryable_expiry_code(service,monkeypatch,capsys):
    from perfsage.vnext.task_heartbeat import LeaseExpired
    from test_workbench_execution import prepared_request
    request,_=prepared_request(service,'trace')
    selected=create_job(service,'expired',request)
    def expire(*args,**kwargs):
        raise LeaseExpired('task lease expired during execution')
    monkeypatch.setattr(worker.tasks,'execute_task',expire)
    worker.execute_job(service,selected['id'],1)
    with service.db() as db:
        assert tuple(db.execute("SELECT status,error_code,cancel_requested FROM jobs WHERE id='expired'").fetchone())==('failed','lease_expired',0)
    assert 'error_code=lease_expired retryable=True' in capsys.readouterr().out


def test_worker_keeps_original_failure_when_failure_registration_also_fails(service,monkeypatch):
    selected=create_job(service,'failure',{})
    primary=ValueError('original frozen request failure')
    monkeypatch.setattr(worker,'validate_request',lambda *a:(_ for _ in ()).throw(primary))
    monkeypatch.setattr(worker,'cancellation_requested',lambda *a:(_ for _ in ()).throw(sqlite3.OperationalError('failure-state read unavailable')))
    with pytest.raises(ValueError) as caught:worker.execute_job(service,selected['id'],1)
    assert caught.value is primary
    assert primary.secondary_failures[0]['phase']=='worker_failure_registration'


@pytest.mark.parametrize('state,resume',[('completed',0),('failed',0),('queued',1)])
def test_mapping_cannot_change_terminal_or_resume_handoff(service,state,resume):
    from perfsage.workbench.job_authority import record_engine_mapping
    create_job(service,'mapping-terminal',{},status=state,explicit_resume=resume,engine_run_id='saved')
    with service.db(write=True) as db:
        assert not record_engine_mapping(db,'mapping-terminal',1,'late')
        assert db.execute("SELECT engine_run_id FROM jobs WHERE id='mapping-terminal'").fetchone()[0]=='saved'


def test_current_mapping_is_idempotent_and_never_advances_attempt(service):
    from perfsage.workbench.job_authority import record_engine_mapping
    create_job(service,'current-mapping',{})
    with service.db(write=True) as db:
        assert record_engine_mapping(db,'current-mapping',1,'engine',now=10)
        assert record_engine_mapping(db,'current-mapping',1,'engine',now=10)
        row=db.execute("SELECT attempt,engine_run_id,updated FROM jobs WHERE id='current-mapping'").fetchone()
        assert tuple(row)==(1,'engine',10)


def test_worker_cleanup_failure_keeps_registered_original_diagnostic(service,monkeypatch):
    from perfsage.workbench import version_source_lifecycle
    selected=create_job(service,'close-failure',{})
    primary=ValueError('original analysis failure')
    class Lifecycle:
        def __init__(self,*a,download_admission=None):pass
        def close(self):raise OSError('source close failed')
    monkeypatch.setattr(worker,'validate_request',lambda *a:{})
    monkeypatch.setattr(version_source_lifecycle,'owns_versions',lambda *a:True)
    monkeypatch.setattr(version_source_lifecycle,'VersionSourceLifecycle',Lifecycle)
    def fail(*a):raise primary
    monkeypatch.setattr(worker,'reconcile_mapping',fail)
    worker.execute_job(service,selected['id'],1)
    assert primary.secondary_failures[0]['phase']=='source_lifecycle_close'
    with service.db() as db:
        assert db.execute("SELECT status FROM jobs WHERE id='close-failure'").fetchone()[0]=='failed'


def test_heartbeat_context_close_cannot_hide_failure_before_activation(monkeypatch):
    from perfsage.vnext.task_heartbeat import TaskHeartbeat
    primary=ValueError('startup failed before activation')
    def close(self):raise OSError('context close also failed')
    monkeypatch.setattr(TaskHeartbeat,'close',close)
    with pytest.raises(ValueError) as caught:
        with TaskHeartbeat():raise primary
    assert caught.value is primary
    assert primary.secondary_failures[0]['phase']=='task_heartbeat_context_close'


@pytest.mark.parametrize('phase',['cancel_probe','failed_write','heartbeat_close'])
def test_window_task_failure_preserves_compute_cause(tmp_path,monkeypatch,phase):
    rows=request(tmp_path);workspace=tmp_path/'tasks'
    task=window_tasks.submit_window_task(workspace,'failure-cause',rows,kind='fence-gap',configuration={})
    primary=ValueError('native compute failed');failing=[False]
    catalog_db=window_tasks.Catalog.db
    @contextmanager
    def database(self,*args,**kwargs):
        if failing[0] and ((phase=='cancel_probe' and kwargs.get('write') is False) or
                          (phase=='failed_write' and kwargs.get('write',True))):
            raise sqlite3.OperationalError('secondary database failure')
        with catalog_db(self,*args,**kwargs) as db:yield db
    def fail(*a,**kw):failing[0]=True;raise primary
    monkeypatch.setattr(window_tasks.Catalog,'db',database)
    monkeypatch.setattr(mode_execution,'run_rows',fail)
    if phase=='heartbeat_close':
        from perfsage.vnext.task_heartbeat import TaskHeartbeat
        close=TaskHeartbeat.close
        def close_then_fail(self):
            was_closed=self.closed;close(self)
            if not was_closed and failing[0]:raise OSError('secondary heartbeat close failure')
        monkeypatch.setattr(TaskHeartbeat,'close',close_then_fail)
    with pytest.raises(ValueError) as caught:window_tasks.execute_window_task(workspace,task['run_id'])
    assert caught.value is primary
