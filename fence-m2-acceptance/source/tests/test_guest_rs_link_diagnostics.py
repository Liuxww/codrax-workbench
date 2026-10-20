"""Fence association failures remain unknown at the production native boundary."""
import hashlib
import re

import pytest

from test_native_content_paths import guest_fence_trace
from test_native_parallel_1_sources_scopes import _execute, _source


def _run(root, path):
    source = _source('content', path, platform='guest',
                     sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row = dict(row=2, source_id='content', kind='fence-gap', start_ms=1180,
               end_ms=1251, platform='guest', application_name='com.example.app', refresh_hz=30)
    return _execute(root, [source], kind='fence-gap', rows=[row])['analysis']


def _bridge(path, hops):
    guest_fence_trace(path)
    # Replace only the main producer's complete synchronous Binder chain.
    original = path.read_text(encoding='utf8').splitlines(keepends=True)
    rows = [line for line in original if not (
        'binder_transaction' in line and re.search(r'transaction=[1-4](?:\s|$)', line))]
    tids = [101] + list(range(210, 210 + hops - 1)) + [300]
    for i, (sender, receiver) in enumerate(zip(tids, tids[1:])):
        for reply, a, b, src, dst in (
            (0, 112 + i * 2, 113 + i * 2, sender, receiver),
            (1, 132 + (hops - i - 1) * 2, 133 + (hops - i - 1) * 2, receiver, sender),
        ):
            serial = 100 + i * 2 + reply
            pid = lambda tid: 100 if tid == 101 else tid
            for ms, tid, body in (
                (a, src, f'binder_transaction: transaction={serial} dest_proc={pid(dst)} dest_thread={dst} reply={reply} flags=0'),
                (b, dst, f'binder_transaction_received: transaction={serial}'),
            ):
                rows.append(f'Bridge-{tid} ({pid(tid)}) [002] .... {1 + ms / 1000:.9f}: {body}\n')
    rows.sort(key=lambda line: float(re.search(r' (\d+\.\d+): ', line)[1]))
    path.write_text(''.join(rows), encoding='utf8')
    return path


@pytest.mark.parametrize('hops', [2, 3, 5])
def test_observed_broker_chain_is_not_truncated(tmp_path, hops):
    analysis = _run(tmp_path, _bridge(tmp_path / 'bridge.ftrace', hops))
    decision = analysis['window_calculations'][0]['frame_decision']
    path = next(p for p in decision['content_paths'] if p['producer_tid'] == 101)
    assert len(path['edges']) == hops
    assert path['path'] == 'main_renderthread'
    audit = decision['content_link_diagnostics']
    assert audit['status'] == 'linked'
    assert audit['linked_producer_count'] == 2
    assert audit['absence_proven'] is False
    assert audit['presentation_claim'] is False


@pytest.mark.parametrize('before,after,reason', [
    ('Waiting for PresentFence_0 5', 'ordinaryWait', 'present_fence_wait_not_observed_in_window'),
    ('H:PresentFence_0 5|5', 'H:PresentFence_0 6|5', 'submission_present_fence_key_unmatched'),
    ('rate:30,now:999,', 'rate:30,now:1000,', 'rs_acquisition_for_commit_cycle_unavailable'),
    ('queueId: 123 sequence: 7', 'queueId: 123 sequence: 9', 'buffer_producers_linked'),
])
def test_failure_stage_is_retained_without_claiming_absence(tmp_path, before, after, reason):
    path = guest_fence_trace(tmp_path / 'missing.ftrace')
    path.write_text(path.read_text(encoding='utf8').replace(before, after), encoding='utf8')
    analysis = _run(tmp_path, path)
    decision = analysis['window_calculations'][0]['frame_decision']
    audit = decision['content_link_diagnostics']
    assert audit['reason'] == reason
    assert audit['absence_proven'] is False
    assert audit['presentation_claim'] is False
    if 'sequence: 9' in after:
        assert audit['linked_producer_count'] == 1
        assert audit['rejected_candidates']['queue_sequence_flush_generation_unavailable_in_lookback'] == 1
        assert {p['producer_tid'] for p in decision['content_paths']} == {102}
    else:
        assert audit['status'] == 'unresolved'
        assert audit['linked_producer_count'] == 0


def test_missing_reply_does_not_create_a_binder_link(tmp_path):
    path = _bridge(tmp_path / 'reply.ftrace', 3)
    path.write_text(''.join(line for line in path.read_text(encoding='utf8').splitlines(keepends=True)
                            if 'transaction=105' not in line), encoding='utf8')
    decision = _run(tmp_path, path)['window_calculations'][0]['frame_decision']
    assert {p['producer_tid'] for p in decision['content_paths']} == {102}
    audit = decision['content_link_diagnostics']
    assert audit['absence_proven'] is False
    assert audit['rejected_candidates']['flush_outside_complete_binder_service'] == 1


def _queue_success(path, *, keep_debug=False, outside=False):
    guest_fence_trace(path)
    text = path.read_text(encoding='utf8')
    rows = []
    for line in text.splitlines(keepends=True):
        if 'AcquireBuffer success' in line and not keep_debug:
            line = line.replace('AcquireBuffer success', 'ordinaryDebug')
        rows.append(line)
    # The exact sequence must be inside the queue scope, not just nearby.
    for stamp, seq in ((1.1842, 7), (1.1882, 8)):
        if outside:
            stamp += .001
        rows.append(f'render_service-301 (300) [002] .... {stamp:.9f}: print: B|300|H:acquire buffer sequence: {seq} desiredPresentTimestamp: 0 isAotuTimestamp: 1\n')
        rows.append(f'render_service-301 (300) [002] .... {stamp + .0001:.9f}: print: E\n')
    rows.sort(key=lambda line: float(re.search(r' (\d+\.\d+): ', line)[1]))
    path.write_text(''.join(rows), encoding='utf8')
    return path


@pytest.mark.parametrize('keep_debug', [False, True])
def test_queue_selected_sequence_is_an_alternative_consumer_witness(tmp_path, keep_debug):
    path = _queue_success(tmp_path / 'queue.ftrace', keep_debug=keep_debug)
    decision = _run(tmp_path, path)['window_calculations'][0]['frame_decision']
    assert decision['content_link_diagnostics']['linked_producer_count'] == 2
    assert {p['queue_id'] for p in decision['content_paths']} == {123, 124}
    for linked in decision['content_paths']:
        assert linked['acquire_queue']['name'].startswith('H:AcquireBuffer name:')
        assert linked['presentation_claim'] is False
        if keep_debug:
            assert 'AcquireBuffer success' in linked['acquire']['name']
        else:
            assert 'acquire buffer sequence:' in linked['acquire']['name']


def test_nearby_sequence_outside_queue_scope_is_not_a_witness(tmp_path):
    decision = _run(tmp_path, _queue_success(tmp_path / 'outside.ftrace', outside=True))[
        'window_calculations'][0]['frame_decision']
    assert decision['content_link_diagnostics']['linked_producer_count'] == 0
    assert decision['content_link_diagnostics']['absence_proven'] is False


def test_conflicting_consumer_sequence_is_not_resolved_by_picking_one(tmp_path):
    path = _queue_success(tmp_path / 'conflict.ftrace', keep_debug=True)
    path.write_text(path.read_text(encoding='utf8').replace('seq = 7.', 'seq = 9.'), encoding='utf8')
    decision = _run(tmp_path, path)['window_calculations'][0]['frame_decision']
    assert {p['producer_tid'] for p in decision['content_paths']} == {102}
    assert decision['content_link_diagnostics']['absence_proven'] is False


@pytest.mark.parametrize('nested', [False, True])
def test_do_flush_is_supported_without_double_counting_public_flush(tmp_path, nested):
    path = guest_fence_trace(tmp_path / 'flush.ftrace')
    text = path.read_text(encoding='utf8')
    if nested:
        rows = text.splitlines(keepends=True)
        for stamp, seq, queue, surface in ((1.1282, 7, 123, 'ShellAssistantAnco_1Surface'),
                                            (1.1682, 8, 124, 'ShellAssistantAnco_2_SurfaceViewSurface')):
            rows.append(f'OS_IPC-300 (300) [002] .... {stamp:.9f}: print: B|300|H:DoFlushBuffer name: {surface} queueId: {queue} seq: {seq}\n')
            rows.append(f'OS_IPC-300 (300) [002] .... {stamp + .0001:.9f}: print: E\n')
        rows.sort(key=lambda line: float(re.search(r' (\d+\.\d+): ', line)[1]))
        text = ''.join(rows)
    else:
        text = text.replace('H:FlushBuffer name:', 'H:DoFlushBuffer name:').replace(' sequence:', ' seq:')
    path.write_text(text, encoding='utf8')
    decision = _run(tmp_path, path)['window_calculations'][0]['frame_decision']
    assert decision['content_link_diagnostics']['linked_producer_count'] == 2
    for linked in decision['content_paths']:
        assert linked['flush']['name'].startswith('H:FlushBuffer' if nested else 'H:DoFlushBuffer')


@pytest.mark.parametrize('enclosed', [True, False])
def test_hardware_commit_requires_exact_nested_fence_identity(tmp_path, enclosed):
    path = guest_fence_trace(tmp_path / 'hardware.ftrace')
    text = path.read_text(encoding='utf8').replace('CompThread_0', 'RSHardwareThread')
    text = text.replace('H:ProcessComposerFrame screenId:0', 'ordinaryHardwareTask')
    if enclosed:
        # Move the CommitLayers E after the exact fence marker. Its task scope,
        # rather than a nearby timestamp or thread name, now proves enclosure.
        text = text.replace('1.202000000: print: E', '1.230000000: print: E')
        rows = text.splitlines(keepends=True)
        rows.sort(key=lambda line: float(re.search(r' (\d+\.\d+): ', line)[1]))
        text = ''.join(rows)
    path.write_text(text, encoding='utf8')
    decision = _run(tmp_path, path)['window_calculations'][0]['frame_decision']
    audit = decision['content_link_diagnostics']
    assert audit['linked_producer_count'] == (2 if enclosed else 0)
    if enclosed:
        assert {p['composition_context'] for p in decision['content_paths']} == {'commit_layers_scope'}
        assert all(p['presentation_claim'] is False for p in decision['content_paths'])
    else:
        assert audit['reason'] == 'composition_for_selected_fence_unresolved'
