"""Prepared native chain: raw synthetic ftrace -> unit/checkpoint -> reduce -> ResultReader.

Status: ``prepared_not_run``.  Nothing here builds, replaces or loads a native
library on its own; the lead must supply an explicit source-bound candidate once
the product tree is frozen.  No product result is replaced, no matching,
measurement or population value is recomputed in Python, and the default
library is refused (see ``guard.bind_candidate``).

Each group asserts the frozen expectations from ``cases.json``.  Multi-run
history expectations are derived from real prior runs of this suite, never from
a hand-written analysis JSON.
"""
from __future__ import annotations

import json
import shutil
import sys
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(ROOT / 'src') not in sys.path:
    sys.path.insert(0, str(ROOT / 'src'))

import guard  # noqa: E402  (local acceptance module)

SUITE = json.loads((HERE / 'cases.json').read_text(encoding='utf-8'))
CASES = {case['id']: case for case in SUITE['cases']}


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def digest(path):
    return guard.digest(path)


def copy_corpus(case, destination):
    """Copy this case's frozen inputs so the product may legitimately mutate them."""
    copied = {}
    for item in case['sources']:
        source = HERE / 'inputs' / item['file']
        target = destination / item['file']
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        copied[item['file']] = dict(item, path=str(target.resolve()), sha256=digest(target))
    return copied


def configuration():
    from perfsage.vnext.configuration import load_configuration
    value = load_configuration()
    value['workers'] = 1
    value['frame_platform'] = 'aosp'
    value['jank_detection'].update(mode='frame_duration', frame_duration_ms=guard.THRESHOLD_MS)
    for key in ('llm', 'codrax', 'trace_streamer', 'trace_conversion', 'io_conversion'):
        value[key] = {'enabled': False}
    return value


def selected_files(copied, *, run=None, side=None):
    return [item['path'] for item in copied.values()
            if (run is None or item['run'] == run) and (side is None or item['side'] == side)]


def inventory(analysis):
    document = analysis.get('operation_frame_inventory') or {}
    return {key: document.get(key) for key in
            ('frame_count', 'normal_frames', 'anomaly_frames', 'unknown_frames',
             'assigned_frames', 'unassigned_frames')}


def matching(analysis):
    return (analysis.get('comparison_contract') or {}).get('frame_matching') or {}


def history(analysis):
    return (analysis.get('comparison_contract') or {}).get('history_comparison_detail')


def manifest_of(run):
    return json.loads((Path(run) / 'import.json').read_text(encoding='utf-8'))


def analysis_of(run):
    return json.loads((Path(run) / 'analysis.json').read_text(encoding='utf-8'))


def _expect(condition, message):
    if not condition:
        raise AssertionError(message)


def assert_denominator(analysis, expected):
    bucket = inventory(analysis)
    actual = dict(frames=bucket.get('frame_count'), normal=bucket.get('normal_frames'),
                  anomaly=bucket.get('anomaly_frames'), unknown=bucket.get('unknown_frames'))
    _expect(actual['frames'] == expected['frames'],
            'complete frame denominator changed: %r != %r' % (actual, expected))
    _expect((actual['normal'], actual['anomaly'], actual['unknown']) ==
            (expected['normal'], expected['anomaly'], expected['unknown']),
            'detection counts changed: %r != %r' % (actual, expected))
    _expect(actual['normal'] + actual['anomaly'] + actual['unknown'] == actual['frames'],
            'denominator is not normal+anomaly+unknown: %r' % (actual,))


def totals(case):
    expected = case['expected']
    return dict(frames=expected['target']['frames'] + expected['baseline']['frames'],
                normal=expected['target']['normal'] + expected['baseline']['normal'],
                anomaly=expected['target']['anomaly'] + expected['baseline']['anomaly'],
                unknown=expected['target']['unknown'] + expected['baseline']['unknown'])


def assert_identities(manifest, copied, case):
    sources = manifest['sources']
    observed = sorted((row.get('side'), row.get('sha256')) for row in sources)
    expected = sorted((item['side'], item['sha256']) for item in copied.values())
    _expect(observed == expected, 'source identity/side set changed: %r != %r'
            % (observed, expected))
    identities = Counter((row.get('test_case_name'), row.get('test_case_execution_id'))
                         for row in sources)
    wanted = Counter((item['case'], item['execution']) for item in case['sources'])
    _expect(identities == wanted, 'case/execution identity changed: %r != %r'
            % (identities, wanted))
    _expect(len({row['source_id'] for row in sources}) == len(sources),
            'duplicate source identity')


def unit_sources(copied):
    rows = []
    for index, item in enumerate(copied.values()):
        rows.append(dict(source_id='source-%02d-%s-%s-%s' % (
            index, item['case'], item['execution'], item['name']),
            path=item['path'], format='text_ftrace', sha256=item['sha256'],
            side=item['side'], status='observed', platform='aosp',
            test_case_name=item['case'], test_case_execution_id=item['execution'],
            data_directory=str(Path(item['path']).parents[1])))
    return rows


def unit_scopes(case, sources):
    by_name = {}
    for row in sources:
        by_name[(row['test_case_name'], row['test_case_execution_id'], row['side'])] = row['source_id']
    scopes = []
    for item in case['operations']:
        source_id = by_name[(item['case'], item['execution'], item['side'])]
        scopes.append(dict(source_id=source_id, side=item['side'],
                           application_name=item['application_name'],
                           test_case_name=item['case'],
                           test_case_execution_id=item['execution'],
                           operation_index=item['operation_index'],
                           operation_name=item['operation_name'],
                           start_us=item['start_us'], end_us=item['end_us'],
                           time_domain=item['time_domain']))
    return scopes


def execute_unit(case, copied, *, run_id, assets):
    from perfsage import native_unit
    from perfsage.vnext.native_execution import _request
    sources = unit_sources(copied)
    manifest = dict(run_id=run_id, config=configuration(), sources=sources,
                    metrics=[], local_scopes=unit_scopes(case, sources),
                    comparison_context={})
    request = _request(manifest, 'unit-' + run_id, 'fingerprint-' + run_id,
                       native_unit.implementation_identity())
    request['input_assets'] = [dict(source, cache_directory=str(assets / source['source_id']))
                               for source in sources]
    outcome = native_unit.execute(request)
    return manifest, outcome['analysis']


def analyze_formal(case, copied, workspace, *, config=None, capture_case_receipt=False):
    """Formal facade: admission freezes real bytes, engine runs and publishes."""
    from perfsage.vnext.engine import analyze_run
    from perfsage.vnext.run_admission import create_run
    targets = selected_files(copied, side='target')
    baselines = selected_files(copied, side='baseline')
    run = create_run(targets, workspace, baseline=baselines,
                     analysis_config=config or configuration(), workers=1)
    for item in copied.values():
        if item['status'] == 'deleted_before_analysis':
            Path(item['path']).unlink()
    result = analyze_run(Path(run), workers=1, capture_case_receipt=capture_case_receipt)
    return Path(run), result


def oracle_half_open(case, copied):
    from oracle import half_open_report, parse
    adjacency = 0
    for item in copied.values():
        frames = parse(item['path'])['frames']
        report = half_open_report(frames)
        _expect(report['valid'] and not report['overlaps'],
                'half-open interval invariant broken in ' + item['file'])
        adjacency += len(report['adjacency'])
    _expect(adjacency == case['expected']['adjacency'],
            'adjacent half-open frame count changed: %d != %d'
            % (adjacency, case['expected']['adjacency']))
    return adjacency


# --------------------------------------------------------------------------- #
# Scenario groups
# --------------------------------------------------------------------------- #

def group_version_ab(candidate, work):
    case = CASES['V01-VERSION-AB']
    copied = copy_corpus(case, work / 'corpus')
    oracle_half_open(case, copied)
    run, result = analyze_formal(case, copied, work / 'workspace')
    assert_identities(manifest_of(run), copied, case)
    assert_denominator(result, totals(case))
    batches = result['case_batch_execution']
    _expect(batches['completed'] == 2 and batches['boundary'] == 'test_case_name+test_case_execution_id',
            'case/execution batch boundary changed: %r' % (batches,))
    # Frames 12 and 13 carry no nested work marker; the anomaly denominator must
    # follow detection, not a root-cause hit.
    _expect(result['operation_frame_inventory']['anomaly_frames'] == 2,
            'anomaly count followed findings instead of the detection condition')
    return dict(case=case['id'], run=str(run), findings=len(result.get('findings') or []),
                inventory=inventory(result), batches=batches)


def group_multi_case(candidate, work):
    case = CASES['V02-MULTI-CASE-EXECUTIONS']
    copied = copy_corpus(case, work / 'corpus')
    oracle_half_open(case, copied)
    run, result = analyze_formal(case, copied, work / 'workspace')
    assert_identities(manifest_of(run), copied, case)
    expected = case['expected']
    assert_denominator(result, dict(frames=expected['target']['frames'],
                                    normal=expected['target']['normal'],
                                    anomaly=expected['target']['anomaly'], unknown=0))
    batches = result['case_batch_execution']
    _expect(batches['completed'] == expected['batches'] == batches['batches'],
            'one batch per case+execution expected: %r' % (batches,))
    return dict(case=case['id'], run=str(run), batches=batches, inventory=inventory(result))


def group_operation(candidate, work):
    receipts = []
    for case_id in ('V03-SAME-OPERATION', 'V03N-WRONG-OPERATION'):
        case = CASES[case_id]
        copied = copy_corpus(case, work / case_id.lower() / 'corpus')
        _, analysis = execute_unit(case, copied, run_id=case_id.lower(),
                                   assets=work / case_id.lower() / 'assets')
        expected = case['expected']
        assert_denominator(analysis, totals(case))
        document = matching(analysis)
        _expect(document.get('aligned_groups') == expected['aligned_groups'],
                '%s aligned_groups=%r != %r' % (case_id, document.get('aligned_groups'),
                                                expected['aligned_groups']))
        references = document.get('baseline_references') or []
        rows = document.get('rows') or []
        _expect(all(row.get('side') == 'baseline' for row in references),
                'a baseline reference is not from the baseline side')
        pairs = sum(1 for row in rows if row.get('status') != 'unmatched')
        _expect(pairs <= expected['max_formal_pairs'],
                '%s produced more formal pairs than the baseline population' % case_id)
        if case_id == 'V03-SAME-OPERATION':
            _expect(references and pairs >= 1,
                    'same operation across captures did not pair')
        else:
            _expect(not references and pairs == 0,
                    'different operation identity was forced into a pair')
        alignment = (analysis.get('operation_frame_observations') or {}).get('alignment') or []
        receipts.append(dict(case=case_id, aligned_groups=document.get('aligned_groups'),
                             pairs=pairs, references=len(references),
                             clock=[row.get('clock_status') for row in alignment]))
    return receipts


def group_correspondence(candidate, work):
    receipts = []
    for case_id in ('V04-INSERTED-FRAME', 'V04N-MISSING-FRAME', 'V05-AMBIGUOUS-BASELINE'):
        case = CASES[case_id]
        copied = copy_corpus(case, work / case_id.lower() / 'corpus')
        oracle_half_open(case, copied)
        _, analysis = execute_unit(case, copied, run_id=case_id.lower(),
                                   assets=work / case_id.lower() / 'assets')
        expected = case['expected']
        assert_denominator(analysis, totals(case))
        document = matching(analysis)
        rows = document.get('rows') or []
        pairs = sum(1 for row in rows if row.get('status') != 'unmatched')
        _expect(pairs <= expected['max_formal_pairs'],
                '%s: formal pair cardinality exceeds the baseline population' % case_id)
        if case_id == 'V04-INSERTED-FRAME':
            _expect(analysis['operation_frame_inventory']['anomaly_frames'] == 2,
                    'inserted normal frame changed the anomaly denominator')
            _expect(not any(row.get('status') == 'unmatched' for row in rows),
                    'inserted normal frame was treated as an unmatched target')
        if case_id == 'V04N-MISSING-FRAME':
            unmatched = [row for row in rows if row.get('status') == 'unmatched']
            used = Counter(row.get('baseline_observation_id') for row in rows
                           if row.get('baseline_observation_id'))
            _expect(len(unmatched) >= expected['min_unmatched'],
                    'missing frame did not stay unmatched')
            _expect(all(count == 1 for count in used.values()),
                    'a baseline frame was reused by two target frames')
        if case_id == 'V05-AMBIGUOUS-BASELINE':
            ambiguous = any(row.get('ambiguous') or (row.get('near_candidate_count') or 0) > 1
                            or row.get('quality') == 'low' for row in rows)
            _expect(not pairs or ambiguous,
                    'a unique correspondence was claimed despite ambiguous baseline frames')
        receipts.append(dict(case=case_id, pairs=pairs, rows=len(rows),
                             anomalies=analysis['operation_frame_inventory']['anomaly_frames']))
    return receipts


def group_target_zero(candidate, work):
    case = CASES['V06-NORMAL-BASELINE-TARGET-ZERO']
    copied = copy_corpus(case, work / 'corpus')
    oracle_half_open(case, copied)
    _, analysis = execute_unit(case, copied, run_id='v06', assets=work / 'assets')
    expected = case['expected']
    document = matching(analysis)
    _expect(document.get('target_jank_frames') == expected['target_jank_frames'],
            'target jank count changed: %r' % (document.get('target_jank_frames'),))
    _expect(document.get('empty_correspondence_reason') == expected['empty_correspondence_reason'],
            'zero-target reason changed: %r' % (document.get('empty_correspondence_reason'),))
    _expect(bool(document.get('all_target_janks_attempted')) is
            expected['vacuous_all_target_janks_attempted'],
            'vacuous all_target_janks_attempted semantics changed')
    bucket = analysis['operation_frame_inventory']
    _expect((bucket.get('normal_frames'), bucket.get('anomaly_frames')) ==
            (expected['target']['normal'] + expected['baseline']['normal'],
             expected['baseline']['anomaly']),
            'normal/anomaly denominator changed for the zero-target case')
    compared = [finding for finding in analysis.get('findings') or []
                if (finding.get('comparison') or {}).get('status') == 'paired']
    _expect(not compared, 'a comparison was fabricated for a target without jank')
    return dict(case=case['id'], target_jank_frames=0,
                reason=document.get('empty_correspondence_reason'), inventory=inventory(analysis))


def group_history_zero(candidate, work):
    case = CASES['V07-HISTORY-ZERO-AND-MISSING']
    copied = copy_corpus(case, work / 'corpus')
    workspace = work / 'workspace'
    prior_a = {name: item for name, item in copied.items()
               if item['run'] == 'baseline-v1' and item['execution'] == 'e1'}
    prior_b = {name: item for name, item in copied.items()
               if item['run'] == 'baseline-v1' and item['execution'] == 'e2'}
    target = {name: item for name, item in copied.items() if item['run'] == 'target-v2'}
    run_a, _ = analyze_formal(case, prior_a, workspace)
    run_b, _ = analyze_formal(case, prior_b, workspace)
    references = {}
    for run in (run_a, run_b):
        saved = Path(run) / 'analysis.json'
        references[Path(run).name] = dict(path=str(saved.resolve()), sha256=digest(saved))
    config = configuration()
    config.update(history_runs=list(references), history_result_refs=references)
    run, result = analyze_formal(case, target, workspace, config=config)
    detail = history(result)
    _expect(detail, 'target version dropped the frozen history population')
    expected = case['expected']
    _expect(len(detail['populations']) == expected['history_populations'],
            'history population count changed: %r' % (len(detail['populations']),))
    counts = [row['frame_population']['frame_count'] for row in detail['populations']]
    _expect(counts == expected['history_frame_counts'],
            'history frame denominator changed: %r != %r'
            % (counts, expected['history_frame_counts']))
    samples = sum(row['sample_count'] for row in detail['cohorts'])
    _expect(samples == expected['history_sample_count'],
            'history metric samples changed: %r' % (samples,))
    member_runs = {member.get('run_id') for cohort in detail['cohorts']
                   for member in cohort['members']}
    zero_runs = [row for row in detail['populations']
                 if row['frame_population']['frame_count'] > 0
                 and row.get('run_id') not in member_runs]
    _expect(not expected['zero_metric_not_normal'] or zero_runs,
            'the zero-metric history run is missing from the frame population')
    for cohort in detail['cohorts']:
        _expect(not any(key in cohort for key in ('ratio', 'percent', 'improvement')),
                'a ratio was produced over a zero/unknown denominator')
    _expect(detail.get('causal_claim') is False, 'history population claimed causality')
    # Missing measurement: an unknown sample stays null, not 0.
    values = [member.get('value') for cohort in detail['cohorts']
              for member in cohort['members']]
    _expect(all(value is not None for value in values),
            'unexpected unknown metric value in this scenario')
    return dict(case=case['id'], populations=len(detail['populations']), counts=counts,
                samples=samples, cohorts=len(detail['cohorts']))


def group_failed_cycle(candidate, work):
    case = CASES['V08-FAILED-CYCLE-MISSING-OPERATION-CLOCK']
    copied = copy_corpus(case, work / 'corpus')
    run, result = analyze_formal(case, copied, work / 'workspace')
    expected = case['expected']
    excluded = [row for row in result.get('sources') or []
                if row.get('status') not in ('observed', 'discovered')]
    _expect(len(excluded) == expected['excluded_sources'],
            'failed execution cycle was not isolated: %r' % (excluded,))
    _expect(any(row.get('error') for row in excluded),
            'an unavailable source became normal without a recorded reason')
    bucket = result['operation_frame_inventory']
    _expect(bucket.get('frame_count') == expected['target']['frames'] + 2,
            'surviving cycles changed the complete denominator: %r' % (bucket,))
    _expect(result['status'] in ('succeeded', 'partial'),
            'a failed cycle took down the other executions: %r' % (result['status'],))
    alignment = (result.get('operation_frame_observations') or {}).get('alignment') or []
    clocks = [row.get('clock_status') for row in alignment]
    _expect(expected['clock_status'] in clocks,
            'clock alignment failure is not reported: %r' % (clocks,))
    for row in alignment:
        _expect(row.get('clock_status') == expected['clock_status']
                or row.get('offset_ns') is None,
                'a physical cross-capture offset was produced without an anchor')
    document = matching(result)
    _expect(document.get('aligned_groups', 0) <= 1,
            'a missing baseline operation was aligned anyway')
    return dict(case=case['id'], excluded=len(excluded), status=result['status'],
                clocks=clocks, aligned_groups=document.get('aligned_groups'),
                inventory=inventory(result))


def group_recovery(candidate, work):
    """Incremental resume, duplicate receipts and input-order identity."""
    from perfsage import native_unit
    from perfsage.vnext import native_checkpoints as checkpoints
    from perfsage.vnext.engine import analyze_run, publish_derived_run
    from perfsage.vnext.native_execution import _reduce, _request
    from perfsage.vnext.result_store import ResultReader
    from perfsage.vnext.run_identity import _analysis_fingerprint

    case = CASES['V09-RECOVERY-DUPLICATE-ORDER']
    copied = copy_corpus(case, work / 'corpus')
    workspace = work / 'workspace'
    run, result = analyze_formal(case, copied, workspace, capture_case_receipt=True)
    manifest = manifest_of(run)
    order_before = (run / 'native-unit-order.json').read_bytes()
    references = json.loads(order_before)['receipts']
    checkpoint_bytes = {Path(row['path']).name: Path(row['path']).read_bytes() for row in references}
    published = (run / 'analysis.json').read_bytes()

    # Duplicate receipts must not double the native population.  Reduction is
    # the same native entry the formal derived publish uses.
    fingerprint = _analysis_fingerprint(manifest, manifest['config'].get('backend', 'numpy'))
    single = _reduce(manifest, references, fingerprint, native_unit.implementation_identity(),
                     cancelled=lambda: False)
    doubled = _reduce(manifest, list(references) + [references[0]], fingerprint,
                      native_unit.implementation_identity(), cancelled=lambda: False)
    if inventory(single) != inventory(doubled):
        raise AssertionError('a duplicate receipt changed the reduced population')

    # Raw inputs deleted after commit: the immutable checkpoints still replay.
    for item in copied.values():
        Path(item['path']).unlink()
    loaded = [checkpoints._load_outcome(row) for row in references]
    replayed = _reduce(manifest, references, fingerprint, native_unit.implementation_identity(),
                       cancelled=lambda: False)
    if inventory(replayed) != inventory(single):
        raise AssertionError('checkpoint replay after raw deletion changed the population')
    if any(Path(item['path']).exists() for item in copied.values()):
        raise AssertionError('replay recreated either raw input')

    # Explicit resume is a separate facade call and must reuse the same run.
    again = analyze_run(run, workers=1, resume=True, capture_case_receipt=True)
    if (run / 'native-unit-order.json').read_bytes() != order_before:
        raise AssertionError('resume rewrote the ordered receipt set')
    if any(Path(row['path']).read_bytes() != checkpoint_bytes[Path(row['path']).name]
           for row in references):
        raise AssertionError('resume changed a committed checkpoint')
    if again.get('analysis_fingerprint') != result.get('analysis_fingerprint'):
        raise AssertionError('resume changed the analysis fingerprint')

    # Input order is an identity, not a presentation detail: old checkpoints are
    # not silently reused for a reordered request, and the identity set stays.
    reversed_manifest = dict(manifest, sources=list(reversed(manifest['sources'])))
    same = _request(manifest, 'unit-order', fingerprint, native_unit.implementation_identity())
    reordered = _request(reversed_manifest, 'unit-order', fingerprint,
                         native_unit.implementation_identity())
    if checkpoints._request_identity(same) == checkpoints._request_identity(reordered):
        raise AssertionError('input order change kept the same request identity')
    forward = Counter(row['source_id'] for row in same['manifest']['sources'])
    backward = Counter(row['source_id'] for row in reordered['manifest']['sources'])
    if forward != backward:
        raise AssertionError('reordering changed the source identity set')

    # ResultReader reads the published projection without re-analysis.
    reader = ResultReader(run / 'analysis.json')
    fields = reader.read(('analysis_fingerprint', 'comparison_contract', 'operation_frame_inventory'))
    if fields.get('analysis_fingerprint') != result.get('analysis_fingerprint'):
        raise AssertionError('ResultReader projected another analysis identity')
    return dict(case=case['id'], run=str(run), receipts=len(references),
                checkpoints=len(loaded), duplicate_population_stable=True,
                replayed_after_raw_delete=True, resume_reused=True,
                order_identity_changed=True,
                inventory=inventory(single), published_sha256=digest(run / 'analysis.json'))


GROUPS = (
    ('version_ab', group_version_ab),
    ('multi_case', group_multi_case),
    ('operation', group_operation),
    ('correspondence', group_correspondence),
    ('target_zero', group_target_zero),
    ('history_zero', group_history_zero),
    ('failed_cycle', group_failed_cycle),
    ('recovery_duplicate_order', group_recovery),
)


def check(candidate, output):
    """Run every prepared group against a bound candidate."""
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    work = output / 'work'
    work.mkdir()
    freeze = guard.verify_freeze()
    receipts = []
    for name, function in GROUPS:
        started = time.perf_counter()
        try:
            detail = function(candidate, work / name)
            receipts.append(dict(group=name, status='passed',
                                 seconds=round(time.perf_counter() - started, 3), detail=detail))
        except guard.WaitingForCandidate:
            raise
        except Exception as exc:  # noqa: BLE001 - a failure must stay in the evidence
            receipts.append(dict(group=name, status='failed',
                                 seconds=round(time.perf_counter() - started, 3),
                                 error=type(exc).__name__, reason=str(exc)))
    receipt = dict(schema='g02-external-version-chain-receipt/1',
                   suite_identity=guard.SUITE_IDENTITY, candidate=candidate,
                   freeze_sha256=digest(HERE / 'freeze.json'),
                   source_guard={name: value for name, value in freeze['source_guard'].items()},
                   started=time.time(), results=receipts,
                   passed=sum(1 for row in receipts if row['status'] == 'passed'),
                   failed=sum(1 for row in receipts if row['status'] == 'failed'),
                   not_run=sum(1 for row in receipts if row['status'].startswith('prepared')))
    (output / 'chain-receipt.json').write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return receipt
