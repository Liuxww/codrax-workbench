"""Read-only comparison of saved investigations at an explicit scope."""
from collections import Counter
from pathlib import Path
import json

from .importer import digest
from .contracts import validate_comparison_context
from .summary_investigation_json import read_investigation, root_proves_frame_cause


SCHEMA = 'perfsage-contract-evaluation/1'


def _identity(scope):
    required = ('source_id', 'source_version', 'platform', 'thread_id', 'start_ns', 'end_ns')
    for key in required[:3]:
        if not isinstance(scope.get(key), str) or not scope[key].strip():
            raise ValueError(f'{key}: expected a non-empty string')
    for key in required[3:]:
        if type(scope.get(key)) is not int:
            raise ValueError(f'{key}: expected integer')
    if scope['thread_id'] <= 0 or not 0 <= scope['start_ns'] < scope['end_ns']:
        raise ValueError('scope: expected positive thread and non-empty half-open range')
    return tuple(scope[key] for key in required)


def _agent_result(arm, path):
    scope = arm['scope']
    attachment = Path(arm['attachment'])
    clip = dict(side='target', path=str(attachment), source_id=scope['source_id'],
                export_start_ns=arm['coverage']['start_ns'], export_end_ns=arm['coverage']['end_ns'])
    result = read_investigation(path, [clip])
    record = dict(target_frame=scope, investigation_target_ids=[arm['observation_id']])
    output = dict(status=result['status'], assessment_status=result.get('assessment_status'),
                  reason_code=result['reason_code'], roots=result['roots'],
                  frame_proven_findings=sum(root_proves_frame_cause(record, root) for root in result['roots']))
    if arm.get('frame_request'):
        from .workbench_frame_handoff import bind_final_output

        try:
            handoff = json.loads(Path(arm['frame_request']).read_text('utf-8-sig'))
            target = handoff['target']
            if (Path(target['path']).resolve() != attachment.resolve()
                    or target['source_id'] != scope['source_id'] or target['source_version'] != scope['source_version']
                    or target['platform'] != scope['platform'] or target['coverage'] != arm['coverage']
                    or target['frame']['tid'] != scope['thread_id']
                    or any(target['frame'][key] != scope[key] for key in ('start_ns', 'end_ns'))):
                raise ValueError('frame request does not bind the evaluation target')
            bind_final_output(dict(investigation_json_path=str(path), investigation_json=output),
                              handoff, arm['observation_id'], allow_partial=True)
        except (AttributeError, KeyError, OSError, TypeError, ValueError) as error:
            output.update(frame_binding_error=str(error), frame_proven_findings=0)
        else:
            output['measured_paired_deltas'] = measured_paired_deltas(output['workbench_frame'])
    return output


def measured_paired_deltas(frame):
    """Only matched, measured pairs can support a measured difference."""
    if (frame.get('comparison_status') != 'attribution_allowed'
            or frame['selection']['selection_grade'] != 'matched'):
        return {}
    return {name: delta for name, delta in (frame.get('deltas') or {}).items()
            if delta['baseline_status'] in ('measured', 'measured_zero')}


def _read_arm(arm, *, agent):
    _identity(arm['scope'])
    coverage = arm['coverage']
    if (type(coverage['start_ns']) is not int or type(coverage['end_ns']) is not int
            or not 0 <= coverage['start_ns'] <= arm['scope']['start_ns']
            < arm['scope']['end_ns'] <= coverage['end_ns']):
        raise ValueError('coverage must contain the requested scope')
    artifact = Path(arm['artifact']) if arm.get('artifact') else None
    actual = digest(Path(arm['attachment'])) if arm.get('attachment') else None
    if arm.get('attachment_digest') and actual != arm['attachment_digest']:
        raise ValueError('actual attachment digest differs from the recorded digest')
    if not agent and actual is not None and actual != arm['scope']['source_version']:
        raise ValueError('saved native analysis source differs from the supplied attachment')
    output = dict(scope=arm['scope'], coverage=coverage, attachment_digest=actual,
                  assistance=arm['assistance'], run_status=arm['run_status'],
                  producer=arm.get('producer'), artifact=str(artifact) if artifact else None,
                  artifact_digest=digest(artifact) if artifact else None,
                  result=None)
    if arm['run_status'] == 'completed':
        if artifact is None:
            raise ValueError('completed arm requires a result artifact')
        if agent:
            output['result'] = _agent_result(arm, artifact)
        else:
            data = json.loads(artifact.read_text('utf-8-sig'))
            row = next(item for item in data['findings'] if item['observation_id'] == arm['observation_id'])
            scope = arm['scope']
            if any(row.get(key) != scope[key] for key in ('source_id', 'thread_id', 'start_ns', 'end_ns')):
                raise ValueError('saved workbench observation differs from the requested scope')
            if row.get('completion_source_sha256') != scope['source_version']:
                raise ValueError('saved workbench observation lacks the requested source digest')
            roots = row.get('conclusions')
            if roots is None:
                roots = row['frame_card']['target']['analysis_results']
            output['result'] = dict(status='available', roots=roots)
    return output


def evaluate_case(case):
    """A matched input is eligible for A/B; claims still require independent evidence."""
    workbench = _read_arm(case['workbench'], agent=False)
    agent = _read_arm(case['agent'], agent=True)
    reasons = []
    if _identity(workbench['scope']) != _identity(agent['scope']):
        reasons.append('source_or_scope_mismatch')
    if workbench['coverage'] != agent['coverage']:
        reasons.append('coverage_mismatch')
    if not workbench['attachment_digest'] or workbench['attachment_digest'] != agent['attachment_digest']:
        reasons.append('attachment_identity_unverified')
    if any(arm['assistance'] != 'blind' for arm in (workbench, agent)):
        reasons.append('assisted_or_unknown_input')
    return dict(case_id=case['case_id'], execution_id=case.get('execution_id'),
                scenario_id=case.get('scenario_id'), comparison_eligible=not reasons,
                exclusion_reasons=reasons, workbench=workbench, agent=agent)


def evaluate_cases(cases):
    results = [evaluate_case(case) for case in cases]
    if len({row['case_id'] for row in results}) != len(results):
        raise ValueError('case_id must be unique')
    return dict(schema=SCHEMA, cases=results, requested_cases=len(results),
                comparable_cases=sum(row['comparison_eligible'] for row in results),
                completed_cases={arm: sum(row[arm]['run_status'] == 'completed' for row in results)
                                 for arm in ('workbench', 'agent')},
                run_status_counts={arm: dict(Counter(row[arm]['run_status'] for row in results))
                                   for arm in ('workbench', 'agent')})


def rollup_reviewed_cases(results, reviews, comparison_context=None):
    """Count reviewed frame causes once, even when both paths found them."""
    by_case = {row['case_id']: row for row in results['cases']}
    groups = {}
    for review in reviews:
        if review['status'] != 'supported':
            continue
        case = by_case[review['case_id']]
        arm = case[review['arm']]
        if arm['run_status'] != 'completed' or arm['result']['status'] != 'available':
            raise ValueError('a supported review requires an available result')
        if not review['evidence_refs']:
            raise ValueError('a supported review requires evidence references')
        if type(review['finding_index']) is not int or not 0 <= review['finding_index'] < len(arm['result']['roots']):
            raise ValueError('review finding_index is outside the saved result')
        scope = arm['scope']
        frame = _identity(scope)
        key = (review['category'], review.get('problem_id'))
        group = groups.setdefault(key, dict(frames={}, executions=set(), scenarios=set()))
        intervals = group['frames'].setdefault(frame, [])
        if case['execution_id'] is not None:
            group['executions'].add(case['execution_id'])
        if case['scenario_id'] is not None:
            group['scenarios'].add(case['scenario_id'])
        # Only independently reviewed wall-time segments for the target thread
        # are additive. Original estimates and cumulative CPU time stay on
        # the raw result and have no entry here.
        for segment in review.get('attributed_intervals_ns', ()):
            lo, hi = segment['start_ns'], segment['end_ns']
            if type(lo) is not int or type(hi) is not int or not scope['start_ns'] <= lo < hi <= scope['end_ns']:
                raise ValueError('review interval is outside the frame scope')
            intervals.append((lo, hi))

    output = []
    for (category, problem_id), group in groups.items():
        total, measured = 0, 0
        for intervals in group['frames'].values():
            if intervals:
                measured += 1
                end = -1
                for lo, hi in sorted(intervals):
                    total += max(0, hi - max(lo, end))
                    end = max(end, hi)
        output.append(dict(category=category, problem_id=problem_id, frame_count=len(group['frames']),
                           execution_count=len(group['executions']), scenario_count=len(group['scenarios']),
                           measured_frame_count=measured, attributed_ns=total if measured else None))
    return dict(groups=output, comparison_context=validate_comparison_context(comparison_context))


def audit_report_counts(analysis, report_html=None):
    """Check published operation counts against their frame ledgers and version totals."""
    overview = analysis['overview']
    comparison = overview['operation_comparison']
    version = overview['version_comparison']
    if not comparison.get('count_comparison_available'):
        return dict(status='insufficient', reason='operation_count_comparison_unavailable')
    seen = set()
    operations = []
    totals = dict(target=0, baseline=0)
    for row in comparison['rows']:
        ledger = (row.get('operation_evidence') or {}).get('comparison_ledger') or {}
        raw = ledger.get('raw')
        counts = dict(target=0, baseline=0)
        errors = []
        for frame in ledger.get('frames', ()):
            if not frame['jank']:
                continue
            identity = (frame['side'], frame['source_id'], frame['thread_id'], frame['start_ns'], frame['end_ns'])
            if identity in seen:
                errors.append('duplicate_physical_frame')
                continue
            seen.add(identity)
            counts[frame['side']] += frame['jank']
        reported = {side: row[f'{side}_count'] for side in counts}
        if counts != reported or counts != raw:
            errors.append('operation_count_mismatch')
        if row.get('frame_count_delta') != reported['target'] - reported['baseline']:
            errors.append('operation_delta_mismatch')
        for side in totals:
            totals[side] += counts[side]
        operations.append(dict(operation=row['atom_scene_operation'], measured=counts, reported=reported,
                               comparable=ledger.get('comparable'), errors=list(dict.fromkeys(errors))))
    counted = dict(target_frame_count=totals['target'], baseline_frame_count=totals['baseline'],
                   frame_count_delta=totals['target'] - totals['baseline'])
    version_errors = [key for key, value in counted.items() if version.get(key) != value]
    result = dict(status='different' if version_errors or any(row['errors'] for row in operations) else 'consistent',
                  operations=operations, version=counted, version_errors=version_errors)
    if report_html is not None:
        marker = '<script>const REPORT_DATA = '
        _, found, data = report_html.partition(marker)
        if not found:
            raise ValueError('published report does not contain the REPORT_DATA payload')
        published, _ = json.JSONDecoder().raw_decode(data)
        published_counts = audit_report_counts(published)
        result['published_html_status'] = (
            'consistent' if published_counts['status'] == 'consistent'
            and published_counts['version'] == counted and published_counts['operations'] == operations
            else 'different')
        if result['published_html_status'] == 'different':
            result['status'] = 'different'
    return result


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text('utf-8-sig'))
    if manifest.get('schema') != SCHEMA:
        parser.error(f'manifest schema must be {SCHEMA}')
    results = evaluate_cases(manifest.get('cases', []))
    if 'replay' in manifest:
        from .contract_replay import replay_trace

        replay = manifest['replay']
        results['trace_replays'] = [
            replay_trace(case, replay['agent'], Path(replay['output_dir']) / str(index),
                         timeout=replay.get('timeout_seconds', 120))
            for index, case in enumerate(replay['cases'], 1)
        ]
    if 'report_analysis' in manifest:
        analysis = json.loads(Path(manifest['report_analysis']).read_text('utf-8-sig'))
        html = Path(manifest['report_html']).read_text('utf-8-sig') if 'report_html' in manifest else None
        results['report_counts'] = audit_report_counts(analysis, html)
    if 'reviews' in manifest:
        results['reviewed_rollup'] = rollup_reviewed_cases(results, manifest['reviews'],
                                                          manifest.get('comparison_context'))
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
