import json
from concurrent.futures import ThreadPoolExecutor
import pytest
from perfsage.vnext import window_tasks as tasks
from perfsage.vnext.engine import _configuration


@pytest.mark.parametrize('kind,result,expected',[
    ('startup',dict(status='PARTIAL',execution_status='succeeded',errors=[]),'completed'),
    ('startup',dict(status='PARTIAL',execution_status='partial',errors=[]),'partial'),
    ('startup',dict(status='PARTIAL',execution_status='succeeded',errors=[{'error':'scope_unavailable'}]),'partial'),
    ('startup',dict(status='PARTIAL',errors=[]),'partial'),
    ('startup',dict(status='FAIL',execution_status='succeeded',errors=[]),'failed'),
    ('startup',dict(status='CANCELLED',execution_status='succeeded',errors=[]),'cancelled'),
    ('trace',dict(status='partial',execution_status='succeeded'),'partial'),
    ('fence-gap',dict(status='partial',execution_status='succeeded'),'partial'),
])
def test_execution_completion_does_not_promote_explanation_quality(kind,result,expected):
    before=json.dumps(result,sort_keys=True)
    assert tasks._terminal_status(result,kind)==expected
    assert json.dumps(result,sort_keys=True)==before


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






def test_changed_input_does_not_block_task_dispatch(tmp_path,monkeypatch):
    rows=request(tmp_path);workspace=tmp_path/'tasks'
    task=tasks.submit_window_task(workspace,'request',rows,kind='fence-gap',configuration={})
    from pathlib import Path
    Path(rows[0]['trace']).write_text('changed',encoding='utf-8')
    from perfsage.vnext import mode_execution
    seen=[]
    def run_rows(rows,*args,**kwargs):
        seen.append(Path(rows[0]['trace']).read_text(encoding='utf8'))
        return dict(status='succeeded')
    monkeypatch.setattr(mode_execution,'run_rows',run_rows)
    tasks.execute_window_task(workspace,task['run_id'],defer_retention=True)
    assert seen==['changed']
    assert tasks.window_task_status(workspace,task['run_id'])['status']=='completed'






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


