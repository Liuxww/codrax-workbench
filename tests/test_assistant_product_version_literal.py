"""Literal product/version tuples use the existing provider verification flow."""
import pytest
from perfsage.workbench.assistant import plan,version_analysis_draft
from test_workbench_app import service


@pytest.mark.parametrize('message,version',[
    ('帮我分析ABC-AL00 6.0.0.1版本的数据','ABC-AL00 6.0.0.1'),
    ('帮我分析 ABC-AL00 6.0.0.1 版本的数据','ABC-AL00 6.0.0.1'),
    ('请帮我分析ABC-AL00 6.0.0.1版本的数据','ABC-AL00 6.0.0.1'),
    ('分析华为手机 6.0.0.1版本的数据','华为手机 6.0.0.1'),
    ('帮我分析华为 Pro 6.0.0.1版本的数据','华为 Pro 6.0.0.1'),
    ('帮我分析ABC-AL00 6.0.0.1(ASB123)版本的数据','ABC-AL00 6.0.0.1(ASB123)'),
    ('帮我分析ABC-AL00 50.0.1（ASB123）版本的数据','ABC-AL00 50.0.1（ASB123）'),
])
def test_complete_literal_version_label_in_one_sentence_needs_no_extra_question(message,version):
    result=plan({},message,lambda *a,**k:pytest.fail('literal source must not call model'),
        {'products':[{'name':'old-memory'}]})
    assert result['source']=='builtin'
    assert result['plan']['action']=='import_version'
    assert result['plan']['parameters']['product_name']==version.rsplit(' ',1)[0]
    assert result['plan']['parameters']['version_name']==version
    assert result['execution']=='review'  # Analysis settings are genuinely unstated.


def test_complete_settings_keep_auto_preparation_and_literal_product():
    result=plan({},'帮我分析ABC-AL00 6.0.0.1版本的数据，安卓丢帧，雷达')
    assert result['plan']['action']=='import_version' and result['execution']=='auto'
    assert result['plan']['parameters']['version_name']=='ABC-AL00 6.0.0.1'
    assert result['plan']['parameters']['product_name']=='ABC-AL00'
    assert result['plan']['parameters']['frame_platform']=='aosp'


def test_explicit_product_keyword_keeps_existing_separate_provider_selection():
    value=version_analysis_draft('分析产品 QQ音乐 的版本 1.2.3 安卓启动',{})
    assert value['parameters']['product_name']=='QQ音乐'
    assert value['parameters']['version_name']=='1.2.3'


@pytest.mark.parametrize('message',[
    '帮我分析 6.0.0.1版本的数据',
    '版本号：6.0.0.1',
])
def test_version_only_does_not_invent_product(message):
    value=version_analysis_draft(message,{'products':[{'name':'old-memory'}]})
    assert value['action']=='import_version' and 'product_name' not in value['parameters']


@pytest.mark.parametrize('message',[
    '帮我分析ABC-AL00.sys 6.0.0.1版本的数据',
    '帮我分析ABC-AL00 6.0.0.1版本.sys文件',
    '帮我分析ABC-AL00-6.0.0.1.ftrace',
])
def test_filename_is_not_a_product_version_request(message):
    assert version_analysis_draft(message,{}) is None


@pytest.mark.parametrize('message',[
    '帮我分析ABC-AL00 6.0.0.1版本和XYZ-AL00 6.0.0.2版本的数据',
    '帮我分析ABC-AL00 6.0.0.1版本和XYZ-AL00 6.0.0.1版本的数据',
])
def test_multiple_unsided_versions_do_not_silently_select_one(message):
    value=version_analysis_draft(message,{})
    assert value['action']=='chat' and 'parameters' not in value


@pytest.mark.parametrize('suffix',['','(ASB123)'])
def test_real_http_plan_retains_both_product_and_complete_version_without_submitting(service,suffix):
    app,client,headers,project,_=service
    profile=client.get('/api/workbench/v1/projects/'+project['id']+'/profiles').json()['items'][0]['id']
    label='ABC-AL00 6.0.0.1'+suffix
    response=client.post('/api/workbench/v1/assistant/plan',headers=headers,
        json=dict(message='帮我分析'+label+'版本的数据',profile_id=profile))
    assert response.status_code==200,response.text
    value=response.json()['plan']
    assert value['action']=='import_version'
    assert value['parameters']['product_name']=='ABC-AL00'
    assert value['parameters']['version_name']==label
    with app.state.store.db() as db:
        assert db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]==0
