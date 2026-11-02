"""Public frame-list validation, independent of spreadsheet representation."""
from collections.abc import Mapping
from pathlib import Path

FIELDS = ('frame_id', 'start_ns', 'end_ns', 'thread_id')


def validate_target_frames(frames, target_root):
    if not isinstance(frames, (list, tuple)) or not frames:
        raise ValueError('target_frames must be a nonempty list or tuple of frame dictionaries')
    root = Path(target_root).resolve()
    result, seen = [], set()
    for index, row in enumerate(frames):
        label = 'target_frames[%d]' % index
        if not isinstance(row, Mapping):
            raise ValueError(label + ': expected frame dictionary')
        locator = row.get('trace_path')
        if not isinstance(locator, (str, Path)) or not str(locator).strip():
            raise ValueError(label + ': trace_path is required')
        trace = Path(locator)
        trace = (trace if trace.is_absolute() else root / trace).resolve()
        if not trace.is_relative_to(root):
            raise ValueError(label + ': Trace escapes target root')
        if not trace.is_file():
            raise FileNotFoundError(label + ': Trace not found: ' + str(trace))
        normalized = dict(trace_path=str(trace))
        for field in FIELDS:
            value = row.get(field)
            if type(value) is not int or not 0 <= value <= 2**63 - 1:
                raise ValueError(label + ' ' + field + ': expected nonnegative int64 integer')
            normalized[field] = value
        if normalized['end_ns'] <= normalized['start_ns']:
            raise ValueError(label + ': expected start_ns < end_ns')
        key = (str(trace), normalized['frame_id'])
        if key in seen:
            raise ValueError(label + ': duplicate Trace + frame ID')
        seen.add(key)
        result.append(normalized)
    return result
