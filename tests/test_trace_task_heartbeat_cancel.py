"""Task authority reaches a real Trace producer before checkpoint publication."""
from contextlib import closing
import sqlite3
import time

import pytest

from perfsage import native_unit
from perfsage.vnext import window_tasks as tasks
from perfsage.vnext.task_heartbeat import TaskHeartbeat
from perfsage.vnext.task_publication import PublicationGate
from test_native_parallel_1_sources_scopes import _config, FACT_TRACE


@pytest.mark.parametrize('failure', ['heartbeat', 'heartbeat_delayed_monitor', 'owner', 'expiry'])
def test_trace_native_checkpoint_observes_lost_authority_before_commit(tmp_path, monkeypatch, failure):
    trace = tmp_path / 'trace.ftrace'
    trace.write_bytes(FACT_TRACE.read_bytes())
    workspace = tmp_path / 'tasks'
    task = tasks.submit_trace_task(workspace, 'trace-authority', [str(trace)], configuration=_config())
    database = workspace / 'window-tasks.sqlite'
    children, observed = [], []
    prepare = TaskHeartbeat.prepare
    def track(self):
        prepare(self)
        children.append(self.process)
    monkeypatch.setattr(TaskHeartbeat, 'prepare', track)
    if failure == 'heartbeat_delayed_monitor':
        activate = TaskHeartbeat.activate
        def delayed_monitor(self, *args, **kwargs):
            # The observer thread may run after the producer's next control read.
            # Process exit must fence publication independently of that callback.
            kwargs['on_error'] = lambda error: None
            return activate(self, *args, **kwargs)
        monkeypatch.setattr(TaskHeartbeat, 'activate', delayed_monitor)
    execute = native_unit.execute
    def controlled(request, *, cancelled, **options):
        outcome = execute(request, cancelled=cancelled, **options)
        if failure.startswith('heartbeat'):
            children[0].terminate()
            children[0].wait(timeout=3)
        else:
            with closing(sqlite3.connect(str(database))) as db:
                with db:
                    if failure == 'expiry':
                        db.execute('UPDATE window_task SET lease_until=0 WHERE run_id=?', (task['run_id'],))
                    else:
                        db.execute('UPDATE window_task SET owner=? WHERE run_id=?', ('replacement', task['run_id']))
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            try:
                if cancelled():
                    observed.append('owner')
                    break
            except (RuntimeError,sqlite3.OperationalError) as error:
                if isinstance(error,sqlite3.OperationalError):
                    assert failure.startswith('heartbeat') and children[0].poll() is not None
                    assert str(error)=='disk I/O error'
                observed.append(str(error))
                break
            time.sleep(.01)
        return outcome
    monkeypatch.setattr(native_unit, 'execute', controlled)
    if failure.startswith('heartbeat'):
        # Killing a WAL writer on Windows can surface its original SQLite IO
        # failure before the process observer reports authority loss. Both
        # paths must fail closed, reap the child and leave no published rows.
        with pytest.raises((RuntimeError,sqlite3.OperationalError)) as caught:
            tasks.execute_window_task(workspace, task['run_id'], defer_retention=True)
        if isinstance(caught.value,sqlite3.OperationalError):
            assert children[0].poll() is not None and str(caught.value)=='disk I/O error'
    elif failure == 'expiry':
        from perfsage.vnext.task_heartbeat import LeaseExpired
        with pytest.raises(LeaseExpired):
            tasks.execute_window_task(workspace, task['run_id'], defer_retention=True)
    else:
        result = tasks.execute_window_task(workspace, task['run_id'], defer_retention=True)
        assert result['status'] != 'completed'
    assert observed, 'Trace producer did not see task authority loss before its publication guard'
    run = workspace / 'e' / task['run_id']
    assert not list((run / 'native-unit-checkpoints').glob('*.reference.json'))
    for completed in (run / 'completed-frames').glob('*.sqlite'):
        with closing(sqlite3.connect(str(completed))) as db:
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            for table in ('completed_unit', 'frame_result'):
                if table in tables:
                    assert db.execute('SELECT COUNT(*) FROM ' + table).fetchone()[0] == 0
    with PublicationGate(run.parent, run.name, filename='native-execution.lock').hold(timeout_seconds=.1):
        pass
    for lock in (run/'completed-frames').glob('*.lock'):
        with PublicationGate(run,'completed-frames',filename=lock.name).hold(timeout_seconds=.1):
            pass
    assert children and all(child.poll() is not None for child in children)
    with closing(sqlite3.connect(str(database))) as db:
        owner, status = db.execute('SELECT owner,status FROM window_task WHERE run_id=?', (task['run_id'],)).fetchone()
    if failure == 'owner':
        assert owner == 'replacement' and status == 'running'
    else:
        assert status == 'failed'


def test_healthy_heartbeat_does_not_hide_catalog_read_error(tmp_path, monkeypatch):
    trace = tmp_path / 'trace.ftrace'
    trace.write_bytes(FACT_TRACE.read_bytes())
    workspace = tmp_path / 'tasks'
    task = tasks.submit_trace_task(workspace, 'trace-catalog-error', [str(trace)], configuration=_config())
    primary = sqlite3.OperationalError('controlled catalog read failure')
    def failed_read(db, run_id):
        raise primary
    monkeypatch.setattr(tasks, '_task_lease_control', failed_read)
    with pytest.raises(sqlite3.OperationalError) as caught:
        tasks.execute_window_task(workspace, task['run_id'], defer_retention=True)
    assert caught.value is primary
    with closing(sqlite3.connect(str(workspace / 'window-tasks.sqlite'))) as db:
        assert db.execute('SELECT status FROM window_task WHERE run_id=?', (task['run_id'],)).fetchone()[0] == 'failed'
