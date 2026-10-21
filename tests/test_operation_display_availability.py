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
    ({'baseline_source':True,'baseline_status':'observed'},'基线 暂无已关联的可展示帧'),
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


@pytest.mark.parametrize('change, reason',[
    ({'source_id':'','status':'source_unresolved'},'操作来源尚未关联'),
    ({'source_id':'not-registered','status':'observed'},'操作来源尚未关联'),
    ({'status':None},'操作覆盖状态暂未确认'),
    ({'status':'clock_or_bounds_unavailable'},'操作时间范围暂未确认'),
    ({'status':'invalid_interval'},'操作时间范围无效'),
    ({'status':'source_unresolved'},'操作来源尚未关联'),
    ({'status':'observed','matched':False},'操作覆盖状态暂未确认'),
])
def test_unavailable_coverage_retains_operation_without_claiming_zero(change,reason):
    value=saved_result();value['operation_frame_observations']['rows']=[]
    cover=value['operation_frame_observations']['coverage'][0]
    cover.update(matched=0,omitted=0);cover.update(change)
    if change.get('status','missing') is None:cover.pop('status')
    before=deepcopy(value);output=previews(value);page=output['pages']['operation']
    assert '<article data-app="demo"' in page
    assert reason in page and '匹配帧数尚未确认' in page
    assert '已匹配 0 帧' not in page and '已保存匹配 0 帧' not in page
    assert '暂无已关联的可展示帧' not in page
    assert value==before and previews(value)==output


def test_observed_registered_zero_preserves_real_zero_count():
    value=saved_result();value['operation_frame_observations']['rows']=[]
    value['operation_frame_observations']['coverage'][0].update(matched=0)
    before=deepcopy(value);page=previews(value)['pages']['operation']
    assert '暂无已关联的可展示帧' in page
    assert '已匹配 0 帧，展示 0 帧，省略 0 帧' in page
    assert '匹配帧数尚未确认' not in page and value==before


def test_truncated_saved_counts_and_omissions_remain_visible():
    value=saved_result()
    value['operation_frame_observations']['coverage'][0].update(status='truncated',matched=12,omitted=11)
    before=deepcopy(value);page=previews(value)['pages']['operation']
    assert '已保存匹配 12 帧，展示 1 帧，省略 11 帧' in page
    assert value==before


def test_known_fragment_does_not_turn_unbound_fragment_into_zero():
    value=saved_result();cover=value['operation_frame_observations']['coverage'][0]
    value['operation_frame_observations']['coverage'].append(dict(cover,source_id='',status='source_unresolved',matched=0))
    before=deepcopy(value);page=previews(value)['pages']['operation']
    assert '已保存匹配 1 帧，展示 1 帧，省略 0 帧' in page
    assert '部分操作记录的关联尚未完成' in page
    assert '操作来源尚未关联，匹配总数尚未确认' in page
    assert value==before
