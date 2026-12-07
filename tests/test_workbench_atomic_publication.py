import json
from pathlib import Path
import re

import pytest

from test_workbench_app import service
from test_workbench_artifacts import registered
from perfsage.workbench.artifacts import publish_job


def test_new_task_identifiers_link_submission_run_and_report(service,capsys):
    from perfsage.runtime_storage import artifact_directory
    from perfsage.vnext.tasks import task_execution_directory
    from perfsage.workbench.cli import main
    from perfsage.workbench.inputs import prepare_dataset
    from perfsage.workbench.job_progress import ProgressWriter, read_progress
    from perfsage.workbench.worker import execution_workspace, submit_analysis, validate_request

    app,client,headers,project,_=service
    store=app.state.store
    api='/api/workbench/v1'
    base=f"{api}/projects/{project['id']}"
    uploaded=client.post(base+'/uploads?name=screen.ftrace',content=b'# synthetic trace',headers=headers).json()
    dataset=uploaded['id']
    prepare_dataset(store,dataset)
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    response=client.post(base+'/jobs',json=dict(request_key='identifiers',dataset_ids=[dataset],
                         profile_id=profile,kind='trace'),headers=headers)
    assert response.status_code==202,response.text
    job_id=response.json()['id']
    for prefix,value in [('prj',project['id']),('dataset',dataset),('job',job_id)]:
        assert re.fullmatch(rf'{prefix}-\d{{8}}_\d{{6}}_[a-f0-9]{{12}}',value)
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET status='running',attempt=1 WHERE id=?",(job_id,))
        db.execute("INSERT INTO attempts(id,job_id,number,status,started) VALUES('a',?,1,'running',1)",(job_id,))
        job=db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
    request=validate_request(job)
    run=submit_analysis(store,job,request)
    run_id='run-'+job_id.removeprefix('job-')
    assert run['run_id']==run_id
    assert submit_analysis(store,job,request)['run_id']==run_id
    with store.db(write=True) as db:
        db.execute('UPDATE jobs SET engine_run_id=? WHERE id=?',(run_id,job_id))
    directory=task_execution_directory(execution_workspace(store,job),run_id)
    directory.mkdir(parents=True,exist_ok=True)
    log=store.root/'logs'/f'{job_id}-1.log'
    log.parent.mkdir(exist_ok=True)
    log.write_text('worker log',encoding='utf-8')
    writer=ProgressWriter(store.root,job_id,1)
    writer('running')
    assert read_progress(store.root,job_id,1)['phase']=='running'
    checkpoints=store.root/'external-checkpoints'
    (directory/'import.json').write_text(json.dumps({'_runtime_storage':{'checkpoints':str(checkpoints)}}),encoding='utf-8')
    checkpoint_dir=artifact_directory(directory,'native-unit-checkpoints')
    checkpoint_dir.mkdir(parents=True)
    report=directory/'report.html'
    report.write_text('<p>synthetic report</p>',encoding='utf-8')
    analysis=directory/'analysis.json'
    analysis.write_text(json.dumps(dict(findings=[],groups=[],ledgers={})),encoding='utf-8')
    result=dict(status='completed',run_id=run_id,artifacts={'report.html':str(report),'analysis.json':str(analysis)})
    assert publish_job(store,job_id,result,attempt=1,progressive=True)
    detail=client.get(f'{api}/jobs/{job_id}').json()['related_ids']
    assert detail['dataset_ids']==[dataset] and detail['engine_run_id']==run_id
    revision,=detail['report_revision_ids']
    revision_stem='r-'+job_id.removeprefix('job-')
    assert revision==revision_stem+'_v1'
    published=store.project_dir(project['id'])/'summary-reports'/job_id
    first=published/revision/'report.html'
    assert first.is_file()
    previous=first.read_bytes()
    report.write_text('<p>second revision</p>',encoding='utf-8')
    assert publish_job(store,job_id,result,attempt=1,progressive=True)
    current=revision_stem+'_v2'
    assert client.get(f'{api}/jobs/{job_id}').json()['related_ids']['report_revision_ids']==[current]
    assert first.read_bytes()==previous
    assert 'second revision' in (published/current/'report.html').read_text(encoding='utf-8')
    for value in (project['id'],dataset,job_id,run_id,job['engine_request_id'],current):
        matches=client.get(api+'/jobs',params={'q':value,'status':'running'}).json()['items']
        assert [match['id'] for match in matches]==[job_id]
    capsys.readouterr()
    main(['--workspace',str(store.root),'locate-task',job_id.removeprefix('job-')])
    locations=json.loads(capsys.readouterr().out)
    assert locations['job_id']==job_id and locations['run_id']==run_id
    assert locations['attempts']==[dict(attempt=1,log=str(log),progress=str(store.root/'progress'/f'{job_id}-1'))]
    assert locations['process']['run']==str(directory)
    assert locations['process']['native-unit-checkpoints']==str(checkpoint_dir)
    assert any(Path(artifact['path']).parent.name==current for artifact in locations['artifacts'])


def test_artifacts_and_terminal_status_commit_together(service):
    store,result=registered(service)
    with store.db(write=True) as db:
        db.execute("INSERT INTO attempts(id,job_id,number,status,started) VALUES('a','job',1,'running',1)")
    assert publish_job(store,'job',result,attempt=1,outcome_status='completed',outcome_progress={'phase':'publication'})
    with store.db() as db:
        assert db.execute("SELECT status FROM jobs WHERE id='job'").fetchone()[0]=='completed'
        assert db.execute("SELECT status FROM attempts WHERE job_id='job'").fetchone()[0]=='completed'
        from perfsage.workbench.report_index import NAME
        assert {row[0] for row in db.execute("SELECT name FROM artifacts WHERE job_id='job'")}=={'report.html','analysis.json',NAME}


def test_completion_failure_rolls_back_registered_artifacts(service,monkeypatch):
    store,result=registered(service)
    from perfsage.workbench import job_authority
    def fail(*args,**kwargs):raise RuntimeError('injected commit fault')
    monkeypatch.setattr(job_authority,'record_worker_outcome',fail)
    with pytest.raises(RuntimeError,match='commit fault'):
        publish_job(store,'job',result,attempt=1,outcome_status='completed')
    with store.db() as db:
        assert db.execute("SELECT status FROM jobs WHERE id='job'").fetchone()[0]=='running'
        assert db.execute("SELECT COUNT(*) FROM artifacts WHERE job_id='job'").fetchone()[0]==0


@pytest.mark.parametrize('progressive',[False,True])
def test_cancellation_during_hashing_prevents_both_publications(service,monkeypatch,progressive):
    store,result=registered(service)
    from perfsage.workbench import artifacts
    original=artifacts._digest
    def digest(path):
        with store.db(write=True) as db:
            from perfsage.workbench.job_authority import request_cancel
            request_cancel(db,'job')
        return original(path)
    monkeypatch.setattr(artifacts,'_digest',digest)
    assert not publish_job(store,'job',result,attempt=1,outcome_status='completed',progressive=progressive)
    with store.db() as db:
        assert db.execute("SELECT status FROM jobs WHERE id='job'").fetchone()[0]=='running'
        assert db.execute("SELECT COUNT(*) FROM artifacts WHERE job_id='job'").fetchone()[0]==0


def test_success_without_report_is_not_committed(service):
    store,result=registered(service)
    result['artifacts'].pop('report.html')
    from perfsage.workbench.contracts import WorkbenchError
    with pytest.raises(WorkbenchError) as error:
        publish_job(store,'job',result,attempt=1,outcome_status='completed')
    assert error.value.code=='publication_incomplete'


def test_progressive_report_advances_stable_id_and_preserves_download_revision(service):
    from pathlib import Path
    store,result=registered(service)
    assert publish_job(store,'job',result,attempt=1,progressive=True)
    with store.db() as db:
        first=dict(db.execute("SELECT * FROM artifacts WHERE job_id='job' AND name='report.html'").fetchone())
        assert db.execute("SELECT status FROM jobs WHERE id='job'").fetchone()[0]=='running'
    original=Path(first['path']).read_bytes()
    engine=Path(result['artifacts']['report.html'])
    engine.write_text(engine.read_text('utf8')+'<p>new saved conclusion</p>',encoding='utf8')
    assert publish_job(store,'job',result,attempt=1,progressive=True)
    with store.db() as db:
        second=dict(db.execute("SELECT * FROM artifacts WHERE job_id='job' AND name='report.html'").fetchone())
        assert db.execute("SELECT status FROM jobs WHERE id='job'").fetchone()[0]=='running'
    assert second['id']==first['id'] and second['path']!=first['path']
    assert Path(first['path']).read_bytes()==original
    assert 'new saved conclusion' in Path(second['path']).read_text('utf8')


def test_failed_final_registration_keeps_previous_summary_revision(service,monkeypatch):
    from pathlib import Path
    from perfsage.workbench import job_authority
    store,result=registered(service)
    assert publish_job(store,'job',result,attempt=1,progressive=True)
    with store.db() as db:
        previous=dict(db.execute("SELECT * FROM artifacts WHERE job_id='job' AND name='report.html'").fetchone())
    engine=Path(result['artifacts']['report.html'])
    engine.write_text('<p>final answer</p>',encoding='utf8')
    def fail(*a,**k):raise RuntimeError('final registry failure')
    monkeypatch.setattr(job_authority,'record_worker_outcome',fail)
    with pytest.raises(RuntimeError,match='final registry failure'):
        publish_job(store,'job',result,attempt=1,progressive=True,outcome_status='completed')
    with store.db() as db:
        assert dict(db.execute("SELECT * FROM artifacts WHERE job_id='job' AND name='report.html'").fetchone())==previous
        assert db.execute("SELECT status FROM jobs WHERE id='job'").fetchone()[0]=='running'
    assert Path(previous['path']).is_file()
    assert len(list((store.project_dir(previous['project_id'])/'summary-reports'/'job').iterdir()))==1


def test_snapshot_storage_and_retention_preserve_legacy_inflight_download(service, tmp_path, monkeypatch):
    from contextvars import Context
    from pathlib import Path

    from anyio import to_thread
    from fastapi.responses import FileResponse
    from perfsage.runtime_storage import namespace
    from perfsage.workbench.result_cleanup import cleanup_completed
    from perfsage.workbench.worker import execution_workspace

    _, client, headers, project, _ = service
    store, result = registered(service)

    def published():
        with store.db() as db:
            return {row['name']: dict(row) for row in db.execute("SELECT * FROM artifacts WHERE job_id='job'")}

    assert publish_job(store, 'job', result, attempt=1, progressive=True)
    obsolete = Path(published()['report.html']['path']).parent
    assert publish_job(store, 'job', result, attempt=1, progressive=True)
    legacy = published()['report.html']
    legacy_file = Path(legacy['path'])
    old_bytes = legacy_file.read_bytes()
    old_revision=legacy_file.parent.name
    assert re.fullmatch(r'r-[a-z0-9_]{8}',old_revision)
    assert client.get('/api/workbench/v1/jobs',params={'q':old_revision}).json()['items'][0]['id']=='job'

    results = tmp_path.with_name(tmp_path.name + '-results')
    store.configure_storage({'results': str(results)})
    route = '/api/workbench/v1/artifacts/' + legacy['id']
    assert client.get(route + '/online').status_code == 200

    workspace = execution_workspace(store, {'project_id': project['id']})
    root = results / namespace(workspace) / 'summary-reports' / 'job'
    call = FileResponse.__call__

    def publish_and_cleanup():
        assert publish_job(store, 'job', result, attempt=1, progressive=True)
        previous_external = Path(published()['report.html']['path']).parent
        engine = Path(result['artifacts']['report.html'])
        engine.write_bytes(old_bytes + b'<p>final revision</p>')
        with store.db(write=True) as db:
            db.execute("INSERT INTO attempts(id,job_id,number,status,started) VALUES('a','job',1,'running',1)")
        assert publish_job(store, 'job', result, attempt=1, progressive=True, outcome_status='completed')
        current = published()
        revision = Path(current['report.html']['path']).parent
        assert revision.parent == root
        assert all(revision in Path(row['path']).parents for row in current.values())
        assert current['report.html']['id'] == legacy['id']
        with store.db() as db:
            assert db.execute("SELECT engine_run_id FROM jobs WHERE id='job'").fetchone()[0] == result['run_id']

        cleanup_completed(store)
        assert not obsolete.exists()
        assert not previous_external.exists()
        assert legacy_file.is_file()
        assert revision.is_dir()

    async def pause_before_open(response, scope, receive, send):
        if Path(response.path) == legacy_file and 'attachment' in response.headers.get('content-disposition', ''):
            await to_thread.run_sync(Context().run, publish_and_cleanup)
        return await call(response, scope, receive, send)

    monkeypatch.setattr(FileResponse, '__call__', pause_before_open)
    response = client.get(route + '/download')
    assert response.status_code == 200
    assert response.content == old_bytes

    cleanup_completed(store)
    assert not legacy_file.parent.exists()
    assert client.get(route + '/online').status_code == 200
    assert client.get(route + '/download').content.endswith(b'<p>final revision</p>')
    assert client.delete('/api/workbench/v1/jobs/job', headers=headers).status_code == 200
    assert not root.exists()


@pytest.mark.parametrize('code',['analysis_startup_empty',None])
def test_failed_analysis_publication_keeps_error_code_and_attempt_reason(service,code):
    store,result=registered(service)
    result['status']='failed'
    with store.db(write=True) as db:
        db.execute("INSERT INTO attempts(id,job_id,number,status,started) VALUES('a','job',1,'running',1)")
    progress={'analysis_error_code':code} if code else {}
    assert publish_job(store,'job',result,attempt=1,outcome_status='failed',outcome_progress=progress)
    with store.db() as db:
        job=db.execute("SELECT status,error_code FROM jobs WHERE id='job'").fetchone()
        attempt=db.execute("SELECT status,reason FROM attempts WHERE job_id='job'").fetchone()
    assert tuple(job)==('failed',code or 'analysis_failed')
    assert tuple(attempt)==('failed',code or 'analysis_failed')
