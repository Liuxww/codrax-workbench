"""Saved native coverage availability must not be rendered as a zero baseline."""
from copy import deepcopy
import pytest
from perfsage.vnext.operation_report import previews


def saved_result(*, baseline_source=False, baseline_status=None, baseline_matched=0):
    scope=dict(application='demo', test_case_name='case', test_case_execution_id='01',
        operation_index=1, operation_name='scroll', operation_start_us=900000, operation_end_us=1200000)
    row=dict(source_id='target-one', side='target', thread_id=10, frame_identity=1,
        start_ns=1000000000, end_ns=1020000000, name='doFrame 1', is_jank=True,
        operation_id='operation-one', scope=scope)
    cover=dict(source_id='target-one', side='target', scope=scope, operation_id='operation-one',
        matched=1, omitted=0, status='observed')
    sources=[dict(source_id='target-one',side='target',path='synthetic-target.ftrace')]
    coverage=[cover]
    if baseline_source:sources.append(dict(source_id='baseline-one',side='baseline',path='synthetic-baseline.ftrace'))
    if baseline_status is not None:
        coverage.append(dict(cover,source_id='baseline-one',side='baseline',status=baseline_status,
                             matched=baseline_matched,omitted=baseline_matched))
    return dict(sources=sources,findings=[],operation_frame_observations=dict(
        schema='operation-frame-observations/1',rows=[row],coverage=coverage,behavior_findings=[],
        unscoped=0,omitted=0,mode='frame_duration'))


@pytest.mark.parametrize('arguments, message',[
    ({},'基线 未提供此侧数据'),
    ({'baseline_source':True},'基线 缺少该操作记录'),
    ({'baseline_source':True,'baseline_status':'observed'},'基线 操作范围内暂无可展示帧'),
    ({'baseline_source':True,'baseline_status':'clock_or_bounds_unavailable'},'基线 操作范围或来源暂不可用'),
    ({'baseline_source':True,'baseline_status':'observed','baseline_matched':12},'基线 已匹配但暂无可展示帧'),
])
def test_saved_side_availability_is_preserved(arguments,message,monkeypatch):
    from perfsage import native_unit
    def forbidden(*args,**kwargs):raise AssertionError('pure saved-result projection must not call native analysis')
    monkeypatch.setattr(native_unit,'execute',forbidden);monkeypatch.setattr(native_unit,'reduce',forbidden)
    value=saved_result(**arguments);before=deepcopy(value)
    result=previews(value);page=result['pages']['operation']
    assert message in page
    assert '目标 展示 1 帧' in page
    assert '基线 <strong>0</strong> 帧' not in page
    assert 'timeline-overview' in page
    assert value==before
    assert previews(value)==result


def test_saved_full_baseline_still_shows_real_display_count():
    value=saved_result(baseline_source=True,baseline_status='observed',baseline_matched=1)
    target=value['operation_frame_observations']['rows'][0]
    value['operation_frame_observations']['rows'].append(dict(target,source_id='baseline-one',side='baseline'))
    page=previews(value)['pages']['operation']
    assert '基线 展示 1 帧' in page
    assert '未提供此侧数据' not in page
