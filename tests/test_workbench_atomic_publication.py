import pytest

from test_workbench_app import service
from test_workbench_artifacts import registered
from perfsage.workbench.artifacts import publish_job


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
