"""Task lease IO in a small process independent of the analysis interpreter GIL."""
import json
import logging
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from threading import Event, Thread
from time import time,monotonic

LOG=logging.getLogger(__name__)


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
                         PYTHONPATH=os.pathsep.join(str(path) for path in sys.path))
        self.process=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,text=True,encoding='utf-8',
            env=environment,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        ready=Event();response=[]
        def startup():
            response.append(self.process.stdout.readline().strip());ready.set()
        reader=Thread(target=startup,name='task-heartbeat-startup',daemon=True)
        reader.start()
        if not ready.wait(10) or response!=['ready']:
            raise RuntimeError('task heartbeat process could not start')

    def activate(self,catalog,run_id,owner,until,*,lease_seconds,interval,retry,lock_wait,on_error):
        self.process.stdin.write(json.dumps(dict(database=str(catalog),run_id=run_id,owner=owner,
            until=until,lease_seconds=lease_seconds,interval=interval,retry=retry,lock_wait=lock_wait))+'\n')
        self.process.stdin.flush()
        def monitor():
            try:
                for line in self.process.stdout:
                    message=json.loads(line)
                    if message.get('event')=='delayed':
                        try:LOG.warning('window_task lease_renewal_delayed run_id=%s remaining_s=%.3f error_type=%s',
                            run_id,message['remaining'],message['type'])
                        except Exception:pass
                        continue
                    error_class=getattr(sqlite3,message['type'],RuntimeError)
                    if not isinstance(error_class,type) or not issubclass(error_class,Exception):error_class=RuntimeError
                    on_error(error_class(message['reason']))
                    return
                code=self.process.wait()
                if code and not self.stopping.is_set():
                    on_error(RuntimeError('task heartbeat process exited with code %s'%code))
            except Exception as error:
                if not self.stopping.is_set():on_error(error)
        self.reader=Thread(target=monitor,name='task-heartbeat-monitor',daemon=True)
        self.reader.start()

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
    def __exit__(self,*exc):self.close()


def _serve():
    # No native library, analysis engine, frozen payload or application container.
    from .catalog import Catalog,is_database_contention
    print('ready',flush=True)
    line=sys.stdin.readline()
    if not line:return
    control=json.loads(line)
    from . import catalog as catalog_module
    catalog_module.LOCK_WAIT_SECONDS=control['lock_wait']
    catalog=Catalog(Path(control['database']))
    stopped=Event()
    def parent_control():
        os.read(sys.stdin.fileno(),1)
        stopped.set()
    Thread(target=parent_control,name='task-heartbeat-parent',daemon=True).start()
    until=control['until'];delay=control['interval'];last_warning=None
    while not stopped.wait(delay):
        try:
            if time()>=until:raise RuntimeError('task lease expired during heartbeat')
            with catalog.db() as db:
                if stopped.is_set():return
                now=time()
                row=db.execute('SELECT cancel_requested,owner,status,lease_until FROM window_task WHERE run_id=?',
                    (control['run_id'],)).fetchone()
                if row is None:raise ValueError('unknown window task')
                cancelled,owner,state,observed_until=row
                if cancelled or owner!=control['owner'] or state!='running':return
                if observed_until<=now:raise RuntimeError('task lease expired during heartbeat')
                renewed_until=now+control['lease_seconds']
                changed=db.execute("UPDATE window_task SET lease_until=? WHERE run_id=? AND owner=? "
                    "AND status='running' AND cancel_requested=0 AND lease_until>?",
                    (renewed_until,control['run_id'],control['owner'],now)).rowcount
                if changed!=1:raise RuntimeError('task lease superseded or cancelled during heartbeat')
            until=renewed_until;delay=control['interval']
        except Exception as error:
            remaining=until-time()
            if not is_database_contention(error) or remaining<=0:
                print(json.dumps(dict(type=type(error).__name__,reason=str(error))),flush=True)
                return
            now=monotonic()
            if last_warning is None or now-last_warning>=5:
                print(json.dumps(dict(event='delayed',type=type(error).__name__,remaining=remaining)),flush=True)
                last_warning=now
            delay=min(control['retry'],remaining)


if __name__=='__main__':_serve()
