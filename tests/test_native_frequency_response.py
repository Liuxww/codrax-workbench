"""Production supply decisions on clipped scheduler and frequency evidence."""
import hashlib

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_cpu_frequency_domains import _trace
from test_native_parallel_1_sources_scopes import _config, _source, FACT_TRACE


def _supply(tmp_path, platform, rows, window=None):
    path = tmp_path / 'response.ftrace'
    rows.sort(key=lambda line: line.split('.... ')[1].split(':')[0])
    path.write_text('\n'.join(rows) + '\n', 'utf8')
    source = _source('response', path, platform='all', sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config = _config('jank_event_sync' if platform == 'harmony' else 'frame_duration')
    config['frame_platform'] = platform
    config['jank_detection']['frame_duration_ms'] = 100
    manifest = dict(run_id='response', config=config, sources=[source], metrics=[],
                    local_scopes=[], comparison_context={})
    req = _request(manifest, 'response', 'response', native_unit.implementation_identity())
    req['input_assets'] = [dict(source, cache_directory=str(tmp_path/'facts'))]
    if window:
        req['frame_fact_window_ms'] = window
    result = native_unit.execute(req)['analysis']
    frame = next(f for f in result['findings'] if f['metric_kind'] == 'jank')
    return frame['native_frame_work_facts']['resource_context']['frequency_supply']


@pytest.mark.parametrize('window', [None, 200])
@pytest.mark.parametrize('case', [
    'short', 'exact_gap', 'sub_us_tail', 'long', 'sleep', 'blocked', 'migrate', 'cap_change',
    'during_gap', 'too_fast', 'second_rise', 'no_rise', 'at_end',
])
def test_response_uses_only_same_cpu_running(tmp_path, case, window):
    path = tmp_path/'base.ftrace'
    _trace(path, cap=3_000_000, work=False, wait=False)
    rows = path.read_text('utf8').splitlines()
    gap = {'exact_gap':150_000, 'sub_us_tail':150_001, 'long':151_000}.get(case, 54_000)
    stop = 900_000 if case == 'too_fast' else 6_894_000
    resume = stop + gap
    state = {'sleep':'S', 'blocked':'D'}.get(case, 'R+')
    cpu = 0 if case == 'migrate' else 1
    if cpu == 0:
        rows = [line.replace('[001]', '[000]') if '1.160000000:' in line else line for line in rows]
    rows.append(f'com.example.app-100 (100) [001] .... 1.{stop:09d}: sched_switch: prev_comm=com.example.app '
                f'prev_pid=100 prev_prio=120 prev_state={state} ==> next_comm=swapper next_pid=0 next_prio=120')
    if state in ('S', 'D'):
        rows.append(f'swapper-0 (0) [001] .... 1.{resume-1:09d}: sched_wakeup: comm=com.example.app pid=100 prio=120 target_cpu=1')
    rows.append(f'swapper-0 (0) [{cpu:03d}] .... 1.{resume:09d}: sched_switch: prev_comm=swapper prev_pid=0 '
                'prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120')
    if case == 'cap_change':
        rows.append(f'swapper-0 (0) [000] .... 1.{stop+1:09d}: cpu_frequency_limits: min=300000 max=2500000 cpu_id=0')
    for core in (0, 1):
        prefix = f'worker-200 (200) [{core:03d}] .... '
        rise = {'during_gap':stop+1, 'at_end':150_000_000}.get(case, resume+68_000)
        if case != 'no_rise':
            rows.append(f'{prefix}1.{rise:09d}: cpu_frequency: state=2000000 cpu_id={core}')
        if case == 'second_rise':
            rows.append(f'{prefix}1.{rise+200_000:09d}: cpu_frequency: state=3000000 cpu_id={core}')
    supply = _supply(tmp_path, 'guest' if window else 'aosp', rows, window)
    if case == 'sub_us_tail':
        gap = 150_000
    assert supply['total_running_ns'] == 150_000_000 - gap
    assert supply['limit_saved_ns'] == 0
    assert supply['saved_ns'] == supply['ramp_saved_ns'] + supply['unexplained_saved_ns']
    assert supply['sustained_low_saved_ns'] <= supply['unexplained_saved_ns']
    if case in ('short', 'exact_gap', 'sub_us_tail', 'second_rise'):
        [ramp] = supply['ramp_intervals']
        assert ramp['start_ns'] == 1_000_000_000 and ramp['end_ns'] == 1_000_000_000 + stop
        assert ramp['response_running_ns'] == stop + 68_000 and ramp['runnable_gap_ns'] == gap
        assert ramp['target_frequency'] == (3_000_000 if case == 'second_rise' else 2_000_000)
        assert supply['ramp_saved_ns'] == (4_596_000 if case == 'second_rise' else 3_447_000)
    else:
        assert supply['ramp_saved_ns'] == 0 and not supply['ramp_intervals']
    if case in ('no_rise', 'at_end'):
        assert supply['sustained_low_running_ns'] == supply['total_running_ns']
        assert supply['sustained_low_saved_ns'] == supply['saved_ns']


def test_harmony_rise_is_bounded_by_running_peak(tmp_path):
    rows = FACT_TRACE.read_text('utf8').splitlines()
    rows.extend([
        'idle-0 (0) [000] .... 1.399000000: sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=200 next_prio=120',
        'com.harmony.app-200 (200) [000] .... 1.402000000: cpu_frequency: state=600000 cpu_id=0',
        'com.harmony.app-200 (200) [000] .... 1.406000000: cpu_frequency: state=1200000 cpu_id=0',
        'com.harmony.app-200 (200) [000] .... 1.431000000: sched_switch: prev_pid=200 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120',
        'idle-0 (0) [000] .... 1.432000000: cpu_frequency: state=1800000 cpu_id=0'])
    supply = _supply(tmp_path, 'harmony', rows)
    assert supply['ramp_saved_ns'] == 2_000_000
    assert supply['ramp_intervals'][0]['target_frequency'] == 1_200_000
    assert supply['sustained_low_running_ns'] > 0
