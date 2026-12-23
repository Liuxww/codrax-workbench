"""Actual unit/owned/writer paths carry prepared learning batches once."""
from copy import deepcopy
from contextlib import nullcontext

import pytest

from perfsage import native_unit, native_marker_statistics
from perfsage.vnext.history_snapshots import prepare_marker_profiles
from test_completed_batch_reports import case

TRANSPORT = 'native-marker-learning-batches/1'
PROJECTION = 'native-frame-card-projection/1'


def stable(value, parent=''):
    if isinstance(value, dict):
        return {key: stable(item, key) for key, item in value.items()
                if not (parent == 'runnable_contention' and key == 'elapsed_ns')}
    if isinstance(value, list):
        return [stable(item, parent) for item in value]
    return value


@pytest.mark.parametrize('owned', [False, True])
def test_prepared_transport_preserves_analysis_and_batches(tmp_path, monkeypatch, owned):
    request = case(tmp_path/'case', 'learning')
    request.update(final_frame_results=True, frame_cards_only=True)
    if owned:
        with native_unit.execute_owned(dict(request, defer_frame_explanations=True)) as owner:
            original = owner.finalize_frames(request['manifest'], lambda: False)
    else:
        original = native_unit.execute(request)
    expected = prepare_marker_profiles(original['analysis'])
    assert expected
    if owned:
        with native_unit.execute_owned(dict(request, defer_frame_explanations=True)) as owner:
            actual = owner.finalize_frames(request['manifest'], lambda: False, marker_learning=True)
        assert not owner._handle.value
    else:
        actual = native_unit.execute(dict(request, marker_learning_transport=TRANSPORT))
    assert stable(actual['analysis']) == stable(original['analysis'])
    sidecar = actual.pop('_native_marker_learning')
    monkeypatch.setattr(native_marker_statistics, 'prepare_profiles', lambda *a: pytest.fail('profile round trip used'))
    assert prepare_marker_profiles(dict(actual['analysis'], _native_marker_learning=sidecar)) == expected


@pytest.mark.parametrize('owned', [False, True])
def test_private_card_projection_preserves_cards_and_learning(tmp_path, owned, monkeypatch):
    from perfsage.vnext import native_preview_projection as previews
    from perfsage.vnext.frame_card_records import prepare, resume_row
    request=case(tmp_path/'case','projection')
    request.update(final_frame_results=True,frame_cards_only=True)
    manifest=request['manifest']
    full=native_unit.execute(dict(request,marker_learning_transport=TRANSPORT))
    expected=prepare(full,manifest)
    def project(value):
        if owned:
            with native_unit.execute_owned(dict(value,defer_frame_explanations=True)) as owner:
                return owner.finalize_frames(manifest,lambda:False,card_projection=True)
        return native_unit.execute(dict(value,marker_learning_transport=PROJECTION))
    projected=project(request)
    assert projected['_native_marker_learning']==full['_native_marker_learning']
    assert 'marker_profiles' not in projected['analysis']['comparison_contract']['frame_matching']
    assert '_native_subtree_aliases' not in projected
    rows=projected['analysis']['findings']
    assert any('completed_evidence_checks' in row for row in full['analysis']['findings'])
    assert all('completed_evidence_checks' not in row for row in rows)
    preview=previews.preview_window
    mirrored=next(row['frame_trace_window'] for row in rows if row.get('frame_trace_window')
                  and row['frame_trace_window'] is row['result']['frame_trace_window'])
    calls=0
    def track(window):
        nonlocal calls
        if window is mirrored:calls+=1
        return preview(window)
    with monkeypatch.context() as patch:
        patch.setattr(previews,'preview_window',track)
        assert stable(prepare(projected,manifest))==stable(expected)
    assert calls==1
    tokens=[resume_row(row,manifest) for row in expected['analysis']['findings']
            if row['side']=='baseline' and row['frame_result_complete']]
    assert tokens
    resumed=project(dict(request,completed_frame_results=tokens))
    assert stable(prepare(resumed,manifest))==stable(expected)


@pytest.mark.parametrize('short_wait', [False, True])
def test_direct_page_columns_preserve_joint_cards_and_replay(tmp_path, short_wait):
    from perfsage.vnext.frame_card_records import AUDIT_FIELDS, FUNCTION_MEASUREMENTS, prepare, resume_row
    from test_native_frame_joint_analysis import execute, joint_supply_trace, selected

    trace = joint_supply_trace(tmp_path/'joint.ftrace', short_wait=short_wait)
    full, manifest, request = execute(tmp_path, trace, baseline=True, final=True, window=200)
    expected = prepare(full, manifest)
    tokens = [resume_row(row, manifest) for row in expected['analysis']['findings']
              if row['side'] == 'baseline' and row['frame_result_complete']]
    assert tokens
    # The replay source is a saved card. Compare both transports against
    # that same source, including all saved CPU frequency domain fields.
    previous = native_unit.execute(dict(request, marker_learning_transport=PROJECTION,
                                        completed_frame_results=tokens))
    expected_replay = prepare(previous, manifest)
    request.update(marker_learning_transport='native-frame-card-projection/2',
                   frame_page_columns=dict(audit=AUDIT_FIELDS, functions=FUNCTION_MEASUREMENTS))
    raw = native_unit.execute(request, defer_card_decode=True)
    assert isinstance(raw, bytes)
    outcome = native_unit.decode_frame_cards(raw, lambda: False)
    original = selected(full['analysis'])
    projected = selected(outcome['analysis'])
    components = projected['frame_components']
    assert components and len(components) == len(original['frame_components'])
    for slim, source in zip(components, original['frame_components']):
        assert 'frame_trace_window' not in slim['finding']
        for key in ('source_id', 'thread_id', 'start_ns', 'end_ns', 'sleep_investigation'):
            assert stable(slim['finding'].get(key)) == stable(source['finding'].get(key))
    audit = projected['frame_analysis']['candidate_audit']
    assert audit and len(audit) == len(original['frame_analysis']['candidate_audit'])
    assert all(set(item) <= set(AUDIT_FIELDS) | {'function_detail'} for item in audit)
    assert stable(prepare(outcome, manifest)) == stable(expected)
    resumed = native_unit.execute(dict(request, completed_frame_results=tokens))
    assert stable(prepare(resumed, manifest)) == stable(expected_replay)


@pytest.mark.parametrize('parallel', [False, True])
def test_completion_writer_uses_native_batches_without_reencoding_profiles(tmp_path, monkeypatch, parallel):
    from contextlib import contextmanager
    from threading import local
    from perfsage.vnext import native_execution, completed_frames, io_writers
    request = case(tmp_path/'case', 'learning-writer')
    request.update(final_frame_results=True, frame_cards_only=True)
    expected = prepare_marker_profiles(native_unit.execute(request)['analysis'])
    assert expected
    monkeypatch.setattr(native_marker_statistics, 'prepare_profiles', lambda *a: pytest.fail('profile round trip used'))
    monkeypatch.setattr(io_writers, 'resident_size', lambda *a: pytest.fail('decoded card tree measured before admission'))
    handoff = []
    submit = io_writers.CompletionWriters.submit
    decode = native_unit.decode_frame_cards
    readers = local()
    @contextmanager
    def lease_reads():
        readers.active = True
        try:
            yield
        finally:
            readers.active = False
    def guard():
        return nullcontext()
    guard.lease_reads = lease_reads
    def queue(self, value, action, *, unit):
        assert isinstance(value, bytes)
        handoff.append('queued')
        return submit(self, value, action, unit=unit)
    def expand(value, cancelled):
        assert readers.active
        assert isinstance(value, str)
        handoff.append('decoded')
        return decode(value, cancelled)
    monkeypatch.setattr(io_writers.CompletionWriters, 'submit', queue)
    monkeypatch.setattr(native_unit, 'decode_frame_cards', expand)
    batches = []
    def collect(analysis):
        assert '_native_marker_learning' in analysis
        batches.extend(prepare_marker_profiles(analysis))
    run = tmp_path/'run'; run.mkdir()
    references = native_execution._execute_jobs(run,
        [dict(batch=dict(sources=request['manifest']['sources']), request=deepcopy(request))],
        request['manifest']['config'], 2, guard, lambda: False,
        resume=False, parallel=parallel, marker_profiles=collect)
    assert handoff == ['queued', 'decoded']
    assert len(references) == 1 and batches == expected
    replay, _ = completed_frames.load(run, request)
    assert replay is not None and '_native_marker_learning' not in replay
    assert '_native_marker_learning' not in replay['analysis']


def test_parallel_handoff_expands_private_cards_in_writer(tmp_path, monkeypatch):
    from perfsage.vnext import native_execution, completed_frames
    from perfsage.vnext.frame_card_records import prepare
    from perfsage.vnext.io_writers import CompletionWriters
    requests = [case(tmp_path/name, name) for name in ('first', 'second')]
    jobs = []
    expected = {}
    for request in requests:
        request.update(final_frame_results=True, frame_cards_only=True)
        jobs.append(dict(batch=dict(sources=request['manifest']['sources']), request=deepcopy(request)))
        expected[request['unit_identity']] = prepare(native_unit.execute(request), request['manifest'])
    queued = []
    submit = CompletionWriters.submit

    def capture(self, value, action, *, unit):
        assert isinstance(value, bytes)
        queued.append(unit)
        return submit(self, value, action, unit=unit)

    monkeypatch.setattr(CompletionWriters, 'submit', capture)
    run = tmp_path/'run'
    run.mkdir()
    batches = []
    native_execution._execute_jobs(run, jobs, requests[0]['manifest']['config'], 2, nullcontext,
        lambda: False, resume=False, parallel=True,
        marker_profiles=lambda analysis: batches.append(prepare_marker_profiles(analysis)))
    assert sorted(queued) == sorted(expected)
    assert len(batches) == 2 and all(batches)
    for request in requests:
        replay, _ = completed_frames.load(run, request)
        assert stable(replay['analysis']['findings']) == stable(expected[request['unit_identity']]['analysis']['findings'])


@pytest.mark.parametrize('invalid', [b'\xff', b'{', b'[]'])
def test_invalid_deferred_card_transport_is_rejected(invalid):
    with pytest.raises(native_unit.NativeUnitRejected):
        native_unit.decode_frame_cards(invalid, lambda: False)


def test_invalid_prepared_transport_never_falls_back(monkeypatch):
    monkeypatch.setattr(native_marker_statistics, 'prepare_profiles', lambda *a: pytest.fail('fallback used'))
    with pytest.raises(native_unit.NativeUnitRejected, match='transport'):
        prepare_marker_profiles(dict(_native_marker_learning=dict(schema='wrong', batches=[])))


def test_missing_native_transport_capability_fails_explicitly(monkeypatch):
    monkeypatch.setattr(native_unit, 'available_library', lambda: object())
    with pytest.raises(native_unit.NativeUnitUnavailable, match='传输'):
        native_unit.require_marker_learning_transport()


def test_missing_prepared_batches_cannot_publish_completed_frames(tmp_path, monkeypatch):
    from perfsage.vnext import native_execution, completed_frames
    request = case(tmp_path/'case', 'missing-learning')
    request.update(final_frame_results=True, frame_cards_only=True)
    decode = native_unit.decode_frame_cards
    def missing(*args, **kwargs):
        value = decode(*args, **kwargs)
        value.pop('_native_marker_learning', None)
        return value
    monkeypatch.setattr(native_unit, 'decode_frame_cards', missing)
    run = tmp_path/'run'; run.mkdir()
    with pytest.raises(native_unit.NativeUnitRejected, match='transport missing'):
        native_execution._execute_jobs(run,
            [dict(batch=dict(sources=request['manifest']['sources']), request=request)],
            request['manifest']['config'], 2, nullcontext, lambda: False,
            resume=False, parallel=False)
    assert not completed_frames.database_path(run, request).exists()


def test_learning_transport_does_not_change_checkpoint_identity():
    from perfsage.vnext.native_checkpoints import _request_identity
    request = dict(unit_identity='unit', analysis_fingerprint='same', manifest=dict(sources=[]))
    assert _request_identity(request) == _request_identity(dict(request, marker_learning_transport=TRANSPORT))
    assert _request_identity(request) == _request_identity(dict(
        request, marker_learning_transport='native-frame-card-projection/2',
        frame_page_columns=dict(audit=['mechanism'], functions=['name'])))


def test_borrowed_profiles_keep_unicode_numeric_identity_and_fallback_apps():
    from perfsage.analysis.report_kernel import _call
    frames = [dict(trace_path_id='t', thread_id=1, kernel_time=1, process_name='应用甲', names=['旧']),
              dict(trace_path_id='t', thread_id=True, kernel_time=1.0, process_name='应用甲', names=['引号"', '\n', '🧪']),
              dict(trace_path_id='t', thread_id=2, kernel_time=2, process_name='应用乙', names=['', 'x', 'x'])]
    profiles = [dict(app='', role='main', frames=frames),
                dict(app='应用\t\\', role='render', frames=frames),
                dict(app='empty', role='main', frames=[])]
    expected = native_marker_statistics.prepare_profiles(profiles)
    result = _call('marker_profiles', profiles=profiles)
    assert native_marker_statistics.prepared_batches(dict(schema=TRANSPORT, batches=result['rows'])) == expected
