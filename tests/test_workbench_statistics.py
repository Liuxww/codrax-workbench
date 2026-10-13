import hashlib
import json
from io import BytesIO

import pytest
from perfsage.workbench.statistics import aggregate_result, statistics_intent, excel_bytes
from perfsage.workbench.contracts import WorkbenchError


def finding(identity, app='音乐', side='target', duration=30_000_000, impact=10_000_000):
    return dict(observation_id=identity, side=side, metric_kind='jank', start_ns=0, end_ns=duration,
                scope=dict(application=app, test_case_name='播放', operation_name='滑动'),
                hypotheses=[dict(mechanism='running', status='supported', function_detail=dict(
                    name='measure', exclusive_running_ns=impact, calls=1))])


def test_statistics_share_primary_rule_and_deduplicate_by_side():
    value={'findings':[finding('one'),finding('one'),finding('two'),finding('one',side='baseline'),
                       dict(finding('control'),metric_kind='normal')]}
    result=aggregate_result(value,group='application')
    assert result['observation_count']==2
    assert result['rows'][0]['count']==2 and result['rows'][0]['duration_ms']==60
    assert result['rows'][0]['impact_ms']==20
    causes=aggregate_result(value,group='cause',side='all')
    from perfsage.analysis.results import _hypothesis_title
    assert {x['name'] for x in causes['rows']}=={_hypothesis_title(value['findings'][0]['hypotheses'][0])}
    assert causes['observation_count']==3
    assert aggregate_result({'findings':[]})['rows']==[]


def test_query_intent_and_export_never_evaluate_labels():
    assert statistics_intent('按根因统计影响时长，画饼图')['metric']=='impact_ms'
    assert statistics_intent('按应用画饼状图')['chart']=='auto'
    assert statistics_intent('按应用统计基线，表格显示')['side']=='baseline'
    assert statistics_intent('提交分析') is None
    assert statistics_intent('统计CPU运行时间')=={'unsupported':True}
    with pytest.raises(WorkbenchError):aggregate_result({},group='sql')
    with pytest.raises(WorkbenchError):aggregate_result({},group={})
    result=aggregate_result({'findings':[finding('one',app='=HYPERLINK("bad")')]})
    from openpyxl import load_workbook
    book=load_workbook(BytesIO(excel_bytes(result)))
    assert book['统计数据']['B2'].data_type=='s'
    assert book['统计数据']['B2'].value.startswith('=')
    assert book.properties.creator=='Codrax'
    assert book['统计数据'].oddFooter.right.text=='Codrax'
    assert book['统计口径'].cell(book['统计口径'].max_row,1).value=='由 Codrax 生成'


def test_automatic_presentation_uses_data_not_saved_chart_choice(monkeypatch):
    values={'findings':[finding('one',app='A'),finding('two',app='B')]}
    assert aggregate_result(values,chart='line')['chart']=='bar'
    assert aggregate_result({'findings':[finding('one')]})['chart']=='table'
    assert aggregate_result({'findings':[]})['chart']=='table'
    assert aggregate_result(values,side='all',chart='pie')['chart']=='bar'
    # Isolate presentation selection from the separately tested cause projection.
    monkeypatch.setattr('perfsage.analysis.results._hypothesis_title',lambda hypothesis:hypothesis['name'])
    monkeypatch.setattr('perfsage.analysis.results._display_hypothesis',lambda row:dict(name=row['scope']['application']))
    assert aggregate_result(values,group='cause')['chart']=='pie'
    assert aggregate_result(values,group='cause',metric='impact_ms')['chart']=='bar'


@pytest.mark.parametrize('indexed',[False,True])
def test_statistics_http_permissions_integrity_and_builtin_plan(service,monkeypatch,indexed):
    from perfsage.workbench import assistant
    app,client,headers,project,_=service
    base='/api/workbench/v1/projects/'+project['id']
    dataset=client.post(base+'/uploads',params={'name':'statistics.ftrace'},content=b'synthetic',headers=headers).json()
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    job=client.post(base+'/jobs',json={'request_key':'statistics','dataset_ids':[dataset['id']],'profile_id':profile,'kind':'trace'},headers=headers).json()
    path=app.state.store.project_dir(project['id'])/'statistics-analysis.json'
    path.write_text(json.dumps({'findings':[finding('one')]}),encoding='utf-8')
    if indexed:
        from perfsage.vnext.result_store import write_result
        write_result(path,{'findings':[finding('one')]})
    with app.state.store.db(write=True) as db:
        db.execute('INSERT INTO artifacts(id,job_id,project_id,name,path,media_type,access,sha256) VALUES(?,?,?,?,?,?,?,?)',
                   ('art-statistics',job['id'],project['id'],'analysis.json',str(path),'application/json','report',hashlib.sha256(path.read_bytes()).hexdigest()))
    monkeypatch.setattr(assistant,'plan',lambda *args,**kwargs:pytest.fail('statistics must not invoke a model'))
    endpoint='/api/workbench/v1/jobs/'+job['id']+'/statistics'
    response=client.get(endpoint)
    assert response.status_code==200 and response.json()['rows'][0]['count']==1
    assert client.get(endpoint,params={'group':'invented'}).status_code==400
    assert client.get(endpoint,params={'format':'xlsx'}).content.startswith(b'PK')
    result=client.post('/api/workbench/v1/assistant/plan',json=dict(message='按应用统计丢帧画柱状图',selected_job_id=job['id']),headers=headers)
    assert result.status_code==200 and result.json()['plan']['action']=='statistics'
    path.write_text('changed',encoding='utf-8')
    assert client.get(endpoint).status_code==409
    assert client.post('/api/workbench/v1/logout',json={},headers=headers).status_code==200
    assert client.get(endpoint).status_code==401


# Reuse the established authorized service fixture, not a bypassing test server.
from test_workbench_app import service
