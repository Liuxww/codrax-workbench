"""R1/R2 regression inputs; run only with the root-approved fresh native build.

The original 31-case O04 module is unchanged and remains required. These tests
use its real raw ftrace, native source-call discovery, and production input IO.
No Python detector or precomputed final candidate is used here.
"""
from copy import deepcopy

import pytest

from test_native_cross_frame_opportunities_o04 import (
    add_context, assemble, baseline_and_calls, digest, envelope,
    explicit_candidate, fixture_request, native_unit, observations,
    unchanged_roots,
)


def chain_observations(calls):
    data = observations(calls, 'queue')
    data['queue_dependencies'][1].update(
        predecessor_call=deepcopy(calls[1]), predecessor_task='task-2',
        ready_ns=calls[1]['start_ns'] + 10_000_000,
    )
    return data


def queue_edges(result):
    edges = []
    for candidate in result['candidates']:
        if candidate['pattern_id'] != 'explicit_predecessor_backlog':
            continue
        refs = candidate['work_refs']
        keys = [(row['source_id'], row['thread_id'], row['source_call']) for row in refs]
        assert len(keys) == len(set(keys)), 'physical work must remain unique per candidate'
        for relation in candidate['relation_evidence']:
            assert relation['kind'] == 'explicit_queue_predecessor'
            edges.append((relation['predecessor']['source_call'],
                          relation['successor']['source_call']))
    assert len(edges) == len(set(edges)), 'a relation must not be emitted twice'
    return set(edges)


@pytest.mark.parametrize('shape', ['chain', 'branch', 'same_call_multi_detector'])
def test_real_native_queue_chain_branch_and_multi_detector_permutations(tmp_path, shape):
    request, before, calls = baseline_and_calls(tmp_path)
    data = observations(calls, 'queue') if shape == 'branch' else chain_observations(calls)
    if shape == 'same_call_multi_detector':
        data['repeated_inputs'] = observations(calls, 'repeat')['repeated_inputs']
        data['stale_requests'] = observations(calls, 'stale')['stale_requests']
    first_outcome = native_unit.execute(add_context(tmp_path, request, data, freeze=True))
    first = envelope(first_outcome)
    expected = {(calls[0]['source_call'], calls[1]['source_call']),
                (calls[0 if shape == 'branch' else 1]['source_call'], calls[2]['source_call'])}
    assert queue_edges(first) == expected
    data['queue_dependencies'].reverse()
    data['repeated_inputs'].reverse()
    again = envelope(native_unit.execute(add_context(tmp_path, request, data, freeze=True)))
    assert first == again
    unchanged_roots(before, first_outcome)
    if shape == 'same_call_multi_detector':
        assert {c['pattern_id'] for c in first['candidates']} == {
            'same_effective_input_repeated_work', 'explicit_predecessor_backlog',
            'cross_operation_stale_work',
        }


@pytest.mark.parametrize('change', ['identical_duplicate', 'ready_conflict', 'predecessor_conflict'])
def test_duplicate_successor_relations_remain_unknown_in_both_orders(tmp_path, change):
    request, before, calls = baseline_and_calls(tmp_path)
    data = chain_observations(calls)
    duplicate = deepcopy(data['queue_dependencies'][0])
    if change == 'ready_conflict':
        duplicate['ready_ns'] += 1
    if change == 'predecessor_conflict':
        duplicate['predecessor_task'] = 'conflicting-parent-task'
    data['queue_dependencies'].append(duplicate)
    first_outcome = native_unit.execute(add_context(tmp_path, request, data))
    first = envelope(first_outcome)
    assert queue_edges(first) == {(calls[1]['source_call'], calls[2]['source_call'])}
    assert first['complete'] is False
    assert 'duplicate_detector_call_binding' in first['missing']
    data['queue_dependencies'].reverse()
    again = envelope(native_unit.execute(add_context(tmp_path, request, data)))
    assert first == again
    unchanged_roots(before, first_outcome)


def test_conflicting_task_identity_is_unknown_and_order_independent(tmp_path):
    request, before, calls = baseline_and_calls(tmp_path)
    data = chain_observations(calls)
    data['queue_dependencies'][1]['predecessor_task'] = 'another-task-for-physical-B'
    first = envelope(native_unit.execute(add_context(tmp_path, request, data)))
    assert not queue_edges(first)
    assert first['complete'] is False
    assert 'conflicting_native_call_semantic_bindings' in first['missing']
    data['queue_dependencies'].reverse()
    assert first == envelope(native_unit.execute(add_context(tmp_path, request, data)))


def many_native_calls(directory):
    """65 anomalous raw WorkUnit calls and a normal frame, not invented IDs."""
    request = fixture_request(directory)
    source = request['manifest']['sources'][0]
    lines = []

    def emit(stamp, body):
        lines.append((stamp, len(lines),
            'o04.app-100 (100) [000] .... %.9f: %s\n' % (stamp / 1e9, body)))

    emit(900_000_000, 'sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=o04.app next_pid=100 next_prio=120')
    for n in range(66):
        start = 1_000_000_000 + n * 100_000_000
        duration = 44_000_000 if n < 65 else 9_000_000
        emit(start, 'print: B|100|Choreographer#doFrame %d' % (71 + n))
        emit(start + 1_000_000, 'print: B|100|WorkUnit')
        emit(start + duration - 1_000_000, 'print: E')
        emit(start + duration, 'print: E')
    emit(7_550_000_000, 'sched_switch: prev_comm=o04.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120')
    emit(7_600_000_000, 'sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=idle next_pid=0 next_prio=120')
    from pathlib import Path
    path = Path(source['path'])
    path.write_text(''.join(row[2] for row in sorted(lines)), encoding='utf8')
    source['sha256'] = digest(path)
    request['manifest']['local_scopes'][-1]['end_us'] = 7_600_000
    request = assemble(directory, request['manifest'])
    baseline = native_unit.execute(request)
    segments = baseline['analysis']['work_evidence_summary']['segments']
    calls = []
    for n in range(65):
        start = 1_001_000_000 + n * 100_000_000
        matches = [row for row in segments if row[4] == start and row[5] == start + 42_000_000]
        assert matches, 'the real admitted native population must contain each bound WorkUnit'
        row = matches[0]
        calls.append(dict(thread_id=row[1], source_call=row[2], start_ns=row[4], end_ns=row[5]))
    return request, baseline, calls


def test_existing_128_normalized_binding_boundary_is_stable(tmp_path):
    request, before, calls = many_native_calls(tmp_path)
    data = observations(calls[:3], 'repeat')
    data['queue_dependencies'] = [dict(
        predecessor_call=deepcopy(calls[n - 1]), successor_call=deepcopy(calls[n]),
        queue='queue-1/life-1', predecessor_task='task-%d' % (n - 1),
        successor_task='task-%d' % n, relation='observed_queue_predecessor',
        ready_ns=calls[n - 1]['start_ns'] + 10_000_000,
        evidence_ref='boundary-edge-%02d' % n,
    ) for n in range(1, 65)]

    def execute():
        prepared = add_context(tmp_path, request, data)
        prepared['manifest']['sources'][0]['optimization_evidence']['scope']['end_ns'] = 8_000_000_000
        return native_unit.execute(assemble(tmp_path, prepared['manifest']))

    first_outcome = execute()
    first = envelope(first_outcome)
    assert first['cost']['normalized_work_bindings'] == 127  # 3 repeat + 62 complete edge pairs
    assert first['omitted_attestation_rows'] == 2
    assert first['capacity_limited'] and first['complete'] is False
    assert 'unit_attestation_admission_capacity_limited' in first['missing']
    data['queue_dependencies'].reverse()
    data['repeated_inputs'].reverse()
    assert first == envelope(execute())
    unchanged_roots(before, first_outcome)
