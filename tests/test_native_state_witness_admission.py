"""Independent state admission and source-frequency carry-in through both decoders."""
import hashlib
import re

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source
from test_native_small_lock_wait import wait_trace
from test_sys_native_facts import capture


@pytest.mark.parametrize('format', ['text_ftrace', 'openharmony_sys'])
@pytest.mark.parametrize('platform', ['guest', 'aosp'])
@pytest.mark.parametrize('window', [None, 200, 500])
@pytest.mark.parametrize('mode', ['inversion', 'excluded_inversion', 'equal', 'frequency', 'frequency_low_priority', 'sparse'])
def test_independent_state_witnesses(tmp_path, format, platform, window, mode):
    path = wait_trace(tmp_path, 'text_ftrace', .012)
    lines = path.read_text(encoding='utf8').splitlines(True)
    lines = [line.replace('1.100000000:', '1.200000000:').replace('1.110000000:', '1.210000000:')
             for line in lines]
    if mode == 'sparse':
        lines = [line for line in lines if not ('[001]' in line and 'sched_switch:' in line and
                  ('1.020000000:' in line or '1.089900000:' in line))]
    else:
        switch_at = '1.085000000:' if mode == 'frequency_low_priority' else '1.075000000:'
        lines = [line.replace('1.020000000:', switch_at) if '[001]' in line else line for line in lines]
    if mode in ('inversion', 'excluded_inversion', 'frequency_low_priority'):
        priority = 20 if platform == 'guest' else 130
        lines = [line.replace('prev_pid=200 prev_prio=120', f'prev_pid=200 prev_prio={priority}')
                 .replace('next_pid=200 next_prio=120', f'next_pid=200 next_prio={priority}') for line in lines]
    else:priority = 120
    lines += [
        'worker-200 (100) [001] .... 1.021000000: print: B|100|tinyWork\n',
        'worker-200 (100) [001] .... 1.021100000: print: E\n',
        'worker-200 (100) [001] .... 1.090100000: sched_switch: prev_comm=worker prev_pid=200 prev_prio=%d prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120\n' % priority,
        'com.example.app-100 (100) [000] .... 1.091000000: print: B|100|mainWork\n',
        'com.example.app-100 (100) [000] .... 1.199000000: print: E\n',
    ]
    if mode in ('frequency', 'frequency_low_priority'):
        for cpu in (0, 1):
            for stamp, value in ((.1, 2_000_000), (.2, 500_000), (.5, 1_000_000), (1.8, 2_000_000)):
                lines.append(f'swapper-0 (0) [{cpu:03d}] .... {stamp:.9f}: cpu_frequency: state={value} cpu_id={cpu}\n')
            lines.append(f'swapper-0 (0) [{cpu:03d}] .... 0.500000000: cpu_frequency_limits: min=500000 max=1000000 cpu_id={cpu}\n')
            lines.append(f'swapper-0 (0) [{cpu:03d}] .... 1.800000000: cpu_frequency_limits: min=500000 max=2000000 cpu_id={cpu}\n')
    lines.sort(key=lambda line: float(line.split('.... ')[1].split(':')[0]))
    if format == 'text_ftrace':
        path.write_text(''.join(lines), encoding='utf8')
    else:
        rows, cpus = [], []
        for line in lines:
            tid, cpu, stamp, kind, body = re.search(r'-(\d+) \(\d+\) \[(\d+)\].*? ([\d.]+): (\w+): (.*)', line).groups()
            fields = {'buf': body} if kind == 'print' else {
                key: int(value) if value.lstrip('-').isdigit() else value
                for key, value in re.findall(r'(\w+)=([^\s]+)', body)}
            rows.append((round(float(stamp)*1e9), kind, int(tid), fields)); cpus.append(int(cpu))
        path = capture(tmp_path/'mixed.sys', rows, names={100:'com.example.app',101:'RenderThread',200:'worker',300:'load'},
                       processes={100:100,101:100,200:100,300:100}, cpus=cpus)
    source = _source('mixed', path, format=format, platform='all', sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    # SYS carries host scheduler provenance even for Android application frames.
    # Explicitly exercise the opposite numeric convention without confusing
    # application platform with source priority authority.
    if platform == 'aosp':source['priority_semantics'] = 'linux_sched_lower_number_is_higher'
    config = _config(); config['frame_platform'] = platform
    if mode == 'excluded_inversion':config['constraints']['exclude_mechanisms'] = ['priority_inversion']
    manifest = dict(run_id='mixed', config=config, sources=[source], metrics=[], local_scopes=[], comparison_context={})
    request = _request(manifest, 'mixed', 'mixed', native_unit.implementation_identity(), output_profile='report')
    request.update(final_frame_results=True, frame_cards_only=True, defer_frame_explanations=True,
                   input_assets=[dict(source, cache_directory=str(tmp_path/'facts'))])
    if window is not None: request['frame_fact_window_ms'] = window
    result = native_unit.execute(request)
    frame = next(f for f in result['analysis']['findings'] if f['scope'].get('do_frame_vsync_id') == 42)
    assert frame['primary_conclusion']['mechanism'] == 'function_load'
    blocker = frame['result']['sleep_investigation']['top_blocker']
    assert blocker['thread_id'] == 200
    child = blocker['result']; local = child['primary_conclusion']
    if mode == 'sparse':
        assert local['mechanism'] == 'unknown_cpu_execution'
        assert local['coverage_ratio'] < .01
        assert local['causal_claim'] is False and local['impact_duration_ns'] is None
        return
    sleep = next(row for row in frame['hypotheses'] if row['mechanism'] == 'sleep_dependency')
    assert sleep['status'] == 'supported'
    assert frame['frame_analysis']['selected_states'] == ['running']
    assert sleep['state_selected'] is False
    root = sleep['sleep_detail']['root_cause']
    if mode in ('frequency', 'frequency_low_priority'):
        supply = child['resource_context']['frequency_supply']
        assert supply['coverage_ratio'] == 1
        assert supply['active_limit_overlap_ns'] == supply['total_running_ns']
        assert supply['limit_saved_ns'] == supply['compute_saved_ns']
        assert local['mechanism'] == root['mechanism'] == 'cpu_supply'
        assert local['supply_counterfactual']['supply_ratio'] == pytest.approx(.5)
        assert sleep['impact_duration_ns'] == local['impact_duration_ns']
        if mode == 'frequency_low_priority':assert blocker['priority_relation']['applied'] == 0
    else:
        assert blocker['states_ns']['running'] > blocker['states_ns']['runnable']
        assert root['mechanism'] == ('priority_inversion' if mode == 'inversion' else 'cpu_scheduling_delay')
        assert sleep['impact_duration_ns'] == blocker['states_ns']['runnable']
        assert blocker['priority_relation']['runnable_dominant'] == 0
        if mode == 'excluded_inversion':assert blocker['priority_relation']['applied'] == 0
