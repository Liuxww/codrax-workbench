"""Published startup cohort statistics reuse saved native measurements."""
import hashlib
import json
from copy import deepcopy
from io import BytesIO

import pytest

from perfsage.workbench.statistics import statistics_intent, project_startup_statistics, validate_query, excel_bytes
from perfsage.workbench.contracts import WorkbenchError
from test_workbench_app import service


def saved_startup_result():
    return dict(schema_version='startup-preview-1', native_startup_schema='native-startup-calculations/1',
        applications=[dict(business_identity=dict(application_name='demo', test_case_name='launch',
            operation_name='open', operation_ordinal=1, startup_type='cold', metric_definition_id='startup',
            definition_revision='1'), target_startup_count=3, baseline_startup_count=2,
            report_metrics=dict(first_frame=dict(target=dict(median=120.5), baseline=dict(median=100.25)),
                complete=dict(target=None, baseline=dict(median=200.0))),
            report_types=dict(target=dict(cold=3), baseline=dict(cold=2)))],
        findings=[], startups=[], errors=[])


def publish_startup(service, value, indexed=False):
    app, client, headers, project, _ = service
    base='/api/workbench/v1/projects/'+project['id']
    dataset=client.post(base+'/uploads',params={'name':'startup.ftrace'},content=b'synthetic',headers=headers).json()
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    response=client.post(base+'/jobs',json=dict(request_key='startup-statistics',dataset_ids=[dataset['id']],
        profile_id=profile,kind='startup',analysis_intensity='low'),headers=headers)
    assert response.status_code==202,response.text
    job=response.json()
    path=app.state.store.project_dir(project['id'])/'startup-result.json'
    if indexed:
        from perfsage.vnext.result_store import write_result
        write_result(path,value)
    else:path.write_text(json.dumps(value),encoding='utf-8')
    with app.state.store.db(write=True) as db:
        db.execute('INSERT INTO artifacts(id,job_id,project_id,name,path,media_type,access,sha256) VALUES(?,?,?,?,?,?,?,?)',
            ('art-startup-statistics',job['id'],project['id'],'result.json',str(path),'application/json','report',
             hashlib.sha256(path.read_bytes()).hexdigest()))
    return job,path


def test_startup_statistics_intent_uses_explicit_cohort_and_measurement():
    query=statistics_intent('统计启动首帧耗时，比较目标和基线')
    assert query==dict(group='startup_cohort',metric='first_frame_ms',side='all',chart='auto')
    assert statistics_intent('统计基线启动完成阶段耗时')['metric']=='content_ms'
    assert statistics_intent('统计启动响应阶段耗时')['metric']=='response_ms'
    assert statistics_intent('统计启动首帧阶段耗时')['metric']=='present_ms'
    assert statistics_intent('统计启动完成耗时')['metric']=='complete_ms'
    assert statistics_intent('统计启动次数')['metric']=='count'
    assert statistics_intent('绘制启动图表')['metric']=='count'
    assert statistics_intent('统计启动耗时')==dict(unsupported=True)
    assert statistics_intent('统计启动时长')==dict(unsupported=True)
    for qualifier in ('最大耗时', '最小耗时', '最长时长', '最短时长', '总耗时', '总时长'):
        assert statistics_intent('统计启动首帧'+qualifier)==dict(unsupported=True)
    assert statistics_intent('统计启动平均耗时')==dict(unsupported=True)
    assert statistics_intent('统计启动p95耗时')==dict(unsupported=True)
    assert statistics_intent('按根因统计启动影响时长')==dict(unsupported=True)
    assert statistics_intent('提交分析并统计启动次数') is None


def test_startup_projection_preserves_native_cohorts_missing_and_nonadditive_metrics(monkeypatch):
    monkeypatch.setattr('perfsage.native_unit.execute',lambda *args,**kwargs:pytest.fail('no Trace reanalysis'))
    value=saved_startup_result()
    second=deepcopy(value['applications'][0])
    second['business_identity']['test_case_name']='another'
    second['target_startup_count']=1
    second['report_metrics']['first_frame']['target']['median']=900.125
    value['applications'].append(second)
    before=deepcopy(value)
    result=project_startup_statistics(value,metric='first_frame_ms',side='all')
    assert result['total'] is None
    assert len(result['rows'])==4
    assert {row['first_frame_ms'] for row in result['rows']}=={120.5,100.25,900.125}
    assert len({row['name'] for row in result['rows']})==2
    assert result['rows'][0]['business_identity']['test_case_name']=='another'
    assert all(row['response_ms'] is None for row in result['rows'])
    assert value==before
    counts=project_startup_statistics(value,side='all')
    assert counts['total']==8 and counts['observation_count']==8
    assert project_startup_statistics(dict(value,applications=[]))['rows']==[]
    del value['applications'][0]['report_metrics']
    assert project_startup_statistics(value)['rows'][0]['first_frame_ms'] is None


def test_startup_export_and_saved_conversation_keep_same_query():
    from openpyxl import load_workbook
    from perfsage.workbench.conversations import validate_snapshot
    value=saved_startup_result()
    value['applications'][0]['business_identity']['application_name']='=HYPERLINK("bad")'
    result=project_startup_statistics(value,metric='first_frame_ms',side='all')
    book=load_workbook(BytesIO(excel_bytes(result)))
    sheet=book['统计数据']
    assert sheet['B2'].data_type=='s' and '=HYPERLINK' in sheet['B2'].value
    assert sheet['G1'].value=='自启动开始至首帧中位数(ms)'
    assert sheet['G2'].value==120.5 and sheet['H2'].value is None
    assert '不跨组求和或平均' in book['统计口径']['A2'].value
    ref=dict(job_id='job-'+'a'*32,**result['query'])
    snapshot,_=validate_snapshot(dict(messages=[dict(role='assistant',content='启动统计',statistics=ref)]))
    assert snapshot['messages'][0]['statistics']==ref


@pytest.mark.parametrize('mutation',[
    lambda value:value.pop('native_startup_schema'),
    lambda value:value['applications'].append(deepcopy(value['applications'][0])),
    lambda value:value['applications'][0].update(target_startup_count=-1),
    lambda value:value['applications'][0]['report_metrics']['first_frame']['target'].update(median=float('nan')),
])
def test_invalid_saved_startup_statistics_fail_explicitly(mutation):
    value=saved_startup_result();mutation(value)
    with pytest.raises(WorkbenchError) as caught:project_startup_statistics(value)
    assert caught.value.code=='statistics_schema_unsupported'
    with pytest.raises(WorkbenchError):validate_query(group='startup_cohort',metric='impact_ms')
    with pytest.raises(WorkbenchError):validate_query(group='application',metric='first_frame_ms')


@pytest.mark.parametrize('indexed',[False,True])
def test_startup_result_statistics_route(service,indexed,monkeypatch):
    app,client,headers,_,_=service
    job,path=publish_startup(service,saved_startup_result(),indexed)
    endpoint='/api/workbench/v1/jobs/'+job['id']+'/statistics'
    response=client.get(endpoint)
    assert response.status_code==200,response.text
    result=response.json()
    assert result['query']['group']=='startup_cohort'
    assert result['rows'][0]['count']==3
    assert result['rows'][0]['first_frame_ms']==120.5
    assert result['rows'][0]['complete_ms'] is None
    both=client.get(endpoint,params=dict(group='startup_cohort',metric='first_frame_ms',side='all'))
    assert both.status_code==200,both.text
    assert both.json()['total'] is None and len(both.json()['rows'])==2
    assert client.get(endpoint,params=dict(group='application')).status_code==400
    excel=client.get(endpoint,params=dict(group='startup_cohort',metric='first_frame_ms',side='all',format='xlsx'))
    assert excel.status_code==200 and excel.content.startswith(b'PK')
    from perfsage.workbench import assistant
    monkeypatch.setattr(assistant,'plan',lambda *args,**kwargs:pytest.fail('statistics must not call a model'))
    reply=client.post('/api/workbench/v1/assistant/plan',json=dict(message='统计启动首帧耗时，比较目标和基线',
        selected_job_id=job['id']),headers=headers)
    assert reply.status_code==200,reply.text
    assert reply.json()['plan']['action']=='statistics'
    assert reply.json()['plan']['statistics']['rows']==both.json()['rows']
    with app.state.store.db(write=True) as db:
        db.execute("UPDATE artifacts SET state='archived' WHERE id='art-startup-statistics'")
    assert client.get(endpoint).status_code==409
    with app.state.store.db(write=True) as db:
        db.execute("UPDATE artifacts SET state='published' WHERE id='art-startup-statistics'")
    assert client.get(endpoint).status_code==200
    path.write_text('changed',encoding='utf-8')
    assert client.get(endpoint).status_code==409
    client.post('/api/workbench/v1/logout',json={},headers=headers)
    assert client.get(endpoint).status_code==401
