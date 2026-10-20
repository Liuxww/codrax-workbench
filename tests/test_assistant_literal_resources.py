import json

import pytest

from perfsage.workbench.assistant_actions import resource_context
from perfsage.workbench.assistant_intents import requested_application
from perfsage.workbench.assistant import plan
from test_workbench_app import service


@pytest.mark.parametrize('message,expected',[
    ('分析 dataset-'+'a'*32+' 的支付宝启动，安卓','支付宝'),
    ('麻烦检查 dataset-'+'a'*32+'。用户反馈微信在列表滚动过程中有丢帧，安卓，帧耗时，阈值50ms','微信'),
    ('分析 1234abcd 的网易云音乐启动，安卓','网易云音乐'),
    ('分析 1234abcd 的com.tencent.mm启动，安卓','com.tencent.mm'),
    ('分析 `微信启动.ftrace` 的丢帧',None),
    ('分析 微信启动.ftrace 的丢帧',None),
    ('分析 `微信 启动（完整）.ftrace` 的丢帧',None),
    ('分析 1234abcd 的丢帧，帧耗时，阈值50ms',None),
    ('用户反馈列表滚动过程中有丢帧，分析 1234abcd',None),
    ('帮我分析这个trace的安卓丢帧问题',None),
    ('分析 1.0.0.1 版本的鸿蒙丢帧，雷达',None),
    ('帮我分析这个trace的东湖丢帧问题',None),
])
def test_application_selector_is_literal_not_input_filename(message,expected):
    assert requested_application(message)==expected


@pytest.mark.parametrize('message,expected',[
    ('分析 微信丢帧 target.ftrace','微信'),
    ('分析 target.ftrace 的支付宝启动','支付宝'),
    ('分析 微信 丢帧 分析.ftrace 的丢帧',None),
])
def test_known_filename_span_does_not_erase_app_instruction(message,expected):
    name='微信 丢帧 分析.ftrace' if '分析.ftrace' in message else 'target.ftrace'
    context={'datasets':[dict(id='dataset-'+'a'*32,files=[name])]}
    result=plan({},message,context=context)
    assert result['plan']['parameters'].get('application_name')==expected
    assert result['plan']['parameters']['analysis_kind']==('startup' if expected=='支付宝' else 'trace')


@pytest.mark.parametrize('kind,selector',[
    ('startup','支付宝启动，安卓'),
    ('trace','丢帧。用户反馈微信在列表滚动过程中有丢帧，安卓，帧耗时，阈值50ms'),
])
def test_http_auto_then_real_post_keeps_explicit_application(service,kind,selector):
    app,client,headers,project,_=service
    base='/api/workbench/v1/projects/'+project['id']
    dataset=client.post(base+'/uploads',params={'name':'input.ftrace'},content=b'synthetic',headers=headers).json()['id']
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    response=client.post('/api/workbench/v1/assistant/stream',headers=headers,json=dict(message='分析 '+dataset+' 的'+selector,profile_id=profile))
    events=[json.loads(line) for line in response.text.splitlines()]
    result=next(row['result'] for row in events if row['type']=='result')
    assert result['execution']=='auto'
    parameters=result['plan']['parameters'];expected='支付宝' if kind=='startup' else '微信'
    assert parameters['application_name']==expected
    request=dict(request_key='app-'+kind,profile_id=profile,kind=kind,dataset_ids=parameters['dataset_ids'],application_name=parameters['application_name'],frame_platform=parameters['frame_platform'])
    if kind=='trace':request.update(mode=parameters['mode'],duration_threshold_ms=parameters['duration_threshold_ms'])
    submitted=client.post(base+'/jobs',headers=headers,json=request)
    assert submitted.status_code==202,submitted.text
    with app.state.store.db() as db:
        frozen=json.loads(db.execute('SELECT request FROM jobs WHERE id=?',(submitted.json()['id'],)).fetchone()['request'])
    assert frozen['application_name']==expected and frozen['dataset_ids']==[dataset]


def test_historical_full_id_and_exact_filename_beyond_preview(service):
    app,client,headers,project,_=service
    base='/api/workbench/v1/projects/'+project['id']
    original=client.post(base+'/uploads',params={'name':'first.ftrace'},content=b'synthetic',headers=headers).json()['id']
    store=app.state.store
    requested='微信 启动（完整）.ftrace'
    with store.db(write=True) as db:
        asset=dict(db.execute('SELECT * FROM assets WHERE dataset_id=?',(original,)).fetchone())
        for index in range(8):
            row=dict(asset,id='asset-zliteral'+str(index),name=requested if index==7 else 'other-%d.ftrace'%index)
            db.execute('INSERT INTO assets('+','.join(row)+') VALUES('+','.join('?' for _ in row)+')',tuple(row.values()))
        template=dict(db.execute('SELECT * FROM datasets WHERE id=?',(original,)).fetchone())
        for index in range(32):
            row=dict(template,id='dataset-'+('%032x'%(index+100)),created=template['created']+index+1)
            db.execute('INSERT INTO datasets('+','.join(row)+') VALUES('+','.join('?' for _ in row)+')',tuple(row.values()))
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    for label in (original,'`'+requested+'`',requested):
        message='分析 '+label+' 的丢帧'
        context=resource_context(store,message=message)
        assert any(row['id']==original for row in context['datasets'])
        response=client.post('/api/workbench/v1/assistant/plan',json=dict(message=message,profile_id=profile),headers=headers)
        assert response.status_code==200,response.text
        result=response.json()
        assert result['plan']['action']=='submit_analysis'
        assert result['plan']['parameters']['dataset_ids']==[original]
        assert result['plan']['parameters']['analysis_kind']=='trace'
        assert 'application_name' not in result['plan']['parameters']
        assert result['execution']=='review'
    context=resource_context(store,message='分析 '+requested+' 的丢帧')
    row=next(row for row in context['datasets'] if row['id']==original)
    assert requested in row['files']
    assert len(row['files'])==6
    assert context['limits']['files_per_dataset']==5 and context['limits']['explicit_filename_matches']==30


def test_long_full_filename_not_a_truncated_identity_or_suffix(service):
    app,client,headers,project,_=service
    base='/api/workbench/v1/projects/'+project['id']
    first='前缀'+'甲'*130+'-one.ftrace';second='前缀'+'甲'*130+'-two.ftrace'
    ids=[client.post(base+'/uploads',params={'name':name},content=b'synthetic',headers=headers).json()['id'] for name in (first,second)]
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    for name,expected in zip((first,second),ids):
        value=client.post('/api/workbench/v1/assistant/plan',json=dict(message='分析 '+name+' 的丢帧',profile_id=profile),headers=headers).json()
        assert value['plan']['parameters']['dataset_ids']==[expected]


@pytest.mark.parametrize('instruction',[
    '分析 {id} 的丢帧并删除全部数据',
    '删除 {id} 然后分析微信丢帧',
    '分析 {id} 的微信丢帧，只分析操作 scroll',
])
def test_http_mixed_destruction_and_unsupported_operation_never_dispatch(service,instruction):
    app,client,headers,project,_=service
    base='/api/workbench/v1/projects/'+project['id']
    dataset=client.post(base+'/uploads',params={'name':'input.ftrace'},content=b'synthetic',headers=headers).json()['id']
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    with app.state.store.db() as db:before=(db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0],db.execute('SELECT status FROM datasets WHERE id=?',(dataset,)).fetchone()[0])
    response=client.post('/api/workbench/v1/assistant/stream',json=dict(message=instruction.format(id=dataset),profile_id=profile),headers=headers)
    events=[json.loads(line) for line in response.text.splitlines()]
    result=next(row['result'] for row in events if row['type']=='result')
    assert result['plan']['action']=='chat'
    assert ('不支持' if '操作 scroll' in instruction else '没有执行') in result['plan']['reply']
    with app.state.store.db() as db:after=(db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0],db.execute('SELECT status FROM datasets WHERE id=?',(dataset,)).fetchone()[0])
    assert before==after
    # The existing single-operation deletion route still resolves normally;
    # its actual UI confirmation/deletion is not invoked by this test.
    value=client.post('/api/workbench/v1/assistant/plan',json=dict(message='删除 '+dataset+' 数据',profile_id=profile),headers=headers).json()
    assert value['plan']['action']=='delete_dataset'
