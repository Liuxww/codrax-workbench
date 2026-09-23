"""Reconstruct logical operations without losing source fragment identities."""
from collections import defaultdict
from .operation_types import infer_operation_type
import logging


def operation_key(row):
    return tuple(str(row[k]) for k in ('test_case_name','test_case_execution_id','operation_id'))


def deduplicate_operations(rows):
    retained = {}
    for row in rows:
        key = operation_key(row)
        if key not in retained:
            retained[key] = row
            continue
        fields = ('operation_name','operation_start_time_us','operation_duration_s','cur_page','next_page')
        conflicts = [f for f in fields if row.get(f) != retained[key].get(f)]
        if conflicts:
            logging.getLogger('perfsage.pipeline').warning(
                'stage=operation_catalog status=conflict action=keep_first identity=%s fields=%s first=%s duplicate=%s',
                key, conflicts, {f:retained[key].get(f) for f in conflicts}, {f:row.get(f) for f in conflicts})
    return list(retained.values())


def inherit_operation(row, operation):
    """Catalog is authoritative; frame/event facts and source ID stay intact."""
    for field in ('operation_name', 'operation_index', 'operation_type',
                  'cur_page', 'next_page', 'operation_start_time_us', 'operation_end_time_us', 'operation_duration_s'):
        row[field] = operation.get(field)
    return row


def _page(value):
    return None if value is None or isinstance(value, str) and not value.strip() else value


def _unresolved_name(name):
    value = str(name or '').strip().lower()
    return not value or value == 'xxx' or any(token in value for token in
        ('unknown', 'unmatched', '未知', '未匹配', '待调整'))


def canonical_operation_name(name):
    """Prefixes are source metadata; the final ampersand component names the operation."""
    return str(name or '').split('&')[-1].strip()


def _spans(rows):
    spans = sorted((r.get('source_operation_start_time_us', r['operation_start_time_us']),
                    r.get('source_operation_start_time_us', r['operation_start_time_us']) +
                    r.get('source_operation_duration_s', r['operation_duration_s']) * 1e6)
                   for r in rows)
    merged = []
    for start, end in spans:
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return merged


def normalize_operations(rows):
    """Repair the complete catalog before frames/events are loaded or filtered.

    All equal canonical names within an execution share one logical identity.
    Unresolved runs between equal known neighbors belong to that operation;
    different known neighbors remain distinct. Source intervals and IDs survive.
    """
    groups = defaultdict(list)
    for row in rows:
        original = dict(row)
        for field in ('operation_name', 'operation_index', 'operation_type', 'cur_page',
                      'next_page', 'operation_start_time_us', 'operation_duration_s'):
            original[field] = row.get('source_'+field, row.get(field))
        groups[(str(row['test_case_name']), str(row['test_case_execution_id']))].append(original)
    output = []
    for group in groups.values():
        ordered = sorted(group, key=lambda r: r['operation_start_time_us'])
        names = [canonical_operation_name(r['operation_name']) for r in ordered]
        start = 0
        while start < len(names):
            if not _unresolved_name(names[start]):
                start += 1
                continue
            end = start + 1
            while end < len(names) and _unresolved_name(names[end]):
                end += 1
            if start > 0 and end < len(names) and names[start-1] == names[end]:
                names[start:end] = [names[end]] * (end-start)
            start = end
        logical = defaultdict(list)
        for row, name in zip(ordered, names):
            logical[name].append(row)
        for ordinal, (name, fragments) in enumerate(logical.items(), 1):
            spans = _spans(fragments)
            duration = sum(b-a for a,b in spans)/1e6
            current_page = _page(fragments[0].get('cur_page'))
            next_page = _page(fragments[-1].get('next_page'))
            for row in fragments:
                row['source_operation_name'] = row['operation_name']
                row['source_operation_index'] = row.get('operation_index')
                row['source_operation_type'] = row.get('operation_type')
                row['source_cur_page'] = row.get('cur_page')
                row['source_next_page'] = row.get('next_page')
                row['source_operation_start_time_us'] = row['operation_start_time_us']
                row['source_operation_duration_s'] = row['operation_duration_s']
                row['operation_name'] = name
                row['operation_index'] = ordinal
                row['operation_type'] = infer_operation_type(row['operation_name'])
                row['cur_page'] = current_page
                row['next_page'] = next_page
                row['operation_start_time_us'] = spans[0][0]
                row['operation_end_time_us'] = spans[-1][1]
                row['operation_duration_s'] = duration
        output.extend(ordered)
    return output


def logical_operations(rows):
    """One engine record per logical operation, with union duration and segments."""
    groups = defaultdict(list)
    for row in rows:
        key = (row['test_case_name'], row['test_case_execution_id'], row['operation_index'])
        groups[key].append(row)
    for fragments in groups.values():
        result = dict(fragments[0])
        merged = _spans(fragments)
        result['operation_start_time_us'] = merged[0][0]
        result['operation_end_time_us'] = merged[-1][1]
        result['operation_duration_s'] = sum(b - a for a, b in merged) / 1e6
        result['operation_segments_us'] = merged
        result['source_operation_ids'] = [r['operation_id'] for r in fragments]
        yield result
