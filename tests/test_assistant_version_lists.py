"""Literal version lists retain complete provider labels and bounded side roles."""
import pytest
from perfsage.workbench.assistant import plan,validate_plan
from test_workbench_app import service
from test_workbench_version_flow import internal_tool

LABELS=['ABC-AL00 6.0.0.1(ASB123)','ABC-AL00 6.0.0.2(ASB123)',
        'ABC-AL00 50.0.1(ASB123)','ABC-AL00 5.0.0.2(ASB123)']
MESSAGE='帮我对比'+ '、'.join(LABELS[:2])+' 对比'+ '、'.join(LABELS[2:])+' 的数据'


def test_four_full_labels_are_one_comparison_plan():
    result=plan({},MESSAGE,context={})
    assert result['plan']['action']=='source_comparison'
    assert result['execution']=='review'
    sources=result['plan']['parameters']['sources']
    assert [source['version_name'] for source in sources]==LABELS
    assert [source['product_name'] for source in sources]==['ABC-AL00']*4
    assert [source['side'] for source in sources]==['target','target','baseline','baseline']


@pytest.mark.parametrize('left,right',[
    (['手机甲 1.2.3（BUILD-1）'],['手机乙 2.3.4（BUILD-2）']),
    (LABELS[:1],LABELS[2:]),(LABELS[:2],LABELS[2:3]),
])
def test_one_or_two_versions_per_side(left,right):
    message='对比'+ '、'.join(left)+' 对比'+ '、'.join(right)+'的数据'
    sources=plan({},message,context={})['plan']['parameters']['sources']
    assert [row['version_name'] for row in sources]==left+right


@pytest.mark.parametrize('message',[
    '对比'+ '、'.join(LABELS[:3])+' 对比'+LABELS[3]+'的数据',
    '对比'+LABELS[0]+'、'+LABELS[0]+' 对比'+LABELS[2]+'的数据',
    '对比ABC-AL00 1.2.3.sys 对比ABC-AL00 2.3.4的数据',
    '对比ABC-AL00 1.2.3 对比未提供版本的数据',
    '对比ABC-AL00 1.2.3 对比ABC-AL00 2.3.4 对比ABC-AL00 3.4.5的数据',
])
def test_ambiguous_or_over_budget_lists_do_not_select_partial_sources(message):
    assert plan({},message,context={})['plan']['action']=='chat'


def test_validator_cannot_bypass_per_side_or_mixed_source_limit():
    sources=plan({},MESSAGE,context={})['plan']['parameters']['sources']
    sources[2]['side']='target'
    with pytest.raises(ValueError,match='one side'):
        validate_plan(dict(action='source_comparison',parameters=dict(sources=sources)),MESSAGE,{})
    sources[2]=dict(source_kind='directory',root_id='r',relative_path='p',side='baseline')
    with pytest.raises(ValueError,match='only version'):
        validate_plan(dict(action='source_comparison',parameters=dict(sources=sources)),MESSAGE,{})


def test_actual_http_plan_keeps_all_four_and_has_no_side_effects(service):
    app,client,headers,project,_=service
    profile=client.get('/api/workbench/v1/projects/'+project['id']+'/profiles').json()['items'][0]['id']
    response=client.post('/api/workbench/v1/assistant/plan',headers=headers,json=dict(message=MESSAGE,profile_id=profile))
    assert response.status_code==200,response.text
    result=response.json()
    assert result['plan']['action']=='source_comparison'
    assert [row['version_name'] for row in result['plan']['parameters']['sources']]==LABELS
    with app.state.store.db() as db:
        assert db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]==0
        assert db.execute('SELECT COUNT(*) FROM datasets').fetchone()[0]==0


@pytest.mark.parametrize('has_execution_path',[False,True])
def test_two_side_datasets_preserve_every_version_page_and_queue_one_job(tmp_path,internal_tool,has_execution_path):
    import json
    from test_workbench_version_flow import service as version_service,group,run_prepare
    from perfsage.vnext.configuration import load_configuration
    state,config=internal_tool
    state['pages']=True
    state['same_execution']=has_execution_path
    app,client,headers,base=version_service(tmp_path,config)
    datasets=[]
    for side in ('target','baseline'):
        groups=[group(client,headers,base,side,number) for number in (1,2)]
        payload=dict(groups=groups,request_key='comparison-'+side)
        response=client.post(base+'/version-import',headers=headers,json=payload)
        assert response.status_code==202,response.text
        admitted=response.json()
        assert client.post(base+'/version-import',headers=headers,json=payload).json()['id']==admitted['id']
        assert run_prepare(app,admitted['id'])['status']=='completed'
        datasets.append(admitted['id'])
        with app.state.store.db() as db:
            row=db.execute('SELECT request FROM datasets WHERE id=?',(admitted['id'],)).fetchone()
            assert len(json.loads(row['request'])['version_groups'])==2
            assets=db.execute('SELECT side FROM assets WHERE dataset_id=?',(admitted['id'],)).fetchall()
            assert len(assets)==4 and {item['side'] for item in assets}=={side}
    profile='version-list-profile'
    with app.state.store.db(write=True) as db:
        db.execute('INSERT INTO profiles(id,name,config) VALUES(?,?,?)',(profile,'test',json.dumps(load_configuration())))
    payload=dict(dataset_ids=datasets,dataset_roles=dict(zip(datasets,('target','baseline'))),
                 profile_id=profile,kind='trace',mode='frame_duration',request_key='comparison-analysis',
                 **({'test_case_names':['music']} if has_execution_path else {}))
    response=client.post(base+'/jobs',headers=headers,json=payload)
    if not has_execution_path:
        assert response.status_code==400 and response.json()['error_code']=='no_common_test_cases'
        with app.state.store.db() as db:
            assert db.execute("SELECT count(*) FROM jobs WHERE kind='analysis'").fetchone()[0]==0
        return
    assert response.status_code==202,response.text
    assert client.post(base+'/jobs',headers=headers,json=payload).json()['id']==response.json()['id']
    with app.state.store.db() as db:
        jobs=db.execute("SELECT request,status FROM jobs WHERE kind='analysis'").fetchall()
        assert len(jobs)==1
        assert jobs[0]['status']=='queued'
        request=json.loads(jobs[0]['request'])
        assert request['dataset_ids']==datasets
        assert request['dataset_roles']==payload['dataset_roles']
    # All provider pages for all four version groups were included, not just b1.
    assert len([row for row in state['calls'] if row['action']=='download'])==8
