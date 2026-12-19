"""Trace clock anchors and microsecond precision in the legacy ns schema."""
from decimal import Decimal
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re

_BEIJING = timezone(timedelta(hours=8))
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_CAPTURE = re.compile(r'(?<!\d)(\d{14})(?!\d)')
_REALTIME = re.compile(r'\brealtime_ts\s*=\s*(\d+)(?=\s|$)')
_MARKER_EVENTS = ('print', 'trace_marker', 'tracing_mark_write',
                  'tracing_mark_write_xacct', 'xacct_tracing_mark_write')
UNIX_MIN_US = 946684800000000
CLOCK_ALIGNMENT_VERSION = 'filename-first-event/3'


def microsecond_ns(ns):
    """Truncate an observed timestamp, preserving negative sentinels."""
    return ns // 1000 * 1000 if ns >= 0 else ns


def measurement_ns(value, scale=1_000_000):
    """Convert a decimal measurement to whole microseconds encoded in ns."""
    number = Decimal(str(value)) * scale
    if not number.is_finite():
        raise ValueError('non-finite producer measurement')
    result = int(number / 1000) * 1000
    if not -(2**63) < result < 2**63:
        raise ValueError('measurement exceeds native integer range')
    return result


def filename_capture_time(path):
    """Beijing capture second: legacy pre-@ date or .ftrace _YYYYmmddHHMMSS_."""
    name = str(path).replace('\\', '/').rsplit('/', 1)[-1]
    prefix, separator, _ = name.partition('@')
    origin = 'filename_before_at'
    if not separator:
        if Path(name).suffix.lower() != '.ftrace':
            return None
        prefix = Path(name).stem
        origin = 'filename_underscore'
    matches = _CAPTURE.findall(prefix)
    if len(matches) != 1:
        return None
    if not separator and '_'+matches[0]+'_' not in prefix:
        return None
    try:
        value = datetime.strptime(matches[0], '%Y%m%d%H%M%S').replace(tzinfo=_BEIJING)
    except ValueError:
        return None
    delta = value - _EPOCH
    return dict(capture_start_unix_us=(delta.days * 86400 + delta.seconds) * 1000000,
                timezone='Asia/Shanghai', precision_us=1000000, origin=origin)


def realtime_sync_point(timestamp_ns, body):
    """HiTrace realtime_ts is Unix milliseconds, paired with this event's clock."""
    values = _REALTIME.findall(body)
    if len(values) != 1 or len(re.findall(r'\brealtime_ts\s*=',body)) != 1:
        return None
    return dict(trace_ns=microsecond_ns(int(timestamp_ns)), unix_ns=int(values[0]) * 1000000,
                uncertainty_ns=999000, origin='trace_event_clock_sync')


def is_clock_sync_event(kind, body):
    return kind=='trace_event_clock_sync' or (
        kind in _MARKER_EVENTS and body.lstrip().startswith('trace_event_clock_sync:'))


def remember_clock_sync(points, point):
    """Retain offset extrema, sufficient for millisecond anchor consistency."""
    if point is None:
        return
    points.append(point)
    if len(points)>2:
        points.sort(key=lambda item:item['unix_ns']-item['trace_ns'])
        points[:] = [points[0], points[-1]]


def source_clock_alignment(path, facts):
    capture = filename_capture_time(path)
    points = facts.get('clock_sync_points') or []
    if points:
        offsets = [point['unix_ns'] - point['trace_ns'] for point in points]
        lower = max(offsets)
        upper = min(offset + int(point.get('uncertainty_ns', 0))
                    for offset, point in zip(offsets, points))
        if upper < lower:
            return dict(status='conflicting_sync_points', capture=capture)
        return dict(status='aligned', origin='trace_event_clock_sync',
                    offset_ns=lower, uncertainty_ns=upper-lower, capture=capture)
    start = facts.get('capture_start_ns')
    if capture is not None and isinstance(start, int) and not isinstance(start, bool) and start >= 0:
        return dict(status='aligned', origin='filename_and_capture_start',
                    offset_ns=capture['capture_start_unix_us']*1000-start,
                    uncertainty_ns=999999000, capture_start_ns=start, capture=capture)
    first = facts.get('first_ns')
    if capture is not None and isinstance(first, int) and not isinstance(first, bool) and first >= 0:
        # Acquisition contract: the filename's Beijing second denotes the
        # first recorded event, not an earlier unobserved capture start. Treat
        # that specified instant as the anchor; do not add a one-second window
        # which would wrongly reject frames near operation boundaries.
        return dict(status='aligned', origin='filename_and_first_observed_event',
                    offset_ns=capture['capture_start_unix_us']*1000-first,
                    uncertainty_ns=0, contract=CLOCK_ALIGNMENT_VERSION, capture=capture,
                    first_observed_ns=first)
    return dict(status='capture_start_clock_missing' if capture else 'wall_clock_anchor_missing',
                capture=capture, first_observed_ns=facts.get('first_ns'))


def epoch_bounds(start_ns, end_ns, alignment, *, allow_estimate=False):
    """Return conservative wall-clock bounds, including source anchor resolution."""
    if alignment.get('status') != 'aligned' and not (
            allow_estimate and alignment.get('status')=='estimated_first_event'):
        return None
    offset = int(alignment['offset_ns'])
    return (int(start_ns)+offset, int(end_ns)+offset+int(alignment.get('uncertainty_ns', 0)))
