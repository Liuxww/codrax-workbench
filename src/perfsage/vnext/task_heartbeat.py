"""Task lease IO in a small process independent of the analysis interpreter GIL."""
import json
import logging
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from ..failure_diagnostics import preserve_failure
from contextlib import closing
from threading import Event, Thread
from time import time,monotonic

LOG=logging.getLogger(__name__)
STARTUP_TIMEOUT_SECONDS=10


class TaskHeartbeat:
    """Own one child and its pipes; transfer only task control, never Trace data."""
    def __init__(self):
        self.process=None
        self.stopping=Event()
        self.reader=None
        self.closed=False

    def prepare(self):
        # Start before claiming the lease: interpreter startup consumes no lease.
        # The Windows venv executable may be a launcher with another child;
        # own the actual interpreter so termination cannot leave a renewer.
        executable=getattr(sys,'_base_executable',None) if os.name=='nt' else None
        command=[executable or sys.executable,'-B','-m',__name__]
        environment=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',
                         PYTHONPATH=os.pathsep.join([str(Path(__file__).resolve().parents[2])]+
                                                  [str(path) for path in sys.path]))
        self.process=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,text=True,encoding='utf-8',
            env=environment,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        ready=Event();response=[]
        def startup():
            response.append(self.process.stdout.readline().strip());ready.set()
        reader=Thread(target=startup,name='task-heartbeat-startup',daemon=True)
        reader.start()
        if not ready.wait(STARTUP_TIMEOUT_SECONDS) or response!=['ready']:
            raise RuntimeError('task heartbeat process could not start')

    def activate(self,catalog,run_id,owner,until,*,lease_seconds,interval,retry,lock_wait,on_error):
        self.process.stdin.write(json.dumps(dict(database=str(catalog),run_id=run_id,owner=owner,
            until=until,lease_seconds=lease_seconds,interval=interval,retry=retry,lock_wait=lock_wait))+'\n')
        self.process.stdin.flush()
        confirmed=Event();failures=[]
        def failed(error):
            failures.append(error)
            try:on_error(error)
            finally:confirmed.set()
        def monitor():
            try:
                for line in self.process.stdout:
                    message=json.loads(line)
                    if message.get('event') in ('activated','inactive'):
                        if message.get('run_id')!=run_id:
                            raise RuntimeError('task heartbeat confirmed a different task')
                        confirmed.set()
                        continue
                    if message.get('event')=='delayed':
                        try:LOG.warning('window_task lease_renewal_delayed run_id=%s remaining_s=%.3f error_type=%s',
                            run_id,message['remaining'],message['type'])
                        except Exception:pass
                        continue
                    error_class=getattr(sqlite3,message['type'],RuntimeError)
                    if not isinstance(error_class,type) or not issubclass(error_class,Exception):error_class=RuntimeError
                    context=message.get('context') or {}
                    details=' '.join('%s=%s'%(key,value) for key,value in context.items())
                    failed(error_class(message['reason']+(' ['+details+']' if details else '')))
                    return
                code=self.process.wait()
                if not self.stopping.is_set():
                    if code:failed(RuntimeError('task heartbeat process exited with code %s'%code))
                    elif not confirmed.is_set():failed(RuntimeError('task heartbeat exited before first renewal'))
            except Exception as error:
                if not self.stopping.is_set():failed(error)
        self.reader=Thread(target=monitor,name='task-heartbeat-monitor',daemon=True)
        self.reader.start()
        if not confirmed.wait(min(STARTUP_TIMEOUT_SECONDS,max(0,until-time()))):
            error=RuntimeError('task heartbeat did not confirm first renewal before analysis')
            failed(error)
            raise error
        if failures:raise failures[0]

    def check(self):
        """Observe a crashed child without waiting for the pipe-reader thread."""
        if self.process is None:raise RuntimeError('task heartbeat process was not prepared')
        code=self.process.poll()
        # A confirmed inactive owner exits normally; the catalog still decides
        # cancellation/supersession in that case, as in the monitor callback.
        if code not in (None,0):
            raise RuntimeError('task heartbeat process exited with code %s'%code)

    def close(self):
        if self.closed:return
        self.closed=True
        self.stopping.set()
        if self.process is None:return
        try:
            try:
                self.process.stdin.close()  # EOF stops renewal, including parent exit.
            except OSError:pass
            try:self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.terminate();self.process.wait(timeout=5)
            if self.reader is not None:self.reader.join(timeout=1)
        finally:
            self.process.stdout.close()

    def __enter__(self):return self
    def __exit__(self,kind,error,traceback):
        with preserve_failure(error,'task_heartbeat_context_close'):self.close()


def _serve():
    # No native library, analysis engine, frozen payload or application container.
    print('ready',flush=True)
    line=sys.stdin.readline()
    if not line:return
    control=json.loads(line)
    stopped=Event()
    def parent_control():
        os.read(sys.stdin.fileno(),1)
        stopped.set()
    Thread(target=parent_control,name='task-heartbeat-parent',daemon=True).start()
    # The claiming parent already initialized this database. Keep one connection
    # for this lease: closing each renewal may run SQLite's last-connection WAL
    # checkpoint. Analysis/catalog writers retain their normal checkpoint policy.
    try:
        with closing(sqlite3.connect(control['database'],isolation_level=None)) as db:
            if db.execute('PRAGMA journal_mode').fetchone()[0].lower()!='wal':
                raise RuntimeError('task heartbeat requires WAL journal mode')
            # Only renewal deadlines may be lost on a host crash (earlier expiry).
            # Claims, cancellation and terminal state keep their durable writers.
            # NORMAL avoids the per-commit WAL sync; never use this for other data.
            db.execute('PRAGMA synchronous=NORMAL')
            db.execute('PRAGMA wal_autocheckpoint=0')
            _renew(control,stopped,db)
    except Exception as error:
        print(json.dumps(dict(type=type(error).__name__,reason=str(error))),flush=True)


def _renew(control,stopped,db):
    from .catalog import is_database_contention
    until=control['until'];delay=0;last_warning=None
    started=monotonic();wall_started=time();expected_wake=started
    renewals=0;last_renewal=started;contention_retries=0
    previous={}
    while not stopped.wait(delay):
        attempt_started=monotonic();wake_lag=max(0,attempt_started-expected_wake)
        phase='before_database';database_wait=0.
        try:
            if time()>=until:raise RuntimeError('task lease expired during heartbeat')
            phase='database_wait'
            db.execute('PRAGMA busy_timeout='+str(int(min(.1,control['lock_wait'],max(0,until-time()))*1000)))
            db.execute('BEGIN IMMEDIATE')
            database_wait=monotonic()-attempt_started;phase='lease_check'
            if stopped.is_set():db.rollback();return
            row=db.execute('SELECT cancel_requested,owner,status,lease_until FROM window_task WHERE run_id=?',
                (control['run_id'],)).fetchone()
            if row is None:raise ValueError('unknown window task')
            cancelled,owner,state,observed_until=row
            if cancelled or owner!=control['owner'] or state!='running':
                db.rollback()
                print(json.dumps(dict(event='inactive',run_id=control['run_id'])),flush=True)
                return
            now=time()
            if observed_until<=now:raise RuntimeError('task lease expired during heartbeat')
            renewed_until=now+control['lease_seconds']
            phase='update';update_started=monotonic()
            changed=db.execute("UPDATE window_task SET lease_until=? WHERE run_id=? AND owner=? "
                "AND status='running' AND cancel_requested=0 AND lease_until>?",
                (renewed_until,control['run_id'],control['owner'],now)).rowcount
            if changed!=1:raise RuntimeError('task lease superseded or cancelled during heartbeat')
            update_seconds=monotonic()-update_started
            phase='commit';commit_started=monotonic()
            db.commit()
            previous=dict(last_database_wait_s=round(database_wait,3),last_update_s=round(update_seconds,3),
                last_commit_s=round(monotonic()-commit_started,3),
                last_transaction_s=round(monotonic()-attempt_started,3),
                last_lease_remaining_s=round(renewed_until-time(),3))
            phase='committed'
            if time()>=renewed_until:raise RuntimeError('task lease expired during heartbeat')
            until=renewed_until;delay=control['interval']
            renewals+=1;last_renewal=monotonic()
            if renewals==1:
                print(json.dumps(dict(event='activated',run_id=control['run_id'])),flush=True)
        except Exception as error:
            if db.in_transaction:db.rollback()
            remaining=until-time()
            if not is_database_contention(error) or remaining<=0:
                now=monotonic()
                context=dict(phase=phase,renewals=renewals,contention_retries=contention_retries,
                    elapsed_s=round(now-started,3),since_renewal_s=round(now-last_renewal,3),
                    wake_lag_s=round(wake_lag,3),
                    database_wait_s=round(now-attempt_started if phase=='database_wait' else database_wait,3),
                    clock_shift_s=round((time()-wall_started)-(now-started),3),remaining_s=round(remaining,3))
                context.update(previous)
                print(json.dumps(dict(type=type(error).__name__,reason=str(error),context=context)),flush=True)
                return
            contention_retries+=1
            now=monotonic()
            if last_warning is None or now-last_warning>=5:
                print(json.dumps(dict(event='delayed',type=type(error).__name__,remaining=remaining)),flush=True)
                last_warning=now
            delay=min(control['retry'],remaining)
        expected_wake=monotonic()+delay


if __name__=='__main__':_serve()
