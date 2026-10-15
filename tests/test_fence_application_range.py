"""The fence gap points back at the application frames that produced it.

Discovery used to be a fixed lookback from the window start, which hides the
frame that actually caused the gap. These tests pin the replacement rule: the
analysis time window is bounded by two PresentFence endpoints on one CompThread,
anchors are taken at fence start time, and each end of the analysis range is the
AOSP frame preceding the composition behind its anchor.
"""
import random
import re
from pathlib import Path

import pytest

from perfsage.analysis.fence_chain import catalogue, fence_application_range
from perfsage.vnext.window_analysis import _select_window_scope
from perfsage.vnext.window_pipeline import TraceBounds, WindowRequest, WindowTrace

_M = 1_000_000
_THRESHOLD = 33_333_334
_FENCE_KEY = re.compile(r'PresentFence_([0-9]+) +([0-9]+)')


def build(pairs, thread_name='CompThread_0'):
    """One CompThread carrying compositions, their fences and their waits.

    Each pair is (composition start/end, fence start/end, serial, wait
    start/end) in milliseconds; the wait is what makes an endpoint observable.
    """
    raw = dict(thread_names={'10': 'com.test.app', '30': thread_name, '31': 'PresentFence_0'},
               thread_process_ids={'10': 10, '30': 30, '31': 30}, functions={})
    rows = []
    for comp_start, comp_end, fence_start, fence_end, serial, wait_start, wait_end in pairs:
        comp = len(rows)
        rows.append(dict(id=comp, parent_id=None, name='H:CommitLayers vsyncId:%d' % serial,
                         start_ns=comp_start * _M, end_ns=comp_end * _M))
        fence = len(rows)
        rows.append(dict(id=fence, parent_id=comp, name='H:PresentFence_0 %d' % serial,
                         start_ns=fence_start * _M, end_ns=fence_end * _M))
        rows.append(dict(id=len(rows), parent_id=fence,
                         name='H:Waiting for PresentFence_0 %d' % serial,
                         start_ns=wait_start * _M, end_ns=wait_end * _M))
    raw['functions'] = {'30': rows}
    return raw


def app_frames(spans):
    return [dict(thread_id=10, name='Choreographer#doFrame %d' % index, thread_name='com.test.app',
                 start_ns=start * _M, end_ns=end * _M, marker_complete=True, platform='android',
                 do_frame_vsync_id=index)
            for index, (start, end) in enumerate(spans)]


def identity(row):
    return None if row is None else (row['thread_id'], row['start_ns'], row['end_ns'])


def oracle(raw, appframes, start_ns, end_ns, threshold):
    """Independent Python statement of the same rule, for native comparison."""
    rows = catalogue(raw)
    index = {str(row['id']): position for position, row in enumerate(rows) if row.get('id') is not None}

    def ancestor(child, parent):
        cursor = child
        for _ in range(64):
            found = index.get(str(rows[cursor].get('parent_id')))
            if found is None or found == cursor:
                break
            cursor = found
            if cursor == parent:
                return True
        return False

    def within(child, parent):
        return (rows[child]['thread_id'] == rows[parent]['thread_id'] and
                rows[child]['start_ns'] >= rows[parent]['start_ns'] and
                rows[child]['end_ns'] <= rows[parent]['end_ns'])

    def key(row):
        match = _FENCE_KEY.search(str(row['name']))
        return (match.group(1), int(match.group(2))) if match else None

    compositions = [position for position, row in enumerate(rows)
                    if str(row['thread_name']).startswith('CompThread_') and
                    'CommitLayers' in str(row['name'])]
    if not compositions:
        return dict(status=6)
    waits, fences = {}, []
    for position, row in enumerate(rows):
        item = key(row)
        if item is None:
            continue
        if 'Waiting for PresentFence_' in str(row['name']):
            waits.setdefault(item, []).append(position)
        else:
            fences.append(position)
    endpoints = []
    for comp in compositions:
        fence, endpoint = comp, rows[comp]['end_ns']
        for position in fences:
            if not (ancestor(position, comp) or within(position, comp)):
                continue
            selected = None
            for wait in waits.get(key(rows[position]), []):
                if (rows[wait]['start_ns'] >= rows[position]['start_ns'] and
                        rows[wait]['end_ns'] >= rows[comp]['end_ns'] and
                        rows[wait]['process_id'] == rows[comp]['process_id'] and
                        (selected is None or rows[wait]['start_ns'] < rows[selected]['start_ns'])):
                    selected = wait
            if selected is not None:
                fence, endpoint = selected, rows[selected]['end_ns']
        endpoints.append(dict(endpoint=endpoint, fence=fence, comp=comp,
                              start=rows[fence]['start_ns'], tid=rows[comp]['thread_id']))
    streams = {}
    for entry in endpoints:
        streams.setdefault(entry['tid'], []).append(entry)
    best, broken = None, False
    for entries in streams.values():
        ordered = sorted(entries, key=lambda entry: (entry['endpoint'], entry['comp']))
        for previous, current in zip(ordered, ordered[1:]):
            gap = current['endpoint'] - previous['endpoint']
            if gap <= threshold:
                continue
            overlap = max(0, min(current['endpoint'], end_ns) - max(previous['endpoint'], start_ns))
            if overlap <= 0:
                continue
            sequence = key(rows[current['fence']])
            prior = key(rows[previous['fence']])
            if sequence and int(sequence[1]) != (int(prior[1]) + 1 if prior else 0):
                broken = True
                continue
            candidate = (overlap, gap, current['endpoint'])
            if best is None or candidate > best[0]:
                best = (candidate, ordered, previous, current)
    if best is None:
        return dict(status=5 if broken else 1)
    _, ordered, previous, current = best

    def anchor(limit):
        found = [entry for entry in ordered if entry['start'] < limit]
        if not found:
            return 2, None
        top = max(entry['start'] for entry in found)
        tied = [entry for entry in found if entry['start'] == top]
        if len({entry['fence'] for entry in tied}) > 1:
            return 4, None
        return 0, max(tied, key=lambda entry: (entry['endpoint'], entry['comp']))

    status, anchor_a = anchor(previous['endpoint'])
    if not status:
        status, anchor_b = anchor(current['endpoint'])
    if status:
        return dict(status=status)

    def preceding(comp):
        found = [position for position, frame in enumerate(appframes)
                 if frame.get('marker_complete', True) and frame['end_ns'] <= rows[comp]['start_ns']]
        return max(found, key=lambda position: (appframes[position]['end_ns'],
                                                appframes[position]['start_ns']),
                   default=-1)

    frame_a, frame_b = preceding(anchor_a['comp']), preceding(anchor_b['comp'])
    if frame_a < 0 or frame_b < 0:
        return dict(status=3)
    return dict(status=0, frame_a=frame_a, frame_b=frame_b,
                range_start_ns=min(appframes[frame_a]['start_ns'], appframes[frame_b]['start_ns']),
                range_end_ns=max(appframes[frame_a]['end_ns'], appframes[frame_b]['end_ns']))


def normalized(native, appframes):
    def position(row):
        if row is None:
            return -1
        for index, frame in enumerate(appframes):
            if identity(frame) == identity(row):
                return index
        return -1
    return dict(status=native['status'], frame_a=position(native['frame_a']),
                frame_b=position(native['frame_b']), range_start_ns=native['range_start_ns'],
                range_end_ns=native['range_end_ns'])


def test_native_range_matches_python_oracle():
    rng = random.Random(37)
    for _ in range(100):
        pairs = []
        start = rng.randrange(0, 40)
        for serial in range(1, rng.randrange(2, 5)):
            comp_start = start
            comp_end = comp_start + rng.randrange(5, 20)
            fence_start = comp_start + rng.randrange(0, 3)
            fence_end = comp_end + rng.randrange(0, 3)
            wait_start = comp_start + rng.randrange(0, 4)
            wait_end = comp_end + rng.randrange(1, 60)
            pairs.append((comp_start, comp_end, fence_start, fence_end, serial, wait_start, wait_end))
            start = comp_end + rng.randrange(1, 40)
        spans = []
        cursor = 0
        for _ in range(4):
            left = cursor + rng.randrange(0, 30)
            spans.append((left, left + rng.randrange(1, 25)))
            cursor = left + 25
        raw = build(pairs)
        frames = app_frames(spans)
        start_ns = rng.randrange(0, 120) * _M
        end_ns = start_ns + rng.randrange(1, 200) * _M
        native = fence_application_range(raw, frames, start_ns, end_ns, _THRESHOLD)
        expected = oracle(raw, frames, start_ns, end_ns, _THRESHOLD)
        assert normalized(native, frames) == dict(expected, frame_a=expected.get('frame_a', -1),
                                                 frame_b=expected.get('frame_b', -1),
                                                 range_start_ns=expected.get('range_start_ns', -1),
                                                 range_end_ns=expected.get('range_end_ns', -1))


def test_range_comes_from_the_composition_preceding_each_anchor():
    raw = build([(100, 110, 100, 111, 1, 100, 120),
                 (200, 210, 200, 211, 2, 200, 240)])
    frames = app_frames([(60, 95), (150, 190)])
    scope = fence_application_range(raw, frames, 100 * _M, 300 * _M, _THRESHOLD)
    assert scope['status'] == 0
    # The second composition starts at 200 ms, so only the frame ending at
    # 190 ms can be its predecessor; the frame ending at 95 ms serves the first.
    assert identity(scope['frame_a']) == (10, 60 * _M, 95 * _M)
    assert identity(scope['frame_b']) == (10, 150 * _M, 190 * _M)
    assert (scope['range_start_ns'], scope['range_end_ns']) == (60 * _M, 190 * _M)
    assert scope['gap_start_ns'] == 120 * _M and scope['gap_end_ns'] == 240 * _M
    assert scope['composition_a']['start_ns'] == 100 * _M
    assert scope['composition_b']['start_ns'] == 200 * _M


def test_anchor_is_the_last_fence_starting_before_the_window_endpoint():
    # The second composition begins before the first endpoint returns, so the
    # last fence starting before that endpoint belongs to the later composition.
    raw = build([(100, 110, 100, 111, 1, 100, 120),
                 (115, 210, 115, 116, 2, 115, 240)])
    frames = app_frames([(60, 95), (150, 190)])
    scope = fence_application_range(raw, frames, 100 * _M, 300 * _M, _THRESHOLD)
    assert scope['status'] == 0
    assert scope['anchor_a']['start_ns'] == 115 * _M
    assert scope['anchor_b']['start_ns'] == 115 * _M
    assert scope['composition_a']['start_ns'] == 115 * _M
    assert identity(scope['frame_a']) == identity(scope['frame_b']) == (10, 60 * _M, 95 * _M)
    assert (scope['range_start_ns'], scope['range_end_ns']) == (60 * _M, 95 * _M)


def test_gap_must_exceed_two_refresh_periods_and_keep_serial_continuity():
    close = build([(100, 110, 100, 111, 1, 100, 120), (200, 210, 200, 211, 2, 200, 230)])
    frames = app_frames([(60, 95), (150, 190)])
    assert fence_application_range(close, frames, 100 * _M, 300 * _M, 200 * _M)['status'] == 1
    broken = build([(100, 110, 100, 111, 1, 100, 120), (200, 210, 200, 211, 7, 200, 240)])
    assert fence_application_range(broken, frames, 100 * _M, 300 * _M, _THRESHOLD)['status'] == 5
    apart = build([(100, 110, 100, 111, 1, 100, 120), (200, 210, 200, 211, 2, 200, 240)])
    assert fence_application_range(apart, frames, 900 * _M, 950 * _M, _THRESHOLD)['status'] == 1


def test_missing_preceding_frame_and_missing_composition_are_distinct():
    raw = build([(100, 110, 100, 111, 1, 100, 120), (200, 210, 200, 211, 2, 200, 240)])
    assert fence_application_range(raw, [], 100 * _M, 300 * _M, _THRESHOLD)['status'] == 3
    without = build([(100, 110, 100, 111, 1, 100, 120), (200, 210, 200, 211, 2, 200, 240)],
                    thread_name='RenderThread')
    frames = app_frames([(60, 95), (150, 190)])
    assert fence_application_range(without, frames, 100 * _M, 300 * _M, _THRESHOLD)['status'] == 6


def test_openharmony_uses_the_same_measurement_without_platform_branches():
    raw = build([(100, 110, 100, 111, 1, 100, 120), (200, 210, 200, 211, 2, 200, 240)])
    raw['functions']['30'] = [dict(row, name='H:' + row['name']) for row in raw['functions']['30']]
    frames = app_frames([(60, 95), (150, 190)])
    scope = fence_application_range(raw, frames, 100 * _M, 300 * _M, _THRESHOLD)
    assert scope['status'] == 0
    assert (scope['range_start_ns'], scope['range_end_ns']) == (60 * _M, 190 * _M)


def selection(raw, start_ms=100, end_ms=300):
    request = WindowRequest(dict(row=2, start_ms=start_ms, end_ms=end_ms, local_trace='fixture.trace'),
                            'fence-gap', 'python', 'aosp', start_ms * _M, end_ms * _M, 60, {})
    trace = WindowTrace(Path('fixture.trace'), dict(format='text_ftrace'), raw, {},
                        TraceBounds(0, 400 * _M))
    return _select_window_scope(request, trace)


def test_located_range_replaces_the_fixed_lookback_as_the_scope_source():
    raw = build([(100, 110, 100, 111, 1, 100, 120), (200, 210, 200, 211, 2, 200, 240)])
    raw['functions']['10'] = [dict(id=900 + index, parent_id=None,
        name='Choreographer#doFrame %d' % index, start_ns=start * _M, end_ns=end * _M,
        marker_complete=True) for index, (start, end) in enumerate([(60, 95), (150, 190)])]
    decision = selection(raw).frame_decision
    assert decision['frame_scope_source'] == 'fence_reverse_range'
    assert decision['frame_scope']['status'] == 0
    assert (decision['frame_scope']['range_start_ns'], decision['frame_scope']['range_end_ns']) == \
        (60 * _M, 190 * _M)


def test_without_composition_markers_the_established_lookback_stands():
    raw = build([(100, 110, 100, 111, 1, 100, 120), (200, 210, 200, 211, 2, 200, 240)],
                thread_name='RenderThread')
    raw['functions']['10'] = [dict(id=900 + index, parent_id=None,
        name='Choreographer#doFrame %d' % index, start_ns=start * _M, end_ns=end * _M,
        marker_complete=True) for index, (start, end) in enumerate([(60, 95), (150, 190)])]
    decision = selection(raw).frame_decision
    assert decision['frame_scope_source'] == 'fixed_lookback_fallback'
    assert decision['frame_scope']['status'] == 6
    assert decision['threshold_ns'] == _THRESHOLD
