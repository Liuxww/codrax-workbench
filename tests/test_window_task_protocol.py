import json
from concurrent.futures import ThreadPoolExecutor
import pytest
from perfsage.vnext import window_tasks as tasks
from perfsage.vnext.engine import _configuration


def request(tmp_path):
    trace=tmp_path/'synthetic.ftrace'
    trace.write_text('# synthetic input',encoding='utf-8')
    return [dict(trace=str(trace),application_name='app',start_ms=1,end_ms=2)]


def test_submission_idempotence_is_concurrent_and_configuration_frozen(tmp_path):
    rows=request(tmp_path);workspace=tmp_path/'tasks'
    def submit(_):return tasks.submit_window_task(workspace,'request',rows,kind='fence-gap',configuration={})
    with ThreadPoolExecutor(2) as pool:results=list(pool.map(submit,range(2)))
    assert results[0]['run_id']==results[1]['run_id']
    with pytest.raises(ValueError,match='idempotency conflict'):
        tasks.submit_window_task(workspace,'request',rows,kind='fence-gap',configuration={'workers':3})






def test_changed_input_fails_instead_of_reusing_result(tmp_path):
    rows=request(tmp_path);workspace=tmp_path/'tasks'
    task=tasks.submit_window_task(workspace,'request',rows,kind='fence-gap',configuration={})
    from pathlib import Path
    Path(rows[0]['trace']).write_text('changed',encoding='utf-8')
    with pytest.raises(ValueError,match='input content changed'):
        tasks.execute_window_task(workspace,task['run_id'])
    assert tasks.window_task_status(workspace,task['run_id'])['status']=='failed'






def test_publication_gate_serializes_same_task_not_other_tasks(tmp_path):
    import threading
    from perfsage.vnext.task_publication import PublicationGate
    gate=PublicationGate(tmp_path,'one');entered=threading.Event();started=threading.Event()
    def enter():
        started.set()
        with PublicationGate(tmp_path,'one').hold():entered.set()
    with gate.hold():
        with gate.hold():pass  # same caller can nest publication sections
        thread=threading.Thread(target=enter);thread.start()
        assert started.wait(1)
        assert not entered.wait(.1)
        with PublicationGate(tmp_path,'two').hold():pass
    thread.join(2)
    assert entered.is_set() and not thread.is_alive()


