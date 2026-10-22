"""Archive analysis commands preserve the selected input and literal app scope."""

import pytest

from perfsage.workbench.assistant import is_source_operation, plan
from perfsage.workbench.assistant_intents import explicit_filenames, requested_application


REQUEST = '解析xxx.zip中的各个Trace里的deepseek的连续丢帧原因'


@pytest.mark.parametrize('message', [REQUEST, REQUEST.replace('解析', '分析'),
    '解析 xxx.zip 中的各个 Trace 里的 deepseek 的连续丢帧原因',
    REQUEST.replace('deepseek', 'com.deepseek.chat'),
    REQUEST.replace('连续', '持续')])
def test_zip_request_routes_without_model_and_preserves_scope(message):
    context = {'datasets': [dict(id='dataset-a', files=['xxx.zip'])]}
    def no_model(*args, **kwargs):
        pytest.fail('explicit source analysis must not require model routing')
    result = plan({}, message, no_model, context)
    assert is_source_operation(message, context)
    assert result['source'] == 'builtin'
    assert result['plan']['action'] == 'submit_analysis'
    assert result['plan']['parameters'] == dict(dataset_ids=['dataset-a'],
        analysis_kind='trace', application_name='com.deepseek.chat' if 'com.deepseek.chat' in message else 'deepseek')
    # Missing detector/platform options still open the existing analysis form.
    assert result['execution'] == 'review'


def test_parse_archive_literal_and_explicit_options():
    assert 'xxx.zip' in explicit_filenames(REQUEST)
    context = {'datasets': [dict(id='dataset-a', files=['xxx.zip'])]}
    assert plan({}, REQUEST+'，安卓，帧耗时，阈值50ms', context=context)['execution'] == 'auto'
    assert requested_application('解析deepseek.zip中的各个Trace的连续丢帧原因',
        {'datasets': [dict(files=['deepseek.zip'])]}) is None


def test_archive_name_collision_does_not_select_multiple_inputs():
    context = {'datasets': [dict(id=identity, files=['xxx.zip'])
        for identity in ('dataset-a', 'dataset-b')]}
    result = plan({}, REQUEST, context=context)
    assert result['plan']['action'] == 'chat'
    assert result['execution'] == 'review'


def test_parse_request_with_analysis_and_delete_stays_separate():
    context = {'datasets': [dict(id='dataset-a', files=['xxx.zip'])]}
    result = plan({}, REQUEST+'并删除数据', context=context)
    assert result['plan']['action'] == 'chat'
    assert result['execution'] == 'review'


@pytest.mark.parametrize('prefix', ['不要', '如何'])
def test_negated_or_instruction_question_does_not_submit(prefix):
    context = {'datasets': [dict(id='dataset-a', files=['xxx.zip'])]}
    assert plan({}, prefix+REQUEST, context=context)['execution'] != 'auto'
