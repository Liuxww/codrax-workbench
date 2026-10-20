"""M1: present_fence_gap is a proven adjacent wait-return endpoint delta.

Contract (docs/architecture-v1/contracts.md):
- fence_boundary keeps [first fence start, last fence end) unchanged;
- present_fence_gap is carried only for an adjacent, serial-continuous
  wait-return endpoint pair from the same display stream;
- a multi-period boundary, a single boundary endpoint or an undecidable pair
  keeps the boundary and the frame investigation but emits no single gap;
- the absence diagnostic exists only when the bounded match produced a usable
  boundary pair; ambiguous or unavailable matches keep the pre-existing
  fallback and gain no new field;
- the reverse path keeps its own basis and is never relabelled as a wait delta.

Coverage note: the production chain does not currently expose usable
fence_window_contributions receipts to Python, so these tests only verify the
gap feed into `_native_explanation_coverage_inputs`. Denominator clipping,
explanation union and the `complete` branch remain an existing coverage gap and
are not part of this acceptance.
"""
import hashlib

from test_native_parallel_1_sources_scopes import _execute, _source
from perfsage.vnext.native_preview_projection import project_previews

NAMES = {100: 'com.example.app', 101: 'RenderThread', 300: 'render_service',
         302: 'CompThread_0', 303: 'PresentFence_0',
         # Buffer marker threads are separate from the fence/commit stack: the
         # function tree nests by B/E order, so overlapping spans on one thread
         # would mis-parent (or drop) the acquire sequence and flush markers.
         304: 'BufferQueue_0', 305: 'BufferReturn_0', 306: 'BufferFlush_0'}
PIDS = {100: 100, 101: 100, 300: 300, 302: 300, 303: 300, 304: 300, 305: 300, 306: 300}


def build_trace(path, *, unclosed_wait=False, serials=(10, 11, 12), extra_display=False,
                no_waits=False, with_buffers=False, buffer_events=(), extra_cycles=0,
                commit_override=None):
    rows = []

    def event(ms, tid, body):
        rows.append((ms, len(rows),
                     '%s-%d (%d) [000] .... %.9f: %s\n'
                     % (NAMES[tid], tid, PIDS[tid], ms / 1000.0, body)))

    def call(a, b, tid, name):
        event(a, tid, 'print: B|%d|%s' % (PIDS[tid], name))
        event(b, tid, 'print: E|%d' % PIDS[tid])

    def cycle(a, b, serial, vsync):
        call(a, b, 302, 'H:ProcessComposerFrame screenId:0')
        if commit_override is not None and serial == serials[1]:
            call(a + 0.5, b - 0.5, 302, commit_override)
        else:
            call(a + 0.5, b - 0.5, 302,
                 'H:CommitLayers rate:60,now:%d,vsyncId:%d' % (int(vsync * 1000000), vsync))
        call(a + 10, a + 11, 302, 'H:PresentFence_0 %d' % serial)

    # Three consecutive present cycles; waits are the endpoint evidence.
    cycle(1020, 1040, serials[0], 1025)
    cycle(1060, 1080, serials[1], 1065)
    cycle(1140, 1160, serials[2], 1145)
    if not no_waits:
        call(1050, 1053, 303, 'H:Waiting for PresentFence_0 %d' % serials[0])
        call(1075, 1078, 303, 'H:Waiting for PresentFence_0 %d' % serials[1])
        call(1150, 1153, 303, 'H:Waiting for PresentFence_0 %d' % serials[2])
    # Extra serial-continuous cycles used to exceed the interval row cap.
    for index in range(extra_cycles):
        start = 1180 + 40 * index
        serial = serials[2] + 1 + index
        cycle(start, start + 20, serial, start + 5)
        if not no_waits:
            call(start + 30, start + 33, 303,
                 'H:Waiting for PresentFence_0 %d' % serial)
    if extra_display:
        # A second display domain before the window start makes the boundary
        # bracket ambiguous; the bounded path then has no usable match.
        call(1040, 1043, 303, 'H:Waiting for PresentFence_1 99')
    if unclosed_wait:
        # A wait without its closing E must never enter the endpoint stream.
        event(1090, 303, 'print: B|300|H:Waiting for PresentFence_0 13')
    if with_buffers:
        # Two independent BufferQueue producers: distinct queue ids, and a same
        # sequence shape so the ledger must not merge them by name or number.
        # Marker spellings carry the separators the production parsers require:
        # the lifecycle index needs "name: <node> queueId:" and
        # "acquire buffer sequence: <seq>"; the content index accepts both.
        for queue, sequence, base in ((8005819041440, 679, 1062), (8005819041453, 681, 1070)):
            call(base, base + 3, 101, 'H:ReceiveVsync name:rs 1')
            call(base + 0.5, base + 4, 304, 'H:AcquireBuffer name: appSurface queueId:%d' % queue)
            call(base + 1, base + 2, 304, 'H:acquire buffer sequence: %d' % sequence)
            call(base + 2, base + 3, 306, 'H:FlushBuffer name: appSurface queueId:%d, sequence:%d' % (queue, sequence))
    # Explicit lifecycle script: (tid, start_ms, end_ms, marker name). Used by the
    # M2 ledger acceptance to observe acquires, releases, flushes and reuse.
    for tid, start, end, name in buffer_events:
        call(start, end, tid, name)
    # One long application frame with real CPU Running, so the frame is found,
    # investigated and can feed the contribution receipt.
    event(1054.9, 100,
          'sched_switch: prev_pid=0 prev_prio=120 prev_state=R+ ==> next_pid=100 next_prio=100')
    call(1055, 1105, 100, 'Choreographer#doFrame 42')
    call(1056, 1059, 101, 'DrawFrames 42')
    call(1061, 1102, 100, 'shader_compile')
    event(1102.1, 100,
          'sched_switch: prev_pid=100 prev_prio=100 prev_state=S ==> next_pid=0 next_prio=120')
    path.write_text(''.join(line for _, _, line in sorted(rows)), encoding='utf-8')
    return path


def analyze(tmp_path, start_ms, end_ms, **options):
    path = build_trace(tmp_path / 'gap-endpoints.ftrace', **options)
    source = _source('gap', path, platform='guest',
                     sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row = dict(row=2, source_id='gap', kind='fence-gap', start_ms=start_ms, end_ms=end_ms,
               platform='guest', thread_id=100, refresh_hz=60,
               application_name='com.example.app')
    analysis = _execute(tmp_path, [source], kind='fence-gap', rows=[row])['analysis']
    calculation = analysis['window_calculations'][0]
    return project_previews(calculation), analysis


def find_key(node, key):
    if isinstance(node, dict):
        if key in node:
            return node[key]
        for value in node.values():
            found = find_key(value, key)
            if found is not None:
                return found
    elif isinstance(node, list):
        for value in node:
            found = find_key(value, key)
            if found is not None:
                return found
    return None


def test_adjacent_continuous_pair_emits_wait_return_delta(tmp_path):
    window, analysis = analyze(tmp_path, 1060, 1080)
    decision = window['frame_decision']
    gap = decision['present_fence_gap']
    # Wait 10 ends at 1053 ms, wait 11 ends at 1078 ms: 25 ms endpoint delta.
    assert (gap['start_ns'], gap['end_ns']) == (1053000000, 1078000000)
    assert gap['duration_ns'] == 25000000
    assert gap['basis'] == 'wait_return_endpoint_delta'
    assert gap['adjacency'] == 'proven'
    assert gap['timestamp_semantics'] == 'wait_return_upper_bound'
    # fence_boundary still starts at the fence start, not at the wait end.
    boundary = decision['fence_boundary']
    assert (boundary['start_ns'], boundary['end_ns']) == (1050000000, 1078000000)
    assert boundary['basis'] == 'strict_predecessor_fence_start_to_last_end'
    # The frame investigation is unchanged: the app frame is still selected.
    assert [frame['frame_identity'] for frame in decision['candidate_frames']] == [42]
    assert decision['kind'] == 'long_frame'


def test_multi_period_boundary_keeps_investigation_without_gap(tmp_path):
    window, analysis = analyze(tmp_path, 1060, 1155)
    decision = window['frame_decision']
    assert decision.get('present_fence_gap') is None
    assert decision['present_fence_gap_absent']['reason'] == 'endpoints_not_adjacent'
    boundary = decision['fence_boundary']
    assert (boundary['start_ns'], boundary['end_ns']) == (1050000000, 1153000000)
    assert decision['frame_search_source'] == 'fence_frame_pipeline'
    assert analysis['window_calculations'][0]['status'] == 'analyzed'
    # Input counting and frame investigation are preserved.
    assert [frame['frame_identity'] for frame in decision['candidate_frames']] == [42]
    assert decision['kind'] == 'long_frame'


def test_single_boundary_endpoint_has_no_gap(tmp_path):
    window, _ = analyze(tmp_path, 1060, 1065)
    decision = window['frame_decision']
    assert decision.get('present_fence_gap') is None
    assert decision['present_fence_gap_absent']['reason'] == 'single_endpoint'
    assert (decision['fence_boundary']['start_ns'], decision['fence_boundary']['end_ns']) == (
        1050000000, 1053000000)


def test_unclosed_wait_never_becomes_an_endpoint(tmp_path):
    window, analysis = analyze(tmp_path, 1085, 1095, unclosed_wait=True)
    decision = window['frame_decision']
    assert decision.get('present_fence_gap') is None
    assert decision['present_fence_gap_absent']['reason'] == 'single_endpoint'
    quality = find_key(analysis, 'gap_absent_reason')
    assert quality == 'single_endpoint'
    # The unclosed serial 13 (1090 ms) must not shift the boundary end.
    assert decision['fence_boundary']['end_ns'] == 1078000000


def test_serial_break_is_reported_as_not_continuous(tmp_path):
    window, _ = analyze(tmp_path, 1060, 1080, serials=(10, 12, 13))
    decision = window['frame_decision']
    assert decision.get('present_fence_gap') is None
    assert decision['present_fence_gap_absent']['reason'] == 'serial_not_continuous'
    boundary = decision['fence_boundary']
    assert (boundary['start_ns'], boundary['end_ns']) == (1050000000, 1078000000)


def test_ambiguous_display_domain_adds_no_gap_diagnostic(tmp_path):
    window, analysis = analyze(tmp_path, 1060, 1080, extra_display=True)
    decision = window['frame_decision']
    assert decision.get('present_fence_gap') is None
    # No usable bounded match: the pre-existing fallback keeps its own reason
    # and gains no new absence field.
    assert decision.get('present_fence_gap_absent') is None
    assert find_key(analysis, 'gap_absent_reason') is None


def test_missing_start_endpoint_never_fabricates_a_wait_delta(tmp_path):
    window, analysis = analyze(tmp_path, 1030, 1045)
    decision = window['frame_decision']
    assert decision.get('present_fence_gap') is None
    assert decision.get('present_fence_gap_absent') is None
    assert decision['frame_search_source'] != 'fence_frame_pipeline'
    quality = find_key(analysis, 'gap_start_ns')
    assert quality in (-1, None)


def coverage_inputs(analysis):
    return analysis['window_calculations'][0].get('_native_explanation_coverage_inputs') or {}


def first_cause(analysis):
    details = analysis['window_calculations'][0].get('details') or []
    return (details[0].get('primary_conclusion') or {}) if details else {}


def test_contribution_feed_uses_the_proven_gap(tmp_path):
    window, analysis = analyze(tmp_path, 1060, 1080)
    gap = window['frame_decision']['present_fence_gap']
    fed = find_key(coverage_inputs(analysis), 'present_fence_gap')
    assert fed and fed['duration_ns'] == gap['duration_ns']
    assert (fed['start_ns'], fed['end_ns']) == (gap['start_ns'], gap['end_ns'])
    assert fed['basis'] == 'wait_return_endpoint_delta'
    # The investigated first cause and its impact are unchanged by the gap fix.
    primary = first_cause(analysis)
    assert primary['mechanism'] == 'function_load'
    assert primary['status'] == 'supported'
    assert primary['impact_duration_ns'] == 41000000
    # The coverage receipt stays insufficient because no explanation receipts
    # were produced for this synthetic frame; the gap feed is still recorded.
    assert analysis['window_calculations'][0]['explanation_coverage']['status'] == 'insufficient'


def test_coverage_feed_records_gap_absence_without_losing_investigation(tmp_path):
    _, analysis = analyze(tmp_path, 1060, 1155)
    inputs = coverage_inputs(analysis)
    assert find_key(inputs, 'present_fence_gap') is None
    absent = find_key(inputs, 'present_fence_gap_absent')
    assert absent and absent['reason'] == 'endpoints_not_adjacent'
    primary = first_cause(analysis)
    assert primary['mechanism'] == 'function_load'
    assert primary['status'] == 'supported'
    assert primary['impact_duration_ns'] == 41000000
    assert analysis['window_calculations'][0]['explanation_coverage']['status'] == 'insufficient'
