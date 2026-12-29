import hashlib
import json

import pytest

from test_workbench_app import service

API='/api/workbench/v1'


def submit(service,**extra):
    app,client,headers,project,_=service
    base=API+'/projects/'+project['id']
    uploaded=client.post(base+'/uploads',params={'name':'matching.ftrace'},
        content=b'synthetic',headers=headers).json()
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    payload=dict(request_key='matching',dataset_ids=[uploaded['id']],profile_id=profile,**extra)
    response=client.post(base+'/frame-matching',json=payload,headers=headers)
    assert response.status_code==202,response.text
    return response.json(),payload


def publish(service,job,*,indexed=True,identities=None):
    app,_,_,project,_=service
    findings=[]
    for i in range(4):
        findings.append(dict(observation_id='frame-'+str(i),side='target',source_id='source',
            thread_id=100,start_ns=i*100,end_ns=i*100+50,scope={'application':'<script>alert(1)</script>'},
            frame_card=dict(target={'vsync_id':i,'frame_duration_ms':50,'trace_url':'PRIVATE'},
                baseline={'vsync_id':i+10,'trace_url':'PRIVATE'},
                baseline_match={'matched':i==0,'reference_only':i==1,'score':.9})))
    findings.insert(1,dict(observation_id='baseline',side='baseline',frame_card={}))
    if identities:findings[0]['frame_card']['baseline_match'].update(identities)
    value=dict(frame_card_schema='frame-card-checkpoint/1',status='succeeded',
        frame_page_overview=dict(comparison_enabled=True,target_frame_count=4,
            matched_frame_count=1,reference_frame_count=1,unmatched_frame_count=2,match_ratio=25),
        overview=dict(version_comparison={'target_frame_count':4},operation_comparison={'status':'available'}),
        findings=findings)
    path=app.state.store.project_dir(project['id'])/'matching-result.json'
    if indexed:
        from perfsage.vnext.result_store import write_result
        write_result(path,value)
    else:path.write_text(json.dumps(value),encoding='utf8')
    with app.state.store.db(write=True) as db:
        db.execute('INSERT INTO artifacts(id,job_id,project_id,name,path,media_type,access,sha256) VALUES(?,?,?,?,?,?,?,?)',
            ('matching-artifact',job['id'],project['id'],'analysis.json',str(path),'application/json','report',
             hashlib.sha256(path.read_bytes()).hexdigest()))
        db.execute("UPDATE jobs SET status='completed' WHERE id=?",(job['id'],))
    return path,value


def test_published_matching_preserves_saved_process_and_thread_identity(service):
    _,client,_,_,_=service
    job,_=submit(service)
    identities=dict(
        target_thread_identity=dict(source_id='target',process_id=100,process_name='com.example.real',
                                    thread_id=100,thread_name='com.example.app',thread_role='main'),
        baseline_thread_identity=dict(source_id='baseline',process_id=400,process_name='com.example.real',
                                      thread_id=401,thread_name='com.example.app',thread_role='worker'))
    publish(service,job,identities=identities)
    response=client.get(job['result_url'])
    assert response.status_code==200,response.text
    assert all(response.json()['items'][0]['match'][key]==value for key,value in identities.items())


def test_frame_matching_exclusions_are_published_with_their_reason(tmp_path):
    from perfsage.vnext.result_store import write_result
    from perfsage.workbench.frame_matching import _read_page, render_summary
    path=tmp_path/'excluded.json'
    gap=dict(matched=False,not_applicable=True,comparison_exclusion='missing_case',reason='基线缺少相同测试用例')
    overview=dict(comparison_enabled=True,target_frame_count=1,comparable_frame_count=0,
                  excluded_frame_count=1,matched_frame_count=0,unmatched_frame_count=0,match_ratio=None)
    write_result(path,dict(frame_card_schema='frame-card-checkpoint/1',status='succeeded',
        frame_page_overview=overview,findings=[dict(observation_id='one',side='target',
        frame_card=dict(target={'vsync_id':7},baseline_match=gap))]))
    result=_read_page(path,10,0)
    assert result['items'][0]['match']==gap
    html=render_summary(dict(result,job_id='test',job_status='completed'))
    assert '不参与匹配的帧数' in html and '无可比帧' in html and gap['reason'] in html
    assert '按新增问题记账' not in html


@pytest.mark.parametrize('indexed',[False,True])
def test_backend_submit_query_summary_integrity_and_auth(service,indexed,monkeypatch):
    from perfsage.workbench import frame_matching
    app,client,headers,project,_=service
    job,payload=submit(service)
    assert job['id'] in [row['id'] for row in client.get(API+'/jobs').json()['items']]
    assert client.get(job['result_url']).status_code==409
    repeated=client.post(API+'/projects/'+project['id']+'/frame-matching',json=payload,headers=headers)
    assert repeated.status_code==202 and repeated.json()['id']==job['id']
    assert client.post(API+'/projects/'+project['id']+'/frame-matching',json=payload).status_code==403
    path,value=publish(service,job,indexed=indexed)
    response=client.get(job['result_url'],params={'limit':2})
    assert response.status_code==200,response.text
    result=response.json()
    assert result['summary']==value['frame_page_overview']
    assert result['version_comparison']==value['overview']['version_comparison']
    assert [row['target_observation_id'] for row in result['items']]==['frame-0','frame-1']
    assert result['items'][1]['match']['reference_only']
    assert 'PRIVATE' not in response.text
    assert result['next_cursor']==2
    second=client.get(job['result_url'],params={'limit':2,'cursor':2}).json()
    assert [row['target_observation_id'] for row in second['items']]==['frame-2','frame-3']
    assert second['next_cursor'] is None
    exact=client.get(job['result_url'],params={'observation_id':'frame-2'})
    assert exact.status_code==200,exact.text
    assert [row['target_observation_id'] for row in exact.json()['items']]==['frame-2']
    assert client.get(job['result_url'],params={'observation_id':'baseline'}).status_code==404
    def unexpected_read(*args):
        pytest.fail('the HTML representation must reuse the matching projection')
    monkeypatch.setattr(frame_matching, '_read_page', unexpected_read)
    report=client.get(job['report_url'],params={'format':'html','limit':2})
    assert report.status_code==200 and 'text/html' in report.headers['content-type']
    assert '<script>' not in report.text and '&lt;script&gt;' in report.text
    assert '下一页匹配明细' in report.text and "default-src 'none'" in report.headers['content-security-policy']
    path.write_text('changed',encoding='utf8')
    assert client.get(job['result_url']).json()['error_code']=='artifact_changed'
    client.post(API+'/logout',json={},headers=headers)
    assert client.get(job['result_url']).status_code==401


@pytest.mark.parametrize('params',[{'limit':0},{'limit':1001},{'cursor':-1},{'format':'csv'},{'unknown':'x'}])
def test_query_validation(params):
    from perfsage.workbench.frame_matching import validate_query
    from perfsage.workbench.contracts import WorkbenchError
    with pytest.raises(WorkbenchError) as error:
        validate_query(params)
    assert error.value.code=='invalid_frame_matching_query'


def test_non_trace_rejected_and_unknown_result_not_fabricated(service):
    app,client,headers,project,_=service
    job,payload=submit(service)
    payload.update(request_key='startup',kind='startup')
    assert client.post(API+'/projects/'+project['id']+'/frame-matching',json=payload,headers=headers).status_code==422
    path,_=publish(service,job,indexed=False)
    path.write_text(json.dumps({'findings':[]}),encoding='utf8')
    with app.state.store.db(write=True) as db:
        db.execute('UPDATE artifacts SET sha256=? WHERE job_id=?',
            (hashlib.sha256(path.read_bytes()).hexdigest(),job['id']))
    assert client.get(job['result_url']).json()['error_code']=='frame_matching_schema_unsupported'
    path.unlink()
    response=client.get(job['result_url'])
    assert response.status_code==409 and response.json()['error_code']=='frame_matching_unavailable'


def test_shared_directory_backend_admission(service,tmp_path):
    app,client,headers,project,_=service
    shared=tmp_path/'shared';shared.mkdir()
    (shared/'one.ftrace').write_text('synthetic',encoding='utf8')
    with app.state.store.db(write=True) as db:
        db.execute('INSERT INTO import_roots(id,project_id,path,label) VALUES(?,?,?,?)',
            ('shared',project['id'],str(shared),'shared'))
    base=API+'/projects/'+project['id']
    prepared=client.post(base+'/datasets',headers=headers,json={
        'sources':[dict(root_id='shared',relative_path='.',side='target',kind='trace')]} )
    assert prepared.status_code==202,prepared.text
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    response=client.post(base+'/frame-matching',headers=headers,json=dict(
        request_key='shared-match',dataset_ids=[prepared.json()['id']],profile_id=profile))
    assert response.status_code==202,response.text
    assert client.get(response.json()['status_url']).status_code==200


def test_version_backend_admission(tmp_path,internal_tool):
    from test_workbench_version_flow import service as version_service,group
    from perfsage.workbench.cli import basic_profile
    _,config=internal_tool
    app,client,headers,base=version_service(tmp_path,config)
    basic_profile(app.state.store)
    registered=client.post(base+'/version-import',headers=headers,
        json=dict(groups=[group(client,headers,base)],request_key='version-match-data'))
    assert registered.status_code==202,registered.text
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    response=client.post(base+'/frame-matching',headers=headers,json=dict(
        request_key='version-match',dataset_ids=[registered.json()['id']],profile_id=profile))
    assert response.status_code==202,response.text
    assert client.get(response.json()['status_url']).status_code==200


from test_workbench_version_flow import internal_tool


def test_html_summary_preserves_reference_and_partial_coverage():
    from perfsage.workbench.frame_matching import render_summary
    result=dict(job_id='synthetic',job_status='partial',result_status='partial',
        accounting='已保存结果',summary={},version_comparison={'count_comparison_available':False},
        operation_comparison={'count_comparison_available':False,'rows':[]},
        items=[dict(target_observation_id='frame',scope={'application':'<script>alert(1)</script>'},
            target={'vsync_id':123,'frame_duration_ms':50},baseline=None,
            match={'matched':False,'reference_only':True,'score':.9})],next_cursor=None)
    html=render_summary(result)
    assert '<script>' not in html and '&lt;script&gt;' in html
    assert '已匹配' in html and '同操作参考' not in html and '覆盖不完整' in html and '未提供' in html
    assert 'Vsync ID：123' in html and '目标丢帧数' in html
    assert '不能代表完整版本差异' in html


def test_actual_native_backend_shared_file_to_report(service,tmp_path,monkeypatch):
    """Synthetic ftrace, actual worker/native execution and artifact publication."""
    import os
    assert os.environ.get('PERFSAGE_NATIVE_LIBRARY'),'set an explicit G-drive native library'
    from test_native_frame_matching_parity import _trace
    from test_workbench_version_flow import run_prepare
    from perfsage.vnext.result_store import read_result
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS',str(tmp_path/'markers.sqlite'))
    app,client,headers,project,_=service
    base=API+'/projects/'+project['id'];ids=[]
    shared=tmp_path/'native-shared';shared.mkdir()
    with app.state.store.db(write=True) as db:
        db.execute('INSERT INTO import_roots(id,project_id,path,label) VALUES(?,?,?,?)',
            ('native-shared',project['id'],str(shared),'native-shared'))
    for side,duration in [('target',.050),('baseline',.010)]:
        directory=shared/side/'matching_1'/'hitrace';directory.mkdir(parents=True)
        path=directory/'one.ftrace'
        _trace(path,[(1,1.,duration,['performTraversals','draw'])])
        uploaded=client.post(base+'/datasets',headers=headers,json={'sources':[
            dict(root_id='native-shared',relative_path=side+'/matching_1/hitrace/one.ftrace',side=side,kind='trace')]})
        assert uploaded.status_code==202,uploaded.text
        result=run_prepare(app,uploaded.json()['job']['id'])
        assert result['status']=='completed',dict(result)
        ids.append(uploaded.json()['id'])
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    with app.state.store.db(write=True) as db:
        config=json.loads(db.execute('SELECT config FROM profiles WHERE id=?',(profile,)).fetchone()[0])
        config['frame_platform']='aosp';config['application_name']='com.example.app'
        config['jank_detection']['mode']='frame_duration'
        db.execute('UPDATE profiles SET config=? WHERE id=?',(json.dumps(config),profile))
    response=client.post(base+'/frame-matching',headers=headers,json=dict(
        request_key='actual-match',dataset_ids=ids,dataset_roles=dict(zip(ids,['target','baseline'])),
        profile_id=profile,mode='frame_duration',frame_platform='aosp',test_case_names=['matching']))
    assert response.status_code==202,response.text
    job=response.json()
    result=run_prepare(app,job['id'])
    assert result['status']=='completed',dict(result)
    response=client.get(job['result_url'])
    assert response.status_code==200,response.text
    value=response.json()
    with app.state.store.db() as db:
        artifact=db.execute("SELECT path FROM artifacts WHERE job_id=? AND name='analysis.json'",(job['id'],)).fetchone()
    canonical=read_result(artifact['path'],keys=('frame_page_overview',))
    assert value['summary']==canonical['frame_page_overview']
    assert value['summary']['target_frame_count']>0 and value['items']
    # No operation catalogue is supplied: retain the native unmatched decision,
    # rather than invent correspondence just because both traces have a frame.
    assert 'matched' in value['items'][0]['match']
    assert client.get(job['report_url']).status_code==200
