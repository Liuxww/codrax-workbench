"""Synthetic cache correctness checks, not evidence of real provider speed."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import multiprocessing
from pathlib import Path
from threading import Event
import time

import pytest

from perfsage.provider_v2 import ProviderSession, FrameLocatorRequired
from perfsage.trace_fact_cache import TraceFactCache, cache_options

SOURCES = {side: dict(test_version='v1', test_date='2026-09-22') for side in ('target', 'baseline')}


def facts(trace_id, frame_id):
    return dict(trace_id=trace_id, frame_id=frame_id,
        main_thread=dict(thread_id=1, thread_name='main', function_trees=[
            dict(function_name='work', start_time_us=0, duration_us=100, children=[], running_time_ms=.1)]),
        render_thread=dict(thread_id=2, thread_name='RenderThread', function_trees=[]), wakeup_trees=[])


class Provider:
    def __init__(self):
        self.calls = []
        self.fail_frames = set()

    def extract_frame_facts_batch(self, **request):
        self.calls.append(request)
        if self.fail_frames & set(request['frame_ids']):
            raise RuntimeError('temporary extraction failure')
        return [facts(request['trace_id'], fid) for fid in request['frame_ids']]

    def extract_frame_facts(self, **request):
        self.calls.append(request)
        if request['frame_id'] in self.fail_frames:
            raise RuntimeError('temporary extraction failure')
        return facts(request['trace_id'], request['frame_id'])

    def extract_thread_interval_facts(self, **request):
        self.calls.append(request)
        return dict({k: v for k, v in request.items() if k != 'side'}, function_trees=[])


def session(provider, root, sources=None):
    return ProviderSession(provider, trace_fact_cache=TraceFactCache(root, sources or SOURCES))


@pytest.mark.parametrize('batch', [True, False])
def test_rerun_and_release_reuse_successful_frames_only_query_new_ids(tmp_path, batch):
    provider = Provider()
    if not batch:
        provider.extract_frame_facts_batch = None
    first = session(provider, tmp_path)
    expected = first.extract_frames(side='target', trace_id='t', frame_ids=[1, 2])
    before = len(provider.calls)
    expected['1']['main_thread']['function_trees'].clear()
    first.release_case('case')
    assert first.extract_frame(side='target', trace_id='t', frame_id=1)['main_thread']['function_trees']
    assert len(provider.calls) == before
    second = session(provider, tmp_path)
    result = second.extract_frames(side='target', trace_id='t', frame_ids=[1, 2, 3])
    assert len(result) == 3 and result['1']['main_thread']['function_trees']
    assert len(provider.calls) == before+1
    assert provider.calls[-1].get('frame_ids', [provider.calls[-1].get('frame_id')]) == [3]
    assert len(list(tmp_path.rglob('frame-*.json'))) == 3


@pytest.mark.parametrize('field', ['test_version', 'test_date'])
def test_changed_source_never_reuses_old_facts(tmp_path, field):
    provider = Provider()
    session(provider, tmp_path).extract_frame(side='target', trace_id='t', frame_id=1)
    changed = deepcopy(SOURCES)
    changed['target'][field] = 'different'
    session(provider, tmp_path, changed).extract_frame(side='target', trace_id='t', frame_id=1)
    session(provider, tmp_path).extract_frame(side='baseline', trace_id='t', frame_id=1)
    session(provider, tmp_path).extract_frame(side='target', trace_id='other', frame_id=1)
    assert len(provider.calls) == 4


def test_fork_keeps_store_and_positive_alias_shares_raw_frame_cache(tmp_path):
    provider = Provider()
    parent = session(provider, tmp_path)
    child = parent.fork_catalogs()
    assert child.trace_fact_cache is parent.trace_fact_cache
    child._frame_identities[('target', 't', '@jank:identity')] = ('t', 1)
    child.extract_frame(side='target', trace_id='t', frame_id='@jank:identity')
    assert parent.extract_frame(side='target', trace_id='t', frame_id='1')['frame_id'] == 1
    assert len(provider.calls) == 1
    parent._frame_query_ambiguities[('target', 't', '1')] = 'ambiguous'
    with pytest.raises(FrameLocatorRequired):
        parent.extract_frame(side='target', trace_id='t', frame_id=1)
    assert len(provider.calls) == 1


def test_failure_not_cached_and_legacy_success_survives_later_failure(tmp_path):
    provider = Provider()
    provider.extract_frame_facts_batch = None
    provider.fail_frames = {2}
    with pytest.raises(RuntimeError):
        session(provider, tmp_path).extract_frames(side='target', trace_id='t', frame_ids=[1, 2])
    assert len(list(tmp_path.rglob('frame-*.json'))) == 1
    provider.fail_frames.clear()
    assert len(session(provider, tmp_path).extract_frames(side='target', trace_id='t', frame_ids=[1, 2])) == 2
    assert [row['frame_id'] for row in provider.calls] == [1, 2, 2]


def test_invalid_batch_not_stored_as_success(tmp_path):
    provider = Provider()
    original = provider.extract_frame_facts_batch
    provider.extract_frame_facts_batch = lambda **request: []
    with pytest.raises(ValueError, match='missing requested frames'):
        session(provider, tmp_path).extract_frame(side='target', trace_id='t', frame_id=1)
    assert not list(tmp_path.rglob('frame-*.json'))
    provider.extract_frame_facts_batch = original
    session(provider, tmp_path).extract_frame(side='target', trace_id='t', frame_id=1)
    assert len(provider.calls) == 1


def test_corrupted_disk_facts_reextracted_not_used(tmp_path, caplog):
    provider = Provider()
    session(provider, tmp_path).extract_frame(side='target', trace_id='t', frame_id=1)
    path = next(tmp_path.rglob('frame-*.json'))
    row = json.loads(path.read_text(encoding='utf-8'))
    row['payload']['frame_id'] = 999
    path.write_text(json.dumps(row), encoding='utf-8')
    assert session(provider, tmp_path).extract_frame(side='target', trace_id='t', frame_id=1)['frame_id'] == 1
    assert len(provider.calls) == 2


def test_exact_thread_interval_cached_but_changed_interval_extracted(tmp_path):
    provider = Provider()
    request = dict(side='target', trace_id='t', thread_id=4, start_time_us=10, end_time_us=20)
    result = session(provider, tmp_path).extract_thread(**request)
    assert session(object(), tmp_path).extract_thread(**request) == result
    session(provider, tmp_path).extract_thread(**dict(request, end_time_us=30))
    assert len(provider.calls) == 2


def test_concurrent_sessions_wait_then_reuse_one_extraction(tmp_path):
    entered, release = Event(), Event()
    provider = Provider()
    original = provider.extract_frame_facts_batch

    def blocking(**request):
        entered.set()
        assert release.wait(5)
        return original(**request)

    provider.extract_frame_facts_batch = blocking
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(session(provider, tmp_path).extract_frame, side='target', trace_id='t', frame_id=1)
        assert entered.wait(3)
        second = pool.submit(session(provider, tmp_path).extract_frame, side='target', trace_id='t', frame_id=1)
        try:
            assert not second.done()
        finally:
            release.set()
        assert first.result(timeout=5) == second.result(timeout=5)
    assert len(provider.calls) == 1


def _process_extract(root, ready, release, counter, results):
    provider = Provider()
    original = provider.extract_frame_facts_batch

    def blocking(**request):
        with counter.get_lock():
            counter.value += 1
        if not release.wait(10):
            raise TimeoutError('test extraction not released')
        return original(**request)

    provider.extract_frame_facts_batch = blocking
    ready.put(True)
    try:
        result = session(provider, root).extract_frame(side='target', trace_id='t', frame_id=1)
        results.put(result)
    except Exception as exc:
        results.put(dict(error=str(exc)))


def test_two_real_processes_extract_identical_frame_only_once(tmp_path):
    context = multiprocessing.get_context('spawn')
    ready, results = context.Queue(), context.Queue()
    release, counter = context.Event(), context.Value('i', 0)
    processes = [context.Process(target=_process_extract,
        args=(str(tmp_path), ready, release, counter, results)) for _ in range(2)]
    try:
        for process in processes:
            process.start()
        for _ in processes:
            assert ready.get(timeout=15)
        time.sleep(.3)
        release.set()
        assert results.get(timeout=15) == facts('t', 1)
        assert results.get(timeout=15) == facts('t', 1)
        for process in processes:
            process.join(timeout=10)
            assert process.exitcode == 0
        assert counter.value == 1
    finally:
        release.set()
        for process in processes:
            if process.is_alive():
                process.terminate()
                process.join(timeout=5)
        ready.close()
        results.close()


def test_source_config_missing_metadata_is_run_only(tmp_path):
    options = cache_options(tmp_path, 'run1', ['target', 'baseline'],
        {'target': SOURCES['target'], 'baseline': {'test_version': 'v0'}})
    assert options['sources']['target'] == SOURCES['target']
    assert options['sources']['baseline'] == {'run_id': 'run1'}
    other = cache_options(tmp_path, 'run2', ['target', 'baseline'],
        {'target': SOURCES['target'], 'baseline': {'test_version': 'v0'}})
    assert other['sources']['baseline'] != options['sources']['baseline']


def test_lock_wait_is_bounded_and_exception_releases_lock(tmp_path):
    cache = TraceFactCache(tmp_path, SOURCES, lock_timeout_seconds=.2, heartbeat_seconds=.05)
    entered, release = Event(), Event()

    def hold():
        with cache.trace_lock('target', 't'):
            entered.set()
            assert release.wait(5)

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(hold)
        assert entered.wait(3)
        try:
            with pytest.raises(TimeoutError, match='lock timed out'):
                with cache.trace_lock('target', 't'):
                    pytest.fail('must not enter a held lock')
        finally:
            release.set()
        future.result(timeout=3)
    with pytest.raises(RuntimeError):
        with cache.trace_lock('target', 't'):
            raise RuntimeError('provider failed')
    with cache.trace_lock('target', 't'):
        pass


def test_current_memory_facts_do_not_wait_for_other_frame_extraction(tmp_path):
    provider = Provider()
    reader = session(provider, tmp_path)
    reader.extract_frame(side='target', trace_id='t', frame_id=1)
    entered, release = Event(), Event()
    original = provider.extract_frame_facts_batch

    def hold(**request):
        entered.set()
        assert release.wait(5)
        return original(**request)

    provider.extract_frame_facts_batch = hold
    with ThreadPoolExecutor(max_workers=2) as pool:
        future = pool.submit(reader.extract_frame, side='target', trace_id='t', frame_id=2)
        assert entered.wait(3)
        try:
            available = pool.submit(reader.extract_frame, side='target', trace_id='t', frame_id=1)
            assert available.result(timeout=1)['frame_id'] == 1
        finally:
            release.set()
        assert future.result(timeout=3)['frame_id'] == 2


@pytest.mark.parametrize('config', [[], {'target': None}, {'target': {'test_date': 123}}, {'directory': []}])
def test_invalid_config_does_not_guess_identity(tmp_path, config):
    with pytest.raises(ValueError, match='trace_fact_cache'):
        cache_options(tmp_path, 'run', ['target'], config)
