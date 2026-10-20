import json
from perfsage.vnext.tasks import task_progress
from perfsage.workbench.contracts import public_job
from test_workbench_scheduler import store,job,get_job
from perfsage.workbench.scheduler import Scheduler


def test_progress_tail_is_bounded_and_ignores_partial_write(tmp_path):
    run=tmp_path/'e'/'run';run.mkdir(parents=True)
    (run/'events.jsonl').write_bytes(b'x'*70000+b'\n'+json.dumps(dict(stage='parse',finished=3,total=10,private_path='secret')).encode()+b'\n{"stage":')
    assert task_progress(tmp_path,'run')==dict(stage='parse',finished=3,total=10)
    assert task_progress(tmp_path,'missing')=={}


def test_public_job_projects_progress_without_private_paths(store):
    job(store,'a',projection=json.dumps(dict(phase='download',downloaded_files=4,total_files=10,private_path='secret')))
    assert public_job(get_job(store,'a'))['progress']==dict(phase='download',downloaded_files=4,total_files=10)


def test_analysis_does_not_block_same_account_project_ingestion(store):
    job(store,'ingest',kind='prepare',dataset_id='fixture-p1')
    scheduler=Scheduler(store)
    # Ingestion has no per-account ban, but shares the configured worker cap.
    scheduler.limits['workers']=3
    scheduler.active['analysis']=dict(kind='analysis',project='p1',user='u1',workers=2)
    assert [row['id'] for row in scheduler._queue('prepare')]==['ingest']
    scheduler.active['prepare']=dict(kind='prepare',project='p1',user='u1',workers=1)
    assert scheduler._queue('prepare')==[]
