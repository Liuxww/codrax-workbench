"""Window decoding substitutes the full scan without changing assembled facts."""
import pickle
import random

import pytest

from perfsage import native_trace as native
from perfsage import compact_windows as windows
from perfsage import trace_pipeline_vnext as pipeline


def index_file(tmp_path):
    strings = bytearray()
    def string(value):
        data = value.encode('utf-8')
        offset = len(strings)
        strings.extend(data)
        return offset, len(data)
    states = [(0, 100000, 7, 0, 3, 1, 20), (15000, 35000, 8, 1, 1, 2, 4)]
    wakes = [(90000, 8, 7, 0, 3, 20, 1, 1), (100000, 9, 7, -1, 2, 30, 0, 3)]
    functions = []
    for a, b, tid, parent, name in [(0, 100000, 7, -1, 'outer'), (20000, 30000, 7, 0, 'inner'),
                                    (80000, 90000, 7, 0, 'decodeImage'), (40000, 40000, 8, -1, 'zero')]:
        offset, size = string(name)
        functions.append((a, b, tid, 0, parent, offset, size, len(functions)+1, 20, 0))
    events = []
    for stamp, tid, kind, body in [
            (-1, 7, '__thread_process', 'pid=70'),
            (15000, 8, 'sched_process_fork', 'child_pid=9'),
            (22000, 7, 'binder_transaction', 'transaction=1 dest_thread=8 dest_proc=80 reply=0 flags=0'),
            (25000, 7, 'block_rq_issue', 'dev=1:2 sector=10 nr_sector=1'),
            (30000, 7, 'mm_filemap_add_to_page_cache', 'dev=1:2 ino=0x12'),
            (33000, 8, 'irq_handler_entry', 'irq=1'),
            (35000, 8, 'irq_handler_exit', 'irq=1'),
            (40000, 7, '__sched_priority', 'priority=120'),
            (82000, 8, 'binder_transaction_received', 'transaction=1'),
            (85000, 8, 'block_rq_complete', 'dev=1:2 sector=10 nr_sector=1'),
            (95000, 9, 'sched_process_exit', 'pid=9'),
            (110000, 9, '__thread_process', 'pid=90')]:
        ko, kl = string(kind)
        bo, bl = string(body)
        events.append((stamp, tid, 0, ko, bo, kl, bl, len(events)+1, 0))
    no, nl = string('main')
    sections = [(native._COMPACT_STATE, states), (native._COMPACT_WAKE, wakes),
                (native._COMPACT_FUNCTION, functions), (native._COMPACT_EVENT, events),
                (native._COMPACT_THREAD, [(7, no, nl, 0)])]
    payload = bytearray()
    header = [1]
    for record, rows in sections:
        header.extend((native._COMPACT_HEADER.size+len(payload), len(rows)))
        payload.extend(b''.join(record.pack(*row) for row in rows))
    header.extend((native._COMPACT_HEADER.size+len(payload), len(strings), 100, 100, 0))
    path = tmp_path/'sample.psidx'
    path.write_bytes(native._COMPACT_HEADER.pack(b'PSIDX02', 2, native._COMPACT_HEADER.size, *header)
                     + payload + strings)
    return path


@pytest.mark.parametrize('numpy', [False, True])
def test_incremental_union_equals_full_scan_and_decodes_each_record_once(tmp_path, monkeypatch, numpy):
    path = index_file(tmp_path)
    if not numpy:
        monkeypatch.setattr(windows, '_numpy', lambda: None)
    raw = {'_compact_index_path': str(path)}
    calls = {'function': [], 'event': [], 'wake': []}
    for family, name in [('function', 'iter_functions'), ('event', 'iter_resource_events'), ('wake', 'iter_wakes')]:
        original = getattr(native.CompactTraceIndex, name)
        def record(self, *args, _original=original, _family=family, **kwargs):
            if kwargs.get('positions') is not None:
                calls[_family].extend(kwargs['positions'])
            return _original(self, *args, **kwargs)
        monkeypatch.setattr(native.CompactTraceIndex, name, record)
    for coverage in [[(20000, 40000)], [(20000, 40000), (80000, 100000)], [(0, 100000)]]:
        actual = pipeline._read_compact_query_facts(raw, coverage)
        with native.CompactTraceIndex(path) as index:
            expected = pipeline.compact_snapshot(index, windows=coverage)
        assert actual == expected
        if actual['functions'].get('7'):
            actual['functions']['7'][0]['name'] = 'caller mutation'
        if actual['wakes'].get('7'):
            actual['wakes']['7'][0]['exited_state'] = 'caller mutation'
    assert all(len(rows) == len(set(rows)) for rows in calls.values())
    assert raw['_compact_query_records'].metadata['processes'] == {'7': 70, '9': 90}
    restored = pickle.loads(pickle.dumps(raw['_compact_query_records']))
    assert restored.metadata is None and not any(restored.records.values())


def test_numeric_selection_matches_unsorted_interval_oracle(tmp_path):
    np = pytest.importorskip('numpy')
    random.seed(53)
    rows = [(random.randint(-50, 200), random.randint(-50, 200), 7, 0, 1, i, i)
            for i in range(1000)]
    # Reuse a validated mmap layout and replace just its scheduler records.
    path = index_file(tmp_path)
    with native.CompactTraceIndex(path) as original:
        data = bytearray(original._map)
        header = list(native._COMPACT_HEADER.unpack_from(data))
    offset = len(data)
    data.extend(b''.join(native._COMPACT_STATE.pack(*row) for row in rows))
    header[4:6] = [offset, len(rows)]
    native._COMPACT_HEADER.pack_into(data, 0, *header)
    path.write_bytes(data)
    coverage = [(-10, 10), (50, 60), (90, 150)]
    # The existing predicate skips all windows ending at/before left, even
    # for clock-regressed records; reproduce that order rather than repair it.
    from bisect import bisect_right
    expected = [i for i, row in enumerate(rows)
                if (lambda p: p < len(coverage) and coverage[p][0] < row[1])(
                    bisect_right([b for _, b in coverage], row[0]))]
    with native.CompactTraceIndex(path) as index:
        assert list(windows.selected_positions(index, 'state', coverage, np)) == expected
        assert list(windows.selected_positions(index, 'state', coverage, None)) == expected


def test_block_ranges_skip_disjoint_records_but_keep_wait_spanning_windows(tmp_path,monkeypatch):
    np=pytest.importorskip('numpy')
    path=index_file(tmp_path)
    monkeypatch.setattr(windows,'_CHUNK',1)
    original=windows._overlap;calls=[]
    def counted(*args):
        calls.append(len(args[0]))
        return original(*args)
    with native.CompactTraceIndex(path) as index:
        for family in ('state','wake','function','event'):
            blocks={}
            for coverage in ([(20000,30000)],[(80000,85000)],[(0,100000)]):
                expected=list(windows.selected_positions(index,family,coverage,np))
                assert list(windows.selected_positions(index,family,coverage,np,blocks))==expected
            assert len(blocks)==getattr(index,family+'_count')
        blocks={}
        list(windows.selected_positions(index,'event',[(20000,30000)],np,blocks))
        monkeypatch.setattr(windows,'_overlap',counted)
        assert list(windows.selected_positions(index,'event',[(20000,30000)],np,blocks))==[2,3]
        assert len(calls)==2  # Other ten records are excluded before masking.


def test_global_metadata_survives_residency_eviction(tmp_path, monkeypatch):
    from perfsage.query_runtime import SourceQueryRuntime
    raw = {'_compact_index_path': str(index_file(tmp_path))}
    calls = []
    original = windows.source_metadata
    def counted(*args):
        calls.append(True)
        return original(*args)
    monkeypatch.setattr(windows, 'source_metadata', counted)
    def query(raw, coverage, backend):
        return pipeline._read_compact_query_facts(raw, coverage)
    with SourceQueryRuntime(1, query) as runtime:
        first = runtime.query(raw, [(20000, 40000)], 'numpy')
        other = {'_compact_index_path': 'fake'}
        runtime.query_facts = lambda *args: None
        runtime.query(other, [], 'numpy')
        assert '_compact_query_records' not in raw
        runtime.query_facts = query
        assert runtime.query(raw, [(20000, 40000)], 'numpy') == first
    assert len(calls) == 1
