from copy import deepcopy

import pytest

from perfsage.vnext.legacy_report_adapter import _hypothesis_detail


def test_parent_priority_witness_and_observed_runnable_are_projected_without_mutation():
    cause = dict(status='supported', mechanism='priority_inversion',
                 priority_relation=dict(waiting_priority=52, blocker_priority=20),
                 observed_ns=78_000_000, impact_duration_ns=90_000_000,
                 priority_detail=dict(waiting_thread_priority=999,
                                      blocker_thread_priority=998, runnable_ns=1))
    before = deepcopy(cause)
    assert _hypothesis_detail(cause) == (
        '等待线程优先级 52；阻塞线程优先级 20；Runnable 78.00 ms')
    assert cause == before
    parent = dict(status='supported', mechanism='sleep_dependency', sleep_detail=dict(
        blocker_thread_name='worker', contribution_ns=90_000_000,
        sleep_segment_count=2, root_cause=cause))
    assert _hypothesis_detail(parent).endswith(_hypothesis_detail(cause))


@pytest.mark.parametrize('runnable,expected', [(None, 'Runnable 时长未记录'),
                                            (0, 'Runnable 0.00 ms')])
def test_missing_measurements_are_distinct_from_recorded_zero(runnable, expected):
    cause = dict(status='supported', mechanism='priority_inversion',
                 priority_relation=dict(waiting_priority=0, blocker_priority=None),
                 observed_ns=runnable, impact_duration_ns=90_000_000)
    assert _hypothesis_detail(cause) == (
        '等待线程优先级 0；阻塞线程优先级 未记录；' + expected)


def test_missing_parent_priority_is_not_replaced_with_child_or_legacy_priority():
    cause = dict(status='supported', mechanism='priority_inversion',
                 priority_relation={}, priority_detail=dict(
                     waiting_thread_priority=52, blocker_thread_priority=20))
    assert _hypothesis_detail(cause) == (
        '等待线程优先级 未记录；阻塞线程优先级 未记录；Runnable 时长未记录')


def test_legacy_saved_priority_detail_remains_readable():
    cause = dict(status='supported', mechanism='priority_inversion', priority_detail=dict(
        waiting_thread_priority=10, blocker_thread_priority=120, runnable_ns=48_000_000))
    assert _hypothesis_detail(cause) == (
        '等待线程优先级 10；阻塞线程优先级 120；Runnable 48.00 ms')


def test_actual_native_priority_witness_reaches_report_detail(tmp_path):
    from test_native_priority_semantics import _execute, _finding, _nested, _trace

    path = _trace(tmp_path / 'priorities.ftrace')
    cause = _nested(_finding(_execute(tmp_path, path, platform='guest')))
    assert cause['mechanism'] == 'priority_inversion'
    assert cause['observed_ns'] > 0
    text = _hypothesis_detail(cause)
    assert text == ('等待线程优先级 52.0；阻塞线程优先级 20.0；Runnable %.2f ms'
                    % (cause['observed_ns'] / 1e6))
