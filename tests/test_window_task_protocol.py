import json
from concurrent.futures import ThreadPoolExecutor
import pytest
from perfsage.vnext import window_tasks as tasks
from perfsage.vnext import window_analysis as windows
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


def test_cancel_resume_and_completed_execution_is_not_repeated(tmp_path,monkeypatch):
    rows=request(tmp_path);workspace=tmp_path/'tasks';calls=[]
    task=tasks.submit_window_task(workspace,'request',rows,kind='fence-gap',configuration={})
    run_id=task['run_id']
    assert tasks.cancel_window_task(workspace,run_id)['status']=='cancelled'
    assert tasks.execute_window_task(workspace,run_id)['status']=='cancelled'
    def execute(rows,run,**options):
        calls.append(options)
        assert options['analysis_config']=={}
        options['on_batch'](rows[0]['trace'],[dict(window=rows[0],status='analyzed')])
        (run/'result.json').write_text(json.dumps(dict(status='completed')),encoding='utf-8')
        (run/'report.html').write_text('synthetic report',encoding='utf-8')
    monkeypatch.setattr(windows,'run_window_rows',execute)
    assert tasks.execute_window_task(workspace,run_id,resume=True)['status']=='completed'
    tasks.execute_window_task(workspace,run_id)
    assert len(calls)==1
    status=tasks.window_task_status(workspace,run_id,artifact_base_url='https://example.test/artifacts')
    assert status['artifacts']['report.html'].startswith('https://example.test/artifacts/')


@pytest.mark.parametrize('defer',[False,True])
def test_retention_waits_for_owner_commit_and_host_can_defer(tmp_path,monkeypatch,defer):
    from perfsage.result_retention import clean_completed_run
    rows=request(tmp_path);workspace=tmp_path/'tasks'
    task=tasks.submit_window_task(workspace,'retention',rows,kind='fence-gap',configuration={})
    def execute(rows,run,**options):
        (run/'result.json').write_text('{"status":"completed"}')
        (run/'report.html').write_text('synthetic report')
        cache=run/'compact-indices';cache.mkdir();(cache/'index.psidx').write_bytes(b'facts')
        checkpoint=run/'checkpoint-source.json';checkpoint.write_text('{}')
        assert clean_completed_run(run,'completed') is None
        assert checkpoint.exists()
    monkeypatch.setattr(windows,'run_window_rows',execute)
    assert tasks.execute_window_task(workspace,task['run_id'],defer_retention=defer)['status']=='completed'
    run=workspace/task['run_id']
    assert (run/'compact-indices').exists() is defer
    assert (run/'checkpoint-source.json').exists() is defer


def test_changed_input_fails_instead_of_reusing_result(tmp_path):
    rows=request(tmp_path);workspace=tmp_path/'tasks'
    task=tasks.submit_window_task(workspace,'request',rows,kind='fence-gap',configuration={})
    from pathlib import Path
    Path(rows[0]['trace']).write_text('changed',encoding='utf-8')
    with pytest.raises(ValueError,match='input content changed'):
        tasks.execute_window_task(workspace,task['run_id'])
    assert tasks.window_task_status(workspace,task['run_id'])['status']=='failed'


def test_partial_source_failure_and_resume_only_queries_missing_source(tmp_path,monkeypatch):
    rows=request(tmp_path)
    second=tmp_path/'second.ftrace';second.write_text('synthetic',encoding='utf-8')
    rows.append(dict(rows[0],row=2,trace=str(second)))
    batches={};calls=[];fallback=[]
    def analyze(path,batch,*args):
        calls.append(path)
        if path==str(second) and len(calls)<=2:raise RuntimeError('synthetic worker failure')
        return [dict(window=w,status='analyzed') for w in batch]
    monkeypatch.setattr(windows,'_analyze_one_trace',analyze)
    from perfsage.vnext import window_fallback,window_report
    monkeypatch.setattr(window_fallback,'apply_fallbacks',lambda result,*a,**kw:fallback.extend(result))
    monkeypatch.setattr(window_report,'render_fence_window_report',lambda result:'synthetic')
    def commit(path,batch):batches[path]=[r for r in batch if r['status']=='analyzed']
    config=_configuration(None)
    windows.run_window_rows(rows,tmp_path/'run',kind='fence-gap',analysis_config=config,
        on_batch=commit,allow_partial=True,trace_workers=1)
    result=json.loads((tmp_path/'run/result.json').read_text(encoding='utf-8'))
    assert result['status']=='partial' and len(result['windows'])==2
    fallback.clear()
    windows.run_window_rows(rows,tmp_path/'run',kind='fence-gap',analysis_config=config,
        completed_batches=batches,on_batch=commit,allow_partial=True,trace_workers=1)
    assert calls.count(rows[0]['trace'])==1 and calls.count(str(second))==2
    assert len(fallback)==1


def test_checkpoint_and_publication_do_not_hold_catalog_writer(tmp_path,monkeypatch):
    import sqlite3
    from pathlib import Path
    workspace=tmp_path/'tasks'
    task=tasks.submit_window_task(workspace,'request',request(tmp_path),kind='fence-gap',configuration={})
    writes=[]
    original=tasks.atomic_text
    def independent_write():
        with sqlite3.connect(str(workspace/'catalog.sqlite'),timeout=.1) as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute("UPDATE window_task SET lease_until=lease_until WHERE run_id=?",(task['run_id'],))
        writes.append('ok')
    def write(path,text):
        independent_write()
        return original(path,text)
    monkeypatch.setattr(tasks,'atomic_text',write)
    def execute(rows,run,**options):
        options['on_batch'](rows[0]['trace'],[dict(window=rows[0],status='analyzed')])
        with options['publication_guard']():
            independent_write()
            original(run/'result.json',json.dumps(dict(status='completed')))
    monkeypatch.setattr(windows,'run_window_rows',execute)
    assert tasks.execute_window_task(workspace,task['run_id'])['status']=='completed'
    assert len(writes)>=2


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


def test_cancel_waits_for_same_task_publication_without_holding_sqlite(tmp_path,monkeypatch):
    import sqlite3
    import threading
    workspace=tmp_path/'tasks'
    task=tasks.submit_window_task(workspace,'request',request(tmp_path),kind='fence-gap',configuration={})
    requested=threading.Event();cancelled=threading.Event();errors=[]
    def cancel():
        requested.set()
        try:tasks.cancel_window_task(workspace,task['run_id'])
        except Exception as exc:errors.append(exc)
        finally:cancelled.set()
    def execute(rows,run,**options):
        with options['publication_guard']():
            thread=threading.Thread(target=cancel);thread.start()
            assert requested.wait(1) and not cancelled.wait(.1)
            # Waiting for the per-task gate must not reserve the database writer.
            with sqlite3.connect(str(workspace/'catalog.sqlite'),timeout=.1) as db:
                db.execute('BEGIN IMMEDIATE')
            (run/'result.json').write_text(json.dumps(dict(status='completed')),encoding='utf-8')
        thread.join(2)
        assert cancelled.is_set() and not errors
        with pytest.raises(RuntimeError,match='cancelled'):
            with options['publication_guard']():pytest.fail('published after cancellation')
    monkeypatch.setattr(windows,'run_window_rows',execute)
    assert tasks.execute_window_task(workspace,task['run_id'])['status']=='cancelled'
