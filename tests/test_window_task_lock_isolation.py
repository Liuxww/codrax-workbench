"""Actual SQLite contention must not make each publication a shared writer."""
from contextlib import closing
import ctypes
import os
import json
import sqlite3
import time

import pytest

from perfsage.vnext import catalog as catalog_module
from perfsage.vnext import window_tasks as tasks


def submitted(tmp_path):
    trace=tmp_path/'controlled.ftrace';trace.write_text('# task control fixture\n',encoding='utf-8')
    workspace=tmp_path/'tasks'
    task=tasks.submit_window_task(workspace,'lock-isolation',[
        dict(trace=str(trace),application_name='controlled',start_ms=1,end_ms=2)],
        kind='fence-gap',configuration={'workers':1})
    database=workspace/'window-tasks.sqlite'
    with closing(sqlite3.connect(str(database))) as db:
        assert db.execute('PRAGMA journal_mode=WAL').fetchone()[0]=='wal'
    return workspace,task['run_id'],database


def update(database,sql,args=()):
    with closing(sqlite3.connect(str(database))) as db:
        with db:db.execute(sql,args)


@pytest.mark.parametrize('shared_database',[True,False])
def test_catalog_writer_held_past_lease_only_stops_shared_database(tmp_path,capsys,shared_database):
    from threading import Event,Thread
    from perfsage.vnext.task_heartbeat import _renew
    business=catalog_module.Catalog(tmp_path/'catalog.sqlite')
    store=business if shared_database else tasks._catalog(tmp_path)
    if shared_database:
        business.initialize(tasks.SCHEMA)
    until=time.time()+8
    with store.db() as db:
        db.execute('INSERT INTO window_task VALUES (?,?,?,?,?,?,?)',('request','run','{}','running',0,'owner',until))
    done=Event()
    def renew():
        with closing(sqlite3.connect(str(store.path),isolation_level=None)) as db:
            _renew(dict(run_id='run',owner='owner',until=until,lease_seconds=8,interval=.5,retry=.1,lock_wait=.1),done,db)
    with closing(sqlite3.connect(str(business.path))) as writer:
        writer.execute('BEGIN IMMEDIATE')
        thread=Thread(target=renew)
        thread.start()
        try:
            if shared_database:
                thread.join(12)
                assert not thread.is_alive()
                events=[json.loads(line) for line in capsys.readouterr().out.splitlines()]
                assert any(row.get('event')=='delayed' and row.get('type')=='OperationalError' for row in events)
                assert events[-1]['context']['remaining_s']<=0
            else:
                time.sleep(max(0,until-time.time())+.25)
                with store.db(write=False) as db:
                    assert db.execute('SELECT lease_until FROM window_task').fetchone()[0]>time.time()
        finally:
            done.set()
            thread.join(12)
        assert not thread.is_alive()


def test_migrate_legacy_tasks_once_and_refuse_live_owner(tmp_path):
    legacy=catalog_module.Catalog(tmp_path/'catalog.sqlite')
    legacy.initialize(tasks.SCHEMA)
    row=('request','run','{"kind":"trace"}','running',0,'legacy-owner',time.time()+60)
    with legacy.db() as db:db.execute('INSERT INTO window_task VALUES (?,?,?,?,?,?,?)',row)
    assert tasks.lookup_window_task(tmp_path,'request')['lease_active']
    with pytest.raises(RuntimeError,match='stop legacy window task workers'):
        tasks._catalog(tmp_path)
    assert not (tmp_path/tasks.TASK_DATABASE).exists()
    with legacy.db() as db:db.execute("UPDATE window_task SET lease_until=0,status='cancelled',cancel_requested=1")
    store=tasks._catalog(tmp_path)
    with store.db(write=False) as db:
        assert db.execute('SELECT * FROM window_task').fetchone()==(*row[:3],'cancelled',1,'legacy-owner',0)
        assert db.execute("SELECT 1 FROM sqlite_master WHERE name='run'").fetchone() is None
    with store.db() as db:db.execute("UPDATE window_task SET status='completed',cancel_requested=0")
    assert tasks.lookup_window_task(tmp_path,'request')['status']=='completed'
    with legacy.db(write=False) as db:assert db.execute('SELECT status FROM window_task').fetchone()==('cancelled',)


def test_real_wal_writer_does_not_block_publication_or_checkpoint(tmp_path,monkeypatch):
    from perfsage.vnext import mode_execution
    workspace,run_id,database=submitted(tmp_path)
    writes=[];acquire=catalog_module._acquire_transaction;writer_held=[False]
    def acquiring(db):
        assert not writer_held[0], 'publication attempted a catalog write behind the held writer'
        writes.append(time.monotonic());return acquire(db)
    monkeypatch.setattr(catalog_module,'_acquire_transaction',acquiring)
    def working(rows,run,*,publication_guard,on_batch,**kwargs):
        with closing(sqlite3.connect(str(database))) as writer:
            writer.execute('BEGIN IMMEDIATE')
            before=len(writes);writer_held[0]=True
            try:
                # This is the same guard supplied to native_tools.ToolSession.
                for _ in range(5):
                    with publication_guard():pass
                on_batch(rows[0]['trace'],[dict(window={'row':rows[0]['row']},status='completed')])
                assert len(writes)==before
            finally:writer_held[0]=False;writer.rollback()
        return {'status':'completed'}
    monkeypatch.setattr(mode_execution,'run_rows',working)
    result=tasks.execute_window_task(workspace,run_id,defer_retention=True)
    assert result['status']=='completed'
    saved=list((workspace/run_id).glob('checkpoint-*.json'))
    assert len(saved)==1 and json.loads(saved[0].read_text(encoding='utf-8'))[0]['status']=='completed'
    with closing(sqlite3.connect(str(database))) as db:
        assert db.execute('SELECT status,lease_until FROM window_task WHERE run_id=?',(run_id,)).fetchone()==('completed',0)
    # Claim and terminal status are still authoritative writes.
    assert len(writes)>=2


@pytest.mark.parametrize('change,arguments,message',[
    ('lease_until=?',(0,),'expired'),
    ('owner=?',('replacement-owner',),'superseded'),
    ('cancel_requested=?',(1,),'cancelled'),
    ('status=?',('partial',),'running'),
])
def test_publication_rejects_expired_superseded_cancelled_or_nonrunning_task(
        tmp_path,monkeypatch,change,arguments,message):
    from perfsage.vnext import mode_execution
    workspace,run_id,database=submitted(tmp_path)
    def working(rows,run,*,publication_guard,**kwargs):
        with closing(sqlite3.connect(str(database))) as db:
            original=db.execute('SELECT status,cancel_requested,owner,lease_until FROM window_task WHERE run_id=?',(run_id,)).fetchone()
        update(database,'UPDATE window_task SET '+change+' WHERE run_id=?',arguments+(run_id,))
        try:
            with pytest.raises(RuntimeError,match=message):
                with publication_guard():pytest.fail('invalid owner published')
        finally:
            update(database,'UPDATE window_task SET status=?,cancel_requested=?,owner=?,lease_until=? WHERE run_id=?',original+(run_id,))
        with publication_guard():pass
        return {'status':'partial'}
    monkeypatch.setattr(mode_execution,'run_rows',working)
    assert tasks.execute_window_task(workspace,run_id,defer_retention=True)['status']=='partial'


def test_actual_cancelled_task_can_resume_saved_checkpoint_without_new_payload(tmp_path,monkeypatch):
    from perfsage.vnext import mode_execution
    workspace,run_id,database=submitted(tmp_path);attempts=[]
    with closing(sqlite3.connect(str(database))) as db:
        frozen=db.execute('SELECT payload FROM window_task WHERE run_id=?',(run_id,)).fetchone()[0]
    def working(rows,run,*,publication_guard,on_batch,cancelled,resume,completed_batches,**kwargs):
        if not attempts:
            on_batch(rows[0]['trace'],[dict(window={'row':rows[0]['row']},status='completed')])
            assert tasks.cancel_window_task(workspace,run_id)['status']=='running'
            assert cancelled() is True
            with pytest.raises(RuntimeError,match='cancelled'):
                with publication_guard():pytest.fail('cancelled task published')
            attempts.append('cancelled');return {'status':'cancelled'}
        assert resume and completed_batches[rows[0]['trace']][0]['status']=='completed'
        with publication_guard():pass
        attempts.append('resumed');return {'status':'completed'}
    monkeypatch.setattr(mode_execution,'run_rows',working)
    assert tasks.execute_window_task(workspace,run_id,defer_retention=True)['status']=='cancelled'
    assert tasks.execute_window_task(workspace,run_id,resume=True,defer_retention=True)['status']=='completed'
    with closing(sqlite3.connect(str(database))) as db:
        assert db.execute('SELECT payload,cancel_requested,lease_until FROM window_task WHERE run_id=?',(run_id,)).fetchone()==(frozen,0,0)
    assert attempts==['cancelled','resumed']


def test_python310_style_busy_without_errorcode_does_not_replay_transaction_body(tmp_path,monkeypatch):
    store=catalog_module.Catalog(tmp_path/'catalog.sqlite');store.initialize()
    original=sqlite3.connect;attempts=[];bodies=[]
    class Connection:
        def __init__(self,*args,**kwargs):self.connection=original(*args,**kwargs)
        def __getattr__(self,name):return getattr(self.connection,name)
        def execute(self,sql,*args):
            if sql=='BEGIN IMMEDIATE':
                attempts.append(sql)
                if len(attempts)==1:
                    error=sqlite3.OperationalError('database is locked')
                    assert getattr(error,'sqlite_errorcode',None) is None
                    raise error
            return self.connection.execute(sql,*args)
    monkeypatch.setattr(catalog_module.sqlite3,'connect',Connection)
    with store.db() as db:
        bodies.append('once');assert db.in_transaction
    assert len(attempts)==2 and bodies==['once']


def test_expiry_before_heartbeat_notification_is_retryable(tmp_path,monkeypatch,caplog):
    from perfsage.vnext import mode_execution
    workspace,run_id,database=submitted(tmp_path)
    def working(rows,run,*,cancelled,**kwargs):
        update(database,'UPDATE window_task SET lease_until=?',(time.time()-1,))
        if cancelled():return {'status':'cancelled'}
        pytest.fail('expired worker continued')
    monkeypatch.setattr(mode_execution,'run_rows',working)
    with pytest.raises(RuntimeError,match='lease expired') as failure:
        tasks.execute_window_task(workspace,run_id,defer_retention=True)
    assert failure.value.code=='lease_expired' and failure.value.retryable
    assert run_id in caplog.text and 'remaining_s=' in caplog.text and 'cancel_requested=0' in caplog.text
    with closing(sqlite3.connect(str(database))) as db:
        assert db.execute('SELECT status,cancel_requested,lease_until FROM window_task').fetchone()==('failed',0,0)
    monkeypatch.setattr(mode_execution,'run_rows',lambda *a,**kw:dict(status='completed'))
    assert tasks.execute_window_task(workspace,run_id,resume=True,defer_retention=True)['status']=='completed'


def test_expiry_during_terminal_write_cannot_complete(tmp_path,monkeypatch):
    from perfsage.vnext import mode_execution
    from perfsage.vnext.task_heartbeat import TaskHeartbeat,LeaseExpired
    workspace,run_id,database=submitted(tmp_path)
    close=TaskHeartbeat.close
    def expire_after_close(self):
        if not self.closed:
            close(self)
            update(database,'UPDATE window_task SET lease_until=0')
    monkeypatch.setattr(TaskHeartbeat,'close',expire_after_close)
    monkeypatch.setattr(mode_execution,'run_rows',lambda *a,**kw:dict(status='completed'))
    with pytest.raises(LeaseExpired,match='terminal'):
        tasks.execute_window_task(workspace,run_id,defer_retention=True)
    with closing(sqlite3.connect(str(database))) as db:
        assert db.execute('SELECT status,cancel_requested FROM window_task').fetchone()==('failed',0)


def test_renewal_in_flight_is_confirmed_before_stopping(tmp_path,monkeypatch,caplog):
    from concurrent.futures import ThreadPoolExecutor
    from perfsage.vnext import mode_execution
    workspace,run_id,database=submitted(tmp_path)
    def working(rows,run,*,cancelled,**kwargs):
        before=time.time()+.2
        update(database,'UPDATE window_task SET lease_until=?',(before,))
        with ThreadPoolExecutor(1) as pool,closing(sqlite3.connect(str(database))) as writer:
            writer.execute('UPDATE window_task SET lease_until=? WHERE lease_until>?',(time.time()+60,time.time()))
            time.sleep(max(0,before-time.time())+.02)
            probe=pool.submit(cancelled)
            time.sleep(.1)
            writer.commit()
            assert probe.result(timeout=2) is False
        return dict(status='completed')
    monkeypatch.setattr(mode_execution,'run_rows',working)
    assert tasks.execute_window_task(workspace,run_id,defer_retention=True)['status']=='completed'
    assert 'lease_rechecked' in caplog.text


def test_heartbeat_retries_real_writer_contention_within_live_lease(tmp_path,monkeypatch,caplog):
    from perfsage.vnext import mode_execution
    workspace,run_id,database=submitted(tmp_path)
    monkeypatch.setattr(tasks,'TASK_LEASE_SECONDS',2)
    monkeypatch.setattr(tasks,'HEARTBEAT_INTERVAL_SECONDS',.02)
    monkeypatch.setattr(tasks,'HEARTBEAT_RETRY_SECONDS',.01)
    monkeypatch.setattr(catalog_module,'LOCK_WAIT_SECONDS',.04)
    def lease():
        with closing(sqlite3.connect(str(database))) as db:
            return db.execute('SELECT lease_until FROM window_task WHERE run_id=?',(run_id,)).fetchone()[0]
    def working(rows,run,*,publication_guard,cancelled,**kwargs):
        with closing(sqlite3.connect(str(database))) as writer:
            writer.execute('BEGIN IMMEDIATE')
            original=writer.execute('SELECT lease_until FROM window_task WHERE run_id=?',(run_id,)).fetchone()[0]
            try:
                time.sleep(.18)
                assert cancelled() is False
                with publication_guard():pass
                assert lease()==original
            finally:writer.rollback()
        deadline=time.monotonic()+1
        while lease()<=original and time.monotonic()<deadline:time.sleep(.01)
        assert lease()>original
        assert 'lease_renewal_delayed' in caplog.text
        with publication_guard():pass
        return {'status':'completed'}
    monkeypatch.setattr(mode_execution,'run_rows',working)
    assert tasks.execute_window_task(workspace,run_id,defer_retention=True)['status']=='completed'


def test_heartbeat_never_revives_expired_lease_after_real_writer_lock(tmp_path,monkeypatch):
    from perfsage.vnext import mode_execution
    workspace,run_id,database=submitted(tmp_path);observed=[]
    monkeypatch.setattr(tasks,'TASK_LEASE_SECONDS',2)
    monkeypatch.setattr(tasks,'HEARTBEAT_INTERVAL_SECONDS',.02)
    monkeypatch.setattr(tasks,'HEARTBEAT_RETRY_SECONDS',.01)
    monkeypatch.setattr(catalog_module,'LOCK_WAIT_SECONDS',.04)
    def working(rows,run,*,publication_guard,cancelled,**kwargs):
        with closing(sqlite3.connect(str(database))) as writer:
            writer.execute('BEGIN IMMEDIATE')
            before=time.time()+.15
            writer.execute('UPDATE window_task SET lease_until=? WHERE run_id=?',(before,run_id))
            try:time.sleep(.3)
            finally:writer.commit()
        deadline=time.monotonic()+1
        while True:
            try:cancelled()
            except RuntimeError:break
            if time.monotonic()>deadline:pytest.fail('expired heartbeat was not surfaced')
            time.sleep(.01)
        with closing(sqlite3.connect(str(database))) as db:
            after=db.execute('SELECT lease_until FROM window_task WHERE run_id=?',(run_id,)).fetchone()[0]
        assert after==before and after<time.time()
        with pytest.raises(RuntimeError):
            with publication_guard():pytest.fail('expired heartbeat published')
        observed.append(True)
        cancelled()  # The authoritative task invocation must fail visibly.
    monkeypatch.setattr(mode_execution,'run_rows',working)
    with pytest.raises(RuntimeError) as failure:tasks.execute_window_task(workspace,run_id,defer_retention=True)
    assert 'phase=' in str(failure.value) and 'contention_retries=' in str(failure.value)
    assert failure.value.code=='lease_expired' and failure.value.retryable
    assert 'since_renewal_s=' in str(failure.value) and 'database_wait_s=' in str(failure.value)
    assert observed==[True]
    with closing(sqlite3.connect(str(database))) as db:
        assert db.execute('SELECT status,lease_until FROM window_task WHERE run_id=?',(run_id,)).fetchone()==('failed',0)


def test_heartbeat_failure_exposes_original_cause_and_still_blocks_checkpoint(
        tmp_path,monkeypatch,caplog):
    from perfsage.vnext import mode_execution
    workspace,run_id,database=submitted(tmp_path)
    monkeypatch.setattr(tasks,'HEARTBEAT_INTERVAL_SECONDS',.01)
    def working(rows,run,*,publication_guard,**kwargs):
        update(database,'ALTER TABLE window_task RENAME TO unavailable_task')
        deadline=time.monotonic()+2
        try:
            while time.monotonic()<deadline:
                if any('heartbeat_failed' in record.message for record in caplog.records):break
                time.sleep(.01)
            else:pytest.fail('heartbeat failure was not logged')
        finally:update(database,'ALTER TABLE unavailable_task RENAME TO window_task')
        with publication_guard():pytest.fail('failed heartbeat published')
    monkeypatch.setattr(mode_execution,'run_rows',working)
    with pytest.raises(RuntimeError,match='heartbeat failed before publication: OperationalError: no such table: window_task') as failure:
        tasks.execute_window_task(workspace,run_id,defer_retention=True)
    assert isinstance(failure.value.__cause__,sqlite3.OperationalError)
    record=next(record for record in caplog.records if 'heartbeat_failed' in record.message)
    assert 'reason=no such table: window_task' in record.message
    assert record.exc_info[1] is failure.value.__cause__
    with closing(sqlite3.connect(str(database))) as db:
        assert db.execute('SELECT status,lease_until FROM window_task WHERE run_id=?',(run_id,)).fetchone()==('failed',0)


def test_heartbeat_renews_while_analysis_interpreter_holds_gil(tmp_path,monkeypatch):
    from perfsage.vnext import mode_execution
    from perfsage.vnext.task_heartbeat import TaskHeartbeat
    workspace,run_id,database=submitted(tmp_path)
    monkeypatch.setattr(tasks,'HEARTBEAT_INTERVAL_SECONDS',.02)
    children=[];prepare=TaskHeartbeat.prepare;activate=TaskHeartbeat.activate
    def short_confirmed_lease(self,*args,**kwargs):
        # Keep normal claim/startup admission. The independent renewer grants
        # the short lease only once it owns the live connection; interpreter
        # startup/handshake disk latency is not the GIL scenario under test.
        kwargs['lease_seconds']=.5
        return activate(self,*args,**kwargs)
    monkeypatch.setattr(TaskHeartbeat,'activate',short_confirmed_lease)
    def track(self):
        prepare(self);children.append(self.process)
    monkeypatch.setattr(TaskHeartbeat,'prepare',track)
    # PyDLL deliberately retains the GIL, unlike the production CDLL call.
    # This models uninterruptible Python C extensions and large JSON decoding.
    library=ctypes.PyDLL('kernel32') if os.name=='nt' else ctypes.PyDLL(None)
    block=library.Sleep if os.name=='nt' else library.usleep
    block.argtypes=(ctypes.c_uint32,);block.restype=None if os.name=='nt' else ctypes.c_int
    def working(rows,run,*,publication_guard,cancelled,**kwargs):
        with closing(sqlite3.connect(str(database))) as db:
            before=db.execute('SELECT lease_until FROM window_task WHERE run_id=?',(run_id,)).fetchone()[0]
        assert 0<before-time.time()<=.5
        block(1200 if os.name=='nt' else 1200000)
        with closing(sqlite3.connect(str(database))) as db:
            after=db.execute('SELECT lease_until FROM window_task WHERE run_id=?',(run_id,)).fetchone()[0]
        assert after>before and after>time.time()
        assert not cancelled()
        with publication_guard():pass
        return {'status':'completed'}
    monkeypatch.setattr(mode_execution,'run_rows',working)
    assert tasks.execute_window_task(workspace,run_id,defer_retention=True)['status']=='completed'
    assert len(children)==1 and children[0].poll() is not None
    assert children[0].stdin.closed and children[0].stdout.closed


def test_heartbeat_process_crash_blocks_publication_and_marks_task_failed(tmp_path,monkeypatch):
    from perfsage.vnext import mode_execution
    from perfsage.vnext.task_heartbeat import TaskHeartbeat
    workspace,run_id,database=submitted(tmp_path)
    children=[];prepare=TaskHeartbeat.prepare
    def track(self):
        prepare(self);children.append(self.process)
    monkeypatch.setattr(TaskHeartbeat,'prepare',track)
    def working(rows,run,*,publication_guard,cancelled,**kwargs):
        children[0].terminate();children[0].wait(timeout=3)
        deadline=time.monotonic()+2
        while time.monotonic()<deadline:
            try:cancelled()
            except RuntimeError:break
            time.sleep(.01)
        else:pytest.fail('heartbeat crash was not surfaced')
        with publication_guard():pytest.fail('failed heartbeat published')
    monkeypatch.setattr(mode_execution,'run_rows',working)
    with pytest.raises(RuntimeError,match='heartbeat process exited with code'):
        tasks.execute_window_task(workspace,run_id,defer_retention=True)
    assert children[0].poll() is not None and children[0].stdout.closed
    with closing(sqlite3.connect(str(database))) as db:
        assert db.execute('SELECT status,lease_until FROM window_task WHERE run_id=?',(run_id,)).fetchone()==('failed',0)


def test_heartbeat_activation_confirms_committed_renewal_before_interval(tmp_path):
    from perfsage.vnext.task_heartbeat import TaskHeartbeat
    workspace,run_id,database=submitted(tmp_path);errors=[]
    with TaskHeartbeat() as heartbeat:
        heartbeat.prepare()
        before=time.time()+2
        update(database,"UPDATE window_task SET status='running',owner='test-owner',lease_until=? WHERE run_id=?",
               (before,run_id))
        # An interpreter 'ready' greeting is not confirmation of a committed lease.
        heartbeat.activate(database,run_id,'test-owner',before,lease_seconds=2,
            interval=60,retry=.01,lock_wait=.04,on_error=errors.append)
        with closing(sqlite3.connect(str(database))) as db:
            after=db.execute('SELECT lease_until FROM window_task WHERE run_id=?',(run_id,)).fetchone()[0]
        assert after>before and not errors
    assert heartbeat.process.poll() is not None


def test_heartbeat_full_sync_delay_does_not_block_renewal_or_change_durable_writers(tmp_path,monkeypatch):
    from perfsage.vnext import task_heartbeat
    workspace,run_id,database=submitted(tmp_path);errors=[]
    launch=task_heartbeat.subprocess.Popen
    bootstrap='''
import sqlite3,time,runpy
connect=sqlite3.connect
class Connection:
    def __init__(self,*args,**kwargs):self.db=connect(*args,**kwargs);self.renewals=0
    def __getattr__(self,name):return getattr(self.db,name)
    def execute(self,sql,*args):
        result=self.db.execute(sql,*args)
        if sql.startswith('UPDATE window_task SET lease_until'):self.renewals+=1
        return result
    def commit(self):
        self.db.commit()
        # A FULL WAL commit synchronizes storage each time. Model that wait
        # only for FULL/EXTRA, after activation, while executing real SQLite.
        if self.renewals>=2 and self.db.execute('PRAGMA synchronous').fetchone()[0]>=2:
            time.sleep(2.65)
    def close(self):self.db.close()
sqlite3.connect=Connection
runpy.run_module('perfsage.vnext.task_heartbeat',run_name='__main__')
'''
    def delayed(command,**kwargs):return launch(command[:2]+['-c',bootstrap],**kwargs)
    monkeypatch.setattr(task_heartbeat.subprocess,'Popen',delayed)
    with task_heartbeat.TaskHeartbeat() as heartbeat:
        heartbeat.prepare()
        before=time.time()+2
        update(database,"UPDATE window_task SET status='running',owner='sync-test',lease_until=? WHERE run_id=?",
               (before,run_id))
        heartbeat.activate(database,run_id,'sync-test',before,lease_seconds=2,
            interval=.02,retry=.01,lock_wait=.04,on_error=errors.append)
        time.sleep(1)
        assert not errors
        store=catalog_module.Catalog(database)
        with store.db() as db:
            assert db.execute('PRAGMA synchronous').fetchone()[0]>=2
            until,owner,status=db.execute('SELECT lease_until,owner,status FROM window_task WHERE run_id=?',
                (run_id,)).fetchone()
            assert until>time.time() and until>before+.7
            assert (owner,status)==('sync-test','running')
            db.execute('UPDATE window_task SET cancel_requested=1 WHERE run_id=?',(run_id,))
    with store.db(write=False) as db:
        assert db.execute('PRAGMA quick_check').fetchone()[0]=='ok'
        assert db.execute('SELECT cancel_requested FROM window_task WHERE run_id=?',(run_id,)).fetchone()[0]==1
    assert heartbeat.process.poll() is not None


def test_heartbeat_rejects_non_wal_database_before_renewing(tmp_path):
    from perfsage.vnext.task_heartbeat import TaskHeartbeat
    workspace,run_id,database=submitted(tmp_path);errors=[]
    before=time.time()+120
    update(database,"UPDATE window_task SET status='running',owner='wal-test',lease_until=? WHERE run_id=?",
           (before,run_id))
    with closing(sqlite3.connect(str(database))) as db:
        assert db.execute('PRAGMA journal_mode=DELETE').fetchone()[0]=='delete'
    with TaskHeartbeat() as heartbeat:
        heartbeat.prepare()
        with pytest.raises(RuntimeError,match='requires WAL journal mode'):
            heartbeat.activate(database,run_id,'wal-test',before,lease_seconds=2,
                interval=.02,retry=.01,lock_wait=.04,on_error=errors.append)
    assert len(errors)==1 and heartbeat.process.poll() is not None
    with closing(sqlite3.connect(str(database))) as db:
        assert db.execute('SELECT lease_until FROM window_task WHERE run_id=?',(run_id,)).fetchone()[0]==before


def test_unconfirmed_heartbeat_never_starts_analysis_and_is_reaped(tmp_path,monkeypatch):
    from perfsage.vnext import mode_execution,task_heartbeat
    workspace,run_id,database=submitted(tmp_path);entered=[];children=[]
    launch=task_heartbeat.subprocess.Popen
    def unresponsive(command,**kwargs):
        command=command[:2]+['-c',
            "import sys,time; print('ready',flush=True); sys.stdin.readline(); time.sleep(.5)"]
        process=launch(command,**kwargs);children.append(process);return process
    monkeypatch.setattr(task_heartbeat.subprocess,'Popen',unresponsive)
    prepare=task_heartbeat.TaskHeartbeat.prepare
    def short_confirmation(self):
        prepare(self)
        monkeypatch.setattr(task_heartbeat,'STARTUP_TIMEOUT_SECONDS',.05)
    monkeypatch.setattr(task_heartbeat.TaskHeartbeat,'prepare',short_confirmation)
    def working(*args,**kwargs):entered.append(True);return {'status':'completed'}
    monkeypatch.setattr(mode_execution,'run_rows',working)
    with pytest.raises(RuntimeError,match='did not confirm first renewal before analysis'):
        tasks.execute_window_task(workspace,run_id,defer_retention=True)
    assert not entered and children[0].poll() is not None
    with closing(sqlite3.connect(str(database))) as db:
        assert db.execute('SELECT status,lease_until FROM window_task WHERE run_id=?',(run_id,)).fetchone()==('failed',0)


@pytest.mark.parametrize('slow_operation',['close','commit'])
def test_heartbeat_slow_database_completion_keeps_live_lease_or_rejects_expiry(
        tmp_path,monkeypatch,slow_operation):
    from perfsage.vnext import task_heartbeat
    workspace,run_id,database=submitted(tmp_path);errors=[]
    launch=task_heartbeat.subprocess.Popen
    # Use real SQLite transactions in the real child. Model a slow WAL close or
    # durable commit after the second renewal, without a BUSY/LOCKED exception.
    bootstrap='''
import sqlite3,time,runpy
connect=sqlite3.connect
renewals=0
class Connection:
    def __init__(self,*args,**kwargs):
        self.db=connect(*args,**kwargs);self.renewed=False
    def __getattr__(self,name):return getattr(self.db,name)
    def execute(self,sql,*args):
        global renewals
        result=self.db.execute(sql,*args)
        if sql.startswith('UPDATE window_task SET lease_until'):
            renewals+=1;self.renewed=True
        return result
    def commit(self):
        self.db.commit()
        if SLOW=='commit' and self.renewed and renewals==2:time.sleep(2.65)
    def close(self):
        self.db.close()
        if SLOW=='close' and self.renewed and renewals>=2:time.sleep(2.65)
sqlite3.connect=Connection
runpy.run_module('perfsage.vnext.task_heartbeat',run_name='__main__')
'''.replace('SLOW',repr(slow_operation))
    def delayed(command,**kwargs):return launch(command[:2]+['-c',bootstrap],**kwargs)
    monkeypatch.setattr(task_heartbeat.subprocess,'Popen',delayed)
    with task_heartbeat.TaskHeartbeat() as heartbeat:
        heartbeat.prepare()
        before=time.time()+2
        update(database,"UPDATE window_task SET status='running',owner='slow-storage',lease_until=? WHERE run_id=?",
               (before,run_id))
        heartbeat.activate(database,run_id,'slow-storage',before,lease_seconds=2,
            interval=.02,retry=.01,lock_wait=.04,on_error=errors.append)
        if slow_operation=='close':
            time.sleep(1)
            assert not errors
            with closing(sqlite3.connect(str(database))) as db:
                until=db.execute('SELECT lease_until FROM window_task WHERE run_id=?',(run_id,)).fetchone()[0]
            assert until>time.time() and until>before+.7
        else:
            deadline=time.monotonic()+5
            while not errors and time.monotonic()<deadline:time.sleep(.01)
            assert len(errors)==1
            assert 'phase=committed' in str(errors[0]) and 'renewals=1 ' in str(errors[0])
            assert 'last_commit_s=' in str(errors[0]) and 'last_lease_remaining_s=-' in str(errors[0])
    assert heartbeat.process.poll() is not None
