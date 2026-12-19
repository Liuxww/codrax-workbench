"""M03 author acceptance, real raw Trace -> explicitly rebuilt native candidate.

No Python numerical oracle, fallback, library replacement, or baseline update.
Typed computational cap tests are separate local/probe.cpp and are not confused
with these complete native ABI cases. Run after A01 applies the final bundle.
"""
from contextlib import nullcontext
import copy
import hashlib
import json
import os
from pathlib import Path

import pytest
from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from perfsage.vnext.native_checkpoints import _save_outcome
from test_native_frame_matching_m02 import (
    actual_m02_candidate, isolated_marker_history, operation_candidates, run_raw,
)
from test_native_parallel_1_sources_scopes import _source, _config


def measurement(analysis):
    result = analysis['comparison_contract']['comparison_measurements']
    assert result['schema'] == 'comparison-measurements/1'
    assert result['causal_claim'] is False
    return result


def _write(path, frames, *, scheduler=True, include_harmony=False):
    events = []
    def emit(t, body):
        events.append((t, len(events), 'com.example.app-100 (100) [000] .... %.9f: %s\n' % (t / 1e9, body)))
    if scheduler:
        emit(900000000, 'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120')
    for identity, start, duration, works in frames:
        emit(start, 'print: B|100|Choreographer#doFrame %d' % identity)
        cursor = start + 100000
        for name, work_ns in works:
            emit(cursor, 'print: B|100|' + name)
            emit(cursor + work_ns, 'print: E')
            cursor += work_ns + 100000
        emit(start + duration, 'print: E')
    if scheduler:
        emit(max(t for t, _, _ in events) + 10000000, 'sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120')
    if include_harmony:
        def oh(t, body):
            events.append((t, len(events), 'oh.example-200 (200) [001] .... %.9f: %s\n' % (t / 1e9, body)))
        if scheduler:
            oh(1100000000, 'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=oh.example next_pid=200 next_prio=120')
        oh(1200000000, 'print: B|200|ReceiveVsync name:WM_demo vsyncId:77 now:1200000000')
        oh(1210000000, 'print: E')
        if scheduler:
            oh(1300000000, 'sched_switch: prev_comm=oh.example prev_pid=200 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120')
    path.write_text(''.join(line for _, _, line in sorted(events)), encoding='utf8')


def request_for(tmp_path, target, baseline, *, dimensions=True, scheduler=True, config_overrides=None, context=None, container_platform='aosp', selected_platform='aosp', include_harmony=False):
    sources = []
    for sid, side, frames in [('target', 'target', target), ('baseline', 'baseline', baseline)]:
        path = tmp_path / (sid + '.ftrace')
        _write(path, frames, scheduler=scheduler, include_harmony=include_harmony)
        source = _source(sid, path, side=side, platform=container_platform, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        if dimensions:
            source['comparison_scope'] = dict(hardware='synthetic-cpu', workload='same-script', clock_duration_semantics='monotonic_ns')
        sources.append(source)
    config = _config('frame_duration')
    config['frame_platform'] = selected_platform
    config.update(config_overrides or {})
    manifest = dict(run_id='m03', config=config, sources=sources, metrics=[], local_scopes=[], comparison_context=context or {})
    request = _request(manifest, 'm03-unit', 'm03-fixed-fp', native_unit.implementation_identity())
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path / 'facts' / source['source_id'])) for source in sources]
    return request, manifest


def _pair(document):
    pair, = document['pair_comparisons']
    assert pair['schema'] == 'work-measurement-comparison/1' and pair['causal_claim'] is False
    assert pair['comparison_ref'] and pair['observation_refs']['target'] and pair['observation_refs']['baseline']
    return pair


def _work(pair, name='BusinessPaint'):
    return next(w for w in pair['work_differences'] if w['name'] == name and w['thread_role'] == 'main')


def test_no_baseline_has_no_new_foundation_queries_or_projection(tmp_path):
    outcome, analysis, _ = run_raw(tmp_path, [('only-target', 'target', [(41, 1., .08, ('BusinessPaint',))])])
    assert 'comparison_measurements' not in analysis['comparison_contract']
    assert 'comparison_foundation' not in outcome['receipt']['budget_receipt']


def test_all_normal_target_only_counts_baseline_population(tmp_path):
    _, analysis, matching = run_raw(tmp_path, [
        ('target', 'target', [(41, 1., .01, ('BusinessPaint',)), (42, 1.4, .01, ('OtherWork',))]),
        ('baseline', 'baseline', [(901, 1., .08, ('BusinessPaint',)), (902, 1.4, .01, ('OtherWork',))])])
    document = measurement(analysis)
    assert matching['target_jank_frames'] == 0 and matching['rows'] == []
    assert document['population']['target']['normal_frames'] == 2
    assert document['population']['target']['anomaly_frames'] == 0
    assert document['population']['baseline']['anomaly_frames'] == 1
    assert document['status'] == 'count_only'
    assert document['population']['target']['observed_frames'] == 0
    assert document['population']['baseline']['observed_frames'] == 0
    assert document['query_budget']['granted_owner_queries'] == 0
    assert document['query_budget']['attempted_owner_queries'] == 0


def test_failed_baseline_has_null_population_not_measured_zero(tmp_path):
    _, analysis, _ = run_raw(tmp_path, [('target', 'target', [(41, 1., .08, ('BusinessPaint',))])], unavailable_baseline=True)
    document = measurement(analysis)
    side = document['population']['baseline']
    assert side['coverage_status'] == 'unmeasured'
    assert side['eligible_frames'] is None and side['normal_frames'] is None and side['anomaly_frames'] is None
    assert any(source['status'] == 'unavailable' and source['population'] is None for source in document['sources'])


def test_inserted_and_missing_frames_keep_formal_pair_cardinality(tmp_path):
    _, analysis, matching = run_raw(tmp_path, [
        ('target', 'target', [(40, .98, .006, ('OtherWork',)), (41, 1., .08, ('BusinessPaint',)), (42, 1.4, .08, ('BusinessPaint',))]),
        ('baseline', 'baseline', [(901, 1., .01, ('BusinessPaint',))])])
    assert matching['counts'] == dict(baseline_normal=1, baseline_jank=0, unmatched=1)
    document = measurement(analysis)
    assert document['population']['target']['eligible_frames'] == 3
    assert document['population']['baseline']['eligible_frames'] == 1
    assert document['population']['target']['observed_frames'] == 2
    assert len({row['baseline_observation_id'] for row in matching['rows'] if row['status'] != 'unmatched'}) == 1


def test_near_candidates_never_become_extra_formal_measurement_pairs(tmp_path):
    _, analysis, matching = run_raw(tmp_path, operation_candidates(2), operations=True)
    row, = matching['rows']
    assert row['quality'] == 'low' and matching['counts']['baseline_normal'] == 1
    document = measurement(analysis)
    assert document['population']['baseline']['eligible_frames'] == 4
    pair = _pair(document)
    assert pair['matching']['quality'] == 'low' and pair['causal_claim'] is False


def test_count_change_and_cpu_per_call_change_are_independent(tmp_path):
    request, _ = request_for(tmp_path,
        [(41, 1000000000, 80000000, [('BusinessPaint', 50000), ('BusinessPaint', 50000)])],
        [(901, 1000000000, 10000000, [('BusinessPaint', 50000)])])
    document = measurement(native_unit.execute(request)['analysis'])
    row = _work(_pair(document))
    assert row['target_calls'] == 2 and row['baseline_calls'] == 1 and row['call_delta'] == 1
    assert row['count_delta_status'] == 'observed'
    assert row['target_cpu_per_call_ns'] == row['baseline_cpu_per_call_ns'] == 50000
    assert row['cpu_per_call_delta_ns'] == 0 and row['cpu_per_call_delta_status'] == 'observed'


def test_cpu_per_call_truncates_before_computing_delta(tmp_path):
    request, _ = request_for(tmp_path,
        [(41, 1000000000, 80000000, [('BusinessPaint', 50000), ('BusinessPaint', 51000)])],
        [(901, 1000000000, 10000000, [('BusinessPaint', 50000)])])
    row = _work(_pair(measurement(native_unit.execute(request)['analysis'])))
    assert row['target_cpu_per_call_ns'] == 50000
    assert row['cpu_per_call_delta_ns'] == 0


def test_same_count_changed_cpu_cost_uses_running_not_frame_wall(tmp_path):
    request, _ = request_for(tmp_path,
        [(41, 1000000000, 80000000, [('BusinessPaint', 100000)])],
        [(901, 1000000000, 10000000, [('BusinessPaint', 50000)])])
    row = _work(_pair(measurement(native_unit.execute(request)['analysis'])))
    assert row['call_delta'] == 0
    assert row['target_cpu_per_call_ns'] == 100000 and row['baseline_cpu_per_call_ns'] == 50000
    assert row['cpu_per_call_delta_ns'] == 50000
    assert row['target_cpu_per_call_ns'] != 80000000  # frame wall is not work CPU


def test_scheduler_gap_outside_work_does_not_disable_measured_cpu_comparison(tmp_path):
    request, manifest = request_for(tmp_path,
        [(41, 1000000000, 80000000, [('BusinessPaint', 100000)])],
        [(901, 1000000000, 10000000, [('BusinessPaint', 50000)])])
    for source, asset in zip(manifest['sources'], request['input_assets']):
        path = Path(source['path'])
        rows = path.read_text(encoding='utf8').replace(
            '0.900000000:', '1.000050000:').splitlines(keepends=True)
        rows.sort(key=lambda line: float(line.split('.... ')[1].split(':')[0]))
        path.write_text(''.join(rows), encoding='utf8')
        source['sha256'] = asset['sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
    document = measurement(native_unit.execute(request)['analysis'])
    assert all(row['unknown_ns'] > 0 and row['status'] == 'observed'
               for row in document['measurements'])
    work = _work(_pair(document))
    assert work['target_cpu_per_call_ns'] == 100000
    assert work['baseline_cpu_per_call_ns'] == 50000
    assert work['cpu_per_call_delta_ns'] == 50000


def test_unknown_workload_or_clock_preserves_count_delta_but_refuses_cpu_delta(tmp_path):
    request, _ = request_for(tmp_path,
        [(41, 1000000000, 80000000, [('BusinessPaint', 50000), ('BusinessPaint', 50000)])],
        [(901, 1000000000, 10000000, [('BusinessPaint', 50000)])], dimensions=False)
    pair = _pair(measurement(native_unit.execute(request)['analysis']))
    row = _work(pair)
    assert pair['comparability']['status'] == 'incomparable'
    assert 'workload_missing' in pair['comparability']['reasons']
    assert 'clock_duration_semantics_missing' in pair['comparability']['reasons']
    assert row['call_delta'] == 1 and row['count_delta_status'] == 'observed'
    assert row['cpu_per_call_delta_ns'] is None and row['cpu_per_call_delta_status'] == 'incomparable'


def test_scheduler_absence_preserves_observed_zero_and_unknown_accounting(tmp_path):
    request, _ = request_for(tmp_path,
        [(41, 1000000000, 80000000, [('BusinessPaint', 50000)])],
        [(901, 1000000000, 10000000, [('BusinessPaint', 50000)])], scheduler=False)
    document = measurement(native_unit.execute(request)['analysis'])
    assert document['population']['target']['observed_frames'] == 1
    assert document['population']['target']['partial_frames'] == 0
    assert all(row['status'] == 'observed' and row['unknown_ns'] > 0 for row in document['measurements'])
    assert all(work['exclusive_running_per_call_ns'] == 0 for row in document['measurements'] for work in row['work'])


def test_cancel_and_replay_preserve_frozen_measurement_identity(tmp_path):
    request, _ = request_for(tmp_path,
        [(41, 1000000000, 80000000, [('BusinessPaint', 50000)])],
        [(901, 1000000000, 10000000, [('BusinessPaint', 50000)])])
    with pytest.raises(native_unit.NativeUnitCancelled):
        native_unit.execute(request, cancelled=lambda: True)
    first = measurement(native_unit.execute(request)['analysis'])
    second = measurement(native_unit.execute(copy.deepcopy(request))['analysis'])
    assert first == second
    assert first['binding']['configuration_ref'] and first['binding']['implementation_revision']


def test_saved_units_reduce_full_improvement_with_real_disjoint_source_proof(tmp_path):
    refs, sources, manifest0 = [], [], None
    for index in range(2):
        directory = tmp_path / str(index)
        directory.mkdir()
        outcome, analysis, _, manifest, ref = run_raw(directory, [
            ('target-%d' % index, 'target', [(41, 1., .01, ('BusinessPaint',))]),
            ('baseline-%d' % index, 'baseline', [(901, 1., .08, ('BusinessPaint',))])], save=True)
        assert measurement(analysis)['population']['target']['normal_frames'] == 1
        refs.append(ref)
        sources.extend(manifest['sources'])
        manifest0 = manifest0 or manifest
        for path in directory.glob('*.ftrace'):
            path.unlink()  # own synthetic input only, immutable saved unit remains
    frozen = dict(manifest0, sources=sources)
    reduced = native_unit.reduce(dict(schema='native-analysis-unit-reduce/1', receipts=refs, frozen_input=dict(manifest=frozen, analysis_fingerprint='m02-fingerprint',
        kind='trace', implementation=native_unit.implementation_identity())))
    global_doc = measurement(reduced)
    assert global_doc['population_aggregation'] == 'verified_disjoint_source_inventory'
    assert global_doc['population']['target']['normal_frames'] == 2
    assert global_doc['population']['target']['anomaly_frames'] == 0
    assert global_doc['population']['baseline']['anomaly_frames'] == 2
    assert global_doc['population']['target']['observed_frames'] == 0
    assert len(global_doc['unit_refs']) == 2
    assert all(row['asset_ref']['path'] and row['section'] == '/analysis/comparison_contract/comparison_measurements' for row in global_doc['unit_refs'])


def test_saved_pair_diff_survives_global_business_clone_stripping(tmp_path):
    outcome, analysis, _, manifest, ref = run_raw(tmp_path, [
        ('target', 'target', [(41, 1., .08, ('BusinessPaint',))]),
        ('baseline', 'baseline', [(901, 1., .01, ('BusinessPaint',))])], save=True)
    local = _pair(measurement(analysis))
    reduced = native_unit.reduce(dict(schema='native-analysis-unit-reduce/1', receipts=[ref], frozen_input=dict(manifest=manifest, analysis_fingerprint='m02-fingerprint',
        kind='trace', implementation=native_unit.implementation_identity())))
    pair = _pair(measurement(reduced))
    assert pair['comparison_ref'] == local['comparison_ref']
    assert pair['observation_refs'] == local['observation_refs']
    assert pair['work_differences'] == local['work_differences']
    assert pair['target_reference_status'] == 'unique'


def test_basic_grant_is_not_the_old_reference_or_client_json_grant(tmp_path):
    request, _ = request_for(tmp_path,
        [(41, 1000000000, 80000000, [('BusinessPaint', 50000)])],
        [(901, 1000000000, 10000000, [('BusinessPaint', 50000)])],
        config_overrides={'max_comparison_candidates': 0}, context={'comparison_foundation_grant': 999999999})
    outcome = native_unit.execute(request)
    document = measurement(outcome['analysis'])
    assert document['query_budget']['eligible_frames'] == 2
    assert document['query_budget']['granted_owner_queries'] == 6
    assert document['query_budget']['attempted_owner_queries'] <= 6
    assert document['population']['baseline']['observed_frames'] == 1
    assert not [row for row in outcome['receipt']['payload']['query_request_ledger']
                if row.get('purpose') == 'baseline_frame_reference']
    assert _pair(document)['measurement_refs']['baseline']


@pytest.mark.parametrize('selection,expected_count,expected_platform', [
    ('aosp', 1, 'aosp'), ('harmony', 1, 'harmony'), ('all', 2, None),
])
def test_frame_kind_is_selected_platform_not_sys_container(tmp_path, selection, expected_count, expected_platform):
    request, _ = request_for(tmp_path,
        [(41, 1000000000, 80000000, [('BusinessPaint', 50000)])],
        [(901, 1000000000, 10000000, [('BusinessPaint', 50000)])],
        container_platform='openharmony', selected_platform=selection, include_harmony=True)
    document = measurement(native_unit.execute(request)['analysis'])
    assert document['population']['target']['eligible_frames'] == expected_count
    assert document['population']['baseline']['eligible_frames'] == expected_count
    assert all(row['frame_ref']['platform'] in ('aosp', 'harmony') for row in document['measurements'])
    if selection == 'harmony':
        assert document['status'] == 'count_only'
        assert document['measurements'] == []
    elif expected_platform:
        assert document['measurements']
        assert all(row['frame_ref']['platform'] == expected_platform for row in document['measurements'])

@pytest.mark.parametrize('post_wait', [True, False])
def test_real_joint_handoff_or_overlap_never_adds_two_thread_walls(tmp_path, post_wait):
    from test_native_frame_report_parity import joint_trace
    sources = []
    for side in ('target', 'baseline'):
        path = joint_trace(tmp_path / (side + '.ftrace'), post_wait=post_wait)
        sources.append(_source(side, path, side=side, platform='openharmony',
                               sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    config = _config('frame_duration')
    config['frame_platform'] = 'aosp'
    manifest = dict(run_id='m03-joint', config=config, sources=sources, metrics=[], local_scopes=[], comparison_context={})
    request = _request(manifest, 'm03-joint-unit', 'm03-joint-fp', native_unit.implementation_identity())
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path / 'facts' / source['source_id'])) for source in sources]
    document = measurement(native_unit.execute(request)['analysis'])
    target = next(row for row in document['measurements'] if row['frame_ref']['side'] == 'target')
    assert target['frame_ref']['platform'] == 'aosp'
    assert {row['thread_role'] for row in target['thread_measurements']} == {'main', 'render'}
    assert any(work['thread_role'] == 'render' and work['name'] == 'shader_compile' for work in target['work'])
    if post_wait:
        assert target['basis'] == 'responsibility_path'
        assert target['states_ns'] is not None
        assert sum(target['states_ns'].values()) + target['unknown_ns'] == target['wall_ns']
    else:
        assert target['basis'] == 'thread_facts_not_additive'
        assert target['states_ns'] is None and target['status'] == 'partial'
        assert all(row['requested_ns'] > 0 for row in target['thread_measurements'])
