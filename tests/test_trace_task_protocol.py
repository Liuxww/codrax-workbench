import json
from pathlib import Path
import pytest
from perfsage.vnext import tasks


def test_directory_snapshot_does_not_import_later_files_and_is_idempotent(tmp_path,monkeypatch):
    root=tmp_path/'inputs';root.mkdir()
    trace=root/'sample.ftrace';trace.write_text('synthetic',encoding='utf-8')
    (root/'notes.txt').write_text('not a Trace',encoding='utf-8')
    workspace=tmp_path/'tasks'
    result=tasks.submit_trace_task(workspace,'id',[str(root)],configuration={})
    assert tasks.submit_trace_task(workspace,'id',[str(root)],configuration={})['run_id']==result['run_id']
    (root/'later.ftrace').write_text('another synthetic capture',encoding='utf-8')
    from perfsage.vnext import engine
    seen=[]
    def create(inputs,workspace,**options):
        seen.extend(inputs);run=workspace/options['run_id'];run.mkdir(parents=True,exist_ok=True)
        (run/'import.json').write_text('{}',encoding='utf-8')
    def analyze(run,**options):
        (run/'report.html').write_text('synthetic report',encoding='utf-8')
        return dict(status='PASS')
    monkeypatch.setattr(engine,'create_run',create);monkeypatch.setattr(engine,'analyze_run',analyze)
    completed=tasks.execute_task(workspace,result['run_id'])
    assert completed['status']=='completed' and seen==[str(trace)]
    public=tasks.task_status(workspace,result['run_id'],artifact_base_url='https://example.test/reports')
    assert all(url.startswith('https://example.test/reports/') for url in public['artifacts'].values())
    tasks.execute_task(workspace,result['run_id'])
    assert seen==[str(trace)]


def test_cancelled_trace_exception_is_cancelled_not_failed(tmp_path,monkeypatch):
    trace=tmp_path/'capture.ftrace';trace.write_text('synthetic',encoding='utf-8')
    workspace=tmp_path/'tasks'
    result=tasks.submit_trace_task(workspace,'id',[str(trace)],configuration={})
    from perfsage.vnext import engine
    def create(inputs,workspace,**options):
        run=workspace/options['run_id'];run.mkdir(parents=True,exist_ok=True)
        (run/'import.json').write_text('{}',encoding='utf-8')
    monkeypatch.setattr(engine,'create_run',create)
    monkeypatch.setattr(engine,'request_cancel',lambda run:None)
    def analyze(run,**options):
        tasks.cancel_task(workspace,result['run_id'])
        raise RuntimeError('synthetic cancelled source boundary')
    monkeypatch.setattr(engine,'analyze_run',analyze)
    assert tasks.execute_task(workspace,result['run_id'])['status']=='cancelled'


def test_trace_task_runs_existing_engine_on_raw_synthetic_events(tmp_path,monkeypatch):
    trace=tmp_path/'capture.ftrace'
    trace.write_text(''.join([
        'other-20 ( 20) [000] .... 0.990000: sched_switch: prev_pid=20 prev_state=R ==> next_pid=10\n',
        'app-main-10 ( 10) [000] .... 1.000000: print: B|10|Choreographer#doFrame 1\n',
        'app-main-10 ( 10) [000] .... 1.001000: print: B|10|measure\n',
        'app-main-10 ( 10) [000] .... 1.080000: print: E|10\n',
        'app-main-10 ( 10) [000] .... 1.090000: print: E|10\n',
        'app-main-10 ( 10) [000] .... 1.091000: sched_switch: prev_pid=10 prev_state=S ==> next_pid=20\n',
    ]),encoding='utf-8')
    import perfsage.vnext.configuration as configuration
    config=json.loads(Path(configuration.__file__).with_name('default_config.json').read_text(encoding='utf-8'))
    config.update(workers=1,backend='python',codrax={'enabled':False},llm={'enabled':False})
    config['jank_detection']['mode']='frame_duration'
    config['history_runs']=['selected-history']
    task=tasks.submit_trace_task(tmp_path/'tasks','synthetic',[str(trace)],configuration=config)
    from perfsage.vnext.catalog import Catalog
    Catalog(tmp_path/'tasks'/'e'/'catalog.sqlite').save_groups('selected-history',[dict(id='old',
        mechanism='function_load',function='measure',status='supported',affected_metric_count=1,members=['old-frame'],
        history_identity=dict(platform='aosp',application='app-main',metric_definition={'id':'frame_duration','revision':'1'},
            object='measure',rule_version='adaptive-deterministic-groups/5'))])
    from perfsage.vnext import engine
    def mutable_defaults_must_not_be_read(*args,**kwargs):
        raise AssertionError('frozen task reloaded configuration')
    monkeypatch.setattr(engine,'_configuration',mutable_defaults_must_not_be_read)
    completed=tasks.execute_task(tmp_path/'tasks',task['run_id'])
    assert completed['status']=='completed'
    analysis=next(Path(path) for key,path in completed['artifacts'].items() if key.endswith('analysis.json'))
    result=json.loads(analysis.read_text(encoding='utf-8'))
    manifest=json.loads((analysis.parent/'import.json').read_text(encoding='utf-8'))
    assert result['metrics'] and result['findings'],(manifest['config']['jank_detection'],result['sources'])
    assert result['history_reviews']['selected_runs']==['selected-history']
    assert result['history_reviews']['queries']==1
    assert result['history_reviews']['reviews'][0]['status']=='supported',result['history_reviews']


def test_import_crash_can_resume_without_deleting_its_artifacts(tmp_path,monkeypatch):
    trace=tmp_path/'capture.ftrace';trace.write_text('synthetic',encoding='utf-8')
    workspace=tmp_path/'tasks'
    task=tasks.submit_trace_task(workspace,'crash',[str(trace)],configuration={})
    from perfsage.vnext import engine
    calls=[]
    def create(inputs,workspace,**options):
        assert options['resume_import'] and 'analysis_config' in options
        run=workspace/options['run_id'];calls.append(run)
        if len(calls)==1:
            (run/'partial-artifact.txt').write_text('keep',encoding='utf-8')
            raise RuntimeError('synthetic import crash')
        assert (run/'partial-artifact.txt').read_text(encoding='utf-8')=='keep'
        (run/'import.json').write_text('{}',encoding='utf-8')
    monkeypatch.setattr(engine,'create_run',create)
    monkeypatch.setattr(engine,'analyze_run',lambda run,**options:dict(status='succeeded'))
    with pytest.raises(RuntimeError):tasks.execute_task(workspace,task['run_id'])
    assert tasks.task_status(workspace,task['run_id'])['status']=='failed'
    assert tasks.execute_task(workspace,task['run_id'],resume=True)['status']=='completed'
    assert len(calls)==2


def test_superseded_worker_cannot_publish_a_late_report(tmp_path,monkeypatch):
    from perfsage.vnext import engine
    from perfsage.vnext.catalog import Catalog
    trace=tmp_path/'capture.ftrace';trace.write_text('synthetic',encoding='utf-8')
    workspace=tmp_path/'tasks';task=tasks.submit_trace_task(workspace,'late',[str(trace)],configuration={})
    def create(inputs,workspace,**options):
        (workspace/options['run_id']/'import.json').write_text('{}',encoding='utf-8')
    def analyze(run,**options):
        with Catalog(workspace/'window-tasks.sqlite').db() as db:
            db.execute("UPDATE window_task SET owner='replacement',status='running' WHERE run_id=?",(task['run_id'],))
        with options['publication_guard']():
            (run/'report.html').write_text('stale report',encoding='utf-8')
        return dict(status='succeeded')
    monkeypatch.setattr(engine,'create_run',create);monkeypatch.setattr(engine,'analyze_run',analyze)
    result=tasks.execute_task(workspace,task['run_id'])
    assert result['status']=='running' and not result['artifacts']
