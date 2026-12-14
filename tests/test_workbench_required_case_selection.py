from pathlib import Path

import pytest

from test_workbench_version_paths import local_tool
from test_workbench_version_flow import service, group, run_prepare
from test_workbench_app import service as upload_service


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
    if kind == 'startup':
        assert missing.status_code == 202, missing.text
        return
    else:
        assert missing.status_code == 400, missing.text
        assert missing.json()['error_code'] == 'test_case_required'
    selected = client.post(base + '/jobs', headers=headers, json=dict(payload, test_case_names=['music']))
    assert selected.status_code == 202, selected.text
    if kind=='trace':
        focused=client.post(base+'/jobs',headers=headers,json=dict(payload,request_key='single-focus',
            test_case_names=['music'],application_name='微信',analysis_intent='核查调度延迟'))
        assert focused.status_code==202,focused.text
        with app.state.store.db() as db:
            import json
            request=json.loads(db.execute('SELECT request FROM jobs WHERE id=?',(focused.json()['id'],)).fetchone()[0])
        assert (request['application_name'],request['analysis_intent'],request['workbench_agent_policy'])==('微信','核查调度延迟','version-goal/7')


@pytest.mark.parametrize('kind',['trace','startup'])
@pytest.mark.parametrize('case_names',[(None,None),('music',None),(None,'music'),('music','camera'),('music','music')])
def test_comparison_without_case_selection_preserves_both_inputs(upload_service,kind,case_names):
    import json
    from perfsage.workbench.inputs import prepare_dataset
    from perfsage.workbench.worker import frozen_inputs
    from test_workbench_version_flow import TRACE
    app,client,headers,project,_=upload_service
    base='/api/workbench/v1/projects/'+project['id'];datasets=[]
    for side,case in zip(('target','baseline'),case_names):
        data=client.post(base+'/uploads',params=dict(name=side+'.ftrace'),content=TRACE,headers=headers).json()
        manifest=prepare_dataset(app.state.store,data['id'])
        if case:
            for entry in manifest['entries']:entry['prepared_context']=dict(case_directory='/capture/'+case+'_01')
            with app.state.store.db(write=True) as db:
                db.execute('UPDATE datasets SET manifest=? WHERE id=?',(json.dumps(manifest),data['id']))
        datasets.append(data['id'])
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    response=client.post(base+'/jobs',headers=headers,json=dict(request_key='no-case-selection',kind=kind,
        profile_id=profile,dataset_ids=datasets,dataset_roles=dict(zip(datasets,('target','baseline')))))
    if kind=='trace' and all(case_names):
        assert response.status_code==400,response.text
        assert response.json()['error_code']==('test_case_required' if len(set(case_names))==1 else 'no_common_test_cases')
        return
    assert response.status_code==202,response.text
    with app.state.store.db() as db:
        job=dict(db.execute('SELECT * FROM jobs WHERE id=?',(response.json()['id'],)).fetchone())
    request=json.loads(job['request'])
    assert 'test_case_names' not in request and 'test_case_name' not in request
    entries=frozen_inputs(app.state.store,job,request)
    assert len(entries)==2 and {entry['side'] for entry in entries}=={'target','baseline'}
