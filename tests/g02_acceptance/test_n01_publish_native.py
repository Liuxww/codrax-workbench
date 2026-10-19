"""A16 independent N01 acceptance; raw events -> native receipts -> publication.

Independent expectations: two target long frames (43 ms), two baseline normal
frames (8 ms), four distinct source identities, and durable checkpoint replay.
No execute/reduce substitute or authored final-analysis document is used.
"""
from contextlib import nullcontext
import copy
import hashlib
import json
import os
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace

import pytest

from perfsage import native_unit
from perfsage.vnext import native_execution as execution
from perfsage.vnext.catalog import Catalog
from perfsage.vnext.configuration import load_configuration
from perfsage.vnext.native_checkpoints import _load_outcome
from perfsage.vnext.run_publication import publish_trace


ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / 'outputs/sprint-20261018-a16/auto-n01' / ('attempt-' + os.environ.get('A16_N01_ATTEMPT', 'manual'))


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def _digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@pytest.fixture(scope='module')
def bound_candidate():
    supplied = os.environ.get('PERFSAGE_NATIVE_LIBRARY')
    if not supplied:
        pytest.skip('Explicit current G01 candidate is required; default DLL forbidden')
    path = Path(supplied).resolve()
    assert path != (ROOT / 'build/perfsage_vnext.dll').resolve()
    build = json.loads(path.with_suffix(path.suffix + '.build.json').read_text(encoding='utf-8'))
    assert build['artifact_sha256'] == _digest(path)
    required = {'analysis_unit.cpp', 'unit_sources.cpp', 'unit_investigation.cpp',
                'unit_population.cpp', 'unit_comparison.cpp'}
    assert required <= {Path(name).name for name in build['sources']}
    source_before = {name: _digest(name) for name in build['sources']}
    assert source_before == build['sources'], 'Candidate does not match current native source snapshot'
    identity = native_unit.implementation_identity()
    assert identity == {'abi': 1, 'artifact_sha256': build['artifact_sha256']}
    python_before = {str(ROOT / 'src/perfsage/vnext' / name):
                     _digest(ROOT / 'src/perfsage/vnext' / name)
                     for name in ('native_execution.py', 'native_checkpoints.py',
                                  'run_publication.py', 'history_snapshots.py', 'source_preparation.py')}
    record = dict(library=str(path), artifact_sha256=_digest(path), abi=identity['abi'],
                  build_sha256=_digest(path.with_suffix(path.suffix + '.build.json')),
                  source_before=source_before, python_before=python_before,
                  native_execute_replaced=False, native_reduce_replaced=False)
    _write(OUTPUT / 'candidate.json', record)
    yield record
    record['source_drift'] = [name for name, value in source_before.items() if _digest(name) != value]
    record['library_drift'] = _digest(path) != build['artifact_sha256']
    record['python_drift'] = [name for name, value in python_before.items() if _digest(name) != value]
    _write(OUTPUT / 'candidate.json', record)
    assert not record['source_drift'] and not record['library_drift'] and not record['python_drift']


def _raw(long_frame):
    end = '044' if long_frame else '009'
    return '\n'.join([
        'n01.synthetic-31415 (31415) [000] .... 5.000000000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=n01.synthetic next_pid=31415 next_prio=120',
        'n01.synthetic-31415 (31415) [000] .... 5.001000000: print: B|31415|Choreographer#doFrame 701',
        'n01.synthetic-31415 (31415) [000] .... 5.001000000: print: B|31415|N01.WorkItem',
        f'n01.synthetic-31415 (31415) [000] .... 5.{end}000000: print: E',
        f'n01.synthetic-31415 (31415) [000] .... 5.{end}000000: print: E',
        'n01.synthetic-31415 (31415) [000] .... 5.046000000: sched_switch: prev_comm=n01.synthetic prev_pid=31415 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120',
        'idle-0 (0) [000] .... 5.080000000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=idle next_pid=0 next_prio=120', ''])


def _inputs(directory):
    config = load_configuration()
    config['jank_detection']['mode'] = 'frame_duration'
    config['jank_detection']['frame_duration_ms'] = 20
    config['frame_platform'] = 'aosp'
    for name in ('llm', 'codrax', 'trace_streamer', 'trace_conversion', 'io_conversion'):
        config[name] = {'enabled': False}
    sources = []
    for side in ('target', 'baseline'):
        for group in ('A', 'B'):
            source_id = f'{side}-{group}'
            path = directory / (source_id + '.ftrace')
            path.write_text(_raw(side == 'target'), encoding='utf-8')
            sources.append(dict(source_id=source_id, path=str(path), format='text_ftrace',
                sha256=_digest(path), side=side, status='observed', dataset_id=f'{side}-dataset',
                selection_id=f'{side}-{group}', item_id=f'{side}-{group}-item',
                test_case_name='independent-case', test_case_execution_id='execution-1'))
    return config, sources


def test_raw_version_receipts_publish_and_checkpoint_resume(bound_candidate, tmp_path):
    started = perf_counter()
    run = tmp_path / 'aggregate'
    run.mkdir()
    config, sources = _inputs(run)
    manifest = dict(run_id='n01-independent-version', config=config, sources=sources,
                    metrics=[], local_scopes=[], cache_scope='run')
    catalog = Catalog(run.parent / 'catalog.sqlite')
    catalog.create(manifest['run_id'], config, str(run / 'import.json'))
    _write(run / 'import.json', manifest)
    context = SimpleNamespace(run=run, manifest=manifest, config=config, catalog=catalog,
                              analysis_fingerprint='n01-independent-aggregate', publication_guard=nullcontext,
                              started=started)
    jobs = []
    for group in ('A', 'B'):
        selected = [source for source in sources if source['selection_id'].endswith(group)]
        part = dict(manifest, run_id='part-' + group, sources=selected)
        request = execution._request(part, 'n01-unit-' + group, 'n01-fp-' + group,
                                     native_unit.implementation_identity())
        jobs.append(dict(batch=dict(sources=selected), request=request))
    _write(OUTPUT / 'raw-requests.json', [job['request'] for job in jobs])
    initial_metrics = []
    refs = execution._execute_jobs(run, jobs, config, 2, nullcontext, lambda: False,
        resume=False, stage_metrics=initial_metrics)
    outcomes = [_load_outcome(ref) for ref in refs]
    _write(OUTPUT / 'raw-outcomes.json', outcomes)
    assert len(refs) == 2 and all(not metric['cache_hit'] for metric in initial_metrics)
    for outcome in outcomes:
        analysis = outcome['analysis']
        assert analysis['status'] == 'succeeded'
        assert len(analysis['sources']) == 2
        assert {source['side'] for source in analysis['sources']} == {'target', 'baseline'}
        target_findings = [row for row in analysis['findings'] if row['side'] == 'target']
        assert len(target_findings) == 1
        finding = target_findings[0]
        assert finding['end_ns'] - finding['start_ns'] == 43_000_000
    before = {ref['path']: (_digest(ref['path']), Path(ref['path']).stat().st_mtime_ns) for ref in refs}
    replayed = []
    replay_metrics = []
    restored = execution._execute_jobs(run, copy.deepcopy(jobs), config, 2, nullcontext, lambda: False,
        resume=True, stage_metrics=replay_metrics, on_unit=lambda job, outcome: replayed.append(outcome))
    assert restored == refs and replayed == outcomes
    assert all(metric['cache_hit'] for metric in replay_metrics)
    assert before == {ref['path']: (_digest(ref['path']), Path(ref['path']).stat().st_mtime_ns) for ref in refs}
    result = execution.publish_receipts(context, refs, 2, load_history=lambda: [],
        publish=lambda value, history: publish_trace(context, value, history))
    saved = json.loads((run / 'analysis.json').read_text(encoding='utf-8'))
    assert saved['run_id'] == manifest['run_id']
    assert saved['analysis_fingerprint'] == context.analysis_fingerprint
    assert {source['source_id'] for source in saved['sources']} == {source['source_id'] for source in sources}
    saved_targets = [row for row in saved['findings'] if row['side'] == 'target']
    assert len(saved_targets) == 2
    assert {row['source_id'] for row in saved_targets} == {'target-A', 'target-B'}
    assert len({row['observation_id'] for row in saved_targets}) == 2
    for row in saved['findings']:
        expected_duration = 43_000_000 if row['side'] == 'target' else 8_000_000
        assert row['end_ns'] - row['start_ns'] == expected_duration
    target_metrics = [row for row in saved['metrics'] if row.get('side') == 'target']
    baseline_metrics = [row for row in saved['metrics'] if row.get('side') == 'baseline']
    # Automatic duration metrics describe detected anomalies only. Baseline
    # normality is proved by the complete frame directory and real reference,
    # never by interpreting an empty baseline metric list as zero.
    assert len(target_metrics) == 2 and not baseline_metrics
    assert all(row['scope']['threshold_ms'] == 20 for row in target_metrics)
    assert all(type(row.get('count')) in (int, float) for row in target_metrics)
    assert sum(row['count'] for row in target_metrics) == 2
    inventory = saved['operation_frame_inventory']
    assert inventory['frame_count'] == 4
    assert inventory['normal_frames'] == inventory['anomaly_frames'] == 2
    assert inventory['unknown_frames'] == 0
    frame_rows = saved['operation_frame_observations']['rows']
    assert len(frame_rows) == 4
    assert saved['operation_frame_observations']['omitted'] == 0
    by_source = {row['source_id']: row for row in frame_rows}
    assert set(by_source) == {'target-A', 'target-B', 'baseline-A', 'baseline-B'}
    for side in ('target', 'baseline'):
        for group in ('A', 'B'):
            row = by_source[side + '-' + group]
            assert row['side'] == side
            assert row['duration_ns'] == (43_000_000 if side == 'target' else 8_000_000)
            assert row['detection_state'] == (1 if side == 'target' else 0)
            assert row['is_jank'] is (side == 'target')
    assert saved['coverage']['status'] == 'complete'
    assert saved['coverage']['target_jank_frames'] == 2
    assert saved['coverage']['baseline_reference_observations'] == 2
    saved_by_observation = {row['observation_id']: row for row in saved['findings']}
    for row in saved_targets:
        comparison = row['comparison']
        assert comparison['frame_match']['status'] == 'baseline_normal'
        assert comparison['measurement_coverage'] == 'complete'
        assert len(comparison['baseline_observation_ids']) == 1
        baseline = saved_by_observation[comparison['baseline_observation_ids'][0]]
        assert baseline['source_id'] == row['source_id'].replace('target-', 'baseline-')
        assert baseline['side'] == 'baseline' and baseline['metric_kind'] == 'jank_reference'
        assert comparison['resource_delta']['baseline_median_cpu_frequency'] is None
    original_findings = {row['source_id']: row for outcome in outcomes
                         for row in outcome['analysis']['findings']}
    for row in saved_targets:
        original = original_findings[row['source_id']]
        assert row['observation_id'] == original['observation_id']
        assert row['states_ns'] == original['states_ns']
        assert row['hypotheses'][0] == row['primary_conclusion']
        for key in ('name', 'mechanism', 'cause', 'function'):
            assert row['primary_conclusion'].get(key) == original['primary_conclusion'].get(key)
    assert (run / 'report.html').is_file()
    assert any(row['stage'] == 'complete' for row in catalog.stages(manifest['run_id']))
    saved_digest = _digest(run / 'analysis.json')
    invalid_refs = copy.deepcopy(refs)
    invalid_refs[0]['sha256'] = '0' * 64
    rejected_publications = []
    with pytest.raises(native_unit.NativeUnitRejected) as corrupt:
        execution.publish_receipts(context, invalid_refs, 2, load_history=lambda: [],
            publish=lambda *args: rejected_publications.append(args))
    assert not rejected_publications
    assert _digest(run / 'analysis.json') == saved_digest
    _write(OUTPUT / 'saved-analysis.json', saved)
    _write(OUTPUT / 'execution-evidence.json', dict(seconds=perf_counter()-started,
        initial_metrics=initial_metrics, replay_metrics=replay_metrics,
        receipts=refs, findings=len(saved['findings']), target_findings=len(saved_targets), sources=len(saved['sources']),
        frame_count=inventory['frame_count'], normal_frames=inventory['normal_frames'],
        unknown_frames=inventory['unknown_frames'], target_anomaly_metrics=2,
        report_bytes=(run / 'report.html').stat().st_size, native_called=True,
        corrupt_receipt_rejected_without_publication=True,
        corrupt_receipt_error=str(corrupt.value),
        real_device_compatibility='not_evaluated', repeated_publication='not_claimed'))
    assert result['case_batch_execution']['completed'] == 2


def test_native_precancel_and_invalid_receipt_do_not_publish(bound_candidate, tmp_path):
    with pytest.raises(native_unit.NativeUnitCancelled):
        native_unit.execute({}, cancelled=lambda: True)
    run = tmp_path / 'failed-publication'
    run.mkdir()
    config, sources = _inputs(run)
    context = SimpleNamespace(run=run, manifest=dict(run_id='bad', sources=sources, config=config),
        analysis_fingerprint='bad-fp', publication_guard=nullcontext, started=perf_counter())
    published = []
    foreign = dict(schema='native-analysis-unit-reference/1', analysis_fingerprint='foreign')
    with pytest.raises(native_unit.NativeUnitRejected):
        execution.publish_receipts(context, [foreign], 1, load_history=lambda: [],
                                   publish=lambda *args: published.append(args))
    assert not published and not (run / 'analysis.json').exists()
    from perfsage.vnext.run_control import CANCEL_FILE
    (run / CANCEL_FILE).write_text('{}', encoding='utf-8')
    with pytest.raises(native_unit.NativeUnitCancelled):
        execution.publish_receipts(context, [dict(schema='case-checkpoint-receipt/1')], 1,
            load_history=lambda: [], publish=lambda *args: published.append(args))
    assert not published and not (run / 'analysis.json').exists()
    _write(OUTPUT / 'negative-evidence.json', dict(native_precancel='passed',
        foreign_receipt_rejected=True, publication_calls=len(published)))
