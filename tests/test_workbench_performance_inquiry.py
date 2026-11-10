import pytest

from perfsage.workbench.performance_inquiry import requested, scope
from perfsage.workbench.chat_router import route
from perfsage.workbench.assistant import validate_plan


@pytest.mark.parametrize('message', [
    '分析 1000-2000ms 区间内微信应用的性能问题',
    '分析微信的性能问题',
    '排查 com.example.demo 的CPU占用问题',
    '分析 1000-2000ms 区间内微信应用的性能问题，不要创建新任务',
    '分析启动器应用的性能问题',
    '分析 1000-2000ms 区间内微信应用的性能问题，生成调查报告',
])
def test_unmatched_performance_routes_to_investigation(message):
    assert requested(message)
    assert route(message, [], None, [], {}, inquiry_available=False) == 'inquiry'
    plan = validate_plan(dict(action='analysis'), message)
    assert plan['action'] == 'chat' and '未创建' in plan['reply']


@pytest.mark.parametrize('message', [
    '分析 1000-2000ms 区间内微信应用的丢帧',
    '分析微信启动', '分析微信卡顿', 'CPU是什么',
    '不要分析微信的性能问题', '只根据报告分析性能问题',
    '分析这份报告中的性能问题',
    '取消这个性能分析任务', '列出最近的性能分析任务',
])
def test_registered_types_and_nonrequests_keep_existing_route(message):
    assert not requested(message)


def test_preserves_literal_application_and_relative_time():
    selected = scope('分析相对 Trace 开始后 1000-2000ms 区间内 com.example.demo 应用的性能问题')
    assert selected['application_name'] == 'com.example.demo'
    assert selected['time_range']['time_basis'] == 'trace-relative'
    assert selected['time_range']['start_ns'] == '1000000000'
    assert selected['time_range']['end_ns'] == '2000000000'
