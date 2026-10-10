import json
from concurrent.futures import CancelledError
from pathlib import Path
import pytest
from perfsage import startup_pipeline as pipeline
from perfsage.startup_checkpoint import encode_decision,decode_decision,startup_identity
from perfsage.startup_analysis import describe_startup,analyze_startups
from test_startup_analysis import row,facts


def test_checkpoint_replay_preserves_aggregation():
    decisions=[describe_startup(row(),facts(40000)),
               describe_startup(row('baseline'),facts(20000))]
    restored=[decode_decision(json.loads(json.dumps(encode_decision(item)))) for item in decisions]
    assert json.dumps(analyze_startups(decisions),sort_keys=True)==json.dumps(analyze_startups(restored),sort_keys=True)


def test_success_replayed_failure_retried(monkeypatch,tmp_path):
    records=[dict(trace_path=str(tmp_path/'trace'),startup_id=name) for name in ('done','retry')]
    completed={startup_identity(records[0]):dict(startup_id='done')}
    calls=[];commits=[]
    def describe(record,facts):
        calls.append(record['startup_id'])
        return dict(startup_id=record['startup_id'])
    monkeypatch.setattr(pipeline,'describe_startup',describe)
    output=list(pipeline._describe_records(records,{str((tmp_path/'trace').resolve()):{}},1,
        completed_records=completed,on_record=lambda r,d:commits.append(r['startup_id'])))
    assert calls==commits==['retry']
    assert [item['startup_id'] for _,item,_ in output]==['done','retry']


def test_cancel_between_instances_retains_only_finished_checkpoint(monkeypatch,tmp_path):
    records=[dict(trace_path=str(tmp_path/'trace'),startup_id=name) for name in ('one','two')]
    completed=[];cancel=[False]
    monkeypatch.setattr(pipeline,'describe_startup',lambda r,f:r)
    def commit(record,decision):
        completed.append(record['startup_id']);cancel[0]=True
    with pytest.raises(CancelledError):
        list(pipeline._describe_records(records,{str((tmp_path/'trace').resolve()):{}},1,
            on_record=commit,cancelled=lambda:cancel[0]))
    assert completed==['one']


def test_task_retries_after_crash_with_checkpoint(tmp_path,monkeypatch):
    from perfsage.vnext import window_tasks as tasks,startup_windows
    from test_window_task_protocol import request
    rows=request(tmp_path);workspace=tmp_path/'tasks'
    task=tasks.submit_window_task(workspace,'startup',rows,kind='startup',configuration={})
    record=dict(side='target',startup_id='one',trace_id='a')
    decision=dict(record,features={('response','main',('work',)):dict(count=1)})
    attempts=[]
    def execute(rows,run,**options):
        attempts.append(options['completed_records'])
        if len(attempts)==1:
            options['on_record'](record,decision)
            raise RuntimeError('crash after first success')
        assert options['completed_records'][startup_identity(record)]==decision
        with options['publication_guard']():
            (run/'result.json').write_text(json.dumps(dict(status='PASS')),encoding='utf-8')
    monkeypatch.setattr(startup_windows,'run_startup_rows',execute)
    with pytest.raises(RuntimeError,match='crash'):
        tasks.execute_window_task(workspace,task['run_id'])
    assert tasks.execute_window_task(workspace,task['run_id'],resume=True)['status']=='completed'


def test_superseded_task_cannot_checkpoint_or_publish(tmp_path,monkeypatch):
    from perfsage.vnext import window_tasks as tasks,startup_windows
    from test_window_task_protocol import request
    workspace=tmp_path/'tasks'
    task=tasks.submit_window_task(workspace,'startup',request(tmp_path),kind='startup',configuration={})
    def execute(rows,run,**options):
        with tasks._catalog(workspace).db() as db:
            db.execute('UPDATE window_task SET owner=? WHERE run_id=?',('new-owner',task['run_id']))
        with pytest.raises(RuntimeError,match='superseded'):
            options['on_record']({},dict(features={}))
        with pytest.raises(RuntimeError,match='superseded'):
            with options['publication_guard']():pytest.fail('old owner published')
        raise CancelledError()
    monkeypatch.setattr(startup_windows,'run_startup_rows',execute)
    tasks.execute_window_task(workspace,task['run_id'])
    run=Path(task['run_dir'])
    assert not (run/'startup-checkpoints.json').exists()
    assert not (run/'report.html').exists()


def test_concurrent_startup_checkpoint_merges_keep_every_record(tmp_path,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from perfsage.vnext import window_tasks as tasks,startup_windows
    from test_window_task_protocol import request
    workspace=tmp_path/'tasks'
    task=tasks.submit_window_task(workspace,'startup',request(tmp_path),kind='startup',configuration={})
    records=[dict(side='target',startup_id=str(i),trace_id='a') for i in range(8)]
    def execute(rows,run,**options):
        def commit(record):options['on_record'](record,dict(record,features={}))
        with ThreadPoolExecutor(8) as pool:list(pool.map(commit,records))
        saved=json.loads((run/'startup-checkpoints.json').read_text(encoding='utf-8'))
        assert set(saved)=={startup_identity(record) for record in records}
        with options['publication_guard']():
            (run/'result.json').write_text(json.dumps(dict(status='PASS')),encoding='utf-8')
    monkeypatch.setattr(startup_windows,'run_startup_rows',execute)
    assert tasks.execute_window_task(workspace,task['run_id'])['status']=='completed'


def test_real_engine_resume_does_not_reparse_or_redescribe(tmp_path,monkeypatch):
    from perfsage.vnext import window_tasks as tasks
    from perfsage.vnext.engine import _configuration
    from test_startup_windows import _line
    # Windows Python 3.8 cache lease filenames need a short test root.
    tmp_path=tmp_path.parent/'startup-e2e'
    tmp_path.mkdir()
    trace=tmp_path/'startup.ftrace'
    trace.write_text(''.join([
        _line(20,20,1.0,'B','publishMotionEvent(inputChannel=launcher, action=1)'),
        _line(30,30,1.05,'B','startActivityInner'),
        _line(42,42,1.1,'B','bindApplication'),
        _line(42,42,1.2,'B','activityStart'),
        _line(42,42,1.25,'B','activityResume'),
        _line(44,42,1.4,'C','QueuedBuffer - com.example.app/Main#0BLAST#0|1'),
        _line(42,42,1.6,'E','')]),encoding='utf-8')
    workspace=tmp_path/'tasks'
    task=tasks.submit_window_task(workspace,'actual-startup',
        [dict(trace=str(trace),application_name='app',start_ms=1000,end_ms=1500)],
        kind='startup',configuration=_configuration(None))
    render=pipeline.render_startup_report
    monkeypatch.setattr(pipeline,'render_startup_report',lambda r:(_ for _ in ()).throw(RuntimeError('render crash')))
    with pytest.raises(RuntimeError,match='render crash'):
        tasks.execute_window_task(workspace,task['run_id'])
    assert (Path(task['run_dir'])/'startup-checkpoints.json').is_file()
    monkeypatch.setattr(pipeline,'render_startup_report',render)
    monkeypatch.setattr(pipeline,'_parse_cached',lambda *a,**k:pytest.fail('completed Trace reparsed'))
    monkeypatch.setattr(pipeline,'describe_startup',lambda *a,**k:pytest.fail('completed startup redescribed'))
    assert tasks.execute_window_task(workspace,task['run_id'],resume=True)['status']=='completed'
    result=json.loads((Path(task['run_dir'])/'result.json').read_text(encoding='utf-8'))
    assert len(result['startups'])==1 and result['errors']==[]
