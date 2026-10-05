"""Substitutability, bounded reads and recovery of derived fact records."""
from dataclasses import replace
from contextlib import closing
import pickle
import sqlite3

import pytest

from perfsage.analysis_state import fingerprint
import perfsage.fact_record_store as storage


def facts(count=5):
    return {
        'states': {'2': [(i*10, i*10+10, 'running', i, i+1, 0) for i in range(count)], '1': []},
        'functions': {'2': [dict(id=i, parent_id=None, name='\u4e2d\u6587', start_ns=i*10,
                                 end_ns=i*10+10, source_lines=[i, i+1]) for i in range(count)]},
        'priorities': {'2': [(1, -120, 2, 'sched_switch')]},
        'wakes': {'2': [dict(timestamp_ns=5, waker_tid=1, wakee_tid=2)]},
        'binder_events': [], 'io_intervals': [dict(start_ns=1, end_ns=2, device='123:456')],
        'thread_names': {'2': 'main', '1': 'worker'},
        'quality': ['unknown'], 'adapter_caveats': ['payload_lines'],
        'present_fence_adapter': {'event_names': ['present']},
        'first_ns': 0, 'last_ns': count*10, 'large_integer': 2**90,
    }


def test_full_round_trip_retains_types_order_metadata_and_empty_owners(tmp_path):
    original = facts(storage.BLOCK_ROWS+3)
    reference = storage.write_snapshot(tmp_path/'rows.sqlite', original, fingerprint(original))
    actual = reference.open()
    restored = storage.materialize(actual)
    assert restored == original and list(restored) == list(original)
    assert list(actual['states']) == ['2', '1']
    assert type(restored['states']['2'][0]) is tuple
    assert type(actual['quality']) is list and type(actual['present_fence_adapter']) is dict
    assert fingerprint(restored) == reference.fact_checksum
    assert len(pickle.dumps(reference)) < 1024


def test_length_and_owner_inventory_do_not_read_records(tmp_path, monkeypatch):
    original = facts(storage.BLOCK_ROWS*4)
    actual = storage.write_snapshot(tmp_path/'rows.sqlite', original, fingerprint(original)).open()
    def unexpected(*args):
        pytest.fail('metadata-only operations must not decode records')
    monkeypatch.setattr(storage.RecordStore, 'read_block', unexpected)
    assert len(actual['states']) == 2 and len(actual['states']['2']) == storage.BLOCK_ROWS*4
    assert list(actual['functions']) == ['2']


def test_random_index_slices_and_shared_sequence_identity(tmp_path):
    original = facts(storage.BLOCK_ROWS*2+5)
    actual = storage.write_snapshot(tmp_path/'rows.sqlite', original, fingerprint(original)).open()
    rows = actual['states']['2']
    assert rows is actual['states']['2']
    for selection in (0, -1, slice(2, -1, 3), slice(None, None, -1), slice(2047, 2050)):
        assert rows[selection] == original['states']['2'][selection]
    with pytest.raises(IndexError):
        rows[len(rows)]
    with pytest.raises(TypeError):
        rows[0.5]


def test_window_reads_only_candidate_blocks_and_preserves_clock_regressions(tmp_path, monkeypatch):
    original = facts(storage.BLOCK_ROWS*5)
    # A long parent and a late record with an earlier timestamp must not be lost.
    original['functions']['2'][0].update(start_ns=0, end_ns=10**6)
    original['functions']['2'][-1].update(start_ns=10, end_ns=20)
    actual = storage.write_snapshot(tmp_path/'rows.sqlite', original, fingerprint(original)).open()
    decoded = []
    decode = storage.marshal.loads
    def measured(payload):
        rows = decode(payload)
        decoded.append(len(rows))
        return rows
    monkeypatch.setattr(storage.marshal, 'loads', measured)
    expected = [row for row in original['functions']['2'] if row['start_ns'] < 20 and row['end_ns'] > 10]
    assert actual['functions']['2'].overlapping(10, 20) == expected
    assert len(decoded) == 2 and all(count == storage.BLOCK_ROWS for count in decoded)
    assert actual['states']['2'].overlapping(10, 20) == original['states']['2'][1:2]


@pytest.mark.parametrize('start,end', [(0, 0), (2, 1), (-1, 2), (False, 2), (0, 2**63), ('0', 2), (0.5, 2)])
def test_invalid_windows_fail_before_reading(tmp_path, monkeypatch, start, end):
    original = facts()
    actual = storage.write_snapshot(tmp_path/'rows.sqlite', original, fingerprint(original)).open()
    monkeypatch.setattr(storage.RecordStore, 'window_blocks', lambda *args: pytest.fail('read invalid window'))
    with pytest.raises(ValueError):
        actual['states']['2'].overlapping(start, end)


def test_corrupt_block_is_rejected_and_derived_store_can_be_rebuilt(tmp_path):
    original = facts()
    path = tmp_path/'rows.sqlite'
    reference = storage.write_snapshot(path, original, fingerprint(original))
    with closing(sqlite3.connect(str(path))) as db:
        db.execute("UPDATE blocks SET payload=? WHERE family='states'", (b'broken',))
        db.commit()
    with pytest.raises(ValueError, match='checksum'):
        reference.open()
    rebuilt = storage.write_snapshot(path, original, fingerprint(original))
    assert storage.materialize(rebuilt.open()) == original


def test_identity_reuse_and_wrong_reference_checksum(tmp_path):
    original = facts()
    path = tmp_path/'rows.sqlite'
    first = storage.write_snapshot(path, original, fingerprint(original))
    stamp = path.stat().st_mtime_ns
    assert storage.write_snapshot(path, original, fingerprint(original)) == first
    assert path.stat().st_mtime_ns == stamp
    with pytest.raises(ValueError, match='identity'):
        replace(first, fact_checksum='incorrect').open()


def test_interrupted_store_publish_leaves_original_valid(tmp_path, monkeypatch):
    original = facts()
    path = tmp_path/'rows.sqlite'
    first = storage.write_snapshot(path, original, fingerprint(original))
    newer = facts(6)
    def fail(*args):
        raise OSError('injected publish interruption')
    monkeypatch.setattr(storage.os, 'replace', fail)
    with pytest.raises(OSError, match='injected'):
        storage.write_snapshot(path, newer, fingerprint(newer))
    assert storage.materialize(first.open()) == original
    assert not list(tmp_path.glob('*.tmp'))


@pytest.mark.parametrize('backend', ['python', 'numpy'])
def test_stored_facts_substitute_through_the_shared_query_contract(tmp_path, backend):
    from test_fact_query_contracts import facts as query_facts, requests
    from perfsage.trace_pipeline_vnext import query_snapshot
    original = query_facts()
    reference = storage.write_snapshot(tmp_path/'query.sqlite', original, fingerprint(original))
    expected = query_snapshot(original, requests(), backend)
    actual = query_snapshot(reference.open(), requests(), backend)
    assert actual == expected
    assert fingerprint(actual) == fingerprint(expected)


def test_indexed_reads_are_bounded_reused_and_released_by_runtime(tmp_path, monkeypatch):
    from perfsage.query_runtime import SourceQueryRuntime
    original = facts(storage.BLOCK_ROWS*12)
    actual = storage.write_snapshot(tmp_path/'query.sqlite', original, fingerprint(original)).open()
    reads = []
    read = storage.RecordStore.read_block
    def measured(self, family, owner, block):
        reads.append(block)
        return read(self, family, owner, block)
    monkeypatch.setattr(storage.RecordStore, 'read_block', measured)
    rows = actual['states']['2']
    assert rows[0] == rows[1-1]
    assert reads == [0]
    for block in range(12):
        rows[block*storage.BLOCK_ROWS]
    assert len(actual.store.indexed) == 8
    SourceQueryRuntime._release(actual)
    assert not actual.store.indexed
    assert rows.count(original['states']['2'][0]) == 1


def test_committed_cache_identity_does_not_reload_large_values(tmp_path, monkeypatch):
    from perfsage.stage_cache_vnext import StageCache
    cache = StageCache(tmp_path/'cache.sqlite', inline_bytes=0)
    original = facts()
    result = cache.run('parse', 'old-version', {'source': 'hash'}, lambda: original)
    monkeypatch.setattr(cache, '_load', lambda *args: pytest.fail('locator must not reload artifacts'))
    assert cache.stored_identity('parse', 'old-version', {'source': 'hash'}) == (result.key, fingerprint(original))
    assert cache.stored_identity('parse', 'old-version', {'source': 'other'}) is None


def test_leased_sources_release_complete_record_graphs_on_eviction_and_exit(tmp_path):
    from perfsage.query_runtime import SourceQueryRuntime
    original = facts()
    checksum = fingerprint(original)
    first = storage.write_snapshot(tmp_path/'first.sqlite', original, checksum).open()
    second = storage.write_snapshot(tmp_path/'second.sqlite', original, checksum).open()
    for raw in (first, second):
        raw['_query_index_owned'] = True
    def query(raw, queries, backend):
        assert type(raw['states']) is dict and type(raw['states']['2']) is list
        return raw['states']['2'][0]
    with SourceQueryRuntime(1, query) as runtime:
        assert runtime.query(first, [], 'python') == original['states']['2'][0]
        assert first.views is not None
        assert runtime.query(second, [], 'python') == original['states']['2'][0]
        assert first.views is None and isinstance(first['states'], storage.OwnerRows)
        assert second.views is not None
    assert first.views is None and second.views is None


def test_cancel_during_source_loading_never_publishes_partial_records(tmp_path):
    original = facts(storage.BLOCK_ROWS*3)
    actual = storage.write_snapshot(tmp_path/'source.sqlite', original, fingerprint(original)).open()
    calls = []
    def check():
        calls.append(1)
        if len(calls) == 4:
            raise RuntimeError('cancelled')
    with pytest.raises(RuntimeError, match='cancelled'):
        actual.acquire_read_cache(check)
    assert actual.views is None and isinstance(actual['states'], storage.OwnerRows)
    assert storage.materialize(actual) == original


def test_sequential_blocks_share_connection_and_keep_complete_order(tmp_path, monkeypatch):
    original = facts(storage.BLOCK_ROWS*3)
    actual = storage.write_snapshot(tmp_path/'stream.sqlite', original, fingerprint(original)).open()
    connect = storage.RecordStore.connect
    calls = []
    def measured(self):
        calls.append(1)
        return connect(self)
    monkeypatch.setattr(storage.RecordStore, 'connect', measured)
    assert list(actual['states']['2']) == list(original['states']['2'])
    assert len(calls) == 1


def test_missing_stream_block_is_rejected(tmp_path):
    import sqlite3
    original = facts(storage.BLOCK_ROWS*3)
    path = tmp_path/'incomplete.sqlite'
    actual = storage.write_snapshot(path, original, fingerprint(original)).open()
    with sqlite3.connect(str(path)) as db:
        db.execute("DELETE FROM blocks WHERE family='states' AND owner=0 AND block=2")
    with pytest.raises(ValueError, match='incomplete fact record rows'):
        list(actual['states']['2'])


def test_source_loading_opens_one_connection_per_family(tmp_path, monkeypatch):
    original = facts(storage.BLOCK_ROWS*3)
    actual = storage.write_snapshot(tmp_path/'family.sqlite', original, fingerprint(original)).open()
    connect = storage.RecordStore.connect
    calls = []
    def measured(self):
        calls.append(1)
        return connect(self)
    monkeypatch.setattr(storage.RecordStore, 'connect', measured)
    actual.acquire_read_cache()
    assert len(calls) <= len(storage.OWNER_FAMILIES) + len(storage.ROW_FAMILIES)
    assert storage.materialize(actual) == original


def test_sys_parse_transfers_a_locator_and_recovers_a_missing_derived_file(tmp_path):
    from test_sys_trace import write_sys
    from perfsage.vnext import engine
    from perfsage.trace_pipeline_vnext import file_digest
    path = write_sys(tmp_path/'capture.sys')
    source = dict(source_id='sys', path=str(path), sha256=file_digest(path),
                  format='openharmony_sys', status='observed')
    task = source, str(tmp_path/'cache.sqlite'), dict(max_bytes=8192, max_events=3, lexer_backend='python')
    produced = engine._parse_source_for_worker(task)
    assert isinstance(produced[1], storage.SnapshotReference)
    from pathlib import Path
    assert Path(produced[1].path).parent == tmp_path/'fact-records'
    assert len(pickle.dumps(produced)) < 2048
    actual = engine._open_parse_result(task, produced)
    expected = engine._parse_source(task)
    assert fingerprint(storage.materialize(actual[1])) == fingerprint(expected[1])
    Path(produced[1].path).unlink()
    recovered = engine._open_parse_result(task, produced)
    assert fingerprint(recovered[1]) == fingerprint(expected[1])
    cached = engine._parse_cache_hit(task)
    assert type(cached[1]) is dict
    recorded = engine._open_parse_result(task, engine._reference_parse_result(task, cached))
    assert isinstance(recorded[1], storage.StoredFacts)
    assert fingerprint(storage.materialize(recorded[1])) == fingerprint(expected[1])


@pytest.mark.parametrize('workers,expected', [(1, 'records'), (3, 'plain')])
@pytest.mark.parametrize('warm', [False, True])
def test_batch_storage_choice_preserves_aliases_and_small_batch_path(tmp_path, monkeypatch, workers, expected, warm):
    from concurrent.futures import Future
    from time import perf_counter
    from perfsage.vnext import engine
    from perfsage.vnext.run_pipeline import AnalysisContext
    run = tmp_path/'run'
    run.mkdir()
    sources = [dict(source_id=name, sha256='same', status='observed', format='openharmony_sys')
               for name in ('a', 'alias-a')]
    sources.append(dict(source_id='b', sha256='other', status='observed', format='openharmony_sys'))
    context = AnalysisContext(run, dict(run_id='run', sources=sources), {}, workers,
                              'python', 'fingerprint', None, perf_counter())
    calls = []
    raw = facts()
    def result(task):
        return task[0], raw, dict(stage='parse', cache_hit=warm)
    def parse_plain(task):
        calls.append('plain')
        return result(task)
    def parse_records(task):
        calls.append('records')
        return result(task)
    def reference(task, parsed):
        calls.append('records')
        return parsed
    class Pool:
        def __init__(self, **kwargs): pass
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def submit(self, function, task):
            future = Future()
            future.set_result(function(task))
            return future
    monkeypatch.setattr(engine, 'discover_native_library', lambda: None)
    monkeypatch.setattr(engine, '_validated_source', lambda value: value)
    monkeypatch.setattr(engine, '_parse_cache_hit', lambda task: result(task) if warm else None)
    monkeypatch.setattr(engine, '_parse_source', parse_plain)
    monkeypatch.setattr(engine, '_parse_source_for_worker', parse_records)
    monkeypatch.setattr(engine, '_reference_parse_result', reference)
    monkeypatch.setattr(engine, 'ProcessPoolExecutor', Pool)
    parsed = engine._parse_run_sources(context)
    assert [source['source_id'] for source, _, _ in parsed.parsed] == ['a', 'alias-a', 'b']
    assert parsed.parsed[0][1] is parsed.parsed[1][1]
    assert set(calls) == ({expected} if not warm or expected == 'records' else set())
