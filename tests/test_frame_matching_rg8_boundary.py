"""RG8 revise (RP31.P04 / RP32.F02): lifecycle and input attribution boundaries.

These are *revision* checks for M01: they pin what the production matching path
must not do (exclude frames because of an Activity name, or prove an operation
trigger from one input mark) and record the remaining gaps. Nothing here adds
an authorization or trigger rule; the shared C++ matcher and the operation
directory stay the only decision points.

Each test feeds real synthetic raw text input into the formal native path
(run admission -> native unit -> persisted matching document). The compact
frame-card report no longer retains the full matching audit; inspect the
actual native result rather than asserting against that report projection. Two harness
seams are environmental: HTML rendering is skipped (jinja2 2.11 lacks
`pass_eval_context`) and `tempfile.mkdtemp` keeps inherited permissions because
this sandbox cannot write inside mode-0700 directories.
"""
import json
import os
import tempfile
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_frame_matching_parity import _native
from test_native_parallel_1_sources_scopes import _config, _source

APP = 'com.example.app'
FIXTURE_THREAD = 100

LIFECYCLE = ('ActivityStart', 'ActivityResume', 'ActivityPause', 'ActivityStop')


@pytest.fixture(autouse=True)
def harness(tmp_path, monkeypatch):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'frame-marker.sqlite'))
    import perfsage.vnext.engine as engine_module
    import perfsage.vnext.run_publication as publication
    monkeypatch.setattr(publication, 'render_run', lambda run: None)
    monkeypatch.setattr(engine_module, 'render_run', lambda run: None)
    original = tempfile.mkdtemp

    def mkdtemp(suffix=None, prefix=None, dir=None):
        suffix = suffix or ''
        prefix = prefix or 'tmp'
        directory = dir or tempfile.gettempdir()
        for _ in range(200):
            candidate = os.path.join(directory, prefix + next(tempfile._get_candidate_names()) + suffix)
            try:
                os.mkdir(candidate)
            except FileExistsError:
                continue
            return candidate
        raise FileExistsError('no usable temporary directory name found')

    monkeypatch.setattr(tempfile, 'mkdtemp', mkdtemp)
    yield
    monkeypatch.setattr(tempfile, 'mkdtemp', original)


def _header(tid, stamp, body, name=APP):
    return '%s-%d (%d) [000] .... %.9f: %s\n' % (name, tid, tid, stamp, body)


def trace(path, frames, extra=()):
    """Raw ftrace with doFrame frames plus explicit marker spans.

    `frames` rows are (identity, start_s, duration_s, markers). `extra` rows are
    (start_s, name, tid, thread_name) and become single marker spans, which is
    how lifecycle (Activity*) and input (ACTION_*) calls appear to the matcher.
    """
    events = []
    def event(t, body, tid=FIXTURE_THREAD, name=APP):
        events.append((t, _header(tid, t, body, name)))
    event(.9, 'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R '
              '==> next_comm=%s next_pid=%d next_prio=120' % (APP, FIXTURE_THREAD))
    functions = []
    for identity, start, duration, markers in frames:
        end = start + duration
        root_id = len(functions)
        functions.append(dict(id=root_id, parent_id=None, name='Choreographer#doFrame %d' % identity,
                              start_ns=round(start * 1e9), end_ns=round(end * 1e9)))
        event(start, 'print: B|%d|Choreographer#doFrame %d' % (FIXTURE_THREAD, identity))
        for index, marker in enumerate(markers):
            left = start + .0001 * (index + 1)
            right = min(end - .00001, left + .00005)
            event(left, 'print: B|%d|' % FIXTURE_THREAD + marker)
            event(right, 'print: E')
            functions.append(dict(id=len(functions), parent_id=root_id, name=marker,
                                  start_ns=round(left * 1e9), end_ns=round(right * 1e9)))
        event(end, 'print: E')
    for start, name, tid, thread_name in extra:
        event(start, 'print: B|%d|%s' % (tid, name), tid=tid, name=thread_name)
        event(start + .0002, 'print: E', tid=tid, name=thread_name)
        functions.append(dict(id=len(functions), parent_id=None, name=name,
                              start_ns=round(start * 1e9), end_ns=round((start + .0002) * 1e9)))
    event(max(t for t, _ in events) + .01,
          'sched_switch: prev_comm=%s prev_pid=%d prev_prio=120 prev_state=S '
          '==> next_comm=swapper next_pid=0 next_prio=120' % (APP, FIXTURE_THREAD))
    path.write_text(''.join(line for _, line in sorted(events)), encoding='utf-8')
    return path


def _operation_scopes(manifest, *, start_us=800000, end_us=1800000, name='open'):
    rows = []
    for row in manifest['sources']:
        rows.append(dict(side=row['side'], source_id=row['source_id'],
                         application_name=APP, test_case_name='case',
                         test_case_execution_id='A', operation_name=name, operation_index=1,
                         start_us=start_us, end_us=end_us, time_domain='trace'))
    return rows


def analyze(tmp_path, target_frames, baseline_frames, *, target_extra=(), baseline_extra=(),
            operation=True, patch=None, run_id='rg8'):
    from perfsage.vnext.engine import create_run
    from perfsage.vnext.native_result_projection import trace_result
    root = tmp_path / run_id
    root.mkdir(parents=True, exist_ok=True)
    target = trace(root / 'target.ftrace', target_frames, target_extra)
    baseline = trace(root / 'baseline.ftrace', baseline_frames, baseline_extra)
    run = create_run([target], root / 'work', run_id=run_id, baseline=[baseline],
                     jank_mode='frame_duration', backend='cpp', workers=1,
                     tool_dir=root / 'no-tools')
    path = run / 'import.json'
    manifest = json.loads(path.read_text(encoding='utf-8'))
    if operation:
        manifest['local_scopes'] = _operation_scopes(manifest)
    if patch is not None:
        patch(manifest)
    path.write_text(json.dumps(manifest), encoding='utf-8')
    request = _request(manifest, run_id, 'rg8-native-matching',
                       native_unit.implementation_identity())
    request['input_assets'] = [dict(source, cache_directory=str(root / 'facts' / source['source_id']))
                               for source in manifest['sources']]
    outcome = native_unit.execute(request)
    document = trace_result(outcome['analysis'], manifest)
    result_path = run / 'native-matching.json'
    result_path.write_text(json.dumps(document), encoding='utf-8')
    return json.loads(result_path.read_text(encoding='utf-8'))


def matching(analysis):
    return (analysis.get('comparison_contract') or {}).get('frame_matching') or {}


def rows(analysis, status=None):
    found = matching(analysis).get('rows') or []
    return [row for row in found if status is None or row.get('status') == status]


def match_reasons(analysis):
    return [reason for row in rows(analysis) for reason in row.get('reasons') or []]


# --------------------------------------------------------------------------
# RP31.P04: Activity lifecycle identity is a matching feature, never scope
# --------------------------------------------------------------------------

JANK = .08
NORMAL = .01


def test_activity_stop_does_not_exclude_later_authorized_frames(tmp_path):
    # One jank frame before the Stop and one after it, both inside the
    # explicitly authorized operation window (0.8s-1.8s).
    target_frames = [(41, 1.0, JANK, ('PaintA',)), (42, 1.3, JANK, ('PaintB',))]
    baseline_frames = [(901, 1.0, NORMAL, ('PaintA',)), (902, 1.3, NORMAL, ('PaintB',))]
    stop = [(1.15, 'ActivityStop', FIXTURE_THREAD, APP)]
    analysis = analyze(tmp_path, target_frames, baseline_frames,
                       target_extra=stop, baseline_extra=stop)
    document = matching(analysis)
    assert document['target_jank_frames'] == 2
    statuses = [row['status'] for row in document['rows']]
    # Both frames stay in the correspondence population: no "stopped" exclusion
    # status exists and the post-Stop frame is still paired.
    assert statuses.count('baseline_normal') == 2
    assert 'excluded' not in ' '.join(statuses)
    assert document['counts']['unmatched'] == 0
    # Stop is only a phase feature: the post-Stop pair carries the same anchor.
    post = next(row for row in document['rows']
                if row['status'] == 'baseline_normal' and 'PaintB' in json.dumps(row))
    assert post['match_basis'] in ('behavior', 'position_and_behavior', 'operation_anchors')


def test_activity_pause_alone_does_not_make_frames_ineligible(tmp_path):
    pause = [(.95, 'ActivityPause', FIXTURE_THREAD, APP)]
    control = analyze(tmp_path, [(41, 1.0, JANK, ('PaintA',))],
                      [(901, 1.0, NORMAL, ('PaintA',))], operation=False, run_id='control')
    paused = analyze(tmp_path, [(41, 1.0, JANK, ('PaintA',))],
                     [(901, 1.0, NORMAL, ('PaintA',))],
                     target_extra=pause, baseline_extra=pause, run_id='paused')
    assert rows(control, 'baseline_normal') and rows(paused, 'baseline_normal')
    # Pause is not an invisibility fact: the pair remains, with no new exclusion.
    assert not any('pause' in json.dumps(row.get('reason', '')).lower()
                   for row in rows(paused))


def test_duplicate_lifecycle_timestamp_keeps_frames_without_a_unique_anchor(tmp_path):
    # Two windows resume in the same millisecond: the anchor is ambiguous, so the
    # matcher must not pick one; frames stay eligible through behavior evidence.
    duplicate = [(.9, 'ActivityResume', FIXTURE_THREAD, APP),
                 (.9, 'ActivityResume', FIXTURE_THREAD + 1, APP)]
    frames_t = [(41, 1.0, JANK, ('PaintA',))]
    frames_b = [(901, 1.0, NORMAL, ('PaintA',))]
    plain = analyze(tmp_path, frames_t, frames_b, operation=False, run_id='plain')
    ambiguous = analyze(tmp_path, frames_t, frames_b,
                        target_extra=duplicate, baseline_extra=duplicate, run_id='duplicate')
    assert rows(plain, 'baseline_normal') and rows(ambiguous, 'baseline_normal')
    # Scores differ when the lifecycle feature is unavailable; the pair itself
    # is not turned into a rejection or an exclusion.
    assert ambiguous['comparison_contract']['frame_matching']['counts']['unmatched'] == 0


def test_stopped_activity_does_not_rewrite_the_operation_window(tmp_path):
    # The operation window is the authorization: it covers both frames even
    # though the first Activity stops inside it. A second Activity is still
    # running in the same process.
    target_frames = [(41, 1.0, JANK, ('PaintA',)), (42, 1.35, JANK, ('PaintB',))]
    baseline_frames = [(901, 1.0, NORMAL, ('PaintA',)), (902, 1.35, NORMAL, ('PaintB',))]
    lifecycle = [(1.15, 'ActivityStop', FIXTURE_THREAD, APP),
                 (1.2, 'ActivityResume', FIXTURE_THREAD + 1, APP)]
    analysis = analyze(tmp_path, target_frames, baseline_frames,
                       target_extra=lifecycle, baseline_extra=lifecycle)
    document = matching(analysis)
    # The compact report retired operation_frame_observations. Exact matching
    # scope membership below is the current native evidence for both frames.
    assert document['target_jank_frames'] == 2
    assert len(document['rows']) == 2
    # Current facts cannot name the Activity/window instance; the document must
    # not claim one (the gap is recorded, not filled with a name guess).
    text = json.dumps(document)
    for invented in ('activity_instance', 'window_token', 'activity_identity'):
        assert invented not in text


# --------------------------------------------------------------------------
# RP32.F02: a single input mark is a feature, not proof of the trigger
# --------------------------------------------------------------------------


def click_at(stamp):
    return (stamp, 'ACTION_DOWN', FIXTURE_THREAD, APP), (stamp + .0002, 'ACTION_UP', FIXTURE_THREAD, APP)


def test_single_sync_input_mark_does_not_become_a_trigger_claim(tmp_path):
    target_extra = click_at(.95)
    baseline_extra = click_at(.95)
    analysis = analyze(tmp_path, [(41, 1.0, JANK, ('PaintA',))],
                       [(901, 1.0, NORMAL, ('PaintA',))],
                       target_extra=target_extra, baseline_extra=baseline_extra)
    matched = rows(analysis, 'baseline_normal')
    assert len(matched) == 1
    # The shared interaction anchor is published as a similarity component only.
    reasons = ' '.join(matched[0].get('reasons') or [])
    assert '交互' in reasons
    # Score semantics stay explicitly uncalibrated, and no trigger conclusion is
    # published anywhere in the correspondence document.
    assert '非准确率' in reasons
    text = json.dumps(matching(analysis))
    for forbidden in ('trigger', 'trigger_status', 'trigger_observed', 'input_event_id'):
        assert forbidden not in text
    # The per-row component map may be withheld by the audit budget; the
    # interaction anchor is still only a similarity feature in the reason text.
    components = matched[0].get('similarity_components')
    assert components in (None, {}) or 'interaction' in components


def test_missing_input_capture_does_not_reject_or_invent_a_trigger(tmp_path):
    analysis = analyze(tmp_path, [(41, 1.0, JANK, ('PaintA',))],
                       [(901, 1.0, NORMAL, ('PaintA',))],
                       target_extra=click_at(.95))
    matched = rows(analysis, 'baseline_normal')
    # One side has no captured input: the pair is still eligible (no invented
    # anchor, no rejection), and nothing claims the input triggered it.
    assert len(matched) == 1
    assert not any('交互' in reason for reason in matched[0].get('reasons') or [])


def test_dispatcher_gesture_and_application_swipe_share_only_the_same_ordinal(tmp_path):
    target_extra = []
    for start in (.95, 1.2, 1.5):
        target_extra.extend((start + i * .0002, 'ACTION_' + action, FIXTURE_THREAD, APP)
                            for i, action in enumerate(('DOWN', 'MOVE', 'UP')))
    baseline_extra = [( .95 + i * .0002,
        'publishMotionEvent(inputChannel=%s, action=%d)' % (APP, action),
        FIXTURE_THREAD + 1, 'InputDispatcher') for i, action in enumerate((0, 2, 1))]
    analysis = analyze(tmp_path,
        [(41, 1., JANK, ('TargetA',)), (42, 1.25, JANK, ('TargetB',)),
         (43, 1.55, JANK, ('TargetC',))],
        [(901, 1., NORMAL, ('BaselineA',)), (902, 1.25, NORMAL, ('BaselineB',)),
         (903, 1.55, NORMAL, ('BaselineC',))],
        target_extra=target_extra, baseline_extra=baseline_extra)
    assert len(rows(analysis, 'baseline_normal')) == 1
    assert len(rows(analysis, 'unmatched')) == 2


def test_input_ordinal_mismatch_rejects_an_otherwise_identical_frame_today(tmp_path):
    """Current result, recorded as the RG8 F02 gap.

    Two gestures are captured on the target before the frame, one on the
    baseline. The anchor is the per-kind capture ordinal, so a missing input
    shifts identity and the pair is rejected even when behavior is identical.
    """
    target_extra = click_at(.90) + click_at(.95)
    baseline_extra = click_at(.95)
    analysis = analyze(tmp_path, [(41, 1.0, JANK, ('PaintA',))],
                       [(901, 1.0, NORMAL, ('PaintA',))],
                       target_extra=target_extra, baseline_extra=baseline_extra)
    assert rows(analysis, 'baseline_normal') == []
    unmatched = rows(analysis, 'unmatched')
    assert unmatched
    assert unmatched[0]['reason'] in ('frame_matcher_no_reliable_pair',
                                      'insufficient_identity_or_position_evidence')
    # The capture-count difference is not published as the reason; only a
    # generic bucket (and at most a coarse sub_reason) is. Fixing this needs an
    # explicit input identity source, not a bigger ordinal heuristic.
    assert 'input_event_id' not in json.dumps(matching(analysis))


def test_input_after_the_frame_is_never_attached(tmp_path):
    after = click_at(1.05)
    analysis = analyze(tmp_path, [(41, 1.0, JANK, ('PaintA',))],
                       [(901, 1.0, NORMAL, ('PaintA',))],
                       target_extra=after, baseline_extra=click_at(.95))
    matched = rows(analysis, 'baseline_normal')
    assert len(matched) == 1
    # The target's only mark is later than the frame: no target anchor exists,
    # so the interaction feature is unavailable rather than mis-anchored.
    assert not any('交互' in reason for reason in matched[0].get('reasons') or [])


def test_two_inputs_before_one_frame_keep_only_the_last(tmp_path):
    # Current behaviour: one frame absorbs only the most recent input; the other
    # captured gesture is not represented (multi-input frame gap).
    single = analyze(tmp_path, [(41, 1.0, JANK, ('PaintA',))],
                     [(901, 1.0, NORMAL, ('PaintA',))],
                     target_extra=click_at(.95), baseline_extra=click_at(.95),
                     run_id='single')
    doubled = analyze(tmp_path, [(41, 1.0, JANK, ('PaintA',))],
                      [(901, 1.0, NORMAL, ('PaintA',))],
                      target_extra=click_at(.90) + click_at(.95),
                      baseline_extra=click_at(.95), run_id='doubled')
    assert rows(single, 'baseline_normal')
    # The extra earlier gesture changes the anchor ordinal and therefore the
    # candidate outcome; no row publishes a second input for the frame.
    assert rows(doubled, 'baseline_normal') == []
    for row in matching(doubled).get('rows') or []:
        assert 'input_count' not in row and 'inputs' not in row


def test_provider_event_time_is_used_only_in_the_trace_domain(tmp_path):
    def baseline_manifest(manifest):
        manifest['provider_events'] = [
            # Trace domain (µs, relative to the operation origin): usable.
            dict(source_id=manifest['sources'][0]['source_id'], side='target',
                 thread_name=APP, event_start_time_us=950000, type='click',
                 semantic_identity='row-41'),
            # Device/uptime-like absolute value: must not be converted into a
            # trace offset by ad-hoc subtraction.
            dict(source_id=manifest['sources'][0]['source_id'], side='target',
                 thread_name=APP, event_start_time_us=10**12, type='click',
                 semantic_identity='row-uptime'),
        ]

    analysis = analyze(tmp_path, [(41, 1.0, JANK, ('PaintA',))],
                       [(901, 1.0, NORMAL, ('PaintA',))],
                       patch=baseline_manifest)
    matched = rows(analysis, 'baseline_normal')
    assert len(matched) == 1
    reasons = ' '.join(matched[0].get('reasons') or [])
    # Baseline has no captured input, so no interaction component is claimed on
    # either side even though the target has two provider events.
    assert '交互' not in reasons
    assert 'uptime' not in json.dumps(matching(analysis))


# --------------------------------------------------------------------------
# Budget and cancellation on the same formal path
# --------------------------------------------------------------------------


def test_parser_budget_exhaustion_never_fabricates_correspondence(tmp_path):
    def budgets(manifest):
        manifest['config']['budgets'] = dict(manifest['config']['budgets'],
                                             max_events_per_trace=3)

    analysis = analyze(tmp_path, [(41, 1.0, JANK, ('PaintA',))],
                       [(901, 1.0, NORMAL, ('PaintA',))], patch=budgets)
    sources = analysis.get('sources') or []
    assert sources and all(source.get('status') in ('failed', 'unsupported', 'budget_exhausted')
                           for source in sources)
    assert any('budget' in json.dumps(source).lower() for source in sources)
    document = matching(analysis)
    assert document.get('rows') == [] and document.get('baseline_references') == []


def test_cancelled_request_produces_no_partial_matching_document(tmp_path):
    root = tmp_path / 'cancel'
    root.mkdir(parents=True, exist_ok=True)
    target = trace(root / 'target.ftrace', [(41, 1.0, JANK, ('PaintA',))])
    baseline = trace(root / 'baseline.ftrace', [(901, 1.0, NORMAL, ('PaintA',))])
    sources = [_source('target', target), _source('baseline', baseline, side='baseline')]
    manifest = dict(run_id='cancel', config=_config('frame_duration'), sources=sources,
                    metrics=[], local_scopes=[], comparison_context={})
    request = _request(manifest, 'cancel', 'cancel', native_unit.implementation_identity())
    request['input_assets'] = [dict(source, cache_directory=str(root / 'facts' / source['source_id']))
                               for source in sources]
    with pytest.raises(native_unit.NativeUnitCancelled):
        native_unit.execute(request, cancelled=lambda: True)
    # No analysis document exists because the unit never returned one.
    assert not (root / 'analysis.json').is_file()
