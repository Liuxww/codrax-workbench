"""O04 raw ftrace + admitted auxiliary observations -> actual candidate kernel.

Run only after A01 applies hooks and root supplies a freshly built candidate.
No Python numerical detector, mocked C ABI, frozen baseline rewrite or default DLL.
"""
from contextlib import nullcontext
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext.configuration import load_configuration
from perfsage.vnext.native_execution import _request
from perfsage.vnext.native_checkpoints import _save_outcome, _load_outcome


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@pytest.fixture(scope='module', autouse=True)
def explicit_candidate():
    chosen = os.environ.get('PERFSAGE_NATIVE_LIBRARY')
    assert chosen, 'O04 needs an explicit root-approved new native candidate'
    library = Path(chosen).resolve()
    build = json.loads(library.with_suffix(library.suffix + '.build.json').read_text('utf8'))
    assert digest(library) == build['artifact_sha256']
    assert 'unit_cross_frame_opportunities.cpp' in {Path(p).name for p in build['sources']}
    assert all(digest(p) == sha for p, sha in build['sources'].items())
    assert native_unit.implementation_identity() == dict(abi=1, artifact_sha256=digest(library))
    yield
    assert all(digest(p) == sha for p, sha in build['sources'].items())


def fixture_request(directory):
    directory.mkdir(parents=True, exist_ok=True)
    lines = []
    def emit(stamp, body):
        lines.append((stamp, len(lines), 'o04.app-100 (100) [000] .... %.9f: %s\n' % (stamp / 1e9, body)))
    emit(900_000_000, 'sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=o04.app next_pid=100 next_prio=120')
    # Three anomalies plus a genuine normal observation remain in the frozen
    # source population. WorkUnit is not a mechanism/proposal selector.
    for n, start in enumerate((1_000_000_000, 1_100_000_000, 1_200_000_000, 1_300_000_000)):
        duration = 44_000_000 if n < 3 else 9_000_000
        emit(start, 'print: B|100|Choreographer#doFrame %d' % (71 + n))
        emit(start + 1_000_000, 'print: B|100|WorkUnit')
        emit(start + duration - 1_000_000, 'print: E')
        emit(start + duration, 'print: E')
    emit(1_350_000_000, 'sched_switch: prev_comm=o04.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120')
    emit(1_400_000_000, 'sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=idle next_pid=0 next_prio=120')
    path = directory / 'work.ftrace'
    path.write_text(''.join(line for _, _, line in sorted(lines)), encoding='utf8')
    source = dict(source_id='o04-source', side='target', status='observed',
                  path=str(path), format='text_ftrace', platform='aosp', sha256=digest(path),
                  test_case_name='o04-case', test_case_execution_id='run-A')
    config = load_configuration()
    config['frame_platform'] = 'aosp'
    config['jank_detection']['mode'] = 'frame_duration'
    for name in ('llm', 'codrax', 'trace_streamer', 'trace_conversion', 'io_conversion'):
        config[name] = dict(enabled=False)
    scopes = []
    for index, name, start, end in ((1, 'open', 900000, 1090000), (2, 'scroll', 1090000, 1400000)):
        scopes.append(dict(source_id=source['source_id'], side='target', application_name='o04.app',
                           test_case_name='o04-case', test_case_execution_id='run-A',
                           operation_index=index, operation_name=name,
                           start_us=start, end_us=end, time_domain='trace'))
    manifest = dict(run_id='o04-run', config=config, sources=[source], metrics=[], local_scopes=scopes)
    return assemble(directory, manifest)


def assemble(directory, manifest):
    request = _request(manifest, 'o04-unit', 'o04-fingerprint', native_unit.implementation_identity())
    request['input_assets'] = [dict(source, cache_directory=str(directory / 'facts')) for source in manifest['sources']]
    return request


def baseline_and_calls(directory, *, execution=True):
    request = fixture_request(directory)
    if not execution:
        source = request['manifest']['sources'][0]
        source.pop('test_case_name')
        source.pop('test_case_execution_id')
        request['manifest']['local_scopes'] = []
        request = assemble(directory, request['manifest'])
    baseline = native_unit.execute(request)
    assert 'cross_frame_opportunities' not in baseline['analysis']
    work = baseline['analysis']['work_evidence_summary']
    calls = []
    for start in (1_001_000_000, 1_101_000_000, 1_201_000_000):
        matches = [row for row in work['segments'] if row[4] == start and row[5] == start + 42_000_000]
        assert matches, 'raw native WorkUnit scope must be retained before O04 admission'
        row = matches[0]
        calls.append(dict(thread_id=row[1], source_call=row[2], start_ns=row[4], end_ns=row[5]))
    return request, baseline, calls


def add_context(directory, request, observations, *, freeze=False):
    request = deepcopy(request)
    source = request['manifest']['sources'][0]
    context = dict(schema='optimization-evidence/1', source_id=source['source_id'], trace_sha256=source['sha256'],
                   scope=dict(thread_id=100, incarnation=1, start_ns=0, end_ns=2_000_000_000),
                   cross_frame_observations=observations)
    source['optimization_evidence'] = context
    if freeze:
        from perfsage.vnext.optimization_evidence_input import freeze_sources
        freeze_sources(directory / 'frozen-evidence', [source])
        assert source['optimization_evidence_intake']['status'] == 'frozen'
        assert 'optimization_evidence' not in source
    return assemble(directory, request['manifest'])


def observations(calls, detector):
    result = dict(schema='cross-frame-work-attestations/1', repeated_inputs=[], queue_dependencies=[], stale_requests=[])
    if detector == 'repeat':
        result['repeated_inputs'] = [dict(call=call, evidence_ref='reviewed-input-%d' % n,
            work_kind='render-content', object_lifetime='object-1/life-1', input_generation='content-7',
            target='view-1/life-1', consumer='display-1', input_complete=True, required_work=False)
            for n, call in enumerate(calls)]
    elif detector == 'queue':
        result['queue_dependencies'] = [dict(predecessor_call=calls[0], successor_call=call,
            queue='queue-1/life-1', predecessor_task='task-1', successor_task='task-%d' % n,
            relation='observed_queue_predecessor', ready_ns=1_020_000_000, evidence_ref='queue-edge-%d' % n)
            for n, call in enumerate(calls[1:], 2)]
    else:
        result['stale_requests'] = [dict(old_call=calls[2], request_origin_call=calls[0], current_call=calls[1],
            evidence_ref='request-owner-and-cancel', object_lifetime='object-1/life-1', target='view-1/life-1',
            task='old-task-1', request_generation='request-1', current_request_generation='request-2',
            cancelled_ns=1_150_000_000, cancellation_complete=True, required_work=False, consumer_present=False)]
    return result


def envelope(outcome):
    result = outcome['analysis']['cross_frame_opportunities']
    assert result == outcome['receipt']['payload']['cross_frame_opportunities']
    assert result['schema'] == 'cross-frame-opportunities/1'
    assert result['additional_queries'] == 0
    assert result['shared_total_reserved_bytes'] <= 8 * 1024 * 1024
    assert result['shared_total_string_reserved_bytes'] <= 256 * 1024
    assert result['coverage']['unknown'] <= result['coverage']['eligible']
    for candidate in result['candidates']:
        assert candidate['causal_claim'] is False
        assert candidate['semantic_evidence_status'] == 'caller_attested_native_call_bound'
        assert candidate['implementation_status'] == 'candidate'
        assert candidate['benefit_status'] == 'not_verified'
        assert candidate['impact_basis']['saving_ns'] is None
        assert candidate['impact_basis']['responsible_delay_ns'] is None
    return result


def unchanged_roots(before, after):
    assert before['analysis']['metrics'] == after['analysis']['metrics']
    old = before['analysis']['findings']
    new = after['analysis']['findings']
    assert len(old) == len(new)
    for a, b in zip(old, new):
        for field in ('primary_conclusion', 'decision_ids', 'hypotheses', 'scope', 'operation_alignment'):
            assert a.get(field) == b.get(field), field


@pytest.mark.parametrize('detector', ['repeat', 'queue', 'stale'])
def test_three_actual_detectors_without_single_frame_proposals(tmp_path, detector):
    request, before, calls = baseline_and_calls(tmp_path)
    assert all(not f.get('native_optimization_proposals') for f in before['analysis']['findings'])
    outcome = native_unit.execute(add_context(tmp_path, request, observations(calls, detector), freeze=True))
    result = envelope(outcome)
    assert result['candidates']
    assert any(c['status'] == 'supported_pattern' for c in result['candidates'])
    unchanged_roots(before, outcome)
    if detector == 'queue':
        candidate, = result['candidates']
        assert len(candidate['relation_evidence']) == 2
        assert candidate['impact_basis']['duration_ns'] == 23_000_000
    if detector == 'stale':
        assert {r['kind'] for r in result['candidates'][0]['relation_evidence']} == {
            'caller_attested_request_origin', 'caller_attested_current_request'}


@pytest.mark.parametrize('detector', ['repeat', 'queue', 'stale'])
def test_missing_native_binding_or_semantics_is_never_normal(tmp_path, detector):
    request, before, calls = baseline_and_calls(tmp_path)
    data = observations(calls, detector)
    for rows in (data['repeated_inputs'], data['queue_dependencies'], data['stale_requests']):
        for row in rows:
            for name in ('call', 'old_call', 'successor_call'):
                if name in row: row[name]['source_call'] = 999999
    result = envelope(native_unit.execute(add_context(tmp_path, request, data)))
    assert result['candidates'] == []
    assert result['complete'] is False
    assert result['missing']
    assert result['coverage']['unknown'] > 0


@pytest.mark.parametrize('kind', ['resource', 'generation', 'duplicate', 'foreign_source', 'no_input', 'cleanup'])
def test_repeat_identity_counterexamples(tmp_path, kind):
    request, before, calls = baseline_and_calls(tmp_path)
    data = observations(calls, 'repeat')
    for index, row in enumerate(data['repeated_inputs']):
        if kind == 'resource': row['object_lifetime'] += '-%d' % index
        if kind == 'generation': row['input_generation'] += '-%d' % index
        if kind == 'foreign_source': row['call']['source_id'] = 'another-collection'
        if kind == 'no_input': row.pop('input_generation')
        if kind == 'cleanup': row['required_work'] = True
    if kind == 'duplicate': data['repeated_inputs'] *= 2
    result = envelope(native_unit.execute(add_context(tmp_path, request, data)))
    if kind == 'cleanup':
        assert result['candidates'] and all(c['status'] == 'refuted' for c in result['candidates'])
    else:
        assert result['candidates'] == []


@pytest.mark.parametrize('change', ['adjacent_only', 'other_queue', 'missing_parent'])
def test_queue_does_not_infer_edges_from_time_or_name(tmp_path, change):
    request, before, calls = baseline_and_calls(tmp_path)
    data = observations(calls, 'queue')
    for row in data['queue_dependencies']:
        if change == 'adjacent_only': row['relation'] = 'time_adjacent'
        if change == 'missing_parent': row['predecessor_call']['source_call'] = 999999
        # Distinct queue observations cannot be combined into sustained backlog.
    if change == 'other_queue': data['queue_dependencies'][1]['queue'] = 'queue-2/life-1'
    result = envelope(native_unit.execute(add_context(tmp_path, request, data)))
    if change == 'other_queue':
        assert all(c['status'] == 'needs_evidence' for c in result['candidates'])
    else: assert not result['candidates']


@pytest.mark.parametrize('change', ['consumer', 'cleanup', 'no_cancel', 'same_generation', 'no_origin', 'invalid_cancel_order'])
def test_stale_work_never_deletes_required_work(tmp_path, change):
    request, before, calls = baseline_and_calls(tmp_path)
    data = observations(calls, 'stale')
    row = data['stale_requests'][0]
    if change == 'consumer': row['consumer_present'] = True
    if change == 'cleanup': row['required_work'] = True
    if change == 'no_cancel': row.pop('cancellation_complete')
    if change == 'same_generation': row['current_request_generation'] = row['request_generation']
    if change == 'no_origin': row.pop('request_origin_call')
    if change == 'invalid_cancel_order': row['cancelled_ns'] = 0
    result = envelope(native_unit.execute(add_context(tmp_path, request, data)))
    if change in ('consumer', 'cleanup'):
        assert result['candidates'] and all(c['status'] == 'refuted' for c in result['candidates'])
    elif change == 'no_cancel':
        assert result['candidates'] and all(c['status'] == 'needs_evidence' for c in result['candidates'])
    else: assert not result['candidates']


def test_lifecycle_mismatch_does_not_promote(tmp_path):
    request, before, calls = baseline_and_calls(tmp_path)
    prepared = add_context(tmp_path, request, observations(calls, 'repeat'))
    prepared['manifest']['sources'][0]['optimization_evidence']['scope']['incarnation'] = 9
    outcome = native_unit.execute(assemble(tmp_path, prepared['manifest']))
    result = envelope(outcome)
    assert not result['candidates']
    assert 'evidence_scope_or_thread_lifetime_mismatch' in result['missing']
    unchanged_roots(before, outcome)


def test_saved_replay_and_global_reduce_need_no_trace(tmp_path):
    request, before, calls = baseline_and_calls(tmp_path)
    prepared = add_context(tmp_path, request, observations(calls, 'repeat'), freeze=True)
    outcome = native_unit.execute(prepared)
    result = envelope(outcome)
    ref = _save_outcome(tmp_path / 'saved', prepared, outcome, nullcontext, lambda: False)
    assert _load_outcome(ref)['analysis']['cross_frame_opportunities'] == result
    Path(prepared['manifest']['sources'][0]['path']).unlink()
    reduced = native_unit.reduce(dict(schema='native-analysis-unit-reduce/1', receipts=[ref, ref],
        frozen_input=dict(kind='trace', analysis_fingerprint='o04-fingerprint', manifest=prepared['manifest'],
            implementation=native_unit.implementation_identity())))
    saved = reduced['cross_frame_opportunities']
    assert saved['schema'] == 'cross-frame-opportunities/1'
    assert saved['unit_summaries'] == [result]
    assert saved['cross_source_physical_join'] is False
    assert saved['missing_units'] == 0


def test_attestation_cap_is_explicit(tmp_path):
    request, before, calls = baseline_and_calls(tmp_path)
    data = observations(calls, 'repeat')
    data['repeated_inputs'] *= 22
    result = envelope(native_unit.execute(add_context(tmp_path, request, data)))
    assert not result['candidates'] and result['capacity_limited']
    assert 'repeated_inputs_capacity_limited' in result['missing']


def test_permuted_observations_keep_candidate_ids_and_accounting(tmp_path):
    request, before, calls = baseline_and_calls(tmp_path)
    data = observations(calls, 'repeat')
    first = envelope(native_unit.execute(add_context(tmp_path, request, data)))
    data['repeated_inputs'].reverse()
    again = envelope(native_unit.execute(add_context(tmp_path, request, data)))
    assert first['candidates'] == again['candidates']
    assert first['coverage'] == again['coverage']


def test_startup_missing_cross_frame_relations_stays_unknown(tmp_path):
    from test_native_image_solution_rs2 import build
    prepared = build(tmp_path, kind='startup', reuse=True, with_context=False)
    source = prepared['manifest']['sources'][0]
    source.update(test_case_name='startup-case', test_case_execution_id='A')
    source['optimization_evidence'] = dict(schema='optimization-evidence/1',
        source_id=source['source_id'], trace_sha256=source['sha256'],
        scope=dict(thread_id=100, incarnation=1, start_ns=0, end_ns=5_000_000_000),
        cross_frame_observations=dict(schema='cross-frame-work-attestations/1'))
    manifest = prepared['manifest']
    updated = _request(manifest, 'startup-o04', 'startup-o04', native_unit.implementation_identity(), kind='startup')
    updated['input_assets'] = [dict(source, cache_directory=str(tmp_path / 'facts'))]
    outcome = native_unit.execute(updated)
    result = envelope(outcome)
    assert not result['candidates']
    assert result['complete'] is False
    assert {'repeated_inputs_not_recorded', 'queue_dependencies_not_recorded', 'stale_requests_not_recorded'} <= set(result['missing'])


def test_pre_cancel_cannot_publish_opportunity_success(tmp_path):
    request = fixture_request(tmp_path)
    with pytest.raises((RuntimeError, native_unit.NativeUnitRejected), match='cancel'):
        native_unit.execute(request, cancelled=lambda: True)


@pytest.mark.parametrize('detector', ['repeat', 'queue'])
def test_source_local_without_execution_remains_explicit_candidate(tmp_path, detector):
    request, before, calls = baseline_and_calls(tmp_path, execution=False)
    result = envelope(native_unit.execute(add_context(tmp_path, request, observations(calls, detector))))
    assert result['candidates']
    assert all(c['status'] == 'needs_evidence' for c in result['candidates'])
    assert all('test_case_execution_identity_unknown' in c['missing'] for c in result['candidates'])


def test_section_hint_cannot_authorize_changed_asset(tmp_path):
    request, before, calls = baseline_and_calls(tmp_path)
    prepared = add_context(tmp_path, request, observations(calls, 'repeat'), freeze=True)
    source = prepared['manifest']['sources'][0]
    assert source['optimization_evidence_intake']['sections']['cross_frame_observations'] == 'cross-frame-work-attestations/1'
    source['optimization_evidence_asset']['sha256'] = '0' * 64
    result = envelope(native_unit.execute(assemble(tmp_path, prepared['manifest'])))
    assert not result['candidates']
    assert 'evidence_frozen_asset_unavailable_or_changed' in result['missing']


def test_old_asset_without_section_hint_is_not_opened_for_o04(tmp_path):
    request, before, calls = baseline_and_calls(tmp_path)
    prepared = add_context(tmp_path, request, observations(calls, 'repeat'), freeze=True)
    source = prepared['manifest']['sources'][0]
    source['optimization_evidence_intake'].pop('sections')
    source['optimization_evidence_asset']['path'] = str(tmp_path / 'must-not-be-an-o04-input.json')
    outcome = native_unit.execute(assemble(tmp_path, prepared['manifest']))
    assert 'cross_frame_opportunities' not in outcome['analysis']  # not_recorded, not normal
    unchanged_roots(before, outcome)
