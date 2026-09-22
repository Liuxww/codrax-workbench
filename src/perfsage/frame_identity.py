"""Stable analysis identities; source frame numbers are never overwritten."""
from collections import defaultdict
import json
from bisect import bisect_left, bisect_right


def locator(row):
    def scalar(value):
        if isinstance(value, (int, float)) and value == int(value):
            return str(int(value))
        return str(value)
    return tuple(scalar(row[k]) for k in ('trace_id','thread_id','frame_start_time_us'))


def assign_frame_identities(frames, jank):
    groups = defaultdict(set)
    reserved = {str(r['frame_id']) for r in frames + jank}
    for row in frames + jank:
        groups[(str(row['trace_id']),str(row['frame_id']))].add(locator(row))
    for row in frames + jank:
        raw = str(row['frame_id'])
        ambiguous = raw in ('-1', '-1.0') or len(groups[(str(row['trace_id']),raw)]) > 1
        key = raw
        if ambiguous:
            key = '@frame:' + json.dumps(locator(row), ensure_ascii=True, separators=(',',':'))
            while key in reserved:
                key = '@' + key
        row['analysis_frame_id'] = key
        row['frame_identity_requires_locator'] = ambiguous


def frame_key(row):
    return str(row['trace_id']), str(row.get('analysis_frame_id',row['frame_id']))


def match_jank_frames(frames, jank, tolerance_us=1_000_000):
    """Same source trace/number, closest time first, one-to-one within tolerance.

    Table-specific timestamps and thread IDs are not required to be identical.
    Return full-table positions indexed by jank-table position.
    """
    groups = defaultdict(list)
    for index, row in enumerate(frames):
        groups[(str(row['trace_id']), str(row['frame_id']))].append(
            (row['frame_start_time_us'], index))
    for values in groups.values():
        values.sort()
    times = {key: [time for time, _ in values] for key, values in groups.items()}
    edges = []
    for index, row in enumerate(jank):
        key = str(row['trace_id']), str(row['frame_id'])
        values = groups.get(key, [])
        stamps = times.get(key, [])
        time = row['frame_start_time_us']
        left = bisect_left(stamps, time - tolerance_us)
        right = bisect_right(stamps, time + tolerance_us)
        edges.extend((abs(time - stamp), index, full) for stamp, full in values[left:right])
    matched, used = {}, set()
    for _, index, full in sorted(edges):
        if index not in matched and full not in used:
            matched[index] = full
            used.add(full)
    return matched
