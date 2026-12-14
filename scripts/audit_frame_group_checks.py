"""Replay a saved single-version dispatch plan locally. Never export clips or start an Agent."""
import argparse
from collections import Counter
import json
from math import comb
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from perfsage.vnext.frame_problem_index import (
    bound_receipt, problem_record, project_index, representative_targets, single_version_checks, verified_seed,
)
from perfsage.vnext.operation_agent_summary import _prepare
from perfsage.vnext.result_store import ResultReader
from perfsage.vnext.single_version_summary import eligible, selected_operation_keys
from perfsage.vnext.summary_framewise import FramewisePlan
from perfsage.vnext.summary_investigation_json import root_proves_frame_cause
from perfsage.vnext.summary_trace_intervals import plan_interval_groups
from perfsage.vnext.trace_frame_analysis import allows_group_checks, frame_groups, investigation_manifest
from perfsage.vnext.workbench_frame_handoff import _anchor, _contains


def label_metrics(issues, labels, targets):
    """Count labelled pairs without enumerating the quadratic set of pairs."""
    if labels is None:
        return None
    if not isinstance(labels, dict) or labels.keys() - targets or not all(
            isinstance(label, str) and label.strip() for label in labels.values()):
        raise ValueError('labels must map known target observations to nonempty reference groups')
    predicted = {}
    for issue in issues:
        for oid in labels.keys() & set(issue['members']):
            if oid in predicted:
                raise ValueError('one reference label cannot score overlapping issues: '+oid)
            predicted[oid] = issue['id']
    def pairs(values):
        return sum(comb(n, 2) for n in Counter(values).values())
    actual = pairs(labels.values())
    grouped = pairs(predicted.values())
    both = pairs((labels[oid], group) for oid, group in predicted.items())
    return dict(labelled=len(labels), assigned=len(predicted), reference_pairs=actual, grouped_pairs=grouped,
                false_merges=grouped-both, missed_pairs=actual-both,
                false_merge_rate=(grouped-both)/grouped if grouped else None,
                missed_pair_rate=(actual-both)/actual if actual else None)


def audit(manifest, result, scratch, labels=None):
    if not eligible(manifest, result) or manifest['config'].get('analysis_intensity', 'medium') != 'medium':
        raise ValueError('expected a medium single-version frame-card run')
    manifest = investigation_manifest(manifest,result)
    overview = result['overview']
    groups = frame_groups(result, operation_keys=selected_operation_keys(overview, manifest['config']))
    targets = {oid for group in groups for oid in group['target_ids']}
    # Build the index over all observations, just like publication, before filtering operations.
    records = []
    split_calls = []
    for row in result['findings'].summary_records():
        if row['metric_kind']!='jank' or row['count']<=0:
            continue
        records.append(problem_record(row))
        if row['observation_id'] not in targets:
            continue
        for cause in row['frame_card']['target'].get('analysis_results') or ():
            detail = cause.get('function_detail') or {}
            refs = detail.get('source_call_refs') or ()
            if refs and detail.get('calls') == len({ref['source_call_id'] for ref in refs}) < len(refs):
                split_calls.append(dict(observation_id=row['observation_id'], function=detail['name'],
                                        calls=detail['calls'], fragments=len(refs)))
    index = project_index(records, manifest, lambda:False)
    if index != project_index(list(reversed(records)), manifest, lambda:False):
        raise ValueError('native index changed under reversal')
    if 'frame_problem_index' in result and result['frame_problem_index'] != index:
        raise ValueError('recomputed index differs from published index')
    current = dict(result, frame_problem_index=index)
    representatives = representative_targets(current)
    checks = single_version_checks(manifest, current)
    operations = [{k:v for k,v in group.items() if k not in ('target_ids','target_frames')} for group in groups]
    paths = _prepare(SimpleNamespace(manifest=manifest), result, operations, lambda:None, root=scratch)
    saved = {}
    for group in (overview.get('trace_frame_analysis') or {}).get('groups', ()):
        for frame in group['agent_analysis']['frame_comparisons']:
            saved[frame['target_observation_id']] = frame
    counts = Counter()
    for r in records:
        if r['observation_id'] not in targets:
            continue
        causes = r['causes']
        functions = [c for c in causes if c.get('root_cause_id')=='function_load']
        if functions:
            counts['with_function_load'] += 1
            if len(causes)==1:
                counts['sole_function_load'] += 1
            if any((c.get('function_detail') or {}).get('measured_call_path') for c in functions):
                counts['with_measured_path'] += 1
    errors, held, omitted = {}, [], []
    planned = ready_count = verified = compared = 0
    anchors = Counter()
    for group, operation in zip(groups, operations):
        plan = FramewisePlan(scratch, manifest, operation, paths[operation['operation_id']][0], [])
        plan.targets = group['target_ids']
        plan.use_native_matching(persist=False)
        plan.representative_targets = representatives
        if allows_group_checks(operation):
            plan.group_checks = checks
        requests, failed = plan_interval_groups(plan._interval_inputs(), plan.targets)
        for request in requests:
            anchor = _anchor(plan.rows[request['target_ids'][0]])
            anchors['missing' if not anchor else
                    'contained' if _contains(request['windows'][0], anchor) else 'outside'] += 1
        errors.update(failed)
        by_id = {item['target_ids'][0]:item['id'] for item in requests}
        planned += len(requests)
        ready, waiting = plan.partition_group_requests(requests, plan.targets)
        ready_count += len(ready)
        for seed, members in waiting.items():
            check = checks[members[0]['target_ids'][0]][0]
            target = plan.frame(seed)
            record = saved.get(seed, {})
            receipt = None
            if seed in by_id and record.get('investigation_id') == by_id[seed]:
                receipt = verified_seed(record, check, target, plan.sources[target['source_id']])
            ids = [request['target_ids'][0] for request in members]
            held.append(dict(group_id=check['group_id'], operation=operation['operation_id'],
                             seed=seed, members=ids, verified=bool(receipt)))
            if not receipt:
                continue
            verified += len(ids)
            for oid in ids:
                independent = saved.get(oid, {})
                member = plan.frame(oid)
                if independent.get('investigation_id')!=by_id[oid] or not bound_receipt(
                        independent, member, plan.sources[member['source_id']]):
                    continue
                roots = (independent.get('investigation_json') or {}).get('roots') or ()
                proven = [r for r in roots if root_proves_frame_cause(independent, r)]
                if not proven:
                    continue
                compared += 1
                for root in proven:
                    if root['mechanism']!='phase_high_load' or root.get('phase_name')!=check['function']:
                        omitted.append(dict(observation_id=oid, mechanism=root['mechanism'], phase=root.get('phase_name')))
    if planned+len(errors)!=len(targets) or planned-ready_count!=sum(len(g['members']) for g in held):
        raise ValueError('dispatch accounting diverged')
    return dict(schema='frame-group-audit/1', mode='offline_replay', fingerprint=result['analysis_fingerprint'],
                sources=len(manifest['sources']), observations=len(records),
                selected_operations=len(groups), selected_targets=len(targets),
                function_coverage={k:counts[k] for k in ('with_function_load','sole_function_load','with_measured_path')},
                fragmented_call_refs=split_calls, frame_anchor_coverage=dict(anchors),
                mechanism_groups=len(index['groups']), path_groups=len(index['issues']), reversal_equal=True,
                eligible_in_selection=len(checks.keys() & targets), planning_errors=errors,
                independent_requests=planned, initially_ready=ready_count, deferred=held,
                verified_members=verified, replay_requests=planned-verified, actual_agent_calls=None,
                proven_member_comparisons=compared, other_proven_causes=omitted,
                other_cause_frame_rate=len({r['observation_id'] for r in omitted})/compared if compared else None,
                label_metrics=label_metrics(index['issues'],labels,targets))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--labels', type=Path)
    args = parser.parse_args()
    manifest = json.loads((args.run/'import.json').read_bytes())
    reader = ResultReader(args.run/'analysis.json')
    result = reader.read(('analysis_fingerprint','overview','frame_card_schema','kind','report_layout',
                          'sources','status','coverage','frame_problem_index'))
    result['findings'] = SimpleNamespace(summary_records=reader.iter_findings)
    labels = json.loads(args.labels.read_bytes()) if args.labels else None
    with TemporaryDirectory(dir=args.output.parent) as scratch:
        report = audit(manifest, result, Path(scratch), labels)
    with args.output.open('x', encoding='utf8') as stream:
        json.dump(report, stream, ensure_ascii=False, sort_keys=True, indent=2)


if __name__=='__main__':
    main()
