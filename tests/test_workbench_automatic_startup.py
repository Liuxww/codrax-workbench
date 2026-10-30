"""Exercise real native startup discovery and durable recovery boundaries."""
import json
from pathlib import Path
import pytest
from perfsage import native_unit
from perfsage.workbench import worker
from perfsage.vnext import tasks
from test_workbench_execution import service, prepared_request, create_job, explicit_configuration
from test_startup_agent_handoff import agent_config


FIXTURE=Path(__file__).parent/'fixtures/native_parallel/1/startup-aosp.ftrace'


@pytest.mark.parametrize('platform',['aosp','harmony'])
def test_console_startup_comparison_preserves_roles_through_publication(service,monkeypatch,platform,agent_config):
    from perfsage.workbench.inputs import UploadSink
    from perfsage.vnext.result_store import read_result
    fixture=FIXTURE.with_name('startup-'+platform+'.ftrace')
    datasets=[]
    for side in ('target','baseline'):
        upload=UploadSink(service,'p','u',side+'.ftrace')
        upload.write(fixture.read_bytes()+b'\n# '+side.encode()+b'\n')
        accepted=upload.finish();datasets.append(accepted['id'])
        preparation=create_job(service,'prepare-'+side,{},kind='prepare',dataset=accepted['id'])
        worker.execute_job(service,preparation['id'],1)
    config=explicit_configuration();config['frame_fact_window_ms']=500
    config['codrax']=agent_config[0]['codrax']
    request=dict(kind='startup',dataset_ids=datasets,
        dataset_roles=dict(zip(datasets,('target','baseline'))),
        frame_platform=platform,configuration=config)
    def wrong_route(*args,**kwargs):raise AssertionError('console startup entered the frame task route')
    monkeypatch.setattr(tasks,'submit_trace_task',wrong_route)
    monkeypatch.setattr(tasks,'submit_source_plan',wrong_route)
    original=native_unit.execute;calls=[]
    def execute(value,**options):
        calls.append(value)
        assert value['kind']=='startup'
        assert value['planning_mode']=='startup_ranges'
        assert not set(value).intersection(('frame_fact_window_ms','frame_cards_only'))
        return original(value,**options)
    monkeypatch.setattr(native_unit,'execute',execute)
    job=create_job(service,'console-startup-comparison',request)
    worker.execute_job(service,job['id'],1)
    with service.db() as db:
        saved=dict(db.execute('SELECT * FROM jobs WHERE id=?',(job['id'],)).fetchone())
        artifacts={row['name']:row['path'] for row in db.execute(
            'SELECT name,path FROM artifacts WHERE job_id=?',(job['id'],))}
    assert saved['status']=='completed',saved['error_code']
    assert calls and 'report.html' in artifacts
    payload=read_result(artifacts['result.json'],('startups','execution_summary'))
    assert payload['execution_summary']['startup_count']==2
    assert {row['side'] for row in payload['startups']}=={'target','baseline'}


@pytest.mark.parametrize('platform',['aosp','harmony'])
def test_startup_comparison_loads_full_traces_with_frame_optimization_enabled(tmp_path,monkeypatch,platform,agent_config):
    """The trace-only acquisition switch must not change startup discovery."""
    fixture=FIXTURE.with_name('startup-'+platform+'.ftrace')
    paths=[]
    for side in ('target','baseline'):
        path=tmp_path/side/'startup.ftrace';path.parent.mkdir()
        path.write_bytes(fixture.read_bytes());paths.append(str(path))
    original=native_unit.execute;calls=[]
    def execute(request,**options):
        calls.append(request)
        assert request['kind']=='startup'
        assert request['planning_mode']=='startup_ranges'
        assert not set(request).intersection(('frame_fact_window_ms',
            'final_frame_results','frame_cards_only'))
        assert all(asset['format']=='text_ftrace' for asset in request['input_assets'])
        return original(request,**options)
    monkeypatch.setattr(native_unit,'execute',execute)
    outcomes=[]
    for name,window in [('full',None),('frame-optimization',500)]:
        config=explicit_configuration();config['frame_platform']=platform
        config['codrax']=agent_config[0]['codrax']
        config['frame_fact_window_ms']=window
        workspace=tmp_path/name
        accepted=tasks.submit_startup_task(workspace,name,[paths[0]],baseline=[paths[1]],configuration=config)
        result=tasks.execute_task(workspace,accepted['run_id'])
        assert result['status']=='completed'
        payload=json.loads(Path(result['artifacts']['result.json']).read_text('utf8'))
        assert len(payload['startups'])==2
        assert {row['side'] for row in payload['startups']}=={'target','baseline'}
        outcomes.append([
            {key:row.get(key) for key in ('side','application_name','start_ns','end_ns',
                'first_frame_endpoint','milestones','start_evidence','completion_evidence')}
            for row in payload['startups']])
    assert calls
    assert outcomes[0]==outcomes[1]


def test_trace_startup_submission_runs_to_first_frame_and_recovers(service,monkeypatch,agent_config):
    import test_workbench_execution as fixtures
    monkeypatch.setattr(fixtures,'synthetic_trace',lambda kind:FIXTURE.read_bytes())
    request,_=prepared_request(service,'startup')
    request.pop('windows')
    request['configuration']['codrax']=agent_config[0]['codrax']
    job=create_job(service,'automatic-startup',request)
    first=worker.submit_analysis(service,job,request)
    assert worker.submit_analysis(service,job,request)['run_id']==first['run_id']
    workspace=worker.execution_workspace(service,job)
    result=tasks.execute_task(workspace,first['run_id'])
    # Missing scheduler evidence is handed to the agent; the local engine only
    # identifies the observed launch interval and first-frame boundary.
    assert result['status']=='completed'
    payload=json.loads(Path(result['artifacts']['result.json']).read_text(encoding='utf-8'))
    assert payload['status']=='completed' and payload['execution_status']=='succeeded'
    assert payload['startup_analysis_owner']=='codrax_agent' and 'findings' not in payload
    assert len(payload['startups'])==1
    row=payload['startups'][0]
    assert row['start_ns']<row['end_ns']
    assert row['preanalysis']['first_frame_endpoint']['status']=='observed'
    assert row['preanalysis']['first_frame_endpoint']['draw']['frame_identity']==91
    assert tasks.execute_task(workspace,first['run_id'],resume=True)['status']=='completed'


def test_ordinary_frame_traffic_is_not_automatic_startup(service,agent_config):
    request,_=prepared_request(service,'trace')
    request['kind']='startup'
    request['configuration']['codrax']=agent_config[0]['codrax']
    job=create_job(service,'no-launch',request)
    first=worker.submit_analysis(service,job,request)
    workspace=worker.execution_workspace(service,job)
    result=tasks.execute_task(workspace,first['run_id'])
    assert result['status']=='failed'
    payload=json.loads(Path(result['artifacts']['result.json']).read_text(encoding='utf-8'))
    assert payload['startups']==[]
    assert payload['execution_summary']['startup_count']==0
    assert tasks.task_status(workspace,first['run_id'])['status']=='failed'


@pytest.mark.parametrize('publication_error',[False,True])
def test_empty_startup_report_publication_keeps_failure_visible(service,monkeypatch,capsys,publication_error,agent_config):
    from perfsage.workbench import artifacts
    from perfsage.workbench.job_progress import read_progress
    request,_=prepared_request(service,'trace')
    request['kind']='startup'
    request['configuration']['codrax']=agent_config[0]['codrax']
    job=create_job(service,'empty-startup-report',request)
    original=artifacts.publish_job
    def publish(*args,**kwargs):
        progress=read_progress(service.root,job['id'],1)
        assert progress['execution_progress']['finished']==0
        assert kwargs['outcome_progress']['execution_progress']['finished']==1
        if publication_error:raise RuntimeError('injected publication failure')
        return original(*args,**kwargs)
    monkeypatch.setattr(artifacts,'publish_job',publish)
    worker.execute_job(service,job['id'],1)
    with service.db() as db:
        saved=dict(db.execute('SELECT * FROM jobs WHERE id=?',(job['id'],)).fetchone())
        report=db.execute("SELECT 1 FROM artifacts WHERE job_id=? AND name='report.html'",(job['id'],)).fetchone()
    if publication_error:
        assert saved['status']=='failed' and saved['error_code']=='worker_failed'
        assert not report
        assert json.loads(saved['projection'])['execution_progress']['finished']==0
        assert 'stage=report_publication status=completed' not in capsys.readouterr().out
        return
    assert report
    assert saved['status']=='failed' and saved['error_code']=='analysis_startup_empty'
    assert json.loads(saved['projection'])['execution_progress']['finished']==1
    log=capsys.readouterr().out
    assert 'stage=analysis_outcome status=failed error_code=analysis_startup_empty' in log
    assert 'stage=report_publication status=completed analysis_status=failed' in log


@pytest.mark.parametrize('changes',[
    {'errors':[{'error_code':'source_unavailable'}]},
    {'execution_status':'failed'},
    {'execution_summary':{'startup_count':1}},
])
def test_startup_failure_projection_does_not_hide_source_or_execution_failures(tmp_path,changes):
    run=tmp_path/'run';run.mkdir()
    path=run/'result.json'
    payload=dict(schema_version='startup-preview-1',execution_status='succeeded',
        errors=[],execution_summary={'startup_count':0})
    payload.update(changes);path.write_text(json.dumps(payload),encoding='utf-8')
    summary=worker.analysis_failure_summary(tmp_path,dict(kind='startup',status='failed',
        run_id='run',artifacts={'result.json':str(path)}))
    assert summary['analysis_error_code']=='analysis_failed'


def test_auto_startup_crash_resume_preserves_checkpoints(tmp_path,monkeypatch,agent_config):
    paths=[]
    for name in ('case_001','case_002'):
        path=tmp_path/name/'hitrace'/'one.ftrace'
        path.parent.mkdir(parents=True);path.write_bytes(FIXTURE.read_bytes())
        paths.append(str(path))
    workspace=tmp_path/'tasks'
    config=explicit_configuration();config['codrax']=agent_config[0]['codrax']
    task=tasks.submit_startup_task(workspace,'automatic',paths,configuration=config)
    from perfsage.vnext import startup_agent
    original=startup_agent._invoke
    seen=[]
    def execute(endpoint,directory,packet,*args,**options):
        seen.append(packet['unit_id'])
        if len(seen)==2:raise RuntimeError('interrupted')
        return original(endpoint,directory,packet,*args,**options)
    monkeypatch.setattr(startup_agent,'_invoke',execute)
    with pytest.raises(RuntimeError,match='interrupted'):
        tasks.execute_task(workspace,task['run_id'])
    run=workspace/task['run_id']
    checkpoints=list((run/'startup-agent').glob('*/completed.json'))
    assert len(checkpoints)==1
    saved=checkpoints[0].read_bytes()
    result=tasks.execute_task(workspace,task['run_id'],resume=True)
    assert result['status']=='completed'
    assert seen==[seen[0],seen[1],seen[1]]
    assert checkpoints[0].read_bytes()==saved
    payload=json.loads(Path(result['artifacts']['result.json']).read_text(encoding='utf-8'))
    assert len(payload['startups'])==2
