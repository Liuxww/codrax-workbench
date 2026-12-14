"""Read-only audit of saved frame-card reports and frozen operation inputs.

Run with src on PYTHONPATH and an explicit native library. No Trace or model
requests. The output contains local observation IDs, not expert labels.
"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

from perfsage import native_unit
from perfsage.report_cause_identity import cause_cluster_key
from perfsage.vnext.operation_mechanism_summary import operation_mechanism_groups
from perfsage.vnext.problem_overview import displayed_frame_problem
from perfsage.vnext.result_store import ResultReader


def report_members(rows, overview):
    if overview.get('problem_aggregation_basis') != 'displayed_first_conclusion':
        raise ValueError('expected a displayed-first frame-card report')
    members = defaultdict(dict)
    observations = set()
    for row in rows:
        if row['metric_kind'] != 'jank' or not row['count']:
            continue
        identity = row['observation_id']
        if identity in observations:
            raise ValueError(f'duplicate jank observation {identity}')
        card = row['frame_card']
        cause = displayed_frame_problem(card)
        label = cause['label'] if cause else '原因待确认'
        key = cause_cluster_key(label)
        observations.add(identity)
        members[key][identity] = dict(side=row['side'], weight=row['count'],
                                      source=row['source_id'], operation=card.get('atom_scene_operation'),
                                      vsync=(card.get('target') or {}).get('vsync_id'))
    expected = {}
    for entry in overview['root_cause_distribution']:
        key = cause_cluster_key(entry['root_cause'])
        if key in expected:
            raise ValueError(f'duplicate published key {key}')
        expected[key] = (entry['affected_frames'], entry['baseline_count'])
    actual = {key: tuple(sum(m['weight'] for m in group.values() if m['side'] == side)
                         for side in ('target', 'baseline')) for key, group in members.items()}
    if actual != expected:
        raise ValueError(f'published and replayed distribution differ: {expected!r} vs {actual!r}')
    for i, side in enumerate(('target', 'baseline')):
        if sum(pair[i] for pair in actual.values()) != overview['version_comparison'][side+'_frame_count']:
            raise ValueError(f'{side} total differs from version comparison')
    return dict(members)


def operation_roster(rows):
    projected = operation_mechanism_groups(rows, [])
    roster = {}
    for group in projected['groups']:
        roster[group['ref']] = dict(
            mechanism=group['mechanism'], direction=group['direction'],
            level=group['evidence_level'], subject=group['subject'],
            frames={m['frame_ref']: sorted({e['observation_id'] for e in m['evidence']})
                    for m in group['frame_members']},
            unlocated=sorted(e['observation_id'] for e in group['unlocated_evidence']))
    return roster


def audit(run, inputs):
    build = native_unit.implementation_identity()
    reader = ResultReader(run/'analysis.json')
    meta = reader.read(('analysis_fingerprint', 'overview', 'sources'))
    members = report_members(reader.iter_findings(), meta['overview'])
    observations = {oid: item for group in members.values() for oid, item in group.items()}
    operations = {}
    covered = set()
    for path in inputs:
        with path.open(encoding='utf8') as stream:
            header = json.loads(next(stream))
            if header['analysis_fingerprint'] != meta['analysis_fingerprint']:
                raise ValueError(f'input is from a different analysis: {path}')
            op = header['operation']['operation_id']
            if op in operations:
                raise ValueError(f'duplicate operation {op}')
            rows = [row for row in map(json.loads, stream) if row['record_kind'] == 'frame']
        roster = operation_roster(rows)
        if roster != operation_roster(reversed(rows)):
            raise ValueError(f'mechanism membership changed under reversal: {op}')
        for row in rows:
            if row['metric_kind'] == 'jank' and row['count']:
                identity = row['observation_id']
                entry = observations.get(identity)
                if entry is None or (entry['source'], entry['side'], entry['weight']) != (
                        row['source_id'], row['side'], row['count']):
                    raise ValueError(f'operation observation outside report: {identity}')
                covered.add(identity)
        operations[op] = dict(groups=roster, counts=dict(Counter(g['direction'] for g in roster.values())),
                              reversal_equal=True)
    return dict(schema='problem-baseline-audit/1', build=build, fingerprint=meta['analysis_fingerprint'],
                sources=len(meta['sources']), report_members=members, operations=operations,
                outside_operation_inputs=sorted(observations.keys()-covered))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    parser.add_argument('--inputs', type=Path, nargs='+', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = audit(args.run, args.inputs)
    with args.output.open('x', encoding='utf8') as stream:
        json.dump(result, stream, ensure_ascii=False, sort_keys=True, indent=2)
    print('sources', result['sources'], 'visible groups', len(result['report_members']),
          'operations', len(result['operations']), 'outside inputs', len(result['outside_operation_inputs']))
