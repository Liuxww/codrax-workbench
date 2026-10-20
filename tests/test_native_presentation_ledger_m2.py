"""M2: read-only facts ledger wired into the existing analysis-unit chain.

Facts only. No verdict, no presented_associated, no healthy/not_delivered.
off = no ledger; diagnose = append facts; on = rejected before M5.
"""
import hashlib
import json
import shutil
import sqlite3
import tempfile
from pathlib import Path

import pytest

from test_native_fence_gap_endpoints import build_trace
from test_native_parallel_1_sources_scopes import FACT_TRACE, _execute, _source
from test_native_presentation import database as frame_timeline_database
from perfsage.vnext.native_preview_projection import project_previews


def analyze(tmp_path, start_ms, end_ms, *, ledger_mode=None, with_buffers=False, rows=None,
            buffer_events=(), extra_cycles=0, commit_override=None):
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = build_trace(tmp_path / 'ledger-m2.ftrace', with_buffers=with_buffers,
                       buffer_events=buffer_events, extra_cycles=extra_cycles,
                       commit_override=commit_override)
    source = _source('ledger', path, platform='guest',
                     sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row = dict(row=2, source_id='ledger', kind='fence-gap', start_ms=start_ms, end_ms=end_ms,
               platform='guest', thread_id=100, refresh_hz=60,
               application_name='com.example.app')
    analysis = _execute(tmp_path, [source], kind='fence-gap', rows=rows or [row], ledger_mode=ledger_mode)
    window = project_previews(analysis['analysis']['window_calculations'][0])
    return window, analysis['analysis']


def ledger_of(window):
    ledgers = window.get('presentation_ledgers') or []
    return ledgers[0] if ledgers else None


# Buffer lifecycle script used by the ledger acceptance. Times are ms in the
# 1060-1080 window; the queue ids are distinct so layers cannot merge.
REUSE_QUEUE = 8100000000001
SUB_ONLY_QUEUE = 8100000000002
LATER_FLUSH_QUEUE = 8100000000003
RELEASE_ONLY_QUEUE = 8100000000004
OUTSIDE_FLUSH_QUEUE = 8100000000005
WINDOW_INVARIANT_QUEUE = 8100000000006
DOUBLE_FLUSH_QUEUE = 8100000000007
UNPROVEN_PREV_QUEUE = 8100000000008
OUTSIDE_PREV_QUEUE = 8100000000009
TRUNCATED_QUEUE = 8100000000010
FLUSH_CAP_QUEUE = 8100000000011


def flush_marker(time_ms, queue, sequence, tid=306):
    return (tid, time_ms, time_ms + 0.3,
            'H:FlushBuffer name: appSurface queueId:%d, sequence:%d' % (queue, sequence))


def acquire_markers(start_ms, end_ms, queue, sequence):
    return [(304, start_ms, end_ms,
             'H:AcquireBuffer name: appSurface queueId:%d' % queue),
            (304, start_ms + 0.5, start_ms + 1.0,
             'H:acquire buffer sequence: %d' % sequence)]


def compact_acquire(start_ms, queue, sequence):
    return [(304, start_ms, start_ms + 0.06,
             'H:AcquireBuffer name: appSurface queueId:%d' % queue),
            (304, start_ms + 0.02, start_ms + 0.03,
             'H:acquire buffer sequence: %d' % sequence)]


def release_marker(time_ms, queue, sequence, tid=305):
    return (tid, time_ms, time_ms + 0.3,
            'H:ReleaseBuffer name: appSurface queueId:%d seq: %d' % (queue, sequence))


def compact_flush(time_ms, queue, sequence):
    # Dense fixtures need non-overlapping spans on one thread so the function
    # tree keeps each marker distinct.
    return (306, time_ms, time_ms + 0.01,
            'H:FlushBuffer name: appSurface queueId:%d, sequence:%d' % (queue, sequence))


def compact_release(time_ms, queue, sequence):
    return (305, time_ms, time_ms + 0.01,
            'H:ReleaseBuffer name: appSurface queueId:%d seq: %d' % (queue, sequence))


def lifecycle_events():
    """Observed acquire/release/flush facts, including reuse and open spans.

    Buffer markers live on dedicated threads (304 acquire/sequence, 305 return)
    with non-overlapping spans: the native function tree nests by B/E order, so
    overlapping markers on the fence/commit thread would mis-parent the sequence.
    """
    return [
        # Generation 1: flush before acquire, acquire and release in window.
        flush_marker(1060.5, REUSE_QUEUE, 900),
        *acquire_markers(1061.0, 1062.5, REUSE_QUEUE, 900),
        release_marker(1063.0, REUSE_QUEUE, 900),
        # Release-only: a resource return with no observed acquire.
        release_marker(1064.0, RELEASE_ONLY_QUEUE, 903),
        # Acquire then a later flush: the later flush must not bind backwards.
        *acquire_markers(1064.0, 1065.5, LATER_FLUSH_QUEUE, 902),
        # Submission outside the window, acquire and release inside it.
        *acquire_markers(1066.0, 1067.5, OUTSIDE_FLUSH_QUEUE, 904),
        release_marker(1079.0, OUTSIDE_FLUSH_QUEUE, 904),
        # Generation 2: same queue and sequence reused after the first release,
        # with its own flush between the previous release and this acquire.
        flush_marker(1067.0, REUSE_QUEUE, 900),
        *acquire_markers(1068.0, 1069.5, REUSE_QUEUE, 900),
        release_marker(1070.0, REUSE_QUEUE, 900),
        # Submitted-only: a flush with no observed acquire.
        flush_marker(1075.0, SUB_ONLY_QUEUE, 901),
        # The later flush for the acquire-before-flush queue.
        flush_marker(1077.0, LATER_FLUSH_QUEUE, 902),
        # The only flush for the window-open generation is before the window.
        flush_marker(1055.0, OUTSIDE_FLUSH_QUEUE, 904),
    ]


def layer_for(window, queue):
    for layer in ledger_of(window)['layer_observations']:
        if layer['queue_id'] == str(queue):
            return layer
    return None


def submissions_for(window, queue):
    layer = layer_for(window, queue)
    return layer['submissions'] if layer else []


def analyze_database(tmp_path, *, options=None, path=None, start_ms=1000, end_ms=1120, rows=None):
    path = path or frame_timeline_database(tmp_path / 'perfetto.db', **(options or {}))
    source = _source('perfetto', path, format='trace_streamer_db', platform='aosp',
                     sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row = dict(row=2, source_id='perfetto', kind='fence-gap', start_ms=start_ms,
               end_ms=end_ms, platform='aosp', thread_id=100, refresh_hz=60,
               application_name='com.example.app')
    analysis = _execute(tmp_path, [source], kind='fence-gap', rows=rows or [row],
                        ledger_mode='diagnose')
    windows = [project_previews(item) for item in analysis['analysis']['window_calculations']]
    return windows, analysis['analysis']


def test_off_is_default_and_keeps_m1_values(tmp_path):
    window, _ = analyze(tmp_path, 1060, 1080)
    decision = window['frame_decision']
    assert not window.get('presentation_ledgers')
    gap = decision['present_fence_gap']
    assert (gap['start_ns'], gap['end_ns']) == (1053000000, 1078000000)
    assert gap['basis'] == 'wait_return_endpoint_delta'
    assert gap['adjacency'] == 'proven'
    assert decision['fence_boundary']['start_ns'] == 1050000000


def test_diagnose_only_appends_ledger(tmp_path):
    off_window, _ = analyze(tmp_path, 1060, 1080)
    diag_window, _ = analyze(tmp_path, 1060, 1080, ledger_mode='diagnose')
    ledger = ledger_of(diag_window)
    assert ledger and ledger['schema'] == 'presentation-ledger-facts/1'
    assert ledger['mode'] == 'diagnose'
    # Business fields are unchanged: only the new diagnostic was appended.
    def business(details):
        rows = []
        for item in (details or []):
            primary = item.get('primary_conclusion') or {}
            row = {key: item.get(key) for key in ('thread_id', 'start_ns', 'end_ns', 'evidence_status', 'unknown_ns')}
            row['cause'] = primary.get('mechanism')
            row['cause_status'] = primary.get('status')
            row['cause_impact'] = primary.get('impact_duration_ns')
            rows.append(row)
        return rows
    assert diag_window['frame_decision'] == off_window['frame_decision']
    assert diag_window['explanation_coverage'] == off_window['explanation_coverage']
    assert business(diag_window['details']) == business(off_window['details'])
    for verdict in ('verdict', 'presented_associated', 'healthy', 'demand_state'):
        assert verdict not in json.dumps(ledger)


def test_on_is_rejected_before_m5(tmp_path):
    from perfsage.native_unit import NativeUnitRejected
    with pytest.raises((RuntimeError, NativeUnitRejected)) as error:
        analyze(tmp_path, 1060, 1080, ledger_mode='on')
    assert 'mode=on' in str(error.value)


def test_interval_identity_is_stable_across_windows(tmp_path):
    first, _ = analyze(tmp_path / 'w1', 1060, 1080, ledger_mode='diagnose')
    second, _ = analyze(tmp_path / 'w2', 1065, 1090, ledger_mode='diagnose')
    left = ledger_of(first)['fence_intervals'][0]
    right = ledger_of(second)['fence_intervals'][0]
    assert left['interval_id'] == right['interval_id']
    assert left['interval_id'].startswith('interval/ledger/display/') or \
        left['interval_id'].startswith('interval/ledger/0/')


def test_rate_only_never_creates_observed_opportunities(tmp_path):
    window, _ = analyze(tmp_path, 1060, 1080, ledger_mode='diagnose')
    axis = ledger_of(window)['fence_intervals'][0]['opportunity_axis']
    assert axis['status'] == 'estimated'
    assert axis['basis'] == 'configured_rate'
    assert axis['delivery_eligible'] is False
    assert axis['opportunities'] == []


def test_released_generation_is_observed_not_presentation(tmp_path):
    """Observed returns are admitted as facts, but never as presentation."""
    window, _ = analyze(tmp_path, 1060, 1080, ledger_mode='diagnose',
                        buffer_events=lifecycle_events())
    ledger = ledger_of(window)
    layer = layer_for(window, REUSE_QUEUE)
    assert layer is not None
    assert layer['pid'] == 300 and layer['tid'] == 304
    # A (pid,queue) anchor cannot prove a stable layer: never "unique".
    assert layer['identity_status'] in ('candidate', 'ambiguous', 'unresolved')
    generations = [row for row in layer['submissions']
                   if row['submission_status'] == 'generation']
    assert len(generations) == 2
    first, second = sorted(generations, key=lambda row: row['submit_ns'] or 0)
    assert first['release_ns'] == 1063000000
    assert first['generation_status'] == 'observed'
    assert first['submit_ns'] == 1060500000 and first['submit_kind'] == 'flush'
    assert first['submit_association'] == 'same_queue_sequence_before_acquire'
    assert second['release_ns'] == 1070000000
    assert second['submit_ns'] == 1067000000
    kinds = {event['kind'] for event in layer['events']}
    assert {'acquired', 'released'} <= kinds
    assert any(event['kind'] == 'released' and event['time_ns'] == 1063000000
               for event in layer['events'])
    # Resource return is not a presentation claim and produces no M3 verdict.
    assert ledger['presentation_evidence'] == []
    assert ledger['requests']['status'] == 'unavailable'
    text = json.dumps(ledger)
    for verdict in ('presented_associated', 'healthy', 'not_delivered', 'demand_state'):
        assert verdict not in text


def test_reuse_generations_keep_identity_across_windows(tmp_path):
    events = lifecycle_events()
    first, _ = analyze(tmp_path / 'w1', 1060, 1080, ledger_mode='diagnose',
                       buffer_events=events)
    second, _ = analyze(tmp_path / 'w2', 1062, 1082, ledger_mode='diagnose',
                        buffer_events=events)
    left = {row['submission_instance']: row for row in submissions_for(first, REUSE_QUEUE)}
    right = {row['submission_instance']: row for row in submissions_for(second, REUSE_QUEUE)}
    # Two reuses of one queue/sequence keep two distinct submission generations.
    assert len(left) == 2
    # The second generation is inside both windows and keeps one identity.
    reused = [row for row in left.values() if row['release_ns'] == 1070000000]
    assert len(reused) == 1
    instance = reused[0]['submission_instance']
    assert instance in right
    assert right[instance]['release_ns'] == 1070000000
    assert right[instance]['submit_ns'] == 1067000000
    # The first generation keeps its identity when only its release overlaps.
    released = [row for row in left.values() if row['release_ns'] == 1063000000]
    assert len(released) == 1
    assert released[0]['submission_instance'] in right


def test_submitted_only_and_later_flush_are_not_bound(tmp_path):
    window, _ = analyze(tmp_path, 1060, 1080, ledger_mode='diagnose',
                        buffer_events=lifecycle_events())
    submitted = submissions_for(window, SUB_ONLY_QUEUE)
    assert len(submitted) == 1
    row = submitted[0]
    assert row['submission_status'] == 'submitted_only'
    assert row['generation_status'] == 'unresolved'
    assert row['release_ns'] is None
    assert row['submit_kind'] == 'flush'
    assert row['submit_ns'] == 1075000000
    assert row['submission_instance'].startswith('submission-candidate/')
    later = submissions_for(window, LATER_FLUSH_QUEUE)
    generations = [item for item in later if item['submission_status'] == 'generation']
    assert len(generations) == 1
    # The flush happens after the acquire: it cannot become that generation's
    # submit fact, and it is kept as its own submitted-only candidate.
    assert generations[0]['submit_ns'] is None
    assert generations[0]['submit_kind'] == 'unknown'
    unbound = [item for item in later if item['submission_status'] == 'submitted_only']
    assert len(unbound) == 1
    assert unbound[0]['submit_ns'] == 1077000000
    assert unbound[0]['release_ns'] is None


def test_release_only_and_window_open_generation(tmp_path):
    window, _ = analyze(tmp_path, 1060, 1080, ledger_mode='diagnose',
                        buffer_events=lifecycle_events())
    release_only = layer_for(window, RELEASE_ONLY_QUEUE)
    assert release_only is not None
    assert [event['kind'] for event in release_only['events']] == ['released']
    assert release_only['events'][0]['time_ns'] == 1064000000
    assert release_only['submissions'] == []
    assert release_only['pid'] == 300 and release_only['tid'] == 305
    generation = submissions_for(window, OUTSIDE_FLUSH_QUEUE)
    assert len(generation) == 1
    # The unique source-wide candidate (flush 1055) and the absence of an
    # earlier generation fact prove this submit even though the flush is
    # outside the window; nothing is fabricated from the window boundary.
    assert generation[0]['submission_status'] == 'generation'
    assert generation[0]['release_ns'] == 1079000000
    assert generation[0]['submit_ns'] == 1055000000
    assert generation[0]['submit_kind'] == 'flush'
    assert generation[0]['submit_association'] == 'same_queue_sequence_before_acquire'
    assert generation[0]['submit_evidence_ref'].startswith('row/')
    assert generation[0]['generation_status'] == 'observed'


def test_submit_association_is_window_invariant(tmp_path):
    events = [flush_marker(1060.5, WINDOW_INVARIANT_QUEUE, 905)] + \
        acquire_markers(1061.0, 1062.5, WINDOW_INVARIANT_QUEUE, 905) + \
        [release_marker(1063.0, WINDOW_INVARIANT_QUEUE, 905)]
    wide, _ = analyze(tmp_path / 'a', 1060, 1080, ledger_mode='diagnose',
                      buffer_events=events)
    narrow, _ = analyze(tmp_path / 'b', 1062, 1082, ledger_mode='diagnose',
                        buffer_events=events)
    def generation(window):
        rows = [item for item in submissions_for(window, WINDOW_INVARIANT_QUEUE)
                if item['submission_status'] == 'generation']
        assert len(rows) == 1
        return rows[0]
    left, right = generation(wide), generation(narrow)
    assert left['submission_instance'] == right['submission_instance']
    # The window must not decide the association: the same generation keeps the
    # same observed submit fact even when the flush is outside one window.
    assert left['submit_ns'] == right['submit_ns'] == 1060500000
    assert left['submit_kind'] == right['submit_kind'] == 'flush'
    assert left['submit_association'] == right['submit_association'] == \
        'same_queue_sequence_before_acquire'
    assert left['submit_evidence_ref'] == right['submit_evidence_ref']


def test_outside_candidate_blocks_window_unique_binding(tmp_path):
    events = [flush_marker(1060.2, DOUBLE_FLUSH_QUEUE, 906),
              flush_marker(1060.7, DOUBLE_FLUSH_QUEUE, 906)] + \
        acquire_markers(1061.0, 1062.5, DOUBLE_FLUSH_QUEUE, 906) + \
        [release_marker(1063.0, DOUBLE_FLUSH_QUEUE, 906)]
    window, _ = analyze(tmp_path, 1060.5, 1080, ledger_mode='diagnose',
                        buffer_events=events)
    generations = [item for item in submissions_for(window, DOUBLE_FLUSH_QUEUE)
                   if item['submission_status'] == 'generation']
    assert len(generations) == 1
    # Only one flush is inside the window, but the source also has an earlier
    # candidate: in-window uniqueness is not source-wide uniqueness.
    assert generations[0]['submit_ns'] is None
    assert generations[0]['submit_kind'] == 'unknown'
    assert generations[0]['submit_association'] == 'unresolved'
    assert generations[0]['submit_evidence_ref'] is None
    submitted = [item for item in submissions_for(window, DOUBLE_FLUSH_QUEUE)
                 if item['submission_status'] == 'submitted_only']
    assert [item['submit_ns'] for item in submitted] == [1060700000]


def test_unproven_previous_boundary_keeps_association_unresolved(tmp_path):
    events = acquire_markers(1061.0, 1062.5, UNPROVEN_PREV_QUEUE, 907) + \
        [flush_marker(1065.0, UNPROVEN_PREV_QUEUE, 907)] + \
        acquire_markers(1066.0, 1067.5, UNPROVEN_PREV_QUEUE, 907) + \
        [release_marker(1068.0, UNPROVEN_PREV_QUEUE, 907)]
    window, _ = analyze(tmp_path, 1060, 1080, ledger_mode='diagnose',
                        buffer_events=events)
    generations = [item for item in submissions_for(window, UNPROVEN_PREV_QUEUE)
                   if item['submission_status'] == 'generation']
    assert len(generations) == 2
    second = [item for item in generations if item['release_ns'] == 1068000000][0]
    # The previous generation is still open, so no trusted lower boundary
    # exists for the second submit: keep it unresolved, do not bind the flush.
    assert second['submit_ns'] is None
    assert second['submit_association'] == 'unresolved'
    submitted = [item for item in submissions_for(window, UNPROVEN_PREV_QUEUE)
                 if item['submission_status'] == 'submitted_only']
    assert [item['submit_ns'] for item in submitted] == [1065000000]


def test_previous_generation_outside_window_supplies_boundary(tmp_path):
    events = acquire_markers(1050.0, 1051.5, OUTSIDE_PREV_QUEUE, 908) + \
        [release_marker(1055.0, OUTSIDE_PREV_QUEUE, 908),
         flush_marker(1059.0, OUTSIDE_PREV_QUEUE, 908)] + \
        acquire_markers(1062.0, 1063.5, OUTSIDE_PREV_QUEUE, 908) + \
        [release_marker(1064.0, OUTSIDE_PREV_QUEUE, 908)]
    window, _ = analyze(tmp_path, 1060, 1080, ledger_mode='diagnose',
                        buffer_events=events)
    generations = [item for item in submissions_for(window, OUTSIDE_PREV_QUEUE)
                   if item['submission_status'] == 'generation']
    assert len(generations) == 1
    # The previous release (1055) and the unique flush (1059) are outside the
    # window; shared source evidence still proves the submit fact.
    assert generations[0]['submit_ns'] == 1059000000
    assert generations[0]['submit_kind'] == 'flush'
    assert generations[0]['submit_association'] == 'same_queue_sequence_before_acquire'
    assert [item for item in submissions_for(window, OUTSIDE_PREV_QUEUE)
            if item['submission_status'] == 'submitted_only'] == []


def test_lifecycle_cap_reports_exact_omitted_rows(tmp_path):
    events = []
    for index in range(130):
        base = 1060.0 + 0.1 * index
        events.extend(compact_acquire(base, TRUNCATED_QUEUE, 909))
        events.append(compact_release(base + 0.07, TRUNCATED_QUEUE, 909))
    window, _ = analyze(tmp_path, 1060, 1080, ledger_mode='diagnose',
                        buffer_events=events)
    ledger = ledger_of(window)
    assert ledger['truncated'] is True and ledger['status'] == 'partial'
    generations = [item for item in submissions_for(window, TRUNCATED_QUEUE)
                   if item['submission_status'] == 'generation']
    assert len(generations) == 128
    scopes = [item for item in ledger['truncated_scopes']
              if item['kind'] == 'submission' and item['id'] == 'buffer_lifecycle']
    assert len(scopes) == 1
    # The accessor reports an exact unique-eligible omitted count.
    assert scopes[0]['affected_rows'] == 2
    assert scopes[0]['limit'] == 128
    assert all(item['submit_association'] == 'unresolved' for item in generations)


def test_flush_cap_reports_limit_not_fake_omitted(tmp_path):
    events = [compact_flush(1060.0 + 0.1 * index, FLUSH_CAP_QUEUE, 1000 + index)
              for index in range(130)]
    window, _ = analyze(tmp_path, 1060, 1080, ledger_mode='diagnose',
                        buffer_events=events)
    ledger = ledger_of(window)
    assert ledger['truncated'] is True and ledger['status'] == 'partial'
    scopes = [item for item in ledger['truncated_scopes']
              if item['kind'] == 'event' and item['id'] == 'queue_generations']
    assert len(scopes) == 1
    # queue_generations only reports a cap flag: never invent an omitted count.
    assert scopes[0]['affected_rows'] is None
    assert scopes[0]['limit'] == 128


def test_interval_cap_is_reported_with_unknown_omitted(tmp_path):
    window, _ = analyze(tmp_path, 1140, 2500, ledger_mode='diagnose',
                        extra_cycles=34)
    ledger = ledger_of(window)
    assert len(ledger['fence_intervals']) == 32
    assert ledger['truncated'] is True and ledger['status'] == 'partial'
    scopes = [item for item in ledger['truncated_scopes'] if item['kind'] == 'interval']
    assert len(scopes) == 1
    assert scopes[0]['id'] == 'fence_wait_pairs'
    assert scopes[0]['affected_rows'] is None
    assert scopes[0]['limit'] == 32


def test_multi_source_keeps_independent_ledgers(tmp_path):
    events = lifecycle_events()
    sources = []
    for source_id in ('ledgerA', 'ledgerB'):
        path = build_trace(tmp_path / (source_id + '.ftrace'), buffer_events=events)
        sources.append(_source(source_id, path, platform='guest',
                               sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    rows = [dict(row=2, source_id='ledgerA', kind='fence-gap', start_ms=1060, end_ms=1080,
                 platform='guest', thread_id=100, refresh_hz=60,
                 application_name='com.example.app'),
            dict(row=3, source_id='ledgerB', kind='fence-gap', start_ms=1060, end_ms=1080,
                 platform='guest', thread_id=100, refresh_hz=60,
                 application_name='com.example.app')]
    analysis = _execute(tmp_path, sources, kind='fence-gap', rows=rows, ledger_mode='diagnose')
    windows = [project_previews(item)
               for item in analysis['analysis']['window_calculations']]
    assert len(windows) == 2
    ledgers = [ledger_of(window) for window in windows]
    assert all(ledgers), 'each source keeps its own ledger'
    assert {ledger['window']['source_id'] for ledger in ledgers} == {'ledgerA', 'ledgerB'}
    instances, submissions = set(), set()
    for ledger in ledgers:
        source_id = ledger['window']['source_id']
        for layer in ledger['layer_observations']:
            assert source_id in layer['instance_id']
            instances.add(layer['instance_id'])
            for row in layer['submissions']:
                assert source_id in row['submission_instance']
                submissions.add(row['submission_instance'])
    queues = {layer['queue_id'] for ledger in ledgers for layer in ledger['layer_observations']}
    assert len(instances) == 2 * len(queues)
    # Identical traces in two sources never share an identity.
    assert len(submissions) == sum(len(layer['submissions'])
                                   for ledger in ledgers
                                   for layer in ledger['layer_observations'])


def test_missing_lifecycle_keeps_candidate(tmp_path):
    window, _ = analyze(tmp_path, 1060, 1080, ledger_mode='diagnose', with_buffers=True)
    layers = ledger_of(window)['layer_observations']
    assert layers
    for layer in layers:
        assert layer['identity_status'] in ('candidate', 'unresolved')
        assert layer['thread_incarnation'] is None


def test_independent_queues_are_not_merged(tmp_path):
    window, _ = analyze(tmp_path, 1060, 1080, ledger_mode='diagnose', with_buffers=True)
    layers = ledger_of(window)['layer_observations']
    queues = {layer['queue_id'] for layer in layers}
    instances = {layer['instance_id'] for layer in layers}
    assert len(queues) == 2
    assert len(instances) == 2
    assert all('8005819041440' in instance or '8005819041453' in instance for instance in instances)


def test_marker_coverage_is_not_faked_complete(tmp_path):
    window, _ = analyze(tmp_path, 1060, 1080, ledger_mode='diagnose')
    ledger = ledger_of(window)
    coverage = {row['family']: row for row in ledger['coverage']}
    for family in ('flush_marker', 'acquire_marker', 'commit_marker'):
        row = coverage[family]
        assert row['marker_specific'] is False
        assert row['status'] != 'complete'
    # Raw families reuse their actual receipts instead of a hardcoded status.
    for family in ('binder', 'present_signals', 'thread_lifecycle'):
        row = coverage[family]
        assert row['marker_specific'] is False
        assert row['source_api'] == 'fact_family_coverage'
        assert row['status'] in ('complete', 'partial', 'unavailable')
    assert coverage['present_signals']['status'] == 'unavailable'  # adapter not configured
    assert coverage['thread_lifecycle']['status'] == 'complete'
    # A direct text trace has no FrameTimeline import.
    assert coverage['frame_timeline']['status'] == 'unavailable'
    assert coverage['frame_timeline']['source_api'] == 'fact_capabilities_frame_timeline'
    assert coverage['frame_timeline']['reason']
    sources = {row['kind']: row for row in ledger['sources']}
    assert sources['frame_timeline']['status'] == 'unavailable'


def test_diagnose_is_deterministic_across_five_runs(tmp_path):
    results = []
    for index in range(5):
        window, _ = analyze(tmp_path / ('run%d' % index), 1060, 1080, ledger_mode='diagnose')
        results.append(json.dumps(ledger_of(window), sort_keys=True))
    assert len(set(results)) == 1


def test_two_windows_keep_two_ledgers(tmp_path):
    rows = [
        dict(row=2, source_id='ledger', kind='fence-gap', start_ms=1060, end_ms=1080,
             platform='guest', thread_id=100, refresh_hz=60, application_name='com.example.app'),
        dict(row=3, source_id='ledger', kind='fence-gap', start_ms=1060, end_ms=1090,
             platform='guest', thread_id=100, refresh_hz=60, application_name='com.example.app'),
    ]
    _, analysis = analyze(tmp_path, 1060, 1080, ledger_mode='diagnose', rows=rows)
    windows = analysis['window_calculations']
    assert len(windows) == 2
    ledgers = [window.get('presentation_ledgers') for window in windows]
    assert all(ledgers), 'each window must keep its own ledger'
    assert [ledger[0]['window']['row'] for ledger in ledgers] == [2, 3]
    first_interval = ledgers[0][0]['fence_intervals'][0]['interval_id']
    second_interval = ledgers[1][0]['fence_intervals'][0]['interval_id']
    assert ledgers[0][0]['fence_intervals'] and ledgers[1][0]['fence_intervals']
    assert first_interval == second_interval, 'two windows may share the same observed interval'


def test_frame_timeline_family_is_surfaced_with_real_tokens(tmp_path):
    windows, _ = analyze_database(tmp_path)
    ledger = ledger_of(windows[0])
    rows = ledger['frame_timeline']
    assert rows
    app = [row for row in rows if row['surface_token'] == 42 and row['actual']]
    assert len(app) == 1
    assert app[0]['display_token'] == 99 and app[0]['layer_name'] == 'target'
    assert app[0]['start_ns'] == 1000000000 and app[0]['end_ns'] == 1110000000
    assert app[0]['clock_kind'] == 'trace' and app[0]['time_domain'] == 'unknown'
    assert app[0]['presentation_claim'] is False and app[0]['delivery_eligible'] is False
    assert app[0]['frame_timeline_ref'].startswith('frame_timeline/perfetto/actual/')
    assert app[0]['layer_association_status'] == 'candidate'
    sources = {row['kind']: row for row in ledger['sources']}
    assert sources['frame_timeline']['status'] == 'observed'
    coverage = {row['family']: row for row in ledger['coverage']}
    # Import success is observed, but no family receipt proves complete capture
    # or trace-wide coverage.
    assert coverage['frame_timeline']['status'] == 'partial'
    assert coverage['frame_timeline']['source_api'] == 'fact_capabilities_frame_timeline'
    assert coverage['frame_timeline']['coverage'] is None
    assert coverage['frame_timeline']['reason'] == 'frame_timeline_import_succeeded_family_coverage_not_recorded'
    scan = ledger['scan']['frame_timeline']
    assert scan['index_rows'] >= 2 and scan['rows_examined'] <= scan['index_rows']
    assert ledger['presentation_evidence'] == []
    assert 'presented_associated' not in json.dumps(ledger)


def test_frame_timeline_missing_family_is_unavailable_not_faked(tmp_path):
    window, _ = analyze(tmp_path, 1060, 1080, ledger_mode='diagnose')
    ledger = ledger_of(window)
    assert ledger['frame_timeline'] == []
    sources = {row['kind']: row for row in ledger['sources']}
    assert sources['frame_timeline']['status'] == 'unavailable'
    assert sources['frame_timeline']['reason']
    coverage = {row['family']: row for row in ledger['coverage']}
    assert coverage['frame_timeline']['status'] == 'unavailable'
    assert coverage['frame_timeline']['source_api'] == 'fact_capabilities_frame_timeline'
    assert coverage['frame_timeline']['reason']
    assert 'missing:frame_timeline' in [row['id'] for row in ledger['missing']]


def test_frame_timeline_identity_is_stable_across_windows_and_sources(tmp_path):
    path = frame_timeline_database(tmp_path / 'perfetto.db')
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    source = _source('perfetto', path, format='trace_streamer_db', platform='aosp', sha256=digest)
    rows = [dict(row=2, source_id='perfetto', kind='fence-gap', start_ms=1000, end_ms=1120,
                 platform='aosp', thread_id=100, refresh_hz=60, application_name='com.example.app'),
            dict(row=3, source_id='perfetto', kind='fence-gap', start_ms=1000, end_ms=1110,
                 platform='aosp', thread_id=100, refresh_hz=60, application_name='com.example.app')]
    analysis = _execute(tmp_path, [source], kind='fence-gap', rows=rows, ledger_mode='diagnose')
    windows = [project_previews(item) for item in analysis['analysis']['window_calculations']]
    refs = []
    for window in windows:
        app = [row for row in ledger_of(window)['frame_timeline'] if row['surface_token'] == 42 and row['actual']]
        assert len(app) == 1
        refs.append(app[0]['frame_timeline_ref'])
    assert refs[0] == refs[1], 'a window must not change a FrameTimeline row identity'

    shutil.copy2(path, tmp_path / 'perfetto-b.db')
    sources = [
        _source('perfettoA', path, format='trace_streamer_db', platform='aosp', sha256=digest),
        _source('perfettoB', tmp_path / 'perfetto-b.db', format='trace_streamer_db',
                platform='aosp', sha256=digest),
    ]
    rows = [dict(row=2, source_id='perfettoA', kind='fence-gap', start_ms=1000, end_ms=1120,
                 platform='aosp', thread_id=100, refresh_hz=60, application_name='com.example.app'),
            dict(row=3, source_id='perfettoB', kind='fence-gap', start_ms=1000, end_ms=1120,
                 platform='aosp', thread_id=100, refresh_hz=60, application_name='com.example.app')]
    analysis = _execute(tmp_path, sources, kind='fence-gap', rows=rows, ledger_mode='diagnose')
    windows = [project_previews(item) for item in analysis['analysis']['window_calculations']]
    by_source = {}
    for window in windows:
        ledger = ledger_of(window)
        app = [row for row in ledger['frame_timeline'] if row['surface_token'] == 42 and row['actual']]
        assert len(app) == 1
        by_source[ledger['window']['source_id']] = app[0]['frame_timeline_ref']
    assert 'perfettoA' in by_source['perfettoA'] and 'perfettoB' in by_source['perfettoB']
    assert by_source['perfettoA'] != by_source['perfettoB']


def test_frame_timeline_actual_and_expected_same_id_have_distinct_identity(tmp_path):
    path = frame_timeline_database(tmp_path / 'perfetto.db')
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO expected_frame_timeline_slice VALUES"
                   "(100,1050000000,20000000,1,77,99,'expected-dup')")
    windows, _ = analyze_database(tmp_path, path=path)
    rows = ledger_of(windows[0])['frame_timeline']
    actual = [row for row in rows if row['actual'] and '/actual/100' in row['frame_timeline_ref']]
    expected = [row for row in rows if not row['actual']
                and '/expected/100' in row['frame_timeline_ref']]
    assert actual and expected
    assert actual[0]['frame_timeline_ref'] != expected[0]['frame_timeline_ref']
    assert actual[0]['frame_timeline_ref'].startswith('frame_timeline/perfetto/actual/')
    assert expected[0]['frame_timeline_ref'].startswith('frame_timeline/perfetto/expected/')


def test_frame_timeline_empty_import_is_unavailable_not_observed(tmp_path):
    path = frame_timeline_database(tmp_path / 'perfetto.db')
    with sqlite3.connect(path) as db:
        db.execute('DELETE FROM actual_frame_timeline_slice')
        db.execute('DELETE FROM expected_frame_timeline_slice')
    windows, _ = analyze_database(tmp_path, path=path)
    ledger = ledger_of(windows[0])
    assert ledger['frame_timeline'] == []
    sources = {row['kind']: row for row in ledger['sources']}
    # With zero imported rows the capability is unavailable; no empty import is
    # promoted to an observed family.
    assert sources['frame_timeline']['status'] == 'unavailable'
    coverage = {row['family']: row for row in ledger['coverage']}
    assert coverage['frame_timeline']['status'] == 'unavailable'
    assert coverage['frame_timeline']['coverage'] is None
    assert coverage['frame_timeline']['row_count'] == 0
    assert coverage['frame_timeline']['reason']


def test_frame_timeline_import_failure_is_unavailable(tmp_path):
    path = frame_timeline_database(tmp_path / 'perfetto.db', bad_family=True)
    windows, _ = analyze_database(tmp_path, path=path)
    ledger = ledger_of(windows[0])
    assert ledger['frame_timeline'] == []
    sources = {row['kind']: row for row in ledger['sources']}
    assert sources['frame_timeline']['status'] == 'unavailable'
    coverage = {row['family']: row for row in ledger['coverage']}
    assert coverage['frame_timeline']['status'] == 'unavailable'
    assert coverage['frame_timeline']['coverage'] is None
    assert coverage['frame_timeline']['reason']


def test_frame_timeline_window_uses_interval_index_not_full_scan(tmp_path):
    path = frame_timeline_database(tmp_path / 'perfetto.db')
    with sqlite3.connect(path) as db:
        # 150 closed rows before the window, 150 after it.
        db.executemany(
            'INSERT INTO actual_frame_timeline_slice VALUES(?,?,?,?,?,?,?,?,?,?,?)',
            [(200 + index, 0 if index < 150 else 1200000000, 10000000, 1, 1000 + index,
              99, 'bulk-%d' % index, 'On-time Present', 1, 'Valid Prediction', 'None')
             for index in range(300)])
        # A long expected row starts before the window and ends inside it.
        db.execute('UPDATE expected_frame_timeline_slice SET ts=900000000,dur=200000000 WHERE id=50')
    rows = [
        dict(row=2, source_id='perfetto', kind='fence-gap', start_ms=1000, end_ms=1120,
             platform='aosp', thread_id=100, refresh_hz=60, application_name='com.example.app'),
        dict(row=3, source_id='perfetto', kind='fence-gap', start_ms=1000, end_ms=1110,
             platform='aosp', thread_id=100, refresh_hz=60, application_name='com.example.app'),
    ]
    windows, _ = analyze_database(tmp_path, path=path, rows=rows)
    assert len(windows) == 2
    for window in windows:
        ledger = ledger_of(window)
        rows = ledger['frame_timeline']
        assert any(row['start_ns'] == 900000000 and row['actual'] is False for row in rows)
        assert all(900000000 <= row['start_ns'] < 1120000000 for row in rows)
        scan = ledger['scan']['frame_timeline']
        assert scan['index_rows'] == 304
        assert scan['rows_examined'] <= 8
        assert scan['rows_examined'] < scan['index_rows']


def test_commit_window_uses_interval_index_not_full_scan(tmp_path):
    rows = [
        dict(row=2, source_id='ledger', kind='fence-gap', start_ms=1060, end_ms=1080,
             platform='guest', thread_id=100, refresh_hz=60, application_name='com.example.app'),
        dict(row=3, source_id='ledger', kind='fence-gap', start_ms=1060, end_ms=1070,
             platform='guest', thread_id=100, refresh_hz=60, application_name='com.example.app'),
    ]
    window, analysis = analyze(tmp_path, 1060, 1080, ledger_mode='diagnose',
                               extra_cycles=200, rows=rows)
    windows = [project_previews(item) for item in analysis['window_calculations']]
    assert len(windows) == 2
    for item in windows:
        ledger = ledger_of(item)
        scan = ledger['scan']['commit']
        assert scan['index_rows'] == 203
        assert scan['rows_examined'] <= 4
        assert scan['rows_examined'] < scan['index_rows']
        assert len(ledger['commits']) == 1


def test_present_signal_scan_uses_time_lower_bound(tmp_path):
    adapter = dict(event_names=['fence_signal'], display_field='display_id',
                   layer_field='layer_id', sequence_field='active_sequence',
                   slot_field='slot_index', refresh_hz_field='refresh_hz',
                   virtual_field='virtual_display', assume_continuous=False)
    source = _source('direct', FACT_TRACE, platform='all', present_fence_adapter=adapter)
    wide = dict(row=2, source_id='direct', kind='fence-gap', start_ms=0, end_ms=100000,
                platform='aosp', thread_id=100, refresh_hz=60,
                application_name='com.example.app')
    analysis = _execute(tmp_path, [source], kind='fence-gap', rows=[wide],
                        ledger_mode='diagnose', present_adapter=adapter)
    ledger = ledger_of(project_previews(analysis['analysis']['window_calculations'][0]))
    explicit = [signal for signal in ledger['display_signals']
                if signal['semantics'] == 'configured_present_signal']
    assert explicit
    wide_scan = ledger['scan']['present_signals']
    assert wide_scan['rows_examined'] == wide_scan['family_rows']
    start_ms = max(signal['time_ns'] for signal in explicit) // 1000000 + 5
    narrow = dict(wide, row=3, start_ms=start_ms, end_ms=start_ms + 20)
    analysis = _execute(tmp_path, [source], kind='fence-gap', rows=[narrow],
                        ledger_mode='diagnose', present_adapter=adapter)
    narrow_ledger = ledger_of(project_previews(analysis['analysis']['window_calculations'][0]))
    narrow_scan = narrow_ledger['scan']['present_signals']
    assert narrow_scan['family_rows'] == wide_scan['family_rows'] > 0
    assert narrow_scan['rows_examined'] == 0
    assert not [signal for signal in narrow_ledger['display_signals']
                if signal['semantics'] == 'configured_present_signal']


def test_frame_timeline_duplicate_token_is_ambiguous_not_forced(tmp_path):
    path = frame_timeline_database(tmp_path / 'perfetto.db')
    with sqlite3.connect(path) as db:
        db.execute('INSERT INTO actual_frame_timeline_slice SELECT 102,ts,dur,upid,'
                   'surface_frame_token,display_frame_token,layer_name,present_type,'
                   'on_time_finish,prediction_type,jank_type FROM actual_frame_timeline_slice WHERE id=100')
    windows, _ = analyze_database(tmp_path, path=path)
    ledger = ledger_of(windows[0])
    app = [row for row in ledger['frame_timeline'] if row['surface_token'] == 42 and row['actual']]
    assert len(app) == 2
    assert {row['layer_association_status'] for row in app} == {'ambiguous'}
    assert all(row['presentation_claim'] is False for row in ledger['frame_timeline'])
    assert ledger['presentation_evidence'] == []
    assert 'presented_associated' not in json.dumps(ledger)


def test_commit_layers_are_candidates_not_stable_identity(tmp_path):
    marker = ('H:CommitLayers rate:60,now:1065000000,vsyncId:11,size:2,'
              'Names:SurfaceA,zorder: 0,SurfaceB,zorder: 1,')
    window, _ = analyze(tmp_path, 1060, 1080, ledger_mode='diagnose', commit_override=marker)
    commits = [row for row in ledger_of(window)['commits'] if row['vsync_id'] == 11]
    assert len(commits) == 1
    commit = commits[0]
    assert commit['declared_size'] == 2 and commit['parsed_layer_count'] == 2
    assert commit['names_count_matches_size'] is True and commit['names_truncated'] is False
    assert commit['names_complete'] is True
    assert commit['layer_identity_complete'] is False
    assert [row['surface_name'] for row in commit['layers']] == ['SurfaceA', 'SurfaceB']
    assert [row['zorder'] for row in commit['layers']] == [0, 1]
    assert {row['identity_status'] for row in commit['layers']} == {'candidate'}
    assert commit['status'] == 'partial' and commit['reason']
    assert ledger_of(window)['presentation_evidence'] == []


def test_commit_layers_missing_truncated_and_duplicate_are_not_proven(tmp_path):
    marker = 'H:CommitLayers vsyncId:11'
    window, _ = analyze(tmp_path / 'missing', 1060, 1080, ledger_mode='diagnose',
                        commit_override=marker)
    commit = [row for row in ledger_of(window)['commits'] if row['vsync_id'] == 11][0]
    assert commit['declared_size'] is None and commit['parsed_layer_count'] == 0
    assert commit['names_complete'] is False and commit['layer_identity_complete'] is False
    assert commit['names_count_matches_size'] is False
    assert 'missing:commit_layer_identity' in [row['id'] for row in ledger_of(window)['missing']]

    marker = ('H:CommitLayers rate:60,now:1065000000,vsyncId:11,size:3,'
              'Names:SurfaceA,zorder: 0,SurfaceB,zorder: 1,')
    window, _ = analyze(tmp_path / 'truncated', 1060, 1080, ledger_mode='diagnose',
                        commit_override=marker)
    commit = [row for row in ledger_of(window)['commits'] if row['vsync_id'] == 11][0]
    assert commit['declared_size'] == 3 and commit['parsed_layer_count'] == 2
    assert commit['names_truncated'] is True and commit['names_complete'] is False
    assert commit['names_count_matches_size'] is False
    assert commit['layer_identity_complete'] is False

    marker = ('H:CommitLayers rate:60,now:1065000000,vsyncId:11,size:2,'
              'Names:SameLayer,zorder: 0,SameLayer,zorder: 1,')
    window, _ = analyze(tmp_path / 'duplicate', 1060, 1080, ledger_mode='diagnose',
                        commit_override=marker)
    commit = [row for row in ledger_of(window)['commits'] if row['vsync_id'] == 11][0]
    assert commit['names_complete'] is True and commit['layer_identity_complete'] is False
    assert {row['identity_status'] for row in commit['layers']} == {'ambiguous'}


def test_configured_trace_signals_do_not_invent_display_ticks(tmp_path):
    adapter = dict(event_names=['fence_signal'], display_field='display_id',
                   layer_field='layer_id', sequence_field='active_sequence',
                   slot_field='slot_index', refresh_hz_field='refresh_hz',
                   virtual_field='virtual_display', assume_continuous=False)
    source = _source('direct', FACT_TRACE, platform='all', present_fence_adapter=adapter)
    row = dict(row=2, source_id='direct', kind='fence-gap', start_ms=0, end_ms=100000,
               platform='aosp', thread_id=100, refresh_hz=60,
               application_name='com.example.app')
    analysis = _execute(tmp_path, [source], kind='fence-gap', rows=[row],
                        ledger_mode='diagnose', present_adapter=adapter)
    window = project_previews(analysis['analysis']['window_calculations'][0])
    ledger = ledger_of(window)
    explicit = [signal for signal in ledger['display_signals']
                if signal['semantics'] == 'configured_present_signal']
    assert explicit
    for signal in explicit:
        # signal_ns is Trace event time; the adapter names do not prove a
        # display clock or a presentation deadline.
        assert signal['clock_kind'] == 'trace'
        assert signal['time_domain'] == 'unknown'
        assert signal['timestamp_semantics'] == 'trace_event_time'
        assert signal['role'] == 'presentation_tick'
        assert signal['role_basis'] == 'configured_present_signal'
        assert signal['signal_status'] == 'unknown'
        assert signal['delivery_eligible'] is False
        assert signal['source'] == 'present_signals'
    for interval in ledger['fence_intervals']:
        axis = interval['opportunity_axis']
        assert axis['status'] != 'observed'
        assert axis['opportunities'] == []
    coverage = {row['family']: row for row in ledger['coverage']}
    assert coverage['present_signals']['source_api'] == 'fact_family_coverage'
    assert coverage['present_signals']['status'] in ('complete', 'partial')
    assert ledger['presentation_evidence'] == []
    assert 'presented_associated' not in json.dumps(ledger)


def test_rendering_ticks_are_not_display_opportunities(tmp_path):
    # ReceiveVsync / render ticks exist, but no present-signal family and no
    # display clock mapping: nothing may be upgraded to an observed display tick.
    window, _ = analyze(tmp_path, 1060, 1080, ledger_mode='diagnose', with_buffers=True)
    ledger = ledger_of(window)
    assert not [signal for signal in ledger['display_signals']
                if signal['semantics'] == 'configured_present_signal']
    for interval in ledger['fence_intervals']:
        axis = interval['opportunity_axis']
        assert axis['status'] != 'observed'
        assert axis['opportunities'] == []
    assert ledger['presentation_evidence'] == []