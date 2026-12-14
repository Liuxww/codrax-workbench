"""Exercise production scope measurement and both sides of frame comparison."""
import hashlib
import json

import pytest

from test_native_frame_difference import pair
from test_native_cpu_frequency_domains import _source_explanation_finding


@pytest.fixture(autouse=True)
def isolated_markers(tmp_path, monkeypatch):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'markers.sqlite'))


def test_saved_operation_compares_equivalent_work(tmp_path):
    from perfsage.vnext.operation_summary_saved_frames import saved_frame_evidence

    operation = dict(app_name='app', test_scene_name='case', atom_scene_operation='open')
    records = [dict(operation=operation)]
    for side, raw, equivalent, missing in [('target', 30, 18, 6), ('baseline', 20, 20, 0)]:
        detail = dict(name='Work', calls=1, exclusive_running_ns=raw*1_000_000,
                      equivalent_exclusive_running_ns=equivalent*1_000_000,
                      uncovered_exclusive_running_ns=missing*1_000_000)
        audit = [dict(thread_id=100, function_detail=detail)]
        cause = dict(root_group_ref='load', function='Work', thread_role='ui', thread_id=100,
                     impact_duration_ns=equivalent*1_000_000)
        records.append(dict(observation_id=side, side=side, metric_kind='jank', start_ns=0, end_ns=40_000_000,
                            frame_metrics=dict(frame_analysis=dict(candidate_audit=audit)),
                            conclusions=[cause]))
    path = tmp_path / 'input.jsonl'
    path.write_text('\n'.join(map(json.dumps, records)), encoding='utf8')
    evidence = dict(saved_input_path=str(path), saved_input_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    groups = {}
    saved_frame_evidence(operation, evidence, lambda: None, load_groups=groups)
    metric, = groups['load']
    assert metric['difference'] == '-2.000 ms'
    assert metric['target']['exclusive_running'] == '30.000 ms'
    assert metric['target']['uncovered'] == '6.000 ms'


def test_frequency_on_child_does_not_discount_parent(tmp_path):
    _, finding = pair(tmp_path,
        dict(duration=.08, work=[(1.005, 1.045, 'Parent'), (1.015, 1.035, 'Child')],
             frequency=[(.9, 2000000), (1.015, 1000000), (1.035, 2000000)]),
        dict(duration=.04, work=[(1.005, 1.025, 'Parent'), (1.010, 1.020, 'Child')],
             frequency=[(.9, 2000000)]))
    work = {row['name']: row for row in finding['functions']}
    assert work['Parent']['exclusive_running_ns'] == 20_000_000
    assert work['Parent']['equivalent_exclusive_running_ns'] == 20_000_000
    assert work['Child']['equivalent_exclusive_running_ns'] == 10_000_000
    deltas = {row['function']: row for row in finding['comparison']['function_deltas']}
    assert deltas['Parent']['running_delta_ns'] == 20_000_000
    assert deltas['Parent']['equivalent_exclusive_running_delta_ns'] == 10_000_000
    assert deltas['Child']['equivalent_exclusive_running_delta_ns'] == 0
    investigation = finding['comparison']['investigation']
    assert not investigation['causes']
    cause, = investigation['local_observations']
    assert cause['function'] == 'Parent'
    assert cause['contribution_delta_ns'] == 10_000_000


@pytest.mark.parametrize('baseline_ms,expected_ms', [(15, 5), (20, 0)])
def test_paired_compares_both_normalized_exclusive_amounts(tmp_path, baseline_ms, expected_ms):
    _, finding = pair(tmp_path,
        dict(duration=.08, work=[(1.005, 1.035, 'Work')],
             frequency=[(.9, 2000000), (1.015, 1000000), (1.035, 2000000)]),
        dict(duration=.04, work=[(1.005, 1.010 + baseline_ms / 1000, 'Work')],
             frequency=[(.9, 2000000), (1.005, 1000000), (1.015, 2000000)]))
    investigation = finding['comparison']['investigation']
    assert not investigation['causes']
    causes = [c for c in investigation['local_observations'] if c['mechanism'] == 'function_load']
    if not expected_ms:
        assert not causes
        return
    cause, = causes
    assert cause['function'] == 'Work'
    assert cause['baseline_contribution_ns'] == baseline_ms * 1_000_000
    assert cause['contribution_delta_ns'] == expected_ms * 1_000_000
    assert cause['function_detail']['equivalent_exclusive_running_delta_ns'] == expected_ms * 1_000_000


def test_migration_changes_function_order_at_the_exact_switch(tmp_path):
    from perfsage import native_unit
    from perfsage.vnext.native_execution import _request
    from test_native_frame_difference import trace
    from test_native_parallel_1_sources_scopes import _config, _source

    path = tmp_path / 'migration.ftrace'
    trace(path, duration=.08, work=[(1.005, 1.045, 'Migrating'), (1.050, 1.075, 'BigCore')],
          frequency=[(.8, 2000000), (.9, 1000000)],
          points=[(.85, 'cpu_frequency: state=3000000 cpu_id=1')])
    events = path.read_text(encoding='utf8').splitlines(keepends=True)
    switch = 'com.example.app-100 (100) [000] .... 1.035000000: sched_switch: '
    index = next(i for i, line in enumerate(events) if '1.045000000:' in line)
    events[index:] = [
        switch + 'prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=R ==> next_comm=swapper next_pid=0 next_prio=120\n',
        switch.replace('[000]', '[001]') + 'prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120\n',
    ] + [line.replace('[000]', '[001]') for line in events[index:]]
    path.write_text(''.join(events), encoding='utf8')
    source = _source('migration', path, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config = _config()
    config['frame_platform'] = 'aosp'
    manifest = dict(run_id='migration', config=config, sources=[source], metrics=[], local_scopes=[], comparison_context={})
    request = _request(manifest, 'migration', 'migration', native_unit.implementation_identity())
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path / 'facts'))]
    finding = native_unit.execute(request)['analysis']['findings'][0]
    work = {row['name']: row for row in finding['functions']}
    assert work['Migrating']['exclusive_running_ns'] == 40_000_000
    assert work['Migrating']['equivalent_exclusive_running_ns'] == 20_000_500
    assert work['BigCore']['equivalent_exclusive_running_ns'] == 25_000_000
    assert finding['primary_conclusion']['function'] == 'BigCore'


def test_uncovered_work_is_retained_and_identified(tmp_path, monkeypatch):
    finding = _source_explanation_finding(tmp_path, monkeypatch, no_frequency=True)
    detail = finding['primary_conclusion']['function_detail']
    assert detail['equivalent_exclusive_running_ns'] == detail['exclusive_running_ns']
    assert detail['uncovered_exclusive_running_ns'] == detail['exclusive_running_ns']
    from perfsage.vnext.legacy_report_adapter import _hypothesis_detail
    assert '未折算' in _hypothesis_detail(finding['primary_conclusion'])


def test_partial_frequency_coverage(tmp_path):
    _, finding = pair(tmp_path,
        dict(duration=.08, work=[(1.005, 1.035, 'Work')],
             frequency=[(1.015, 1000000), (1.035, 2000000)]),
        dict(duration=.04, work=[(1.005, 1.015, 'Work')]))
    detail = next(row for row in finding['functions'] if row['name'] == 'Work')
    assert detail['uncovered_exclusive_running_ns'] == 10_000_000
    assert detail['equivalent_exclusive_running_ns'] == 20_000_000


@pytest.mark.parametrize('platform', ['guest', 'harmony'])
def test_fence_work_uses_owner_frequency(tmp_path, platform):
    from test_native_fence_window_boundaries import trace
    from test_native_fence_independent_producer_label import _row, _run
    from test_native_parallel_1_sources_scopes import _source

    path = trace(tmp_path / 'owner.ftrace', harmony=platform == 'harmony')
    points = ''.join(f'swapper-0 (0) [{cpu:03}] .... {stamp:.9f}: cpu_frequency: state={freq} cpu_id={cpu}\n'
                     for stamp, freq in ((.95, 2000000), (.96, 1600000))
                     for cpu in (100, 101))
    path.write_text(points + path.read_text(encoding='utf8'), encoding='utf8')
    source = _source('owner', path, platform=platform, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row = dict(_row('owner'), platform=platform, start_ms=1060, end_ms=1160)
    analysis, _ = _run(tmp_path, [source], [row])
    primary = analysis['window_calculations'][0]['native_window_conclusion']
    detail = primary['function_detail']
    assert detail['uncovered_exclusive_running_ns'] == 0
    assert detail['equivalent_exclusive_running_ns'] == round(detail['exclusive_running_ns'] * .8)
