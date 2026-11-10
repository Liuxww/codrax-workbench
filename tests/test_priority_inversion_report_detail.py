from copy import deepcopy

import pytest

from perfsage.vnext.legacy_report_adapter import _hypothesis_detail
from perfsage.analysis.results import wait_evidence_text
from perfsage.analysis.result_formatting import priority_pair_text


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


@pytest.mark.parametrize('relation,expected',[
    (dict(waiting_priority=53,blocker_priority=10),'等待线程优先级 53；阻塞线程优先级 10'),
    (dict(waiting_priority=0,blocker_priority=None),'等待线程优先级 0；阻塞线程优先级 未记录'),
    ({},'等待线程优先级 未记录；阻塞线程优先级 未记录'),
    (None,'等待线程优先级 52；阻塞线程优先级 20')])
def test_shared_wait_path_keeps_parent_priorities_and_existing_measurement(relation,expected):
    child=dict(mechanism='priority_inversion',status='supported',priority_relation=relation,
        priority_detail=dict(waiting_thread_priority=52,blocker_thread_priority=20),impact_duration_ns=151_202_000)
    before=deepcopy(child)
    assert priority_pair_text(child)==expected
    assert wait_evidence_text(child)==expected+'；优先级 20，Runnable 0.00 ms'
    assert _hypothesis_detail(child).startswith(expected+'；')
    parent=dict(mechanism='sleep_dependency',sleep_detail=dict(root_cause=child))
    assert expected in wait_evidence_text(parent)
    assert wait_evidence_text(parent).count('等待线程优先级')==1
    assert child==before


def test_other_wait_mechanisms_do_not_gain_priority_fields():
    row=dict(mechanism='cpu_scheduling_delay',impact_duration_ns=151_202_000)
    assert wait_evidence_text(row)=='影响时长 151.20 ms'


def test_actual_native_priority_witness_reaches_report_detail(tmp_path):
    from test_native_priority_semantics import _execute, _nested, _trace

    path = _trace(tmp_path / 'priorities.ftrace')
    path.write_text(
        'com.example.guest10-10 (10) [000] .... 0.997000000: print: B|10|Choreographer#doFrame 9\n'
        'com.example.guest10-10 (10) [000] .... 0.998000000: print: E\n'+path.read_text(encoding='utf8'),
        encoding='utf8')
    outcome=_execute(tmp_path,path,platform='guest')
    cause=_nested(next(f for f in outcome['analysis']['findings'] if f['scope'].get('do_frame_vsync_id')==10))
    assert cause['mechanism'] == 'priority_inversion'
    assert cause['local_root_cause']['observed_ns'] > 0
    text = _hypothesis_detail(cause)
    assert text == '等待线程优先级 52.0；阻塞线程优先级 20.0；Runnable 时长未记录'
    assert '等待线程优先级 52.0；阻塞线程优先级 20.0' in wait_evidence_text(cause)


def test_integrity_downgrade_keeps_priority_evidence_explicitly_unconfirmed():
    from perfsage.analysis.results import wait_evidence_text
    child=dict(mechanism='priority_inversion',status='insufficient',
        reason='trace_capture_integrity_incomplete',impact_duration_ns=None,
        priority_relation=dict(waiting_priority=53,blocker_priority=40),
        priority_detail=dict(target_priority=40,competitors=[]))
    text=wait_evidence_text(child)
    assert 'Trace 完整性不足' in text and '根因待确认' in text and '影响时长未量化' in text
    assert '等待线程优先级 53' in text and '阻塞线程优先级 40' in text
    assert _hypothesis_detail(child)==text
