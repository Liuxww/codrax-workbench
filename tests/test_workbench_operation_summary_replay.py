import json
from time import monotonic, sleep, time

import pytest
from fastapi.testclient import TestClient

from perfsage.vnext import summary_agent
from perfsage.workbench.app import create_app


def test_replay_monitor_only_reports_live_calls_and_redacts_other_owners(tmp_path):
    from perfsage.model_pool import role_activity
    from perfsage.workbench.storage import Store
    from perfsage.workbench.version_summary_replay import VersionSummaryReplays
    replays=VersionSummaryReplays(Store(tmp_path).initialize(),dict(enabled=True))
    settings=replays.model_settings(dict(owner='reader',job_id='job-7'))
    with pytest.raises(ValueError),role_activity(settings,'version'):
        assert replays.running_calls('reader')==[dict(role='version',job_id='job-7')]
        assert replays.running_calls('other')==[dict(role='version',job_id=None)]
        raise ValueError('interrupted')
    assert not replays.running_calls('reader')


@pytest.mark.parametrize('platform', ['default', 'harmony', 'guest'])
def test_single_operation_replay_inspects_generates_and_publishes_separate_preview(tmp_path, monkeypatch, platform):
    settings = dict(enabled=True, endpoints=[dict(id='fixture', url='https://offline.invalid',
                                                  model='fixture', api_key='fixture')])
    app = create_app(tmp_path, hosts=('testserver',), origins=('http://testserver',), assistant_model=settings)
    auth, store = app.state.auth, app.state.store
    password = 'synthetic-password-1234'
    user = auth.create_user('analyst', password, admin=True)
    project = auth.create_project(user, 'saved operation', user['id'])
    analysis = store.project_dir(project['id'])/'analysis.json'
    metrics = ['traversal', 'draw-VRI', 'postAndWait', 'measure', 'Binder']
    comparison = dict(baseline=dict(value=2_000_000, coverage='complete'),
                      current=dict(value=8_000_000, coverage='complete', caliber='closed_sync_span'),
                      delta=6_000_000)
    frame = dict(status='succeeded', investigation_id='sample', context_basis='comparable_stage',
                 target_frame=dict(observation_id='sample'), investigation_json=dict(
                     comparisons=[dict(comparison, metric=metric) for metric in metrics]))
    row = dict(app_name='App', test_scene_name='Case', atom_scene_operation='Cold start',
               target_count=5, baseline_count=2, frame_count_delta=3,
               operation_evidence=dict(summary_html='<p>已保存的预分析。</p>'), agent_analysis=dict(
                   status='succeeded', frame_comparisons=[frame]))
    overview = dict(version_comparison=dict(target_frame_count=5, baseline_frame_count=2,
                                            frame_count_delta=3, frame_count_delta_ratio=1.5),
                    operation_comparison=dict(rows=[row]))
    result = dict(overview=overview, report_layout=dict(has_baseline=True, metric_kind='jank'))
    if platform != 'default':
        result['platform_reports'] = {platform:dict(result)}
        # Legacy zero-jank companions can still contain generated HTML.
        companion = 'guest' if platform == 'harmony' else 'harmony'
        result['platform_reports'][companion] = dict(overview=dict(
            version_comparison=dict(target_frame_count=0, baseline_frame_count=0),
            operation_comparison=dict(rows=[dict(row, target_count=0, baseline_count=0, frame_count_delta=0)])))
    analysis.write_text(json.dumps(result), encoding='utf-8')
    original = analysis.read_bytes()
    with store.db(write=True) as db:
        db.execute('INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,created,updated) '
                   'VALUES(?,?,?,?,?,?,?,?,?,?)',
                   ('job',project['id'],user['id'],'analysis','test','input','{}','completed',time(),time()))
        db.execute('INSERT INTO artifacts(id,job_id,project_id,name,path,media_type,access,sha256) VALUES(?,?,?,?,?,?,?,?)',
                   ('analysis','job',project['id'],'analysis.json',str(analysis),'application/json','internal','saved-hash'))
    model_calls = []

    async def request(settings, prompt, payload, check, *, validate, **kwargs):
        model_calls.append(payload)
        findings = [dict(text=f'{fact["metric"]} 多 6 ms。', refs=[ref], claim='measurement', priority='P1')
                    for ref,fact in payload['facts'].items() if fact['kind']=='measurement']
        return validate(dict(overview='布局遍历变慢。', overview_refs=findings[0]['refs'], items=findings))

    monkeypatch.setattr(summary_agent,'request_report_json',request)
    base = '/api/workbench/v1/jobs/job'
    replays = base+'/operation-summary-replays'
    with TestClient(app) as client:
        assert client.get(base+'/operation-summary-inputs').status_code==401
        login = client.post('/api/workbench/v1/login', json={'username':'analyst','password':password},
                            headers={'Origin':'http://testserver'})
        headers = {'Origin':'http://testserver','X-CSRF-Token':login.json()['csrf']}
        operation, = client.get(base+'/operation-summary-inputs').json()['items']
        assert operation['platform']==platform

        def run(mode):
            request = client.post(replays, json=dict(operation_id=operation['operation_id'], mode=mode,
                                                     platform=platform),headers=headers)
            assert request.status_code==202, request.text
            url = replays+'/'+request.json()['id']
            deadline = monotonic()+10
            while monotonic()<deadline:
                answer = client.get(url).json()
                if answer['status'] not in ('queued','running'):
                    assert answer['status']=='succeeded',answer
                    return answer
                sleep(.01)
            raise AssertionError('replay did not complete')

        inspected = run('inspect')
        assert model_calls==[]
        generated = run('generate')
        assert model_calls==[inspected['request']['payload']]
        assert inspected['request']['input_id']==generated['request']['input_id']
        finding, = generated['summary']['items']
        assert finding['text']=='traversal 多 6 ms。'
        assert finding['sample_observations']==[f'{metric} 多 6 ms。' for metric in metrics[1:]]
        preview = client.get(generated['preview_url'])
        assert preview.status_code==200
        assert '操作小结回放' in preview.text and 'postAndWait 多 6 ms。' in preview.text
    assert analysis.read_bytes()==original


def test_version_replay_uses_verified_packet_from_a_completed_summary(tmp_path, monkeypatch):
    from perfsage.vnext import version_summary
    from perfsage.vnext.result_store import write_result
    from perfsage.workbench.worker import execution_run
    from test_summary_publication import _version_retry_fixture

    app=create_app(tmp_path,hosts=('testserver',),origins=('http://testserver',),
                   assistant_model=dict(enabled=True,endpoints=[dict(id='fixture',url='https://offline.invalid',
                                                                     model='fixture',api_key='fixture')]))
    auth,store=app.state.auth,app.state.store
    password='synthetic-password-1234'
    actor=auth.create_user('analyst',password,admin=True)
    project=auth.create_project(actor,'saved version replay',actor['id'])
    job=dict(id='version-job',project_id=project['id'],engine_run_id='run',request='{}',projection=None)
    destination=execution_run(store,job)
    destination.parent.mkdir(parents=True)
    version_dir,saved,_=_version_retry_fixture(destination.parent)
    assert version_dir==destination
    saved['overview']['agent_version_summary']=dict(status='succeeded',html='<p>生产版本总结</p>')
    saved['overview']['version_comparison']['frame_count_delta_ratio']=100.0
    analysis=destination/'analysis.json'
    write_result(analysis,saved)
    original=analysis.read_bytes()
    with store.db(write=True) as db:
        db.execute('INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,engine_run_id,created,updated) '
                   'VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                   (job['id'],project['id'],actor['id'],'analysis','test','input','{}','completed','run',time(),time()))
        db.execute('INSERT INTO artifacts(id,job_id,project_id,name,path,media_type,access,sha256) VALUES(?,?,?,?,?,?,?,?)',
                   ('version-analysis',job['id'],project['id'],'analysis.json',str(analysis),'application/json','internal','saved-hash'))
    calls=[]

    def compose(context,result,facts,settings,*,cancelled,allow_trace_supplement):
        assert not allow_trace_supplement and context.run.is_relative_to(tmp_path/'version-summary-replays')
        assert facts[0].read_bytes()==(destination/'operation-summaries/version-investigation-old/input.jsonl').read_bytes()
        calls.append(facts)
        return dict(result,overview=dict(result['overview'],agent_version_summary=dict(status='succeeded',html='<p>回放版本总结</p>')))

    monkeypatch.setattr(version_summary,'add_investigation',compose)
    endpoint='/api/workbench/v1/jobs/'+job['id']+'/version-summary-replays'
    with TestClient(app) as client:
        login=client.post('/api/workbench/v1/login',json=dict(username='analyst',password=password),
                          headers={'Origin':'http://testserver'})
        headers={'Origin':'http://testserver','X-CSRF-Token':login.json()['csrf']}

        def replay(mode):
            accepted=client.post(endpoint,json={'mode':mode},headers=headers)
            assert accepted.status_code==202,accepted.text
            deadline=monotonic()+10
            while monotonic()<deadline:
                answer=client.get(endpoint+'/'+accepted.json()['id']).json()
                if answer['status'] not in ('queued','running'):
                    assert answer['status']=='succeeded',answer
                    return answer
                sleep(.01)
            raise AssertionError('version replay did not finish')

        inspected=replay('inspect')
        assert not calls and inspected['request']['input_record_count']==1
        generated=replay('generate')
        assert len(calls)==1 and generated['source_input_sha256']==inspected['source_input_sha256']
        assert '生产版本总结' in generated['original_summary']['html']
        preview=client.get(generated['preview_url'])
        assert preview.status_code==200 and '回放版本总结' in preview.text
    assert analysis.read_bytes()==original
