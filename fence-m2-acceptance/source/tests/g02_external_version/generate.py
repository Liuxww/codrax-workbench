"""Deterministic generator for the G02 version-comparison acceptance corpus.

The generator owns the synthetic inputs. Every Trace is emitted as plain text
``ftrace`` under a ``<case>_<execution>/hitrace/`` directory so that the formal
admission path derives the business identity from the input layout, exactly as
it does for a real version A/B capture set. No expectation is written backwards
from a product result: counts are authored from the frame plan and re-derived
from the emitted bytes by ``oracle.py`` in the test module.

Run ``generate.py --write`` to (re)create ``inputs/`` and ``cases.json``;
``generate.py --check`` verifies that the corpus on disk is byte-identical to a
fresh generation and that ``cases.json`` is the derived suite.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
INPUTS = HERE / 'inputs'
CASES = HERE / 'cases.json'

SUITE_IDENTITY = 'A16-G02-VERSION-CASES-20261018-v1'
SCHEMA = 'g02-external-version-suite/1'
PROVENANCE = 'A16 independent synthetic; not production data'
THRESHOLD_MS = 20.0
THRESHOLD_NS = 20_000_000
APP = 'g02v.app'
PID = 700
BASE_NS = 5_000_000_000

# Frame plan: (identity, start offset from BASE_NS, duration ns, nested markers)
NORMAL = 8_000_000
JANK = 44_000_000


def frame(identity, offset, duration, markers=()):
    return dict(identity=identity, offset=offset, duration=duration, markers=list(markers))


def source(name, side, case, execution, frames, *, status='observed', run='main'):
    return dict(name=name, side=side, case=case, execution=execution, frames=frames,
                status=status, run=run)


def operation(source_name, side, case, execution, name, *, start_us=90_000, end_us=200_000):
    return dict(source=source_name, side=side, case=case, execution=execution,
                operation_name=name, operation_index=1, start_us=start_us, end_us=end_us,
                application_name=APP, time_domain='trace')


# --------------------------------------------------------------------------- #
# Scenario plan.  ``expected`` is the independently authored acceptance truth;
# counts follow the detection condition (duration > threshold) and the frame
# plan, never the number of findings.
# --------------------------------------------------------------------------- #

def scenarios():
    value = []

    value.append(dict(
        id='V01-VERSION-AB',
        title='两个执行的目标A/B与基线A/B',
        adapter='formal_task',
        tags=['target_ab_baseline_ab', 'multiple_executions', 'identity',
              'complete_denominator', 'half_open_interval', 'counts_independent_of_root_cause'],
        product_path=('create_run -> vnext.run_admission.create_run -> import.json '
                      'sources{side,case,sha256} -> engine.analyze_run -> native_unit.execute/reduce'),
        negative_control='V03N-WRONG-OPERATION',
        sources=[
            source('target', 'target', 'launch', 'e1',
                   [frame(11, 0, NORMAL, ['BusinessPaint']), frame(12, NORMAL, JANK)]),
            source('baseline', 'baseline', 'launch', 'e1', [frame(21, 0, NORMAL, ['BusinessPaint'])]),
            source('target', 'target', 'launch', 'e2', [frame(13, 0, 50_000_000)]),
            source('baseline', 'baseline', 'launch', 'e2', [frame(22, 0, 9_000_000, ['BusinessPaint'])]),
        ],
        expected=dict(counts_independent_of_findings=True,
                      batch_boundary='test_case_name+test_case_execution_id'),
    ))

    value.append(dict(
        id='V02-MULTI-CASE-EXECUTIONS',
        title='多个用例多 execution',
        adapter='formal_task',
        tags=['multiple_cases_multiple_executions', 'complete_denominator',
              'counts_independent_of_root_cause', 'identity'],
        product_path='create_run -> case_batches.source_batches -> case-receipts -> native reduce',
        negative_control='V01-VERSION-AB',
        sources=[
            source('target', 'target', 'scroll', 'e1',
                   [frame(31, 0, NORMAL, ['Scroll']), frame(32, NORMAL, JANK)]),
            source('target', 'target', 'scroll', 'e2', [frame(33, 0, 12_000_000, ['Scroll'])]),
            source('target', 'target', 'draw', 'e1', [frame(41, 0, JANK, ['Draw'])]),
            source('target', 'target', 'draw', 'e2',
                   [frame(42, 0, NORMAL, ['Draw']), frame(43, NORMAL, 60_000_000)]),
        ],
        expected=dict(counts_independent_of_findings=True,
                      batch_boundary='test_case_name+test_case_execution_id'),
    ))

    value.append(dict(
        id='V03-SAME-OPERATION',
        title='同操作跨 Trace',
        adapter='native_unit',
        tags=['same_operation_across_traces', 'identity', 'half_open_interval',
              'complete_denominator'],
        product_path=('native_unit.execute(_request) -> analysis_unit.cpp plan_comparisons -> '
                      'build_operation_inventory + plan_frame_matches'),
        negative_control='V03N-WRONG-OPERATION',
        sources=[
            source('target', 'target', 'open', 'e1', [frame(51, 0, JANK, ['BusinessPaint'])]),
            source('baseline', 'baseline', 'open', 'e1', [frame(901, 0, NORMAL, ['BusinessPaint'])]),
        ],
        operations=[operation('target', 'target', 'open', 'e1', 'open'),
                    operation('baseline', 'baseline', 'open', 'e1', 'open')],
        expected=dict(aligned_groups=1, max_formal_pairs=1,
                      baseline_reference_side='baseline'),
    ))

    value.append(dict(
        id='V03N-WRONG-OPERATION',
        title='不同操作身份不得强制配对（反例）',
        adapter='native_unit',
        tags=['same_operation_across_traces', 'identity'],
        product_path='plan_frame_matches group keyed by exact operation identity',
        negative_control='V03-SAME-OPERATION',
        sources=[
            source('target', 'target', 'open', 'e1', [frame(52, 0, JANK, ['BusinessPaint'])]),
            source('baseline', 'baseline', 'open', 'e1', [frame(902, 0, NORMAL, ['BusinessPaint'])]),
        ],
        operations=[operation('target', 'target', 'open', 'e1', 'open'),
                    operation('baseline', 'baseline', 'open', 'e1', 'close')],
        expected=dict(aligned_groups=0, max_formal_pairs=0),
    ))

    value.append(dict(
        id='V04-INSERTED-FRAME',
        title='目标插入正常帧不改变正式配对基数',
        adapter='native_unit',
        tags=['inserted_frame', 'half_open_interval', 'complete_denominator',
              'counts_independent_of_root_cause'],
        product_path='perfsage_ordered_pairs monotone one-to-one over the exact operation group',
        negative_control='V04N-MISSING-FRAME',
        sources=[
            source('target', 'target', 'insert', 'e1',
                   [frame(61, 0, JANK, ['BusinessPaint']),
                    frame(62, JANK, NORMAL, ['IdleBusiness']),
                    frame(63, JANK + NORMAL, JANK, ['BusinessPaint'])]),
            source('baseline', 'baseline', 'insert', 'e1',
                   [frame(903, 0, NORMAL, ['BusinessPaint']),
                    frame(904, 100_000_000, NORMAL, ['BusinessPaint'])]),
        ],
        expected=dict(max_formal_pairs=2, inserted_is_normal=True),
    ))

    value.append(dict(
        id='V04N-MISSING-FRAME',
        title='目标缺帧保留未匹配且不复用基线身份（反例）',
        adapter='native_unit',
        tags=['missing_frame', 'identity'],
        product_path='unmatched_evidence + baseline identity used at most once',
        negative_control='V04-INSERTED-FRAME',
        sources=[
            source('target', 'target', 'missing', 'e1',
                   [frame(71, 0, JANK, ['BusinessPaint']),
                    frame(72, 100_000_000, JANK, ['BusinessPaint'])]),
            source('baseline', 'baseline', 'missing', 'e1', [frame(905, 0, NORMAL, ['BusinessPaint'])]),
        ],
        expected=dict(max_formal_pairs=1, min_unmatched=1),
    ))

    value.append(dict(
        id='V05-AMBIGUOUS-BASELINE',
        title='歧义基线不得声称唯一对应',
        adapter='native_unit',
        tags=['ambiguous_correspondence', 'identity'],
        product_path='match_frame_population near_candidate_frame_keys/quality',
        negative_control='V03-SAME-OPERATION',
        sources=[
            source('target', 'target', 'ambig', 'e1', [frame(81, 0, JANK, ['BusinessPaint'])]),
            source('baseline', 'baseline', 'ambig', 'e1',
                   [frame(906, 0, NORMAL, ['BusinessPaint']),
                    frame(907, 40_000_000, 8_400_000, ['BusinessPaint'])]),
        ],
        expected=dict(max_formal_pairs=1, ambiguity_preserved=True),
    ))

    value.append(dict(
        id='V06-NORMAL-BASELINE-TARGET-ZERO',
        title='正常基线且目标0异常',
        adapter='native_unit',
        tags=['normal_baseline', 'target_zero_anomaly', 'complete_denominator',
              'half_open_interval', 'counts_independent_of_root_cause'],
        product_path='plan_frame_matches early exit no_target_jank_frames + inventory',
        negative_control='V04-INSERTED-FRAME',
        sources=[
            source('target', 'target', 'steady', 'e1',
                   [frame(91, 0, NORMAL, ['BusinessPaint']), frame(92, NORMAL, 9_000_000)]),
            source('baseline', 'baseline', 'steady', 'e1', [frame(908, 0, JANK, ['BusinessPaint'])]),
        ],
        expected=dict(target_jank_frames=0,
                      empty_correspondence_reason='no_target_jank_frames',
                      vacuous_all_target_janks_attempted=True,
                      no_fabricated_comparison=True),
    ))

    value.append(dict(
        id='V07-HISTORY-ZERO-AND-MISSING',
        title='基线0与缺测量不可比',
        adapter='formal_task',
        tags=['baseline_zero', 'missing_measurement_not_comparable', 'complete_denominator',
              'facts_and_unknown', 'target_ab_baseline_ab'],
        product_path=('create_run+analyze_run of a real prior version -> freeze_history result_refs -> '
                      'engine.analyze_run target version -> history_reduction_input -> native reduce'),
        negative_control='V06-NORMAL-BASELINE-TARGET-ZERO',
        sources=[
            source('target', 'target', 'history', 'e1', [frame(101, 0, NORMAL, ['Work'])],
                   run='baseline-v1'),
            source('target', 'target', 'history', 'e2', [frame(102, 0, JANK)], run='baseline-v1'),
            source('target', 'target', 'history', 'e1', [frame(111, 0, JANK, ['Work'])],
                   run='target-v2'),
            source('target', 'target', 'history', 'e2', [frame(112, 0, 50_000_000)],
                   run='target-v2'),
            source('baseline', 'baseline', 'history', 'e1', [frame(921, 0, NORMAL, ['Work'])],
                   run='target-v2'),
            source('baseline', 'baseline', 'history', 'e2', [frame(922, 0, 9_000_000)],
                   run='target-v2'),
        ],
        expected=dict(history_populations=2, history_frame_counts=[1, 1],
                      history_sample_count=1, zero_metric_not_normal=True,
                      no_ratio_for_zero_denominator=True),
    ))

    value.append(dict(
        id='V08-FAILED-CYCLE-MISSING-OPERATION-CLOCK',
        title='一个执行周期失败、缺操作与钟表对齐失败',
        adapter='formal_task',
        tags=['one_execution_cycle_failed', 'missing_operation', 'clock_alignment_failure',
              'missing_measurement_not_comparable', 'complete_denominator', 'facts_and_unknown'],
        product_path=('create_run (one registered baseline deleted before analysis) -> '
                      'partition_parse_sources excluded -> operation inventory operation_catalog_empty '
                      '-> clock_alignment wall_clock_anchor_missing'),
        negative_control='V03-SAME-OPERATION',
        sources=[
            source('target', 'target', 'cycle', 'e1', [frame(121, 0, JANK, ['Work'])], run='cycle-1'),
            source('baseline', 'baseline', 'cycle', 'e1', [frame(931, 0, NORMAL, ['Work'])], run='cycle-1'),
            source('target', 'target', 'cycle', 'e2', [frame(122, 0, 50_000_000, ['Work'])], run='cycle-2'),
            source('baseline', 'baseline', 'cycle', 'e2', [frame(932, 0, NORMAL, ['Work'])],
                   run='cycle-2', status='deleted_before_analysis'),
            source('target', 'target', 'cycle', 'e3', [frame(123, 0, JANK, ['Work'])], run='cycle-3'),
            source('baseline', 'baseline', 'cycle', 'e3', [frame(933, 0, NORMAL, ['Work'])], run='cycle-3'),
        ],
        operations=[operation('target', 'target', 'cycle', 'e1', 'open'),
                    operation('baseline', 'baseline', 'cycle', 'e1', 'open'),
                    operation('target', 'target', 'cycle', 'e3', 'open')],
        expected=dict(failed_cycle='cycle-2', excluded_sources=1,
                      surviving_cycles=['cycle-1', 'cycle-3'],
                      clock_status='wall_clock_anchor_missing',
                      missing_operation_source='baseline'),
    ))

    value.append(dict(
        id='V09-RECOVERY-DUPLICATE-ORDER',
        title='增量恢复、重复收据与输入顺序变化',
        adapter='formal_task',
        tags=['incremental_recovery', 'duplicate_receipts', 'input_order_change',
              'target_ab_baseline_ab'],
        product_path=('analyze_run(capture_case_receipt) -> native-unit-checkpoints -> '
                      'resume after raw deletion -> publish_derived_run staged receipts -> '
                      '_request_identity order semantics'),
        negative_control='V01-VERSION-AB',
        sources=[
            source('target', 'target', 'recover', 'e1', [frame(131, 0, JANK, ['Work'])], run='recover'),
            source('baseline', 'baseline', 'recover', 'e1', [frame(941, 0, NORMAL, ['Work'])], run='recover'),
            source('target', 'target', 'recover', 'e2', [frame(132, 0, NORMAL)], run='recover'),
            source('baseline', 'baseline', 'recover', 'e2', [frame(942, 0, 9_000_000)], run='recover'),
        ],
        expected=dict(duplicate_receipt_does_not_double_population=True,
                      reordered_sources_change_request_identity=True),
    ))

    return value


# --------------------------------------------------------------------------- #
# Emission
# --------------------------------------------------------------------------- #

def _stamp(value):
    seconds, nanos = divmod(value, 1_000_000_000)
    return '%d.%09d' % (seconds, nanos)


def trace_text(frames, *, app=APP, pid=PID):
    events = []

    def event(stamp, body):
        events.append((stamp, len(events), '%s-%d (%d) [000] .... %s: %s\n'
                       % (app, pid, pid, _stamp(stamp), body)))

    event(BASE_NS - 100_000_000,
          'sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> '
          'next_comm=%s next_pid=%d next_prio=120' % (app, pid))
    for frame in frames:
        start = BASE_NS + frame['offset']
        end = start + frame['duration']
        event(start, 'print: B|%d|Choreographer#doFrame %d' % (pid, frame['identity']))
        for index, marker in enumerate(frame['markers']):
            left = start + 1_000_000 + index * 1_000_000
            right = left + 500_000
            if right >= end:
                raise AssertionError('marker %r does not fit frame %r' % (marker, frame['identity']))
            event(left, 'print: B|%d|%s' % (pid, marker))
            event(right, 'print: E')
        event(end, 'print: E')
    last = BASE_NS + max(frame['offset'] + frame['duration'] for frame in frames)
    event(last + 10_000_000,
          'sched_switch: prev_comm=%s prev_pid=%d prev_prio=120 prev_state=S ==> '
          'next_comm=idle next_pid=0 next_prio=120' % (app, pid))
    return ''.join(row[2] for row in sorted(events))


def _counts(frames):
    normal = sum(1 for frame in frames if frame['duration'] <= THRESHOLD_NS)
    anomaly = sum(1 for frame in frames if frame['duration'] > THRESHOLD_NS)
    return dict(frames=len(frames), normal=normal, anomaly=anomaly, unknown=0)


def _adjacency(frames):
    ordered = sorted(frames, key=lambda row: (row['offset'], row['identity']))
    return sum(1 for previous, current in zip(ordered, ordered[1:])
               if previous['offset'] + previous['duration'] == current['offset'])


def build():
    """Return ``(files, suite)``; ``files`` maps relative path to text."""
    files = {}
    cases = []
    for scenario in scenarios():
        slug = scenario['id'].lower()
        sources, operations = [], []
        for item in scenario['sources']:
            parts = [slug]
            if item['run'] != 'main':
                parts.append(item['run'])
            parts.append('%s_%s' % (item['case'], item['execution']))
            parts.extend(['hitrace', item['name'] + '.ftrace'])
            relative = '/'.join(parts)
            files[relative] = trace_text(item['frames'])
            sources.append(dict(file=relative, side=item['side'], case=item['case'],
                                execution=item['execution'], status=item['status'],
                                run=item['run']))
        for item in scenario.get('operations') or []:
            operations.append(dict(item))
        target, baseline, adjacency = {}, {}, 0
        for item in scenario['sources']:
            bucket = _counts(item['frames'])
            aggregate = target if item['side'] == 'target' else baseline
            for key in ('frames', 'normal', 'anomaly', 'unknown'):
                aggregate[key] = aggregate.get(key, 0) + bucket[key]
            adjacency += _adjacency(item['frames'])
        expected = dict(scenario['expected'])
        expected.update(
            sources=len(scenario['sources']),
            sides={'target': sum(1 for item in scenario['sources'] if item['side'] == 'target'),
                   'baseline': sum(1 for item in scenario['sources'] if item['side'] == 'baseline')},
            target=target or dict(frames=0, normal=0, anomaly=0, unknown=0),
            baseline=baseline or dict(frames=0, normal=0, anomaly=0, unknown=0),
            adjacency=adjacency,
            case_identities=[[item['case'], item['execution']] for item in scenario['sources']],
        )
        if scenario['adapter'] == 'formal_task':
            expected['batches'] = len({(item['case'], item['execution'])
                                       for item in scenario['sources']})
        cases.append(dict(id=scenario['id'], title=scenario['title'], adapter=scenario['adapter'],
                          tags=scenario['tags'], product_path=scenario['product_path'],
                          negative_control=scenario['negative_control'], provenance=PROVENANCE,
                          sources=sources, operations=operations, expected=expected))
    suite = dict(schema=SCHEMA, suite_identity=SUITE_IDENTITY, owner='A16',
                 task='G02-VERSION-CASES', threshold_ms=THRESHOLD_MS,
                 threshold_ns=THRESHOLD_NS, provenance=PROVENANCE,
                 update_allowed=False, cases=cases)
    return files, suite


def write():
    files, suite = build()
    for relative, payload in sorted(files.items()):
        path = INPUTS / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(payload, encoding='utf-8')
    CASES.write_text(json.dumps(suite, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return files, suite


def check():
    files, suite = build()
    if CASES.read_text(encoding='utf-8') != json.dumps(suite, ensure_ascii=False, indent=2) + '\n':
        raise SystemExit('cases.json differs from the generator suite')
    for relative, payload in sorted(files.items()):
        path = INPUTS / relative
        if not path.is_file():
            raise SystemExit('missing generated input: ' + relative)
        if path.read_text(encoding='utf-8') != payload:
            raise SystemExit('generated input drifted: ' + relative)
    extras = {str(path.relative_to(INPUTS)).replace('\\', '/')
              for path in INPUTS.rglob('*') if path.is_file()} - set(files)
    if extras:
        raise SystemExit('unexpected input files: ' + ', '.join(sorted(extras)))
    return files, suite


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--write', action='store_true', help='regenerate inputs/ and cases.json')
    group.add_argument('--check', action='store_true', help='verify the frozen corpus is unchanged')
    group.add_argument('--seal', action='store_true',
                       help='write freeze.json and its seal anchor from the current tree')
    args = parser.parse_args(argv)
    if args.seal:
        import guard
        freeze = guard.seal()
        print(json.dumps({'sealed': True, 'files': len(freeze['files']),
                          'source_guard': len(freeze['source_guard']),
                          'sealed_receipts': len(freeze['sealed_receipts']),
                          'freeze_sha256': digest(guard.FREEZE)}, ensure_ascii=False))
        return 0
    if args.write:
        files, suite = write()
        print(json.dumps({'written': len(files), 'cases': len(suite['cases']),
                          'cases_sha256': digest(CASES)}, ensure_ascii=False))
        return 0
    files, suite = check()
    print(json.dumps({'checked': len(files), 'cases': len(suite['cases']),
                      'cases_sha256': digest(CASES)}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
