from collections import Counter

import pandas as pd
import pytest

from perfsage.analysis_state import AnalysisState
from perfsage.blocking_statistics import BlockingStatisticsReader
from perfsage.function_statistics import FunctionStatisticsReader
from perfsage.provider_v2 import ProviderSession
from perfsage.provider_v2_bridge import ProviderV2Bridge
from perfsage.trace_context import TraceQuery


class StatisticsProvider:
    def __init__(self):
        self.calls = []
        self.failures = set()

    def _statistics(self, kind, side, frames):
        frame = frames[0]
        frame_id = frame['frame_id']
        self.calls.append((kind, side, frame_id))
        if frame_id in self.failures:
            raise RuntimeError('statistics temporarily unavailable for ' + frame_id)
        values = (dict(function_name='measure', call_count=3, total_time_ms=8, running_time_ms=5)
                  if kind == 'function' else dict(thread_name='worker', blocked_time_ms=8))
        return pd.DataFrame([dict(frame, **values)])

    def load_function_statistics(self, *, side, frames):
        return self._statistics('function', side, frames)

    def load_blocking_thread_statistics(self, *, side, frames):
        return self._statistics('blocking', side, frames)

    def extract_frame_facts(self, *, side, trace_id, frame_id):
        self.calls.append(('tree', side, frame_id))
        return dict(trace_id=trace_id, frame_id=frame_id,
                    main_thread={'function_trees': []}, render_thread={'function_trees': []},
                    wakeup_trees=[])


def reader_for(kind, bridge, state):
    return (FunctionStatisticsReader if kind == 'function' else BlockingStatisticsReader)(bridge, state)


def request_items(frame_ids):
    return [(dict(trace_path_id='trace', function_name=frame_id), {}) for frame_id in frame_ids]


@pytest.mark.parametrize('kind', ['function', 'blocking'])
@pytest.mark.parametrize('unsafe_id', ['-1', 'ambiguous'])
def test_unsafe_frame_does_not_discard_other_statistics_or_cache_failure(tmp_path, monkeypatch, caplog, kind, unsafe_id):
    provider = StatisticsProvider()
    session = ProviderSession(provider)
    session._frame_identities[('target', 'trace', 'ambiguous')] = ('trace', 'ambiguous')
    session._frame_query_ambiguities[('target', 'trace', 'ambiguous')] = 'duplicate_frame_number'
    checks = Counter()
    original = session.ensure_frame_query_safe

    def count_checks(side, trace_id, frame_id):
        checks[frame_id] += 1
        return original(side, trace_id, frame_id)

    monkeypatch.setattr(session, 'ensure_frame_query_safe', count_checks)
    bridge = ProviderV2Bridge(session)
    state = AnalysisState(tmp_path / 'state.db', 'mixed-statistics')
    items = request_items(['before', unsafe_id, 'after'])
    reader = reader_for(kind, bridge, state)
    results = reader.read_many('target', items)
    assert [item['status'] for item in results] == ['available', 'error', 'available']
    assert results[1]['error_code'] == 'FRAME_LOCATOR_REQUIRED'
    assert unsafe_id in results[1]['message']
    assert results[1][reader.payload_field] == []
    assert provider.calls == [(kind, 'target', 'before'), (kind, 'target', 'after')]
    assert 'action=continue_other_frames' in caplog.text
    assert 'analysis_frame_id=' + unsafe_id in caplog.text

    # A new reader reuses successful persistent entries, but reattempts the
    # unresolved frame. An error must never become an empty cached success.
    again = reader_for(kind, bridge, state).read_many('target', items)
    assert [item['status'] for item in again] == ['available', 'error', 'available']
    assert checks == Counter({'before': 1, unsafe_id: 2, 'after': 1})
    assert len(provider.calls) == 2


@pytest.mark.parametrize('kind', ['function', 'blocking'])
def test_provider_failure_isolated_and_retried_until_success(tmp_path, kind):
    provider = StatisticsProvider()
    provider.failures.add('middle')
    bridge = ProviderV2Bridge(ProviderSession(provider))
    state = AnalysisState(tmp_path / 'state.db', 'provider-retry')
    items = request_items(['before', 'middle', 'after'])
    first = reader_for(kind, bridge, state).read_many('target', items)
    assert [item['status'] for item in first] == ['available', 'error', 'available']
    assert first[1]['error_code'] == 'RuntimeError'
    assert 'middle' in first[1]['message']

    provider.failures.clear()
    second = reader_for(kind, bridge, state).read_many('target', items)
    assert all(item['status'] == 'available' for item in second)
    reader_for(kind, bridge, state).read_many('target', items)
    assert provider.calls == [(kind, 'target', 'before'), (kind, 'target', 'middle'),
                              (kind, 'target', 'after'), (kind, 'target', 'middle')]


def test_tree_locator_error_preserves_reason_and_safe_query():
    provider = StatisticsProvider()
    bridge = ProviderV2Bridge(ProviderSession(provider))
    queries = [TraceQuery(frame_id, dict(trace_path_id='trace', function_name=frame_id),
                          'frame_call_tree', 'traverse') for frame_id in ('-1', 'safe')]
    results = bridge.query_batch(queries)
    assert [item.status for item in results] == ['error', 'empty']
    assert results[0].error_code == 'FRAME_LOCATOR_REQUIRED'
    assert '-1' in results[0].message
    assert provider.calls == [('tree', 'target', 'safe')]
