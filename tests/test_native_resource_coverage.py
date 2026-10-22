"""Resource coverage uses native facts without unrelated parser warnings."""
from test_native_parallel_1_sources_scopes import _execute, _source


def _measured(tmp_path, *, warnings=(), blank_comm=False, bracket_comm=False):
    events = [
        (0.8, 'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120'),
        (0.85, 'cpu_frequency: state=1200000 cpu_id=0'),
        (0.86, 'cpu_frequency_limits: min=300000 max=1800000 cpu_id=0'),
        (1.0, 'print: B|100|Choreographer#doFrame 41'),
        (1.01, 'print: B|100|BusinessPaint'),
        (1.07, 'print: E'),
        (1.08, 'print: E'),
        (1.1, 'sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120'),
    ]
    events.extend((1.2 + i * 0.001, body) for i, body in enumerate(warnings))
    path = tmp_path / 'resources.ftrace'
    text=''.join('%s-100 (100) [000] .... %.9f: %s\n' %
        ('' if blank_comm else 'com.example.app', stamp, body) for stamp, body in sorted(events))
    if bracket_comm:
        text+='sdcu[0xe2b20000-200 (2) [001] .... 0.900000000: cpu_frequency: state=1200000 cpu_id=1\n'
    path.write_text(text, encoding='utf8')
    outcome = _execute(tmp_path, [_source('target', path)])
    row, = outcome['analysis']['scope_views']
    return row['resource_measurements'], outcome


def test_unrelated_marker_damage_does_not_hide_resource_measurements(tmp_path):
    resources, outcome = _measured(tmp_path, warnings=['print: E'] * 25)
    family = outcome['analysis']['sources'][0]['fact_family_coverage']['families']
    assert family['scheduler']['complete'] is False  # Original root contract stays conservative.
    for field in ('median_cpu_frequency', 'median_cpu_max_limit', 'competing_running_ns',
                  'io_duration_ns', 'blocked_callers', 'binder_pair_count'):
        assert resources['coverage'][field]['complete'] is True
    assert resources['summary']['median_cpu_frequency'] == 1200000
    assert resources['summary']['median_cpu_max_limit'] == 1800000
    from perfsage.vnext.operation_resource_summary import summary_table
    target = dict(source_id='target', observation_id='target-frame', resource_measurements=resources)
    baseline = dict(source_id='baseline', observation_id='baseline-frame', resource_measurements=resources)
    html = summary_table([dict(target=target, baselines=[baseline])])
    assert '帧内 CPU 频率中位数</td><td>1.2e+06</td><td>1.2e+06</td><td>0</td>' in html
    assert '帧内 CPU 频率上限中位数</td><td>1.8e+06</td><td>1.8e+06</td><td>0</td>' in html


def test_blank_comm_keeps_valid_tid_events_and_resource_values(tmp_path):
    resources, outcome = _measured(tmp_path, blank_comm=True)
    assert outcome['diagnostics']['source_diagnostics'][0]['diagnostics']['quality_count'] == 0
    assert resources['coverage']['median_cpu_frequency']['complete'] is True
    assert resources['summary']['median_cpu_frequency'] == 1200000


def test_bracket_in_comm_does_not_hide_valid_cpu_header(tmp_path):
    resources, outcome = _measured(tmp_path, bracket_comm=True)
    assert outcome['diagnostics']['source_diagnostics'][0]['diagnostics']['quality_count'] == 0
    assert resources['coverage']['median_cpu_frequency']['complete'] is True


def test_scheduler_damage_keeps_competitors_incomplete_but_not_frequency(tmp_path):
    resources, _ = _measured(tmp_path, warnings=[
        'sched_switch: prev_comm=wrong prev_pid=999 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120'])
    assert resources['coverage']['competing_running_ns']['complete'] is False
    assert resources['coverage']['median_cpu_frequency']['complete'] is True


def test_malformed_unclassified_events_do_not_become_complete(tmp_path):
    resources, _ = _measured(tmp_path, warnings=['cpu_frequency: state=broken cpu_id=0'])
    assert resources['coverage']['median_cpu_frequency']['complete'] is False


def test_idle_damage_does_not_contaminate_other_resources(tmp_path):
    resources, _ = _measured(tmp_path, warnings=['cpu_idle: state=4294967295 cpu_id=0'])
    assert resources['coverage']['cpu_idle_ns']['complete'] is False
    assert resources['coverage']['median_cpu_frequency']['complete'] is True


def test_matched_baseline_reference_retains_its_measured_resources(tmp_path):
    from test_native_frame_matching_m02 import run_raw
    _, analysis, matching = run_raw(tmp_path, [
        ('target', 'target', [(41, 1., .08, ('BusinessPaint',))]),
        ('baseline', 'baseline', [(901, 1., .01, ('BusinessPaint',))])], operations=True)
    reference, = matching['baseline_references']
    row = next(row for row in analysis['scope_views']
               if row['observation_id'] == reference['observation_id'])
    assert row['role'] == 'baseline_reference'
    assert row['resource_measurements']['schema'] == 'native-resource-measurements/1'
    assert row['resource_measurements']['coverage']['io_duration_ns']['complete'] is True
