from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import pytest

from perfsage.provider_v2 import FrameLocatorRequired, ProviderSession


class StatisticsProvider:
    def __init__(self):
        self.calls = []
        self.failed_frames = set()
        self.empty_frames = set()
        self.fail_batches = False
        self.invalid_frames = set()

    def _query(self, kind, side, frames):
        self.calls.append((kind, side, [dict(frame) for frame in frames]))
        if self.fail_batches and len(frames) > 1:
            raise RuntimeError('batch failed')
        if any(frame['frame_id'] in self.failed_frames for frame in frames):
            raise RuntimeError('frame query failed')
        fields = (['function_name', 'call_count', 'total_time_ms', 'running_time_ms']
                  if kind == 'function' else ['thread_name', 'blocked_time_ms'])
        output = []
        for frame in frames:
            if frame['frame_id'] in self.empty_frames:
                continue
            values = (dict(function_name='measure', call_count=3, total_time_ms=8, running_time_ms=5)
                      if kind == 'function' else dict(thread_name='worker', blocked_time_ms=8))
            if frame['frame_id'] in self.invalid_frames:
                values['call_count' if kind == 'function' else 'blocked_time_ms'] = -1
            output.append(dict(frame, **values))
        return pd.DataFrame(output, columns=['trace_id', 'frame_id'] + fields)

    def load_function_statistics(self, *, side, frames):
        return self._query('function', side, frames)

    def load_blocking_thread_statistics(self, *, side, frames):
        return self._query('blocking', side, frames)


def frames(*frame_ids, trace_id='trace'):
    return [dict(trace_id=trace_id, frame_id=frame_id) for frame_id in frame_ids]


@pytest.mark.parametrize('kind', ['function', 'blocking'])
def test_statistics_use_real_bounded_batches_and_shared_single_cache(kind):
    provider = StatisticsProvider()
    session = ProviderSession(provider)
    requested = frames(*[str(index) for index in range(259)])
    result = session.frame_statistics_many(kind, side='target', frames=requested)
    assert all(item['error'] is None and item['rows'] for item in result)
    assert [len(call[2]) for call in provider.calls] == [128, 128, 3]
    session.frame_statistics_many(kind, side='target', frames=list(reversed(requested)))
    assert session.frame_statistics(kind, side='target', trace_id='trace', frame_id='258')
    assert len(provider.calls) == 3
    assert not any(key[0] == 'statistics_batch_result' for key in session._cache)


@pytest.mark.parametrize('kind', ['function', 'blocking'])
def test_aliases_deduplicate_raw_requests_and_preserve_native_identifiers(kind):
    provider = StatisticsProvider()
    session = ProviderSession(provider)
    for alias in ('alias-1', 'alias-2'):
        session._frame_identities[('target', '7', alias)] = (7, 12)
    result = session.frame_statistics_many(kind, side='target',
        frames=frames('alias-1', 'alias-2', trace_id='7') + frames(12, trace_id=7))
    assert len(result) == 3 and all(item['error'] is None for item in result)
    assert provider.calls == [(kind, 'target', [dict(trace_id=7, frame_id=12)])]
    result[0]['rows'][0]['frame_id'] = 'changed'
    assert result[1]['rows'][0]['frame_id'] == 12
    assert session.frame_statistics(kind, side='target', trace_id='7', frame_id='alias-2')[0]['frame_id'] == 12
    assert len(provider.calls) == 1


@pytest.mark.parametrize('kind', ['function', 'blocking'])
def test_unsafe_members_never_reach_provider_and_do_not_poison_batch(kind):
    provider = StatisticsProvider()
    session = ProviderSession(provider)
    session._frame_query_ambiguities[('target', 'trace', 'duplicate')] = 'duplicate_frame_number'
    result = session.frame_statistics_many(kind, side='target',
        frames=frames('before', '-1', 'duplicate', 'after'))
    assert [type(item['error']) if item['error'] else None for item in result] == [
        None, FrameLocatorRequired, FrameLocatorRequired, None]
    assert provider.calls == [(kind, 'target', frames('before', 'after'))]
    with pytest.raises(FrameLocatorRequired):
        session.frame_statistics(kind, side='target', trace_id='trace', frame_id='-1')
    assert len(provider.calls) == 1


@pytest.mark.parametrize('kind', ['function', 'blocking'])
def test_successful_no_rows_is_empty_but_failure_is_retried(kind):
    provider = StatisticsProvider()
    provider.empty_frames.add('empty')
    provider.failed_frames.add('broken')
    session = ProviderSession(provider)
    requested = frames('before', 'empty', 'broken', 'after')
    first = session.frame_statistics_many(kind, side='target', frames=requested)
    assert [item['error'] is None for item in first] == [True, True, False, True]
    assert first[1]['rows'] == [] and first[2]['rows'] == []
    assert [len(call[2]) for call in provider.calls] == [4, 1, 1, 1, 1]
    # Only failed evidence is retried; successful empty is a real cached result.
    provider.failed_frames.clear()
    second = session.frame_statistics_many(kind, side='target', frames=requested)
    assert all(item['error'] is None for item in second)
    assert provider.calls[-1] == (kind, 'target', frames('broken'))
    assert len(provider.calls) == 6


@pytest.mark.parametrize('kind', ['function', 'blocking'])
def test_batch_validation_failure_isolates_bad_row_with_one_fallback_pass(kind):
    provider = StatisticsProvider()
    provider.invalid_frames.add('bad')
    session = ProviderSession(provider)
    result = session.frame_statistics_many(kind, side='target', frames=frames('before', 'bad', 'after'))
    assert [item['error'] is None for item in result] == [True, False, True]
    assert len(provider.calls) == 4
    assert (('load_function_statistics' if kind == 'function' else 'load_blocking_thread_statistics'),
            'target', 'trace', 'bad') not in session._cache


def test_failed_batch_can_fall_back_once_without_permanent_empty_cache():
    provider = StatisticsProvider()
    provider.fail_batches = True
    session = ProviderSession(provider)
    result = session.frame_statistics_many('function', side='target', frames=frames('a', 'b', 'c'))
    assert all(item['error'] is None and item['rows'] for item in result)
    assert [len(call[2]) for call in provider.calls] == [3, 1, 1, 1]
    session.frame_statistics_many('function', side='target', frames=frames('a', 'b', 'c'))
    assert len(provider.calls) == 4


def test_concurrent_overlapping_statistics_requests_coalesce():
    provider = StatisticsProvider()
    session = ProviderSession(provider)
    requested = frames('a', 'b', 'c')
    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(lambda _: session.frame_statistics_many(
            'function', side='target', frames=requested), range(12)))
    assert all(item['error'] is None for result in results for item in result)
    assert len(provider.calls) == 1


def test_statistics_cache_isolates_side_and_kind():
    provider = StatisticsProvider()
    session = ProviderSession(provider)
    for side, kind in [('target', 'function'), ('baseline', 'function'), ('target', 'blocking')]:
        session.frame_statistics_many(kind, side=side, frames=frames('a', 'b'))
    assert len(provider.calls) == 3


def test_batch_groups_all_rows_by_trace_and_frame_not_return_order(monkeypatch):
    provider = StatisticsProvider()
    original = provider.load_function_statistics

    def reordered_rows(**kwargs):
        result = original(**kwargs)
        extra = result.iloc[[0]].copy()
        extra['function_name'] = 'layout'
        return pd.concat([result.iloc[::-1], extra], ignore_index=True)

    monkeypatch.setattr(provider, 'load_function_statistics', reordered_rows)
    requested = frames('same', trace_id='trace-a') + frames('same', trace_id='trace-b')
    result = ProviderSession(provider).frame_statistics_many('function', side='target', frames=requested)
    assert [len(item['rows']) for item in result] == [2, 1]
    assert {row['trace_id'] for row in result[0]['rows']} == {'trace-a'}
    assert {row['trace_id'] for row in result[1]['rows']} == {'trace-b'}
    assert len(provider.calls) == 1


@pytest.mark.parametrize('kind', ['function', 'blocking'])
def test_adapter_returning_only_first_frame_is_confirmed_without_losing_facts(monkeypatch, kind):
    provider = StatisticsProvider()
    method = 'load_function_statistics' if kind == 'function' else 'load_blocking_thread_statistics'
    original = getattr(provider, method)
    requests = []

    def first_only(*, side, frames):
        requests.append([dict(frame) for frame in frames])
        return original(side=side, frames=frames[:1])

    monkeypatch.setattr(provider, method, first_only)
    session = ProviderSession(provider)
    requested = frames('a', 'b', 'c')
    result = session.frame_statistics_many(kind, side='target', frames=requested)
    assert [item['rows'][0]['frame_id'] for item in result] == ['a', 'b', 'c']
    assert all(item['error'] is None for item in result)
    assert requests == [requested, frames('b'), frames('c')]
    session.frame_statistics_many(kind, side='target', frames=requested)
    assert len(requests) == 3


@pytest.mark.parametrize('empty_frames', [{'a', 'c'}, {'a', 'b', 'c'}])
def test_real_empty_frames_are_confirmed_once_before_successful_caching(empty_frames):
    provider = StatisticsProvider()
    provider.empty_frames = empty_frames
    session = ProviderSession(provider)
    requested = frames('a', 'b', 'c')
    result = session.frame_statistics_many('function', side='target', frames=requested)
    assert all(item['error'] is None for item in result)
    assert [bool(item['rows']) for item in result] == [frame['frame_id'] not in empty_frames for frame in requested]
    assert [call[2] for call in provider.calls] == [requested] + [frames(fid) for fid in ('a', 'b', 'c') if fid in empty_frames]
    session.frame_statistics_many('function', side='target', frames=requested)
    assert len(provider.calls) == 1 + len(empty_frames)


def test_failed_empty_confirmation_is_not_cached_or_retried_recursively(monkeypatch):
    provider = StatisticsProvider()
    provider.failed_frames.add('bad')
    original = provider.load_function_statistics
    requests = []

    def omit_failure(*, side, frames):
        requests.append([dict(frame) for frame in frames])
        return original(side=side, frames=[frame for frame in frames if frame['frame_id'] != 'bad']
                        if len(frames) > 1 else frames)

    monkeypatch.setattr(provider, 'load_function_statistics', omit_failure)
    session = ProviderSession(provider)
    requested = frames('a', 'bad', 'c')
    result = session.frame_statistics_many('function', side='target', frames=requested)
    assert [item['error'] is None for item in result] == [True, False, True]
    assert requests == [requested, frames('bad')]
    provider.failed_frames.clear()
    again = session.frame_statistics_many('function', side='target', frames=requested)
    assert all(item['error'] is None for item in again)
    assert requests == [requested, frames('bad'), frames('bad')]
