import json
import time

from fastapi.testclient import TestClient

from perfsage.workbench.app import create_app
from perfsage.workbench.artifacts import publish_job
from perfsage.workbench.cli import basic_profile
from test_workbench_app import service
from test_workbench_version_flow import TRACE, group, internal_tool, run_prepare, service as version_service


API = '/api/workbench/v1'


def wait_for(client, url, condition):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        response = client.get(url)
        if condition(response):
            return response
        time.sleep(.05)
    raise AssertionError(response.text)


def test_shared_request_resumes_after_restart_and_uses_normal_report(service, tmp_path):
    app, client, headers, project, _ = service
    store = app.state.store
    trace = tmp_path / 'shared' / 'target.ftrace'
    trace.parent.mkdir()
    trace.write_bytes(TRACE)
    with store.db(write=True) as db:
        db.execute('INSERT INTO import_roots(id,project_id,path,label) VALUES(?,?,?,?)',
                   ('root_test', project['id'], str(trace.parent), 'synthetic'))
    payload = dict(request_key='external-1',
                   source=dict(type='shared', root_id='root_test', target=trace.name),
                   analysis=dict(kind='trace', analysis_intensity='low'))
    assert client.post(API + '/analysis-requests', json=payload).status_code == 403
    accepted = client.post(API + '/analysis-requests', headers=headers, json=payload)
    assert accepted.status_code == 202, accepted.text
    receipt = accepted.json()
    url = receipt['report_url']
    assert client.post(API + '/analysis-requests', headers=headers, json=payload).json() == receipt
    conflict = client.post(API + '/analysis-requests', headers=headers,
                           json=dict(payload, analysis=dict(kind='startup')))
    assert conflict.status_code == 409 and conflict.json()['error_code'] == 'idempotency_conflict'
    assert TestClient(app).get(url).status_code == 401
    pending = client.get(url)
    assert pending.status_code == 202 and pending.headers['retry-after'] == '2'
    assert len(pending.json()['prepare_job_ids']) == 1
    assert run_prepare(app, pending.json()['prepare_job_ids'][0])['status'] == 'completed'

    restarted = create_app(store.root, hosts=('testserver',), origins=('http://testserver',))
    with TestClient(restarted, cookies=client.cookies) as restarted_client:
        progress = wait_for(restarted_client, url, lambda reply: 'job_id' in reply.json()).json()
        job_id = progress['job_id']
        job = restarted_client.get(f'{API}/jobs/{job_id}').json()
        assert job['kind'] == 'analysis' and job['status'] == 'queued'
        viewer = TestClient(restarted)
        login = viewer.post(API + '/login', headers={'Origin': 'http://testserver'},
                            json={'username': 'outsider', 'password': 'synthetic-password-1234'})
        assert login.status_code == 200 and not login.json()['user']['admin']
        items = viewer.get(API + '/jobs?limit=20').json()['items']
        visible = next(item for item in items if item['id'] == job_id)
        assert visible['creator_name'] == 'analyst' and visible['kind'] == 'analysis'
        assert 'cancel' not in visible['allowed_actions']
        report_path = store.project_dir(project['id']) / 'report.html'
        report_path.write_text('<html>published report</html>', encoding='utf-8')
        result_path = report_path.with_name('result.json')
        result_path.write_text('{"findings":[]}', encoding='utf-8')
        with store.db(write=True) as db:
            assert db.execute("SELECT COUNT(*) FROM jobs WHERE kind='prepare'").fetchone()[0] == 1
            row = db.execute('SELECT request FROM jobs WHERE id=?', (job_id,)).fetchone()
            assert list(json.loads(row['request'])['dataset_roles'].values()) == ['target']
            db.execute("UPDATE jobs SET attempt=1,status='running',engine_run_id='test-run' WHERE id=?", (job_id,))
        engine_output = dict(status='completed', run_id='test-run',
                             artifacts={'report.html': str(report_path), 'result.json': str(result_path)})
        assert publish_job(store, job_id, engine_output, attempt=1, outcome_status='completed')
        downloaded = restarted_client.get(url)
        assert downloaded.status_code == 200, downloaded.text[:1000]
        assert downloaded.headers['x-analysis-status'] == 'completed'
        assert 'attachment' in downloaded.headers['content-disposition']
        artifacts = restarted_client.get(f'{API}/jobs/{job_id}/artifacts').json()['items']
        report = next(item for item in artifacts if item['name'] == 'codrax-report.html')
        legacy = restarted_client.get(f'{API}/artifacts/{report["id"]}/download')
        assert downloaded.content == legacy.content


def test_prepare_failure_does_not_submit_analysis(service, tmp_path):
    app, client, headers, project, _ = service
    with app.state.store.db(write=True) as db:
        db.execute('INSERT INTO import_roots(id,project_id,path,label) VALUES(?,?,?,?)',
                   ('root_test', project['id'], str(tmp_path), 'synthetic'))
    accepted = client.post(API + '/analysis-requests', headers=headers, json={
        'request_key': 'missing-file',
        'source': {'type': 'shared', 'root_id': 'root_test', 'target': 'absent.ftrace'},
        'analysis': {'kind': 'trace'},
    })
    assert accepted.status_code == 202, accepted.text
    url = accepted.json()['report_url']
    job = run_prepare(app, client.get(url).json()['prepare_job_ids'][0])
    assert job['status'] == 'failed'
    with client:
        failure = client.get(url)
        assert failure.status_code == 409
        assert failure.json()['stage'] == 'prepare'
        assert failure.json()['error_code'] == job['error_code']
    with app.state.store.db() as db:
        assert not db.execute("SELECT 1 FROM jobs WHERE kind='analysis'").fetchone()


def test_existing_version_dataset_submits_without_a_prepare_job(tmp_path, internal_tool):
    state, config = internal_tool
    app, client, headers, base = version_service(tmp_path, config)
    basic_profile(app.state.store)
    registered = client.post(base + '/version-import', headers=headers, json={
        'request_key': 'register-version',
        'groups': [group(client, headers, base)],
    }).json()
    assert registered['status'] == 'registered'
    accepted = client.post(API + '/analysis-requests', headers=headers, json={
        'request_key': 'use-version',
        'source': {'type': 'dataset', 'dataset_ids': [registered['id']]},
        'analysis': {'kind': 'trace'},
    })
    assert accepted.status_code == 202, accepted.text
    with client:
        url = accepted.json()['report_url']
        progress = wait_for(client, url, lambda reply: reply.status_code == 409 or 'job_id' in reply.json())
        assert progress.status_code == 202, progress.text
        assert progress.json()['status'] == 'queued'
    with app.state.store.db() as db:
        assert [row[0] for row in db.execute('SELECT kind FROM jobs')] == ['analysis']
    assert not any(call['action'] == 'download' for call in state['calls'])
