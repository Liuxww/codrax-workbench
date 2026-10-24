from pathlib import Path

import pytest

from test_workbench_version_paths import local_tool
from test_workbench_version_flow import service, group, run_prepare


@pytest.mark.parametrize('kind', ['trace', 'startup', 'fence-gap'])
def test_new_analysis_requires_selection_when_cases_are_available(tmp_path, local_tool, kind):
    script = Path(local_tool['script'])
    script.write_text(script.read_text().replace('labels={}',
                      "labels={},trace_path='capture/music_01/hitrace/a.ftrace'"))
    app, client, headers, base = service(tmp_path / 'required-case', local_tool)
    imported = client.post(base + '/version-import', headers=headers,
                          json=dict(groups=[group(client, headers, base)], request_key='required-case')).json()
    if imported.get('job_id'):
        assert run_prepare(app, imported['job_id'])['status'] == 'completed'
    with app.state.store.db(write=True) as db:
        db.execute('INSERT INTO profiles(id,name,config) VALUES(?,?,?)', ('required-case', 'test', '{"workers":1}'))
    payload = dict(dataset_ids=[imported['id']], profile_id='required-case',
                   kind=kind, request_key='required-case-analysis')
    missing = client.post(base + '/jobs', headers=headers, json=payload)
    assert missing.status_code == 400, missing.text
    assert missing.json()['error_code'] == 'test_case_required'
    selected = client.post(base + '/jobs', headers=headers, json=dict(payload, test_case_names=['music']))
    assert selected.status_code == 202, selected.text
