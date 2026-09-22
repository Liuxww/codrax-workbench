"""Stable analysis identities; source frame numbers are never overwritten."""
from collections import defaultdict
import json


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
