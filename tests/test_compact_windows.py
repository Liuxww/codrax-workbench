"""Window decoding substitutes the full scan without changing assembled facts."""
import pickle
import random

import pytest

from perfsage import native_trace as native
from perfsage import compact_windows as windows
from perfsage import trace_pipeline_vnext as pipeline


def index_file(tmp_path,extra_events=()):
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
            (110000, 9, '__thread_process', 'pid=90')]+list(extra_events):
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


@pytest.mark.parametrize('workers',[1,2,4])
def test_residency_eviction_preserves_query_history_and_fact_identity(tmp_path,workers):
    from perfsage.query_runtime import SourceQueryRuntime
    path=index_file(tmp_path,extra_events=(
        (25000,7,'cpu_idle','state=1 cpu_id=0'),
        (95000,7,'cpu_idle','state=-1 cpu_id=0'),
        (25000,7,'cpu_frequency_limits','cpu_id=0 min=100 max=200'),
        (85000,7,'cpu_frequency_limits','cpu_id=0 min=100 max=300')))
    def query(raw,scopes,backend):
        return pipeline._hydrate_query_facts(raw,[dict(thread_id=7,
            start_time_us=a,end_time_us=b) for a,b in scopes])
    first={'_compact_index_path':str(path)}
    other={'_compact_index_path':str(path)}
    reference={'_compact_index_path':str(path)}
    with SourceQueryRuntime(workers,query) as runtime:
        for scopes in ([(20,40)],[(80,100)],[(20,40)]):
            expected=query(reference,scopes,'numpy')
            actual=runtime.query(first,scopes,'numpy')
            assert {key:value for key,value in actual.items() if key!='_fact_query_index'}=={
                key:value for key,value in expected.items() if key!='_fact_query_index'}
            runtime.query(other,[(20,40)],'numpy')
            # Exercise both capacity eviction and explicit stage release.
            if scopes==[(80,100)]:
                assert runtime.release_idle()>0
                assert '_query_hydration' not in first
                assert '_compact_query_records' not in first
                assert first['_query_coverage']==[[20000,40000],[80000,100000]]
    assert actual['functions']['7'][-1]['id']==2
    assert actual['functions']['7'][-1]['parent_id']==0
    assert actual['cpu_idle_intervals'][0]['end_ns']==95000
    assert actual['cpu_frequency_limits']['0']==[(25000,100,200,15),(85000,100,300,16)]


def test_failed_rehydration_does_not_expand_committed_query_coverage(tmp_path):
    from perfsage.query_runtime import SourceQueryRuntime
    raw={'_compact_index_path':str(index_file(tmp_path))}
    queries=[dict(thread_id=7,start_time_us=20,end_time_us=40)]
    pipeline._hydrate_query_facts(raw,queries)
    SourceQueryRuntime._release(raw)
    def failed(*args):raise RuntimeError('read cancelled')
    with pytest.raises(RuntimeError,match='read cancelled'):
        pipeline._hydrate_query_facts(raw,[dict(thread_id=7,start_time_us=80,end_time_us=100)],reader=failed)
    assert raw['_query_coverage']==[[20000,40000]]
    assert '_query_hydration' not in raw
    facts=pipeline._hydrate_query_facts(raw,queries)
    assert raw['_query_hydration']['facts'] is facts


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


def test_startup_window_preserves_whole_source_resource_context(tmp_path):
    path=index_file(tmp_path)
    with native.CompactTraceIndex(path) as index:
        full=pipeline.compact_snapshot(index)
        selected=pipeline.compact_snapshot(index,windows=[(20000,30000)],retain_resource_context=True)
    for key in ('priorities','cpu_frequencies','cpu_frequency_limits','binder_events',
                'filemap_events','io_intervals','thread_lifecycles','clock_sync_points'):
        assert selected.get(key)==full.get(key)
    assert selected['priorities']==full['priorities'] and selected['priorities']
    assert len(selected['functions']['7'])<len(full['functions']['7'])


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


def test_native_metadata_matches_numpy_and_scalar_without_sorting_all_records(tmp_path,monkeypatch):
    from perfsage import compact_metadata
    from perfsage.analysis.decision_kernel import supports
    np=pytest.importorskip('numpy')
    if not supports('perfsage_compact_metadata'):pytest.skip('metadata kernel unavailable')
    path=index_file(tmp_path);original=compact_metadata.reduce_chunk
    monkeypatch.setattr(windows,'_CHUNK',2)
    with native.CompactTraceIndex(path) as index:
        monkeypatch.setattr(compact_metadata,'reduce_chunk',lambda *args:None)
        expected=windows.source_metadata(index,np)
        scalar=windows.source_metadata(index,None)
        assert expected==scalar
        monkeypatch.setattr(compact_metadata,'reduce_chunk',original)
        def forbidden(*args,**kwargs):raise AssertionError('metadata repeated full NumPy sort')
        monkeypatch.setattr(np,'unique',forbidden)
        actual=windows.source_metadata(index,np)
        assert actual==expected
        assert list(actual['observed'])==list(expected['observed'])


@pytest.mark.parametrize('numpy',[False,True])
def test_selection_proof_matches_legacy_projection_even_after_shrinking(tmp_path,monkeypatch,numpy):
    if not numpy:monkeypatch.setattr(windows,'_numpy',lambda:None)
    path=index_file(tmp_path);cache=windows.CompactWindowRecords(('test',))
    with native.CompactTraceIndex(path) as index:
        for coverage in ([(0,120000)],[(20000,30000)],[(80000,100000)],[(40000,40001)]):
            view=cache.view(index,coverage)
            metadata=view.projection_metadata(coverage)
            assert metadata is not None
            assert view.projection_metadata([(123,456)]) is None
            actual=pipeline.compact_snapshot(view,windows=coverage)
            with monkeypatch.context() as guard:
                guard.setattr(view,'projection_metadata',lambda windows:None)
                expected=pipeline.compact_snapshot(view,windows=coverage)
            assert actual==expected
            # Full resource retention cannot trust the narrow extent or hide
            # previously decoded resources, even on the same view object.
            retained=pipeline.compact_snapshot(view,windows=coverage,retain_resource_context=True)
            with monkeypatch.context() as guard:
                guard.setattr(view,'projection_metadata',lambda windows:None)
                assert retained==pipeline.compact_snapshot(view,windows=coverage,retain_resource_context=True)


def test_selection_extent_excludes_clock_and_policy_but_retains_cached_events(tmp_path):
    path=index_file(tmp_path,extra_events=(
        (-20,7,'trace_event_clock_sync','parent_ts=123'),
        (-10,7,'sched_switch','next_pid=7 next_info=3fff,4,3,0,0,14')))
    cache=windows.CompactWindowRecords(('test',))
    with native.CompactTraceIndex(path) as index:
        # Existing iterators retain source order and all resident records.
        broad=cache.view(index,[(-30,120000)])
        narrow=cache.view(index,[(20000,30000)])
        assert len(list(narrow.iter_functions()))==len(list(broad.iter_functions()))
        projection=narrow.projection_metadata([(20000,30000)])
        assert len(list(projection['functions']))<len(list(narrow.iter_functions()))
        assert (projection['first_ns'],projection['last_ns'])==(0,100000)
        facts=pipeline.compact_snapshot(narrow,windows=[(20000,30000)])
        assert facts['next_info']['7']==[(-10,'3fff,4,3,0,0,14',14)]
        with pytest.MonkeyPatch.context() as guard:
            guard.setattr(narrow,'projection_metadata',lambda windows:None)
            assert facts==pipeline.compact_snapshot(narrow,windows=[(20000,30000)])


@pytest.mark.parametrize('numpy',[False,True])
def test_random_regressed_negative_and_zero_state_extents_match_projection(tmp_path,monkeypatch,numpy):
    if not numpy:monkeypatch.setattr(windows,'_numpy',lambda:None)
    path=index_file(tmp_path);rng=random.Random(194)
    rows=[(rng.randrange(-50,200),rng.randrange(-50,200),rng.randrange(-2,3),-1,
        rng.randrange(7),i,i) for i in range(1000)]
    with native.CompactTraceIndex(path) as index:
        data=bytearray(index._map);header=list(native._COMPACT_HEADER.unpack_from(data))
    offset=len(data);data.extend(b''.join(native._COMPACT_STATE.pack(*row) for row in rows))
    header[4:6]=[offset,len(rows)];native._COMPACT_HEADER.pack_into(data,0,*header)
    path.write_bytes(data)
    coverage=[(-30,20),(40,60),(100,130)]
    with native.CompactTraceIndex(path) as index:
        view=windows.CompactWindowRecords(('test',)).view(index,coverage)
        actual=pipeline.compact_snapshot(view,windows=coverage)
        with monkeypatch.context() as guard:
            guard.setattr(view,'projection_metadata',lambda windows:None)
            assert actual==pipeline.compact_snapshot(view,windows=coverage)
