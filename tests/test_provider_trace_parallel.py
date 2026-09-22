"""Trace groups can overlap without multiplying the provider concurrency cap."""
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore, Event, Lock

import pytest
import pandas as pd

from perfsage.provider_v2 import ProviderSession
from perfsage.provider_v2_bridge import ProviderV2Bridge
from perfsage.trace_context import TraceQuery


def query(identifier, trace, frame='f', *, side='target', kind='frame_call_tree'):
    return TraceQuery(identifier, dict(trace_path_id=trace, function_name=frame), kind, 'traverse', side=side)


class ControlledProvider:
    def __init__(self, *, expected_active=2, blocked=True):
        self.calls = []
        self.active = self.maximum = 0
        self.lock = Lock()
        self.concurrent = Event()
        self.release = Event()
        self.expected_active = expected_active
        self.failures = set()
        if not blocked:
            self.release.set()

    def _enter(self, request):
        with self.lock:
            self.calls.append(request)
            self.active += 1
            self.maximum = max(self.maximum, self.active)
            if self.active >= self.expected_active:
                self.concurrent.set()
        if not self.release.wait(5):
            with self.lock:
                self.active -= 1
            raise AssertionError('test failed to release provider')

    def _leave(self):
        with self.lock:
            self.active -= 1

    def extract_frame_facts_batch(self, *, side, trace_id, frame_ids):
        self._enter((side, trace_id, tuple(frame_ids)))
        try:
            if trace_id in self.failures:
                raise RuntimeError('temporary Trace failure: ' + trace_id)
            return [dict(trace_id=trace_id, frame_id=fid,
                main_thread=dict(thread_id=1, thread_name='main', function_trees=[dict(
                    function_name='work-' + trace_id, start_time_us=0, duration_us=100, children=[])]),
                render_thread=dict(thread_id=2, thread_name='RenderThread', function_trees=[]),
                wakeup_trees=[]) for fid in frame_ids]
        finally:
            self._leave()

    def extract_thread_interval_facts(self, **request):
        self._enter(('thread', request['trace_id'], request['thread_id']))
        try:
            return dict({key: value for key, value in request.items() if key != 'side'}, function_trees=[])
        finally:
            self._leave()


def test_independent_trace_groups_overlap_preserve_order_and_same_trace_batch():
    provider = ControlledProvider()
    bridge = ProviderV2Bridge(ProviderSession(provider), trace_workers=2)
    requests = [query('first', 'a'), query('second', 'b'), query('wake', 'a', kind='frame_wakeup_tree'),
                query('extra', 'a', frame='f2'), query('baseline', 'a', side='baseline'),
                query('unsafe', 'a', frame='-1'), query('unsupported', 'z', kind='other')]
    with ThreadPoolExecutor(max_workers=1) as runner:
        future = runner.submit(bridge.query_batch, requests)
        try:
            assert provider.concurrent.wait(3), 'independent Trace extraction did not overlap'
            assert provider.maximum == 2
        finally:
            provider.release.set()
        results = future.result(timeout=5)
    assert [result.query_id for result in results] == [item.query_id for item in requests]
    assert [result.status for result in results] == ['available', 'available', 'empty', 'available',
                                                   'available', 'error', 'unsupported']
    assert results[-2].error_code == 'FRAME_LOCATOR_REQUIRED'
    assert sorted(provider.calls) == [('baseline', 'a', ('f',)), ('target', 'a', ('f', 'f2')),
                                     ('target', 'b', ('f',))]
    assert provider.maximum == 2
    bridge.query_batch(requests)
    assert len(provider.calls) == 3  # both fact types and subsequent batches share raw-frame caches


def test_serial_setting_keeps_trace_order_and_single_active_call():
    provider = ControlledProvider(blocked=False)
    bridge = ProviderV2Bridge(ProviderSession(provider), trace_workers=1)
    assert all(result.status == 'available' for result in bridge.query_batch([query('a', 'a'), query('b', 'b')]))
    assert provider.maximum == 1
    assert provider.calls == [('target', 'a', ('f',)), ('target', 'b', ('f',))]


class ObservedGate:
    """Count waiters to prove all competing tasks reached the shared limiter."""
    def __init__(self, capacity, expected_attempts):
        self.gate = BoundedSemaphore(capacity)
        self.lock = Lock()
        self.attempts = 0
        self.expected_attempts = expected_attempts
        self.all_attempted = Event()

    def __enter__(self):
        with self.lock:
            self.attempts += 1
            if self.attempts >= self.expected_attempts:
                self.all_attempted.set()
        self.gate.acquire()
        return self

    def __exit__(self, *args):
        self.gate.release()


@pytest.mark.parametrize('separate_bridges', [False, True])
def test_concurrent_batches_share_total_active_limit(separate_bridges):
    provider = ControlledProvider()
    gate = ObservedGate(2, 4)
    first = ProviderV2Bridge(ProviderSession(provider), trace_workers=2, query_gate=gate)
    second = ProviderV2Bridge(ProviderSession(provider), trace_workers=2, query_gate=gate) if separate_bridges else first
    with ThreadPoolExecutor(max_workers=2) as runner:
        futures = [runner.submit(first.query_batch, [query('a', 'a'), query('b', 'b')]),
                   runner.submit(second.query_batch, [query('c', 'c'), query('d', 'd')])]
        try:
            assert gate.all_attempted.wait(3)
            assert provider.concurrent.wait(3)
            assert provider.active == provider.maximum == 2
        finally:
            provider.release.set()
        assert all(result.status == 'available' for future in futures for result in future.result(timeout=5))
    assert len(provider.calls) == 4
    assert provider.maximum == 2


def test_thread_interval_query_shares_frame_extraction_limit():
    provider = ControlledProvider(expected_active=1)
    gate = ObservedGate(1, 2)
    bridge = ProviderV2Bridge(ProviderSession(provider), trace_workers=1, query_gate=gate)
    with ThreadPoolExecutor(max_workers=2) as runner:
        frame_future = runner.submit(bridge.query_batch, [query('a', 'a')])
        assert provider.concurrent.wait(3)
        thread_future = runner.submit(bridge.extract_thread, side='target', trace_id='b', thread_id=3,
                                      start_time_us=0, end_time_us=100)
        try:
            assert gate.all_attempted.wait(3)
            assert provider.maximum == 1
        finally:
            provider.release.set()
        assert frame_future.result(timeout=5)[0].status == 'available'
        assert thread_future.result(timeout=5)['function_trees'] == []
    assert provider.maximum == 1


def test_statistics_batch_shares_trace_limit_and_preserves_per_frame_rows():
    provider = ControlledProvider(expected_active=1)
    gate = ObservedGate(1, 2)
    statistics_calls = []
    def load_statistics(*, side, frames):
        statistics_calls.append((side, frames))
        provider._enter(('statistics', side, len(frames)))
        try:
            return pd.DataFrame([dict(frame, function_name='work-' + frame['frame_id'], call_count=2,
                                      total_time_ms=4, running_time_ms=3) for frame in frames])
        finally:
            provider._leave()
    provider.load_function_statistics = load_statistics
    bridge = ProviderV2Bridge(ProviderSession(provider), trace_workers=2, query_gate=gate)
    keys = [dict(trace_path_id='a', function_name=frame) for frame in ('one', 'two')]
    with ThreadPoolExecutor(max_workers=2) as runner:
        frame_future = runner.submit(bridge.query_batch, [query('a', 'a')])
        assert provider.concurrent.wait(3)
        statistics_future = runner.submit(bridge.load_frame_function_stats, side='target', frame_keys=keys)
        try:
            assert gate.all_attempted.wait(3)
            assert provider.maximum == 1
        finally:
            provider.release.set()
        assert frame_future.result(timeout=5)[0].status == 'available'
        statistics = statistics_future.result(timeout=5)
    assert [entry['frame_key'] for entry in statistics] == keys
    assert [entry['frame_func_info'][0]['function_name'] for entry in statistics] == ['work-one', 'work-two']
    assert len(statistics_calls) == 1 and len(statistics_calls[0][1]) == 2
    assert provider.maximum == 1


def test_statistics_malformed_batch_does_not_silently_drop_frames():
    class BrokenSession:
        def frame_statistics_many(self, *args, **kwargs):
            return []
    bridge = ProviderV2Bridge(BrokenSession())
    keys = [dict(trace_path_id='a', function_name=frame) for frame in ('one', 'two')]
    result = bridge.load_frame_function_stats(side='target', frame_keys=keys)
    assert [row['frame_key'] for row in result] == keys
    assert all(row['status'] == 'error' and row['frame_func_info'] == [] for row in result)
    assert all('one result per requested frame' in row['message'] for row in result)


def test_trace_failure_does_not_discard_other_groups_or_persist_failure():
    provider = ControlledProvider(blocked=False)
    provider.failures.add('bad')
    bridge = ProviderV2Bridge(ProviderSession(provider), trace_workers=2)
    requests = [query('bad', 'bad'), query('good', 'good')]
    results = bridge.query_batch(requests)
    assert [item.status for item in results] == ['error', 'available']
    assert results[0].error_code == 'RuntimeError'
    provider.failures.clear()
    assert [item.status for item in bridge.query_batch(requests)] == ['available', 'available']
    assert sum(trace == 'good' for _, trace, _ in provider.calls) == 1
    assert sum(trace == 'bad' for _, trace, _ in provider.calls) == 2


@pytest.mark.parametrize('workers', [0, -1, True, 1.5])
def test_trace_worker_limit_is_validated(workers):
    with pytest.raises(ValueError, match='positive integer'):
        ProviderV2Bridge(ProviderSession(ControlledProvider()), trace_workers=workers)
