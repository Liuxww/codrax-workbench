import json

import pytest

from perfsage.workbench.assistant import plan,validate_plan
from perfsage.workbench.assistant_intents import requested_application
from perfsage.vnext.application_checks import application_checks
from perfsage.workbench.performance_knowledge import knowledge_context
from perfsage.workbench.report_answers import is_report_question,overview_excerpts


CONTEXT=dict(attachments=[dict(id='dataset-a')],datasets=[dict(id='dataset-a',files=['test.ftrace'])])


@pytest.mark.parametrize('message,app,kind',[
    ('分析微信的启动问题','微信','startup'),
    ('分析微信丢帧','微信','trace'),
    ('分析 com.example.long.application 的丢帧','com.example.long.application','trace'),
    ('分析这个Trace，指定应用：网易云音乐，检查启动','网易云音乐','startup'),
])
def test_literal_application_is_filled_without_another_question(message,app,kind):
    value=plan({},message,context=CONTEXT)['plan']
    assert value['action']=='submit_analysis'
    assert value['parameters']['application_name']==app
    assert value['parameters']['analysis_kind']==kind


@pytest.mark.parametrize('message',['分析这个Trace的启动','分析附件的丢帧','分析 test.ftrace 的启动','test.ftrace','com.example.sys'])
def test_input_reference_does_not_invent_application(message):
    assert requested_application(message) is None


def test_model_cannot_invent_or_change_application():
    with pytest.raises(ValueError,match='application'):
        validate_plan(dict(action='submit_analysis',parameters=dict(dataset_ids=['dataset-a'],application_name='com.other.app')),
                      '分析微信的启动',CONTEXT)


@pytest.mark.parametrize('message',['微信','指定应用：微信','com.example.full.package'])
def test_application_only_reply_fills_the_existing_form(message):
    value=plan({},message,context=CONTEXT)['plan']
    assert value['action']=='submit_analysis'
    assert value['parameters']['application_name']==('微信' if '微信' in message else message)
    assert 'analysis_kind' not in value['parameters']


@pytest.mark.parametrize('status,phrase',[
    ('no_startup_observed','未观测到'),('no_jank_observed','未观测到'),
    ('application_not_observed','未识别到'),('insufficient_evidence','无法确认'),
    ('startup_evidence_incomplete','部分启动线索'),('observed','仅分析该应用'),
])
def test_saved_native_status_controls_display(status,phrase):
    result=dict(frame_inventory=dict(source_counts=[dict(application_check=dict(status=status,
        requested_application='微信',analysis_kind='startup'))]))
    check=application_checks(result)[0]
    assert phrase in check['message']
    if status!='observed':assert '默认分析结果' in check['message']
    overview=overview_excerpts('const REPORT_DATA = '+json.dumps(dict(overview=dict(application_checks=[check]))))
    assert any(check['message'] in text for text in overview)


def test_dormant_knowledge_helper_keeps_report_topics_without_research_documents():
    assert is_report_question('详细点',selected_job_id='job-a')
    assert is_report_question('这个报告的 AOSP RenderThread 为什么耗时很长？',selected_job_id='job-a')
    knowledge=knowledge_context('这个问题怎么优化？',report=dict(status='ready',excerpts=[dict(text='主线程 doFrame 等待 RenderThread，postAndWait 高耗时')]))
    assert knowledge['research_documents']==[]
    assert all(row['source'].startswith('docs/') for row in knowledge['research_documents'])
    assert sum(sum(map(len,row['excerpts'])) for row in knowledge['research_documents'])<=9900
