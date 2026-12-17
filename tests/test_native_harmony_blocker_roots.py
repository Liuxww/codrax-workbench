"""OH ReceiveVsync blocker diagnoses survive the complete report path."""
import hashlib
import json
import re

import pytest

from perfsage import native_unit
from perfsage.vnext.frame_card_records import prepare
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source
from test_native_priority_semantics import _trace
from test_sys_native_facts import capture


@pytest.mark.parametrize('format', ['text_ftrace', 'openharmony_sys'])
@pytest.mark.parametrize('window', [None, 200])
@pytest.mark.parametrize('deferred', [False, True])
@pytest.mark.parametrize('scenario,expected,label', [
    ('priority', 'priority_inversion', '优先级反转'),
    ('priority_partial', 'priority_inversion', '优先级反转'),
    ('excluded_inversion', 'cpu_scheduling_delay', 'CPU调度延迟'),
    ('unknown_priority', 'cpu_scheduling_delay', 'CPU调度延迟'),
    ('scheduling', 'cpu_scheduling_delay', 'CPU调度延迟'),
    ('running', 'thread_high_load', '线程高负载'),
    ('running_partial', 'thread_high_load', '线程高负载'),
    ('function', 'function_load', 'knownCompute'),
    ('supply', 'cpu_supply', '供给不足'),
    ('chain_running', 'thread_high_load', '线程高负载'),
    ('chain_function', 'function_load', 'knownCompute'),
    ('chain_priority', 'priority_inversion', '优先级反转'),
    ('missing_worker_scheduler', 'unknown', 'postAndWait被CookieMonsterCl阻塞'),
    ('unresolved_upstream_sleep', 'thread_high_load', '线程高负载'),
    ('short_waits_filtered', 'unknown', ''),
    ('priority_below_floor_function', 'function_load', 'knownCompute'),
    ('priority_below_floor_io', 'io_blocking', 'IO'),
    ('priority_below_floor_running', 'thread_high_load', '线程高负载'),
])
def test_receive_vsync_preserves_blocker_root(tmp_path, format, window, deferred, scenario, expected, label):
    path = _trace(tmp_path/'blocking.ftrace', waiting=10 if scenario == 'scheduling' else 53,
                  worker=53 if scenario == 'scheduling' else 10)
    text = path.read_text(encoding='utf8').replace(
        'Choreographer#doFrame 10', 'H:ReceiveVsync name:WM_10 now:1000000000 vsyncId:10')
    text = text.replace('1.100000000', '1.150000000').replace('1.101000000', '1.151000000')
    lines = text.splitlines(keepends=True)
    names = {10: 'com.example.guest10', 20: 'CookieMonsterCl', 30: 'upstream', 40: 'other', 90: 'busy'}
    def event(stamp, tid, cpu, body):
        lines.append(f'{names[tid]}-{tid} ({tid}) [{cpu:03}] .... {stamp:.9f}: {body}\n')
    if scenario in ('running', 'running_partial', 'function', 'supply'):
        lines = [line for line in lines if not ('1.080000000:' in line and 'sched_switch:' in line)]
        lines = [line.replace('prev_pid=20 prev_prio=10 prev_state=R ==> next_pid=90 next_prio=40',
                              'prev_pid=90 prev_prio=40 prev_state=R ==> next_pid=20 next_prio=10')
                 for line in lines]
        if scenario == 'function':
            event(1.001, 20, 1, 'print: B|20|knownCompute')
            event(1.089, 20, 1, 'print: E|20')
        if scenario == 'supply':
            event(.980, 20, 1, 'cpu_frequency: state=3000000 cpu_id=1')
            event(.990, 20, 1, 'cpu_frequency: state=1000000 cpu_id=1')
            event(1.160, 20, 1, 'cpu_frequency: state=3000000 cpu_id=1')
    if scenario in ('priority_partial', 'running_partial'):
        lines = [line for line in lines if not ('0.999000000:' in line and '[001]' in line)]
        event(1.010, 20 if scenario == 'priority_partial' else 90, 1,
              'sched_switch: '+('prev_pid=20 prev_prio=10 prev_state=R ==> next_pid=90 next_prio=40'
                                if scenario == 'priority_partial' else
                                'prev_pid=90 prev_prio=40 prev_state=R ==> next_pid=20 next_prio=10'))
    if scenario.startswith('chain_'):
        lines = [line.replace('prev_pid=20 prev_prio=10 prev_state=R',
                              'prev_pid=20 prev_prio=10 prev_state=S') for line in lines]
        event(.998, 30, 2, 'sched_switch: '+(
            'prev_pid=30 prev_prio=10 prev_state=R ==> next_pid=0 next_prio=120'
            if scenario == 'chain_priority' else
            'prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=30 next_prio=10'))
        if scenario == 'chain_priority':
            event(1.069, 30, 2, 'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=30 next_prio=10')
        event(1.079, 30, 2, 'sched_wakeup: comm=CookieMonsterCl pid=20 prio=10 success=1 target_cpu=1')
        event(1.103, 30, 2, 'sched_switch: prev_pid=30 prev_prio=10 prev_state=S ==> next_pid=0 next_prio=120')
        if scenario == 'chain_function':
            event(1.001, 30, 2, 'print: B|30|knownCompute')
            event(1.078, 30, 2, 'print: E|30')
    if scenario == 'unresolved_upstream_sleep':
        # The worker's own Sleep has no recorded wake source, but its later
        # Running still contributes to the parent's observed dependency.
        lines = [line.replace('prev_pid=20 prev_prio=10 prev_state=R',
                              'prev_pid=20 prev_prio=10 prev_state=S')
                 .replace('1.080000000:', '1.040000000:') for line in lines]
    if scenario.startswith('priority_below_floor_'):
        switch_at = '1.003000000:' if scenario.endswith('_running') else '1.007000000:'
        lines = [line.replace('1.080000000:', switch_at) for line in lines]
        if scenario.endswith('_function'):
            event(1.008, 20, 1, 'print: B|20|knownCompute')
            event(1.089, 20, 1, 'print: E|20')
        elif scenario.endswith('_io'):
            event(1.008, 20, 1, 'sched_switch: prev_pid=20 prev_prio=10 prev_state=D ==> next_pid=90 next_prio=40')
            event(1.009, 20, 1, 'sched_blocked_reason: pid=20 caller=0x123 io_wait=1')
            event(1.050, 90, 1, 'sched_wakeup: comm=CookieMonsterCl pid=20 prio=10 success=1 target_cpu=1')
            event(1.051, 90, 1, 'sched_switch: prev_pid=90 prev_prio=40 prev_state=R ==> next_pid=20 next_prio=10')
    lines.extend([
        'com.example.guest10-10 (10) [000] .... 1.095000000: print: B|10|H:JANK_FRAME_UNFILTERED: skipppedFrameTime=150(ms), filterType=0\n',
        'com.example.guest10-10 (10) [000] .... 1.096000000: print: E|10\n',
    ])
    if scenario == 'unknown_priority':
        lines = [re.sub(r'\s(?:prev_prio|next_prio|prio)=\d+', '', line) for line in lines]
    if scenario == 'missing_worker_scheduler':
        lines = [line for line in lines if not ('[001]' in line and 'sched_switch:' in line)]
    lines.sort(key=lambda row: float(re.search(r' ([\d.]+): ', row).group(1)))
    if format == 'text_ftrace':
        path.write_text(''.join(lines), encoding='utf8')
    else:
        events, cpus = [], []
        for line in lines:
            tid, cpu, stamp, kind, body = re.search(
                r'-(\d+) \(\s*\d+\) \[(\d+)\].*? ([\d.]+): (\w+): (.*)', line).groups()
            fields = {'buf': body} if kind == 'print' else {
                k: int(v) if v.lstrip('-').isdigit() else v
                for k, v in re.findall(r'(\w+)=([^\s]+)', body)}
            events.append((round(float(stamp)*1e9), kind, int(tid), fields))
            cpus.append(int(cpu))
        path = capture(tmp_path/'blocking.sys', events, cpus=cpus,
                       names=names, processes={tid: tid for tid in names})
    source = _source('oh-blocking', path, format=format, platform='harmony',
                     sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config = _config('jank_event_sync')
    config['frame_platform'] = 'harmony'
    if scenario == 'excluded_inversion':
        config['constraints']['exclude_mechanisms'] = ['priority_inversion']
    if scenario == 'short_waits_filtered':
        config['thresholds']['sleep_wakeup_min_duration_us'] = 100_000
    manifest = dict(run_id='oh-blocking', config=config, sources=[source],
                    metrics=[], local_scopes=[], comparison_context={})
    request = _request(manifest, 'oh-blocking', 'oh-blocking',
                       native_unit.implementation_identity(), output_profile='report')
    request.update(final_frame_results=True, frame_cards_only=True,
                   input_assets=[dict(source, cache_directory=str(tmp_path/'facts'))])
    if window is not None:
        request['frame_fact_window_ms'] = window
    if deferred:
        with native_unit.execute_owned(dict(request, defer_frame_explanations=True)) as owned:
            result = owned.finalize_frames(manifest, lambda: False)
    else:
        result = native_unit.execute(request)
    (tmp_path/'result.json').write_text(json.dumps(result, ensure_ascii=False), encoding='utf8')
    finding, = result['analysis']['findings']
    if scenario == 'short_waits_filtered':
        assert finding.get('dependency_diagnostic') != 'invalid Sleep node evidence shape'
        investigation = finding.get('sleep_investigation') or finding['result']['sleep_investigation']
        assert investigation['status'] == 'dependency_unresolved'
        assert not investigation['segments'] and investigation['top_blocker'] is None
        assert investigation['skipped_short_sleep_count'] == 1
        return
    expected_blocker = 30 if scenario.startswith('chain_') else 20
    cause = next(h for h in finding['hypotheses']
                 if (h.get('sleep_detail') or {}).get('blocker_thread_id') == expected_blocker)
    root = cause['sleep_detail']['root_cause']
    if scenario == 'missing_worker_scheduler':
        assert root['status'] != 'supported', cause
        assert cause['root_cause_display']['title'] == label, cause
        card, = prepare(result, manifest)['analysis']['findings']
        assert not any('优先级反转' in row['root_cause'] or 'CookieMonsterCl线程高负载' in row['root_cause']
                       for row in card['frame_card']['target']['analysis_results'])
        return
    assert root['mechanism'] == expected and root['status'] == 'supported', cause
    if scenario in ('scheduling','unknown_priority'):
        priority=root['local_root_cause']['priority_detail']['selected_priority']
        assert priority == root['priority_relation']['blocker_priority'] == (53 if scenario=='scheduling' else None)
    assert cause['mechanism'] == 'sleep_dependency' and cause['status'] == 'supported', cause
    card, = prepare(result, manifest)['analysis']['findings']
    assert any(label in row['root_cause']
               for row in card['frame_card']['target']['analysis_results'])
