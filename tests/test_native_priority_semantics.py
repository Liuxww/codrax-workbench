"""Scheduler direction is source/request context, never a guest call marker.

Controlled ftrace/SQLite inputs call the complete production unit ABI. No
Python rule replacement or fake fact measurements are used here.
"""
import hashlib
from copy import deepcopy
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source, _make_official_export


def _trace(path, *, waiting=52, worker=20, second_waiter=None, runnable_only=False):
    rows = []

    def line(stamp, tid, name, cpu, event, body):
        # Preserve the recorded application comm: renaming it to bare "main"
        # would correctly make app_thread() reject this package-less fixture.
        if name == 'main':
            name = 'com.example.guest%d' % tid
        rows.append((stamp, len(rows),
                     '%s-%d ( %d) [%03d] .... %.9f: %s: %s\n' %
                     (name, tid, tid, cpu, stamp, event, body)))

    waiters = [(10, waiting, 0)] + ([(11, second_waiter, 2)] if second_waiter is not None else [])
    for tid, priority, cpu in waiters:
        other = 30 + tid
        line(.999, other, 'other', cpu, 'sched_switch',
             'prev_pid=%d prev_prio=40 prev_state=R ==> next_pid=%d next_prio=%d' %
             (other, tid, priority))
        line(.9991, tid, 'main', cpu, 'print', 'B|%d|Choreographer#doFrame 0' % tid)
        line(1.000, tid, 'main', cpu, 'print', 'E|%d' % tid)
        line(1.000, tid, 'com.example.guest%d' % tid, cpu, 'print',
             'B|%d|Choreographer#doFrame %d' % (tid, tid))
        if not runnable_only:
            line(1.001, tid, 'main', cpu, 'print', 'B|%d|postAndWait' % tid)
        line(1.002, tid, 'main', cpu, 'sched_switch',
             'prev_pid=%d prev_prio=%d prev_state=%s ==> next_pid=%d next_prio=40' %
             (tid, priority, 'R' if runnable_only else 'S', other))
        line(1.092, other, 'other', cpu, 'sched_switch',
             'prev_pid=%d prev_prio=40 prev_state=R ==> next_pid=%d next_prio=%d' %
             (other, tid, priority))
        if not runnable_only:
            line(1.094, tid, 'main', cpu, 'print', 'E|%d' % tid)
        line(1.100, tid, 'main', cpu, 'print', 'E|%d' % tid)
        line(1.101, tid, 'main', cpu, 'sched_switch',
             'prev_pid=%d prev_prio=%d prev_state=R ==> next_pid=%d next_prio=40' %
             (tid, priority, other))
    if not runnable_only:
        line(.999, 20, 'CookieMonsterCl', 1, 'sched_switch',
             'prev_pid=20 prev_prio=%d prev_state=R ==> next_pid=90 next_prio=40' % worker)
        line(1.080, 90, 'busy', 1, 'sched_switch',
             'prev_pid=90 prev_prio=40 prev_state=R ==> next_pid=20 next_prio=%d' % worker)
        for tid, priority, _ in waiters:
            line(1.090, 20, 'CookieMonsterCl', 1, 'sched_wakeup',
                 'pid=%d prio=%d success=1 target_cpu=0' % (tid, priority))
        line(1.102, 20, 'CookieMonsterCl', 1, 'sched_switch',
             'prev_pid=20 prev_prio=%d prev_state=S ==> next_pid=90 next_prio=40' % worker)
    path.write_text(''.join(row[2] for row in sorted(rows)), encoding='utf8')
    return path


def _execute(tmp_path, path, *, platform='all', source_platform='all', source_id='priorities',
             explicit=None, thresholds=None, assets=None, source_format='text_ftrace',
             side_platforms=None):
    config = _config()
    config['frame_platform'] = platform
    if side_platforms is not None:
        config['frame_platform_by_side'] = side_platforms
    if thresholds:
        config['analysis_policy'].update(thresholds)
    source = _source(source_id, path, platform=source_platform, format=source_format,
                     sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    if explicit is not None:
        source['priority_semantics'] = explicit
    manifest = dict(run_id='priority-semantics', config=config, sources=[source],
                    metrics=[], local_scopes=[], comparison_context={})
    request = _request(manifest, 'priority-semantics', 'priority-semantics-' + platform,
                       native_unit.implementation_identity())
    request['input_assets'] = assets if assets is not None else [
        dict(source, cache_directory=str(tmp_path / 'facts'))]
    return native_unit.execute(request)


def _finding(outcome, tid=10):
    return next(row for row in outcome['analysis']['findings'] if row['thread_id'] == tid)


def _nested(finding):
    return finding['primary_conclusion']['sleep_detail']['root_cause']


@pytest.mark.parametrize('platform,waiting,worker,expected,semantics', [
    ('guest', 52, 20, 'priority_inversion', 'higher_number_is_higher'),
    ('harmony', 52, 20, 'priority_inversion', 'higher_number_is_higher'),
    ('aosp', 52, 20, 'cpu_scheduling_delay', 'linux_sched_lower_number_is_higher'),
    ('aosp', 10, 120, 'priority_inversion', 'linux_sched_lower_number_is_higher'),
    ('guest', 10, 120, 'cpu_scheduling_delay', 'higher_number_is_higher'),
])
def test_explicit_host_direction_drives_parent_witness_and_preserves_child_local_verdict(
        tmp_path, platform, waiting, worker, expected, semantics):
    path = _trace(tmp_path / 'guest-aosp-calls.ftrace', waiting=waiting, worker=worker)
    # Explicit source host context is independent of this recorded AOSP call.
    selected = 'all' if platform == 'harmony' else platform
    source_platform = 'harmony' if platform == 'harmony' else 'aosp'
    outcome = _execute(tmp_path, path, platform=selected, source_platform=source_platform)
    finding = _finding(outcome)
    nested = _nested(finding)
    assert nested['mechanism'] == expected and nested['status'] == 'supported'
    assert nested['priority_relation']['priority_semantics'] == semantics
    assert nested['priority_relation']['waiting_priority'] == waiting
    assert nested['priority_relation']['blocker_priority'] == worker
    assert nested['impact_duration_ns'] > 0
    blocker = finding['sleep_investigation']['top_blocker']
    assert blocker['result']['primary_conclusion']['mechanism'] == 'cpu_scheduling_delay'
    assert blocker['result']['query_coverage']['complete'] is True
    assert not blocker['result']['functions'], 'scheduler evidence does not require function calls'
    assert outcome['analysis']['sources'][0]['priority_semantics'] == semantics
    # The saved app frame remains AOSP; it must not override an explicit guest host.
    assert finding['frame_timeline']['frame_links']


def test_same_child_consumed_by_different_waiters_does_not_share_parent_classification(tmp_path):
    path = _trace(tmp_path / 'two-waiters.ftrace', second_waiter=10)
    outcome = _execute(tmp_path, path, platform='guest')
    high, low = _finding(outcome, 10), _finding(outcome, 11)
    assert _nested(high)['mechanism'] == 'priority_inversion'
    assert _nested(low)['mechanism'] == 'cpu_scheduling_delay'
    for finding in (high, low):
        blocker = finding['sleep_investigation']['top_blocker']
        assert blocker['thread_id'] == 20
        assert blocker['result']['primary_conclusion']['mechanism'] == 'cpu_scheduling_delay'
    assert _nested(high)['priority_relation']['waiting_priority'] == 52
    assert _nested(low)['priority_relation']['waiting_priority'] == 10


def test_auto_mixed_guest_and_harmony_share_host_scheduler(tmp_path):
    path = _trace(tmp_path / 'mixed.ftrace', waiting=53, worker=10)
    with path.open('a', encoding='utf8') as trace:
        trace.write('com.harmony.app-200 (200) [002] .... 1.110000000: print: B|200|H:ReceiveVsync name:WM_Window vsyncId:2\n'
                    'com.harmony.app-200 (200) [002] .... 1.120000000: print: E|200\n')
    outcome = _execute(tmp_path, path, platform='auto')
    source = outcome['analysis']['sources'][0]
    assert source['analysis_platform'] == 'all'
    assert source['application_platform_detection']['android_application_environment'] == 'guest'
    assert source['priority_semantics'] == 'higher_number_is_higher'
    assert source['priority_semantics_provenance']['analysis_platform'] == 'guest'
    finding = _finding(outcome)
    assert _nested(finding)['mechanism'] == 'priority_inversion'
    assert finding['frame_attribution']['priority_direction'] == 2


@pytest.mark.parametrize('platform', ['all', 'auto'])
def test_all_unknown_does_not_infer_linux_from_aosp_function_marker(tmp_path, platform):
    path = _trace(tmp_path / 'unclassified.ftrace')
    outcome = _execute(tmp_path, path, platform=platform)
    source = outcome['analysis']['sources'][0]
    assert source['priority_semantics'] == 'unknown'
    assert source['priority_semantics_provenance']['authority'] == 'unresolved'
    finding = _finding(outcome)
    assert _nested(finding)['mechanism'] == 'cpu_scheduling_delay'
    assert _nested(finding)['priority_relation']['priority_semantics'] == 'unknown'
    assert _nested(finding)['priority_relation']['blocker_lower_priority'] == 0


def test_explicit_source_semantics_override_and_provenance_are_retained(tmp_path):
    path = _trace(tmp_path / 'explicit.ftrace')
    outcome = _execute(tmp_path, path, platform='guest',
                       explicit='linux_sched_lower_number_is_higher')
    assert _nested(_finding(outcome))['mechanism'] == 'cpu_scheduling_delay'
    source = outcome['analysis']['sources'][0]
    assert source['priority_semantics_provenance']['authority'] == 'explicit_source'
    assert source['priority_semantics_provenance']['platform_conflict'] is True


def test_trusted_oh_export_format_is_host_authority_even_for_selected_aosp_application(tmp_path):
    path = tmp_path / 'official-oh.db'
    _make_official_export(path)
    outcome = _execute(tmp_path, path, platform='aosp', source_platform='aosp',
                       source_format='openharmony_sys_export')
    source = outcome['analysis']['sources'][0]
    assert source['priority_semantics'] == 'higher_number_is_higher'
    assert source['priority_semantics_provenance']['authority'] == 'source_format'
    assert source['priority_semantics_provenance']['platform_conflict'] is True


@pytest.mark.parametrize('platform,priority,threshold,expected,semantics', [
    ('aosp', 120, 100, 'priority_insufficiency', 'linux_sched_lower_number_is_higher'),
    ('aosp', 80, 100, 'cpu_scheduling_delay', 'linux_sched_lower_number_is_higher'),
    ('guest', 20, 40, 'priority_insufficiency', 'higher_number_is_higher'),
    ('guest', 60, 40, 'cpu_scheduling_delay', 'higher_number_is_higher'),
    ('all', 120, 100, 'cpu_scheduling_delay', 'unknown'),
])
def test_low_priority_threshold_comparison_uses_same_source_direction(
        tmp_path, platform, priority, threshold, expected, semantics):
    path = _trace(tmp_path / 'runnable.ftrace', waiting=priority, runnable_only=True)
    outcome = _execute(tmp_path, path, platform=platform, thresholds=dict(
        low_priority_threshold=threshold, aosp_low_priority_threshold=threshold,
        harmony_low_priority_threshold=threshold))
    primary = _finding(outcome)['primary_conclusion']
    assert primary['mechanism'] == expected and primary['status'] == 'supported'
    assert primary['priority_detail']['semantics'] == semantics
    assert primary['priority_detail']['selected_priority'] == priority
    if platform != 'all':
        assert primary['priority_detail']['low_priority_threshold'] == threshold


def test_recovery_reuses_physical_facts_without_cross_request_direction_pollution(tmp_path):
    path = _trace(tmp_path / 'recovered.ftrace')
    first = _execute(tmp_path, path, platform='aosp')
    assets = deepcopy(first['continuation']['assets'])
    before = {row['path']: hashlib.sha256(Path(row['path']).read_bytes()).hexdigest()
              for row in assets}
    second = _execute(tmp_path, path, platform='guest', assets=assets)
    third = _execute(tmp_path, path, platform='aosp', assets=assets)
    assert _nested(_finding(first))['mechanism'] == 'cpu_scheduling_delay'
    assert _nested(_finding(second))['mechanism'] == 'priority_inversion'
    assert _nested(_finding(third))['mechanism'] == 'cpu_scheduling_delay'
    for name, digest in before.items():
        assert hashlib.sha256(Path(name).read_bytes()).hexdigest() == digest
    assert second['diagnostics']['source_diagnostics'][0]['diagnostics']['recovery_status'] == 'reused'


def test_side_specific_platform_is_not_replaced_by_source_application_platform(tmp_path):
    path = _trace(tmp_path / 'side-platform.ftrace')
    outcome = _execute(tmp_path, path, platform='all', source_platform='aosp',
                       side_platforms=dict(target='guest', baseline='aosp'))
    assert _nested(_finding(outcome))['mechanism'] == 'priority_inversion'
    assert outcome['analysis']['sources'][0]['priority_semantics'] == 'higher_number_is_higher'
