"""Compare admitted catalogue ordinals, independently of native frame binding."""
from collections import defaultdict
import os
from pathlib import Path

from .case_identity import from_source


def operation_execution_coverage(sources, scopes):
    """Inventory each execution once, using only indices observed in the same case."""
    directories = {}
    def directory(value):
        if not value:
            return ''
        key = str(value)
        if key not in directories:
            directories[key] = os.path.normcase(str(Path(key).resolve()))
        return directories[key]

    catalog = defaultdict(lambda: defaultdict(set))
    for row in scopes:
        if not row.get('operation_name') or row.get('_unresolved_source'):
            continue
        key = (row.get('side'), directory(row.get('data_directory')),
               str(row.get('test_case_name') or '').strip(),
               str(row.get('test_case_execution_id') or row.get('execution_id') or '').strip())
        catalog[key][row.get('source_id')].add(row.get('operation_index'))

    known, unknown, with_files = defaultdict(set), set(), set()
    for source in sources:
        identity = from_source(source)
        if not identity and not source.get('business_identity_required') and source.get('test_case_name') and source.get('test_case_execution_id'):
            identity = source
        root = directory(source.get('data_directory'))
        selection = source.get('selection_id') or (source.get('acquisition_group') or {}).get('selection_id')
        if not identity:
            unknown.add((selection, source.get('side'), root, source.get('source_id')))
            continue
        key = (selection, source.get('side'), root, identity['test_case_name'], str(identity['test_case_execution_id']))
        known[key].add(source['source_id'])
        if source.get('operation_files'):
            with_files.add(key)

    executions, missing, by_side = [], [], {}
    observed = defaultdict(set)
    for key, ids in known.items():
        selection, side, root, case, execution = key
        counts = by_side.setdefault(side, dict(executions=0, with_operation_files=0, with_operation_catalog=0))
        counts['executions'] += 1
        counts['with_operation_files'] += int(key in with_files)
        item = dict(side=side, test_case_name=case, test_case_execution_id=execution)
        if selection is not None:
            item['selection_id'] = selection
        records = catalog[side, root, case, execution]
        indices = set(records.get(None, ()))
        for sid in ids:
            indices.update(records.get(sid, ()))
        if indices:
            counts['with_operation_catalog'] += 1
            status = 'unknown' if None in indices else 'complete'
        else:
            missing.append(item)
            status = 'missing_catalog'
        indices.discard(None)
        observed[case].update(indices)
        executions.append(dict(item, source_ids=sorted(ids), operation_indices=sorted(indices), index_status=status))

    partial = False
    for item in executions:
        reference = observed[item['test_case_name']]
        item['reference_count'] = len(reference)
        ranges = item['missing_ranges'] = []
        if item['index_status'] == 'unknown':
            continue
        for index in sorted(reference.difference(item['operation_indices'])):
            if ranges and ranges[-1][1] + 1 == index:
                ranges[-1][1] = index
            else:
                ranges.append([index, index])
        if ranges and item['index_status'] == 'complete':
            item['index_status'] = 'partial'
            partial = True

    covered = len(known) - len(missing)
    status = ('complete' if known and not missing and not unknown and not partial else
              'partial' if covered else 'unavailable' if known else 'unknown')
    return dict(status=status, known_case_executions=len(known), with_operation_catalog=covered,
                missing_case_executions=missing, operation_index_coverage=executions,
                unidentified_sources=len(unknown), frame_alignment='not_checked', by_side=by_side)


def execution_lookup(coverage):
    return {(item['side'], sid): item for item in coverage.get('operation_index_coverage', ())
            for sid in item['source_ids']}


def unbound_operation(row, item):
    scope = row.get('scope') or {}
    detail = dict(side=row['side'], execution_id=scope.get('test_case_execution_id'),
                  reason=scope.get('operation_binding_reason'))
    if item:
        detail.update(execution_id=item['test_case_execution_id'], index_status=item['index_status'],
                      index_count=len(item['operation_indices']), reference_count=item['reference_count'],
                      missing_ranges=item['missing_ranges'])
        if 'selection_id' in item:
            detail['selection_id'] = item['selection_id']
    return detail
