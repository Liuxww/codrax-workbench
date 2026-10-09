"""Exercise the portal's whole-Trace startup path with real synthetic facts."""
import json
import pytest
from perfsage.workbench import worker
from perfsage.vnext import tasks
from test_workbench_execution import service, prepared_request, create_job


def test_trace_startup_submission_runs_to_first_frame_and_recovers(service):
    request,entry=prepared_request(service,'startup')
    request.pop('windows')
    job=create_job(service,'automatic-startup',request)
    first=worker.submit_analysis(service,job,request)
    assert worker.submit_analysis(service,job,request)['run_id']==first['run_id']
    workspace=worker.execution_workspace(service,job)
    result=tasks.execute_task(workspace,first['run_id'])
    assert result['status']=='completed'
    payload=json.loads(open(result['artifacts']['result.json'],encoding='utf-8').read())
    assert payload['startups']
    for row in payload['startups']:
        assert row['start_us']<row['first_frame_us']
        assert row['complete_us']==row['first_frame_us']
        assert row['milestone_evidence']['complete']=='observed_first_frame'
    assert tasks.execute_task(workspace,first['run_id'],resume=True)['status']=='completed'


def test_ordinary_frame_traffic_is_not_automatic_startup(service):
    request,_=prepared_request(service,'trace')
    request['kind']='startup'
    job=create_job(service,'no-launch',request)
    first=worker.submit_analysis(service,job,request)
    workspace=worker.execution_workspace(service,job)
    with pytest.raises(ValueError,match='No application startup'):
        tasks.execute_task(workspace,first['run_id'])
    assert tasks.task_status(workspace,first['run_id'])['status']=='failed'


def test_auto_startup_crash_resume_preserves_checkpoints(tmp_path,monkeypatch):
    from perfsage import startup_auto
    path=tmp_path/'one.ftrace';path.write_text('synthetic',encoding='utf-8')
    workspace=tmp_path/'tasks'
    task=tasks.submit_startup_task(workspace,'automatic',[str(path)],configuration={})
    record=dict(side='target',trace_id='one',startup_id='one')
    decision=dict(record,features={})
    seen=[]
    def execute(inputs,run,**options):
        seen.append(options['completed_records'])
        assert options['stop_at_first_frame'] is True
        if len(seen)==1:
            options['on_record'](record,decision)
            raise RuntimeError('interrupted')
        assert list(options['completed_records'].values())==[decision]
        with options['publication_guard']():
            (run/'analysis.json').write_text(json.dumps(dict(status='PASS')),encoding='utf-8')
    monkeypatch.setattr(startup_auto,'run_startup_traces',execute)
    with pytest.raises(RuntimeError,match='interrupted'):
        tasks.execute_task(workspace,task['run_id'])
    assert tasks.execute_task(workspace,task['run_id'],resume=True)['status']=='completed'
