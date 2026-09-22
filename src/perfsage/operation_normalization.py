"""Reconstruct logical operations without losing source fragment identities."""
from collections import defaultdict


def normalize_operations(rows):
    """Per execution, absorb fragments between the first and last equal name.

    The earliest unconsumed operation owns the interval; enclosed names do not
    start competing intervals. Input order breaks equal-timestamp ties.
    """
    groups = defaultdict(list)
    for row in rows:
        groups[(row['test_case_name'], row['test_case_execution_id'])].append(dict(row))
    output = []
    for group in groups.values():
        ordered = sorted(group, key=lambda r: r['operation_start_time_us'])
        last = {r['operation_name']: i for i, r in enumerate(ordered)}
        start, ordinal = 0, 1
        while start < len(ordered):
            anchor = ordered[start]
            end = last[anchor['operation_name']]
            for row in ordered[start:end + 1]:
                row['source_operation_name'] = row['operation_name']
                row['source_operation_index'] = row.get('operation_index')
                row['operation_name'] = anchor['operation_name']
                row['operation_index'] = ordinal
                output.append(row)
            start, ordinal = end + 1, ordinal + 1
    return output


def logical_operations(rows):
    """One engine record per logical operation, with union duration and segments."""
    groups = defaultdict(list)
    for row in rows:
        key = (row['test_case_name'], row['test_case_execution_id'], row['operation_index'])
        groups[key].append(row)
    for fragments in groups.values():
        result = dict(fragments[0])
        spans = sorted((r['operation_start_time_us'],
                        r['operation_start_time_us'] + r['operation_duration_s'] * 1e6)
                       for r in fragments)
        merged = []
        for start, end in spans:
            if merged and start <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([start, end])
        result['operation_start_time_us'] = spans[0][0]
        result['operation_duration_s'] = sum(b - a for a, b in merged) / 1e6
        result['operation_segments_us'] = merged
        result['source_operation_ids'] = [r['operation_id'] for r in fragments]
        yield result
