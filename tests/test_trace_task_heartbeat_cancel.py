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


@pytest.mark.parametrize('failure', ['heartbeat', 'owner'])
def test_trace_native_checkpoint_observes_lost_authority_before_commit(tmp_path, monkeypatch, failure):
    trace = tmp_path / 'trace.ftrace'
    trace.write_bytes(FACT_TRACE.read_bytes())
    workspace = tmp_path / 'tasks'
    task = tasks.submit_trace_task(workspace, 'trace-authority', [str(trace)], configuration=_config())
    database = workspace / 'catalog.sqlite'
    children, observed = [], []
    prepare = TaskHeartbeat.prepare
    def track(self):
        prepare(self)
        children.append(self.process)
    monkeypatch.setattr(TaskHeartbeat, 'prepare', track)
    execute = native_unit.execute_checkpoint
    def controlled(request, write, *, cancelled, on_stream=None):
        injected = [False]
        def writing(chunk):
            if not injected[0]:
                injected[0] = True
                if failure == 'heartbeat':
                    children[0].terminate()
                    children[0].wait(timeout=3)
                else:
                    with closing(sqlite3.connect(str(database))) as db:
                        with db:
                            db.execute('UPDATE window_task SET owner=? WHERE run_id=?', ('replacement', task['run_id']))
                deadline = time.monotonic() + 2
                while time.monotonic() < deadline:
                    try:
                        if cancelled():
                            observed.append('owner')
                            break
                    except RuntimeError as error:
                        observed.append(str(error))
                        break
                    time.sleep(.01)
            write(chunk)
        return execute(request, writing, cancelled=cancelled, on_stream=on_stream)
    monkeypatch.setattr(native_unit, 'execute_checkpoint', controlled)
    if failure == 'heartbeat':
        with pytest.raises(RuntimeError):
            tasks.execute_window_task(workspace, task['run_id'], defer_retention=True)
    else:
        result = tasks.execute_window_task(workspace, task['run_id'], defer_retention=True)
        assert result['status'] != 'completed'
    assert observed, 'Trace producer did not see task authority loss before its publication guard'
    run = workspace / 'e' / task['run_id']
    assert not list((run / 'native-unit-checkpoints').glob('*.reference.json'))
    with PublicationGate(run.parent, run.name, filename='native-execution.lock').hold(timeout_seconds=.1):
        pass
    assert children and all(child.poll() is not None for child in children)
    with closing(sqlite3.connect(str(database))) as db:
        owner, status = db.execute('SELECT owner,status FROM window_task WHERE run_id=?', (task['run_id'],)).fetchone()
    if failure == 'owner':
        assert owner == 'replacement' and status == 'running'
    else:
        assert status == 'failed'
