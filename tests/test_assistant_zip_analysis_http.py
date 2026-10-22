"""HTTP path for a grounded multi-Trace archive analysis request."""
import io
import json
import zipfile

from test_workbench_app import service

REQUEST = '解析xxx.zip中的各个Trace里的deepseek的连续丢帧原因'


def test_stream_archive_request_then_submit_preserves_all_trace_input(service):
    app, client, headers, project, _ = service
    base = '/api/workbench/v1/projects/'+project['id']
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, 'w') as bundle:
        for name in ('first.ftrace', 'second.ftrace'):
            bundle.writestr(name, b'synthetic trace')
    data = client.post(base+'/uploads', params={'name': 'xxx.zip'},
        content=archive.getvalue(), headers=headers).json()
    profile = client.get(base+'/profiles').json()['items'][0]['id']
    response = client.post('/api/workbench/v1/assistant/stream', headers=headers,
        json=dict(message=REQUEST, profile_id=profile))
    assert response.status_code == 200, response.text
    events = [json.loads(line) for line in response.text.splitlines()]
    assert not [row for row in events if row['type'] == 'error']
    result = next(row['result'] for row in events if row['type'] == 'result')
    params = result['plan']['parameters']
    assert result['plan']['action'] == 'submit_analysis'
    assert params['dataset_ids'] == [data['id']]
    assert params['application_name'] == 'deepseek'
    assert params['analysis_kind'] == 'trace'
    submitted = client.post(base+'/jobs', headers=headers, json=dict(
        request_key='parse-zip', profile_id=profile, kind=params['analysis_kind'],
        dataset_ids=params['dataset_ids'], application_name=params['application_name']))
    assert submitted.status_code == 202, submitted.text
    with app.state.store.db() as db:
        request = json.loads(db.execute('SELECT request FROM jobs WHERE id=?',
            (submitted.json()['id'],)).fetchone()[0])
    assert request['dataset_ids'] == [data['id']]
    assert request['application_name'] == 'deepseek'
