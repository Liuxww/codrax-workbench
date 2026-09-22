"""Association aliases must not change the source provider's frame locator."""
from copy import deepcopy

import pandas as pd
import pytest

from perfsage.provider_v2 import FrameLocatorRequired, ProviderSession
from perfsage.provider_v2_bridge import ProviderV2Bridge
from perfsage.trace_context import TraceQuery
from test_provider_v2 import Provider


def alias_provider(conflict='time', batch=False):
    provider = Provider()
    provider.frames.loc[0, 'frame_id'] = 1234
    provider.jank.loc[0, 'frame_id'] = 1234
    provider.tree['frame_id'] = 1234
    if conflict == 'time':
        provider.jank.loc[0, 'frame_start_time_us'] = 1_200_000
    else:
        other = dict(provider.operations.iloc[0], operation_id='other',
                     operation_name='swipe', operation_start_time_us=1_000_000)
        provider.operations = pd.concat([provider.operations, pd.DataFrame([other])], ignore_index=True)
        provider.jank.loc[0, 'operation_id'] = 'other'
    if batch:
        def extract(**kwargs):
            provider.calls.append(('batch', kwargs))
            return [dict(deepcopy(provider.tree), frame_id=fid) for fid in kwargs['frame_ids']]
        provider.extract_frame_facts_batch = extract
    return provider


@pytest.mark.parametrize('conflict', ['time', 'owner'])
@pytest.mark.parametrize('batch', [False, True])
def test_unique_positive_source_id_remains_queryable_after_association_conflict(conflict, batch):
    provider = alias_provider(conflict, batch)
    session = ProviderSession(provider)
    loaded = session.load_case('case', mode='optimization')
    jank = loaded['target']['jank_frames'][0]
    alias = jank['analysis_frame_id']
    assert alias.startswith('@jank:')
    assert jank['frame_id'] == 1234
    assert jank['full_frame_association'] == 'unconfirmed'
    assert not jank['frame_identity_requires_locator']
    assert len(loaded['target']['frames']) == 2

    facts = session.extract_frames(side='target', trace_id='t', frame_ids=[alias, 1234])
    assert set(facts) == {alias, '1234'}
    assert facts[alias]['frame_id'] == 1234
    assert facts[alias] == facts['1234']
    facts[alias]['wakeup_trees'].clear()
    assert facts['1234']['wakeup_trees']  # callers never share a mutable fact object
    session.extract_frame(side='target', trace_id='t', frame_id=alias)
    session.extract_frame(side='target', trace_id='t', frame_id=1234)
    calls = [args for kind, args in provider.calls if kind in ('batch', 'extract')]
    assert len(calls) == 1
    assert calls[0]['side'] == 'target'
    assert calls[0].get('frame_ids', [calls[0].get('frame_id')]) == [1234]


@pytest.mark.parametrize('kind', ['function', 'blocking'])
def test_statistics_resolve_analysis_alias_to_raw_identity_and_share_cache(kind):
    provider = alias_provider()
    calls = []
    def statistics(**kwargs):
        calls.append(kwargs)
        row = dict(kwargs['frames'][0])
        if kind == 'function':
            row.update(function_name='work', call_count=2, total_time_ms=4, running_time_ms=3)
        else:
            row.update(thread_name='worker', blocked_time_ms=4)
        return pd.DataFrame([row])
    setattr(provider, 'load_function_statistics' if kind == 'function' else 'load_blocking_thread_statistics', statistics)
    session = ProviderSession(provider)
    alias = session.load_case('case', mode='optimization')['target']['jank_frames'][0]['analysis_frame_id']
    first = session.frame_statistics(kind, side='target', trace_id='t', frame_id=alias)
    second = session.frame_statistics(kind, side='target', trace_id='t', frame_id=1234)
    assert first == second
    assert calls == [dict(side='target', frames=[dict(trace_id='t', frame_id=1234)])]


def test_jank_only_positive_duplicates_are_not_treated_as_safe_aliases():
    provider = Provider()
    provider.frames = provider.frames.iloc[:0].copy()
    other = dict(provider.jank.iloc[0], frame_start_time_us=40000, thread_id=99)
    provider.jank = pd.concat([provider.jank, pd.DataFrame([other])], ignore_index=True)
    session = ProviderSession(provider)
    rows = session.load_case('case', mode='optimization')['target']['jank_frames']
    assert len({row['analysis_frame_id'] for row in rows}) == 2
    assert all(row['frame_identity_requires_locator'] for row in rows)
    for fid in [row['analysis_frame_id'] for row in rows] + ['f0']:
        with pytest.raises(FrameLocatorRequired, match='multiple_locators_in_jank_frames'):
            session.extract_frame(side='target', trace_id='t', frame_id=fid)
    assert not any(kind == 'extract' for kind, _ in provider.calls)


def test_duplicate_full_id_blocks_both_raw_and_orphan_alias():
    provider = alias_provider()
    provider.frames.loc[1, 'frame_id'] = 1234
    session = ProviderSession(provider)
    rows = session.load_case('case', mode='optimization')['target']
    for row in rows['frames'] + rows['jank_frames']:
        assert row['frame_identity_requires_locator']
        with pytest.raises(FrameLocatorRequired, match='multiple_locators_in_frames'):
            session.extract_frame(side='target', trace_id='t', frame_id=row['analysis_frame_id'])
    with pytest.raises(FrameLocatorRequired):
        session.extract_frame(side='target', trace_id='t', frame_id=1234)


def test_ambiguity_is_sticky_and_checked_before_cached_facts():
    provider = Provider()
    session = ProviderSession(provider)
    loaded = session.load_case('case', mode='optimization')
    session.extract_frame(side='target', trace_id='t', frame_id='f0')
    original = deepcopy(loaded['target'])
    duplicate = dict(original['frames'][0], thread_id=99)
    session._register_frame_queries('target', dict(frames=[original['frames'][0], duplicate], jank_frames=[]))
    session._register_frame_queries('target', original)
    with pytest.raises(FrameLocatorRequired):
        session.extract_frame(side='target', trace_id='t', frame_id='f0')
    assert len([1 for kind, _ in provider.calls if kind == 'extract']) == 1
    # The other side has an independent identity and evidence cache.
    assert session.extract_frame(side='baseline', trace_id='t', frame_id='f0')['frame_id'] == 'f0'


@pytest.mark.parametrize('alias', ['@jank:["t","1","0"]', '@frame:["t","1","0"]'])
def test_unregistered_analysis_alias_never_reaches_provider(alias):
    provider = Provider()
    with pytest.raises(FrameLocatorRequired, match='unresolved_analysis_identity'):
        ProviderSession(provider).extract_frame(side='target', trace_id='t', frame_id=alias)
    assert provider.calls == []


@pytest.mark.parametrize('frame_id', ['frame:123', 'jank:123'])
def test_source_string_ids_without_synthetic_prefix_remain_valid(frame_id):
    provider = Provider()
    provider.tree['frame_id'] = frame_id
    result = ProviderSession(provider).extract_frame(side='target', trace_id='t', frame_id=frame_id)
    assert result['frame_id'] == frame_id
    assert provider.calls[0][1]['frame_id'] == frame_id


def test_release_case_does_not_turn_an_alias_into_a_source_id():
    provider = alias_provider()
    session = ProviderSession(provider)
    alias = session.load_case('case', mode='optimization')['target']['jank_frames'][0]['analysis_frame_id']
    session.release_case('case')
    with pytest.raises(FrameLocatorRequired, match='unresolved_analysis_identity'):
        session.extract_frame(side='target', trace_id='t', frame_id=alias)


@pytest.mark.parametrize('batch', [False, True])
def test_failed_alias_extraction_is_retried_without_losing_safe_source_mapping(batch):
    provider = alias_provider(batch=batch)
    session = ProviderSession(provider)
    alias = session.load_case('case', mode='optimization')['target']['jank_frames'][0]['analysis_frame_id']
    bridge = ProviderV2Bridge(session)
    query = TraceQuery('q', dict(trace_path_id='t', function_name=alias), 'frame_call_tree', 'traverse')
    method = 'extract_frame_facts_batch' if batch else 'extract_frame_facts'
    original = getattr(provider, method)
    def fail(**kwargs):
        raise OSError('temporary extraction failure')
    setattr(provider, method, fail)
    assert bridge.query_batch([query])[0].status == 'error'
    setattr(provider, method, original)
    assert bridge.query_batch([query])[0].status == 'available'
