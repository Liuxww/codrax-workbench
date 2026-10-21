"""Event logging is advisory; checkpoints and terminal state remain reliable."""
import json
from pathlib import Path

import pytest

from perfsage.vnext import run_store


def test_event_success_keeps_compact_record_and_reports_success(tmp_path):
    assert run_store.append_event(tmp_path, phase='native_progress', completed=3) is True
    lines=(tmp_path/'events.jsonl').read_text(encoding='utf-8').splitlines()
    assert len(lines)==1
    record=json.loads(lines[0])
    assert record['phase']=='native_progress' and record['completed']==3
    assert record['timestamp'] and record['engine']


def test_real_event_path_io_failure_is_noncritical_and_diagnostic_is_bounded(tmp_path,caplog):
    (tmp_path/'events.jsonl').mkdir()
    secret='PRIVATE_PAYLOAD_'+'x'*100000
    assert run_store.append_event(tmp_path, phase='progress', private_value=secret) is False
    assert caplog.records
    assert secret not in caplog.text and 'PRIVATE_PAYLOAD_' not in caplog.text
    assert len(caplog.text)<4096


@pytest.mark.parametrize('kind',['unsupported','circular'])
def test_unserializable_event_does_not_fail_analysis_or_log_payload(tmp_path,caplog,kind):
    payload={'phase':'progress','private_value':'PRIVATE_PAYLOAD'}
    payload['value']=object() if kind=='unsupported' else payload
    assert run_store.append_event(tmp_path, **payload) is False
    assert 'PRIVATE_PAYLOAD' not in caplog.text
    assert len(caplog.text)<4096


def test_programming_error_is_not_hidden_by_event_io_policy(tmp_path,monkeypatch):
    original=Path.open
    def broken(path,*args,**kwargs):
        if path.name=='events.jsonl':raise RuntimeError('unexpected programmer failure')
        return original(path,*args,**kwargs)
    monkeypatch.setattr(Path,'open',broken)
    with pytest.raises(RuntimeError,match='programmer failure'):
        run_store.append_event(tmp_path,phase='progress')


def test_event_failure_cannot_erase_checkpoint_or_completed_task(tmp_path,monkeypatch):
    from perfsage.vnext import mode_execution,window_tasks
    trace=tmp_path/'controlled.ftrace';trace.write_text('# orchestration fixture\n',encoding='utf-8')
    workspace=tmp_path/'tasks'
    task=window_tasks.submit_window_task(workspace,'event-io',[
        dict(trace=str(trace),application_name='controlled',start_ms=1,end_ms=2)],
        kind='fence-gap',configuration={'workers':1})
    run=workspace/task['run_id'];run.mkdir(exist_ok=True)
    (run/'events.jsonl').mkdir()
    def working(rows,run,*,on_batch,publication_guard,**kwargs):
        assert run_store.append_event(run,phase='native_progress') is False
        on_batch(rows[0]['trace'],[dict(window={'row':rows[0]['row']},status='completed')])
        with publication_guard():pass
        return {'status':'completed'}
    monkeypatch.setattr(mode_execution,'run_rows',working)
    result=window_tasks.execute_window_task(workspace,task['run_id'],defer_retention=True)
    assert result['status']=='completed'
    checkpoint=json.loads((run/('checkpoint-'+window_tasks.stable_id('source',str(trace.resolve()))+'.json')).read_text(encoding='utf-8'))
    assert checkpoint[0]['status']=='completed'
    with window_tasks._catalog(workspace).db(write=False) as db:
        assert db.execute('SELECT status,lease_until FROM window_task WHERE run_id=?',
                          (task['run_id'],)).fetchone()==('completed',0)
