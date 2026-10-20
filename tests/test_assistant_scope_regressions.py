import hashlib
import json

import pytest

from perfsage.workbench.assistant import is_source_operation, plan
from perfsage.workbench.assistant_intents import requested_application
from perfsage.workbench.report_answers import is_report_question, report_followup_query
from test_workbench_app import service


@pytest.mark.parametrize('message,expected',[
    ('帮我分析3f9882af的微信丢帧问题','微信'),
    ('帮我分析3f9882af的WeChat丢帧问题','WeChat'),
    ('帮我分析3f9882af的com.tencent.mm丢帧问题','com.tencent.mm'),
    ('分析3f9882af的网易云音乐丢帧问题','网易云音乐'),
    ('帮我分析3f9882af的丢帧问题',None),
    ('分析3f9882af丢帧问题',None),
    ('df1fbe2b帮我分析这份Trace第5-6秒间的丢帧问题',None),
])
def test_dataset_handle_never_becomes_application(message,expected):
    assert requested_application(message)==expected


def test_exact_dataset_request_uses_builtin_and_preserves_wechat():
    dataset='dataset-'+'a'*24+'3f9882af'
    context={'datasets':[dict(id=dataset,files=['trace.ftrace'])]}
    def no_model(*args,**kwargs):pytest.fail('grounded command must not call a model')
    message='帮我分析3f9882af的微信丢帧问题'
    assert is_source_operation(message,context)
    result=plan({},message,no_model,context)
    assert result['source']=='builtin'
    assert result['plan']['parameters']==dict(dataset_ids=[dataset],analysis_kind='trace',application_name='微信')
    # Existing explicit-option admission stays intact: open the populated form.
    assert result['execution']=='review'


def test_three_turn_report_followup_keeps_topic_and_no_trace_payload():
    history=[dict(role='user',content='ef81633e的丢帧原因是什么'),
             dict(role='assistant',content='RV CreateView高负载23.34ms'),
             dict(role='user',content='RV CreateView是什么意思'),
             dict(role='assistant',content='RecyclerView创建ViewHolder')]
    job='job-'+'a'*32
    question='如何解决这个高负载的问题'
    assert is_report_question(question,history,job)
    assert 'RV CreateView' in report_followup_query(question,history)
    assert report_followup_query('其他id ef81633e的主要问题',history)=='其他id ef81633e的主要问题'
    assert report_followup_query('分析微信丢帧',history)=='分析微信丢帧'
    assert not is_report_question('什么是GPU原理',history,job)
    assert not is_report_question('重新分析微信丢帧',history,job)
    huge=[dict(role='user',content='RV CreateView'+'x'*10000)]
    assert len(report_followup_query(question,huge))<=1024+1+len(question)


def _published_job(service,key='report'):
    app,client,headers,project,_=service
    base='/api/workbench/v1/projects/'+project['id']
    data=client.post(base+'/uploads',params={'name':'sample.ftrace'},content=b'synthetic',headers=headers).json()
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    job=client.post(base+'/jobs',json=dict(request_key=key,dataset_ids=[data['id']],profile_id=profile,kind='trace'),headers=headers).json()
    root=app.state.store.project_dir(project['id'])
    path=root/(key+'.html');path.write_text('<h2>根因</h2><p>RV CreateView高负载，23.34ms，调用1次。</p>',encoding='utf8')
    with app.state.store.db(write=True) as db:
        db.execute('INSERT INTO artifacts(id,job_id,project_id,name,path,media_type,access,sha256) VALUES(?,?,?,?,?,?,?,?)',
                   ('art-'+key,job['id'],project['id'],'report.html',str(path),'text/html','report',hashlib.sha256(path.read_bytes()).hexdigest()))
    return data,profile,job


def test_http_three_turn_read_only_report_context_and_explicit_new_data(service,monkeypatch):
    from perfsage.workbench import assistant
    app,client,headers,project,_=service
    data,profile,job=_published_job(service)
    captured=[]
    real_plan=assistant.plan
    def local_model(config,message,context=None,history=None,**kwargs):
        captured.append(context)
        return real_plan({'llm':{'enabled':True,'endpoints':[{'id':'fake','url':'https://example.invalid','model':'fake','api_key':''}]}},
                         message,lambda *a,**k:{'action':'chat','reply':'RV CreateView高负载23.34ms。[1]'},context,history)
    monkeypatch.setattr(assistant,'plan',local_model)
    history=[]
    for index,message in enumerate([job['id'][-8:]+'的丢帧原因是什么','RV CreateView是什么意思','如何解决这个高负载的问题']):
        payload=dict(message=message,profile_id=profile,history=history)
        if index:payload['selected_job_id']=job['id']
        response=client.post('/api/workbench/v1/assistant/plan',json=payload,headers=headers)
        assert response.status_code==200,response.text
        result=response.json()
        assert result['plan'].get('report_job_id')==job['id'],(index,message,result,captured[-1])
        assert captured[-1]['report']['status']=='ready'
        assert any('RV CreateView' in row['text'] for row in captured[-1]['report']['excerpts'])
        history.extend([dict(role='user',content=message),dict(role='assistant',content=result['plan']['reply'])])
    with app.state.store.db() as db:assert db.execute('SELECT COUNT(*) FROM jobs WHERE kind="analysis"').fetchone()[0]==1
    # A new conversation without its own anchor must not inherit another report.
    response=client.post('/api/workbench/v1/assistant/plan',json=dict(message='如何解决这个高负载的问题',profile_id=profile),headers=headers)
    assert 'report_job_id' not in response.json()['plan']
    assert captured[-1].get('report',{}).get('status')!='ready'
    message=data['id'][-8:]+'帮我分析这份Trace的微信丢帧问题'
    monkeypatch.setattr(assistant,'plan',real_plan)
    response=client.post('/api/workbench/v1/assistant/plan',json=dict(message=message,profile_id=profile,selected_job_id=job['id'],history=history),headers=headers)
    assert response.status_code==200,response.text
    result=response.json()
    assert result['plan']['action']=='submit_analysis'
    assert result['plan']['parameters']['application_name']=='微信'
    assert result['plan']['parameters']['dataset_ids']==[data['id']]


@pytest.mark.parametrize('kind,ending',[('trace','丢帧'),('startup','启动')])
def test_stream_exact_wechat_dataset_request_no_generic_error_and_job_keeps_scope(service,monkeypatch,kind,ending):
    app,client,headers,project,_=service
    data,profile,_=_published_job(service)
    message=data['id'][-8:]+'帮我分析这个trace的微信'+ending+'问题'
    response=client.post('/api/workbench/v1/assistant/stream',json=dict(message=message,profile_id=profile),headers=headers)
    assert response.status_code==200,response.text
    events=[json.loads(line) for line in response.text.splitlines()]
    assert not [row for row in events if row['type']=='error']
    result=next(row['result'] for row in events if row['type']=='result')
    params=result['plan']['parameters']
    assert params['analysis_kind']==kind
    submitted=client.post('/api/workbench/v1/projects/'+project['id']+'/jobs',headers=headers,
                          json=dict(request_key='wechat-request',profile_id=profile,kind=params['analysis_kind'],dataset_ids=params['dataset_ids'],application_name=params['application_name']))
    assert submitted.status_code==202,submitted.text
    with app.state.store.db() as db:
        request=json.loads(db.execute('SELECT request FROM jobs WHERE id=?',(submitted.json()['id'],)).fetchone()[0])
    assert request['application_name']=='微信'
    assert request['dataset_ids']==[data['id']]


def test_explicit_relative_window_returns_grounded_relative_request(service):
    app,client,headers,project,_=service
    data,profile,_=_published_job(service)
    message=data['id'][-8:]+'帮我分析这份Trace第5-6秒间的丢帧问题'
    with app.state.store.db() as db:before=db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]
    response=client.post('/api/workbench/v1/assistant/stream',json=dict(message=message,profile_id=profile),headers=headers)
    events=[json.loads(line) for line in response.text.splitlines()]
    assert not [row for row in events if row['type']=='error']
    result=next(row['result'] for row in events if row['type']=='result')
    assert result['plan']['parameters']['time_range']==dict(start_ms=5000,end_ms=6000,
        start_ns='5000000000',end_ns='6000000000',time_basis='trace-relative')
    with app.state.store.db() as db:assert db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]==before
