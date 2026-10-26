"""Exercise real native startup discovery and durable recovery boundaries."""
import json
from pathlib import Path
import pytest
from perfsage import native_unit
from perfsage.workbench import worker
from perfsage.vnext import tasks
from test_workbench_execution import service, prepared_request, create_job, explicit_configuration


FIXTURE=Path(__file__).parent/'fixtures/native_parallel/1/startup-aosp.ftrace'


def test_trace_startup_submission_runs_to_first_frame_and_recovers(service,monkeypatch):
    import test_workbench_execution as fixtures
    monkeypatch.setattr(fixtures,'synthetic_trace',lambda kind:FIXTURE.read_bytes())
    request,_=prepared_request(service,'startup')
    request.pop('windows')
    job=create_job(service,'automatic-startup',request)
    first=worker.submit_analysis(service,job,request)
    assert worker.submit_analysis(service,job,request)['run_id']==first['run_id']
    workspace=worker.execution_workspace(service,job)
    result=tasks.execute_task(workspace,first['run_id'])
    # This fixture has a complete draw but no scheduler events. Discovery must
    # survive. Execution is complete; missing causal facts remain insufficient.
    assert result['status']=='completed'
    payload=json.loads(Path(result['artifacts']['result.json']).read_text(encoding='utf-8'))
    assert payload['status']=='PARTIAL' and payload['execution_status']=='succeeded'
    assert payload['findings'][0]['primary_conclusion']['status']=='insufficient'
    assert len(payload['startups'])==1
    row=payload['startups'][0]
    assert row['start_ns']<row['end_ns']
    assert row['first_frame_endpoint']['status']=='observed'
    assert row['first_frame_endpoint']['draw']['frame_identity']==91
    assert row['completion_evidence']=='not_observed'
    assert tasks.execute_task(workspace,first['run_id'],resume=True)['status']=='completed'


def test_ordinary_frame_traffic_is_not_automatic_startup(service):
    request,_=prepared_request(service,'trace')
    request['kind']='startup'
    job=create_job(service,'no-launch',request)
    first=worker.submit_analysis(service,job,request)
    workspace=worker.execution_workspace(service,job)
    result=tasks.execute_task(workspace,first['run_id'])
    assert result['status']=='failed'
    payload=json.loads(Path(result['artifacts']['result.json']).read_text(encoding='utf-8'))
    assert payload['startups']==[]
    assert payload['execution_summary']['startup_count']==0
    assert tasks.task_status(workspace,first['run_id'])['status']=='failed'


def test_auto_startup_crash_resume_preserves_checkpoints(tmp_path,monkeypatch):
    paths=[]
    for name in ('case_001','case_002'):
        path=tmp_path/name/'hitrace'/'one.ftrace'
        path.parent.mkdir(parents=True);path.write_bytes(FIXTURE.read_bytes())
        paths.append(str(path))
    workspace=tmp_path/'tasks'
    task=tasks.submit_startup_task(workspace,'automatic',paths,configuration=explicit_configuration())
    # Startup orchestration writes native checkpoints directly; interrupt the
    # production streaming boundary rather than the retired materialized call.
    original=native_unit.execute_checkpoint
    seen=[]
    def execute(request,write,**options):
        seen.append(request['unit_identity'])
        if len(seen)==2:raise RuntimeError('interrupted')
        return original(request,write,**options)
    monkeypatch.setattr(native_unit,'execute_checkpoint',execute)
    with pytest.raises(RuntimeError,match='interrupted'):
        tasks.execute_task(workspace,task['run_id'])
    run=workspace/task['run_id']
    checkpoints=list((run/'native-unit-checkpoints').glob('*.reference.json'))
    assert len(checkpoints)==1
    saved=checkpoints[0].read_bytes()
    result=tasks.execute_task(workspace,task['run_id'],resume=True)
    assert result['status']=='completed'
    assert seen==[seen[0],seen[1],seen[1]]
    assert checkpoints[0].read_bytes()==saved
    payload=json.loads(Path(result['artifacts']['result.json']).read_text(encoding='utf-8'))
    assert len(payload['startups'])==2
