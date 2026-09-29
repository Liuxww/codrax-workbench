"""Locate observations within independent interaction and lifecycle intervals."""
from bisect import bisect_right
from collections import Counter, defaultdict
import math

from .diagnosis_orchestrator import _frame_key


def locate_frames(frames, events):
    """Inputs belong to one trial/operation. Never infer event ownership."""
    streams = defaultdict(list)
    diagnostics = Counter()
    for event in events:
        status = str(event.get('status', '')).lower()
        kind = str(event.get('type', '')).lower() if status == 'input' else status
        family = 'interaction' if kind in {'click', 'swipe', 'gesture'} else 'lifecycle' if kind in {'bind', 'start', 'resume', 'pause', 'stop'} else None
        if family is None:
            continue
        stamp = event.get('timestamp')
        if isinstance(stamp, bool) or not isinstance(stamp, (int, float)) or not math.isfinite(stamp):
            diagnostics['invalid_event_timestamp'] += 1
            continue
        if not event.get('thread_name'):
            diagnostics['event_owner_missing'] += 1
            continue
        streams[(str(event['thread_name']), family)].append((stamp, kind))
    indexed = {}
    for identity, values in streams.items():
        ordered = sorted(values)
        duplicates = Counter(t for t, _ in ordered)
        counts, anchors = Counter(), []
        for stamp, kind in ordered:
            counts[kind] += 1
            # Ambiguous boundaries are not used as evidence of lifecycle order.
            anchors.append(None if duplicates[stamp] > 1 else
                           dict(kind=kind, ordinal=counts[kind], start_time_us=stamp))
        diagnostics['ambiguous_event_timestamps'] += sum(n > 1 for n in duplicates.values())
        indexed[identity] = ([t for t, _ in ordered], anchors)
    locations = {}
    for row in frames:
        location = {}
        process = row.get('process_name')
        if not process:
            diagnostics['frame_owner_missing'] += 1
        else:
            for family in ('interaction', 'lifecycle'):
                times, anchors = indexed.get((str(process), family), ([], []))
                i = bisect_right(times, row['kernel_time']) - 1
                if i >= 0 and anchors[i] is not None:
                    location[family] = dict(anchors[i], end_time_us=times[i+1] if i+1 < len(times) else None)
        locations[_frame_key(row)] = location
    return locations, dict(diagnostics)
