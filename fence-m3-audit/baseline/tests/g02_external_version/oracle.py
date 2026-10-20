"""Independent oracle for the G02 version-comparison cases.

This module owns the acceptance arithmetic. It reads only the reviewer-written
synthetic ``ftrace`` bytes and derives expectations that any correct product
path must satisfy:

* half-open frame intervals ``[start_ns, end_ns)`` are adjacent, never
  overlapping and never share an instant;
* a frame is an anomaly only when its duration is strictly above the configured
  threshold, so counts follow the detection condition and not a root-cause hit;
* the complete denominator is every admitted frame (normal + anomaly +
  unknown), never the number of produced findings.

It contains no product import and no Trace parser: the grammar implemented here
is the small, explicit subset used by this suite's own generator. It is not a
second product rule set and must not be lifted into production code.
"""
from __future__ import annotations

import re
from pathlib import Path

LINE = re.compile(r'^(?P<comm>.+)-(?P<pid>\d+) \((?P<tid>\d+)\) '
                  r'\[(?P<cpu>\d+)\] (?P<flags>\S+) '
                  r'(?P<sec>\d+)\.(?P<ns>\d{9}): (?P<body>.*)$')
FRAME = re.compile(r'^Choreographer#doFrame (?P<identity>\d+)$')


class OracleError(AssertionError):
    """The raw input or the derived expectation is invalid."""


def _stamp_ns(match):
    return int(match.group('sec')) * 1_000_000_000 + int(match.group('ns'))


def parse(path):
    """Parse one synthetic trace into ordered frames and half-open sections."""
    path = Path(path)
    events = []
    for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
        if not line.strip():
            continue
        match = LINE.match(line)
        if not match:
            raise OracleError('%s:%d is not a readable ftrace line: %r' % (path.name, number, line))
        events.append(dict(number=number, tid=int(match.group('tid')),
                           pid=int(match.group('pid')), cpu=int(match.group('cpu')),
                           time_ns=_stamp_ns(match), body=match.group('body')))
    events.sort(key=lambda row: (row['time_ns'], row['number']))
    for previous, current in zip(events, events[1:]):
        if current['time_ns'] < previous['time_ns']:
            raise OracleError('%s: timestamps are not monotonic' % path.name)

    frames, markers, stacks = [], [], {}
    for event in events:
        body = event['body']
        if not body.startswith('print: '):
            continue
        payload = body[len('print: '):]
        stack = stacks.setdefault(event['tid'], [])
        if payload == 'E':
            if not stack:
                raise OracleError('%s:%d closes a section that was never opened'
                                  % (path.name, event['number']))
            name, start = stack.pop()
            row = dict(tid=event['tid'], name=name, start_ns=start, end_ns=event['time_ns'])
            (frames if FRAME.match(name or '') else markers).append(row)
            continue
        if not payload.startswith('B|'):
            raise OracleError('%s:%d has an unexpected print payload' % (path.name, event['number']))
        parts = payload.split('|', 2)
        if len(parts) != 3 or not parts[2]:
            raise OracleError('%s:%d has a malformed print begin' % (path.name, event['number']))
        stack.append((parts[2], event['time_ns']))
    if any(stack for stack in stacks.values()):
        raise OracleError('%s leaves unclosed print sections' % path.name)

    for frame in frames:
        match = FRAME.match(frame['name'])
        frame['identity'] = int(match.group('identity'))
        frame['duration_ns'] = frame['end_ns'] - frame['start_ns']
        if frame['duration_ns'] <= 0:
            raise OracleError('%s has a non-positive frame interval' % path.name)
        frame['markers'] = sorted(marker['name'] for marker in markers
                                  if marker['tid'] == frame['tid']
                                  and frame['start_ns'] <= marker['start_ns'] < frame['end_ns'])
        del frame['name']
    frames.sort(key=lambda row: (row['start_ns'], row['tid'], row['identity']))
    return dict(path=str(path), events=events, frames=frames)


def frames_of(path):
    return parse(path)['frames']


def half_open_report(frames):
    """Return adjacency and overlap facts for one trace in half-open terms."""
    ordered = sorted(frames, key=lambda row: (row['tid'], row['start_ns']))
    adjacency, overlaps = [], []
    for previous, current in zip(ordered, ordered[1:]):
        if previous['tid'] != current['tid']:
            continue
        if previous['end_ns'] == current['start_ns']:
            adjacency.append((previous['identity'], current['identity']))
        elif previous['end_ns'] > current['start_ns']:
            overlaps.append((previous['identity'], current['identity']))
    return dict(adjacency=adjacency, overlaps=overlaps,
                valid=all(frame['end_ns'] > frame['start_ns'] for frame in frames))


def classify(frames, threshold_ns):
    """Split a frame population by the detection condition, not by findings."""
    anomalies = [frame for frame in frames if frame['duration_ns'] > threshold_ns]
    normals = [frame for frame in frames if frame['duration_ns'] <= threshold_ns]
    if len(anomalies) + len(normals) != len(frames):
        raise OracleError('frame population is not fully classified')
    return dict(normal=len(normals), anomaly=len(anomalies), unknown=0, total=len(frames),
                anomaly_frames=[{'identity': row['identity'], 'duration_ns': row['duration_ns'],
                                 'markers': row['markers']} for row in anomalies])


def identities(frames):
    return sorted(row['identity'] for row in frames)
