"""Actual native persistence: legacy reads, lossless dictionaries and corruption."""
import ctypes as C
import json
import struct

import pytest

from perfsage.interval_ops import native_library


def _u(n):
    return struct.pack('<Q', n)


def _string(s):
    raw = s.encode('utf-8')
    return _u(len(raw)) + raw


def _value(v):
    if v is None:
        return b'\0'
    if isinstance(v, bool):
        return b'\1' + bytes([v])
    if isinstance(v, int):
        return b'\2' + struct.pack('<q', v)
    if isinstance(v, str):
        return b'\3' + _string(v)
    if isinstance(v, float):
        return b'\6' + struct.pack('<d', v)
    if isinstance(v, list):
        return b'\4' + _u(len(v)) + b''.join(map(_value, v))
    return b'\5' + _u(len(v)) + b''.join(
        _string(k) + _value(v[k]) for k in sorted(v))


def _checksum(raw):
    h = 14695981039346656037
    for byte in raw:
        h = ((h ^ byte) * 1099511628211) & ((1 << 64) - 1)
    return _u(h)


def _legacy(metadata, version=4):
    # Empty typed sections isolate the arbitrary metadata codec. Line count
    # permits the separate function dictionary fixture below.
    raw = _u({2: 0x32544341465350, 3: 0x33544341465350, 4: 0x34544341465350}[version])
    raw += struct.pack('<6q', 0, 10, 0, 0, -1, 0) + _value(metadata)
    raw += _u(0) * (9 if version == 4 else 6)
    return raw + (_checksum(raw) if version >= 3 else b'')


@pytest.fixture
def api():
    lib = native_library()
    lib.perfsage_facts_open.argtypes = [C.c_char_p, C.POINTER(C.c_void_p)]
    lib.perfsage_facts_save.argtypes = [C.c_void_p, C.c_char_p]
    lib.perfsage_facts_free.argtypes = [C.c_void_p]
    lib.perfsage_facts_error.restype = C.c_char_p
    lib.perfsage_facts_project.argtypes = [C.c_void_p, C.c_void_p, C.c_size_t,
                                          C.POINTER(C.c_char_p), C.POINTER(C.c_size_t)]
    return lib


def _open(api, path):
    handle = C.c_void_p()
    rc = api.perfsage_facts_open(str(path).encode(), C.byref(handle))
    assert rc == 0, api.perfsage_facts_error().decode()
    return handle


def _project(api, handle):
    data = C.c_char_p()
    size = C.c_size_t()
    assert api.perfsage_facts_project(handle, None, 0, C.byref(data), C.byref(size)) == 0
    return json.loads(C.string_at(data, size.value))


@pytest.mark.parametrize('version', [2, 3, 4])
def test_legacy_read_and_compact_roundtrip_preserve_all_metadata(api, tmp_path, version):
    metadata = {'nested': {'unicode': '线程/🙂', 'empty': [], 'optional': None,
                           'false': False, 'true': True, 'signed': -(1 << 63),
                           'max': (1 << 63) - 1, 'float': -0.125},
                'blocked_reasons': {
                    '11': [{'timestamp_ns': 1000, 'caller': None, 'source_line': 1},
                           {'timestamp_ns': 1000, 'caller': 'wait', 'io_wait': 0, 'source_line': 2,
                            'wait_start_ns': 0, 'wait_end_ns': 2000, 'wait_owner_claim': False}],
                    '2': []},
                'next_info': {'11': [[1000, '1,100,1,0,0', 3], [1000, '', 4]],
                              '2': [[2000, '1,100,1,0,0', 5]]},
                'instant_markers': [{'timestamp_ns': 1000, 'name': 'a', 'source_line': i}
                                    for i in (7, 6)],
                'interrupt_intervals': [
                    {'family': 'irq', 'relation_kind': 'typed_interrupt_entry_exit',
                     'start_ns': i, 'end_ns': i + 1, 'vector': 7}
                    for i in range(1000)],
                # CompactRows must retain its nested-value fallback semantics.
                'frame_timeline': [{'nested': {'data': [None, '线程/🙂', 1]}}]}
    old = tmp_path / 'old.psfacts'
    new = tmp_path / 'new.psfacts'
    old.write_bytes(_legacy(metadata, version))
    h = _open(api, old)
    try:
        expected = _project(api, h)
        for key in ('blocked_reasons', 'next_info', 'instant_markers'):
            assert expected[key] == metadata[key]
        assert api.perfsage_facts_save(h, str(new).encode()) == 0
    finally:
        api.perfsage_facts_free(h)
    assert new.stat().st_size < old.stat().st_size * .5
    h = _open(api, new)
    try:
        assert _project(api, h) == expected
        assert api.perfsage_facts_save(h, str(new.with_suffix('.again')).encode()) == 0
    finally:
        api.perfsage_facts_free(h)
    assert new.read_bytes() == new.with_suffix('.again').read_bytes()


@pytest.mark.parametrize('version', [2, 3, 4])
def test_scheduler_rows_keep_wide_source_refs_and_values(api, tmp_path, version):
    # A legacy cache can contain 64-bit row IDs and TIDs even for a short span.
    wide = (1 << 40) + 37
    end = (1 << 32) * 1000
    raw = _u({2: 0x32544341465350, 3: 0x33544341465350, 4: 0x34544341465350}[version])
    raw += struct.pack('<6q', 3, wide + 1, 0, 0, end - 1000, end)
    raw += _value({'priorities': {}, 'padding': 'z' * 65533})  # Cross the buffered codec boundary.
    thread = _u(1) + _u(7) + _u(1)
    raw += thread + struct.pack('<5qi', end - 1000, end, wide, wide + 1, wide, 1)
    raw += _u(0)  # functions
    raw += thread + struct.pack('<6qiiB', end, wide, 7, end - 1000, wide, wide + 1, 3, 1, 0)
    raw += _u(1) + _string('priorities') + thread
    raw += struct.pack('<4qi', end, -wide, wide, wide + 1, 1)
    raw += _u(0) * (5 if version == 4 else 2)
    path = tmp_path / 'scheduler.psfacts'
    path.write_bytes(raw + (_checksum(raw) if version >= 3 else b''))
    for attempt in range(2):
        h = _open(api, path)
        try:
            facts = _project(api, h)
            state, = facts['states']['7']
            assert state[:2] == [end - 1000, end] and state[3:] == [wide, wide + 1, wide]
            wake, = facts['wakes']['7']
            assert (wake['waker_tid'], wake['wait_start_line'], wake['source_line']) == (
                wide, wide, wide + 1)
            assert facts['priorities']['7'] == [[end, -wide, wide + 1, 'sched_pi_setprio']]
            assert api.perfsage_facts_save(h, str(path).encode()) == 0
        finally:
            api.perfsage_facts_free(h)
        saved = path.read_bytes()
        assert _checksum(saved[:-8]) == saved[-8:]
        if attempt:
            assert saved == first
        first = saved


@pytest.mark.parametrize('mode', ['checksum', 'truncated', 'dictionary', 'schema', 'trailing'])
def test_compact_corruption_is_rejected_without_an_owned_handle(api, tmp_path, mode):
    path = tmp_path / 'facts.psfacts'
    path.write_bytes(_legacy({'test': 'value'}))
    h = _open(api, path)
    try:
        assert api.perfsage_facts_save(h, str(path).encode()) == 0
    finally:
        api.perfsage_facts_free(h)
    raw = bytearray(path.read_bytes())
    if mode == 'checksum':
        raw[-1] ^= 1
    elif mode == 'truncated':
        raw = raw[:60]
    elif mode == 'schema':
        # Metadata root: tag 5, then the shared schema ID.
        raw[57:61] = struct.pack('<I', 0xffffffff)
        raw[-8:] = _checksum(raw[:-8])
    elif mode == 'dictionary':
        # Root schema ID + new-schema count precede its first key string ID.
        raw[69:73] = struct.pack('<I', 0xffffffff)
        raw[-8:] = _checksum(raw[:-8])
    else:
        raw = raw[:-8] + b'x'
        raw += _checksum(raw)
    path.write_bytes(raw)
    h = C.c_void_p(123)
    assert api.perfsage_facts_open(str(path).encode(), C.byref(h)) != 0
    assert h.value is None
    assert api.perfsage_facts_error()


@pytest.mark.parametrize('version', [2, 3, 4])
def test_sparse_families_preserve_nested_evidence_and_repeat_save(api, tmp_path, version):
    metadata = {
        'binder_events': [{'timestamp_ns': 1, 'event': 'binder_transaction',
                           'transaction': 7, 'emitter_tid': 1, 'optional': None}],
        'binder_pairs': {'status': 'observed', 'ambiguous': [], 'pairs': [
            {'transaction': 7, 'start_ns': 1, 'end_ns': 2,
             'sender_tid': 1, 'receiver_tid': 2, 'evidence_lines': [1, 2],
             'extra': {'unicode': '线程/🙂', 'values': [False, None, -0.125]}}]},
        'io_intervals': [{'start_ns': 1, 'end_ns': 2, 'issuer_tid': 1}],
        'block_requests': [{'start_ns': 1, 'issuer_tid': 1, 'source_line': 1,
                            'sector': 0, 'nr_sector': 1, 'dev': '8:0', 'status': 'issued'}],
    }
    old, saved, again = (tmp_path / name for name in ('old.psfacts', 'new.psfacts', 'again.psfacts'))
    old.write_bytes(_legacy(metadata, version))
    handle = _open(api, old)
    try:
        projected = _project(api, handle)
        for family, value in metadata.items():
            assert projected[family] == value
        assert api.perfsage_facts_save(handle, str(saved).encode()) == 0
    finally:
        api.perfsage_facts_free(handle)
    handle = _open(api, saved)
    try:
        assert _project(api, handle) == projected
        assert api.perfsage_facts_save(handle, str(again).encode()) == 0
    finally:
        api.perfsage_facts_free(handle)
    assert saved.read_bytes() == again.read_bytes()


@pytest.mark.parametrize('family', ['binder_events', 'binder_pairs', 'block_requests', 'io_intervals'])
def test_sparse_family_does_not_admit_a_new_wire_tag(api, tmp_path, family):
    path = tmp_path / 'facts.psfacts'
    path.write_bytes(_legacy({family: []}))
    handle = _open(api, path)
    try:
        assert api.perfsage_facts_save(handle, str(path).encode()) == 0
    finally:
        api.perfsage_facts_free(handle)
    raw = bytearray(path.read_bytes())
    # v5 root object, one schema key and its UTF-8 dictionary definition.
    offset = 56 + 1 + 4 + 8 + 4 + 8 + len(family.encode())
    assert raw[offset:offset + 9] == b'\4' + _u(0)
    raw[offset:offset + 9] = b'\7' + _u(0) * 3
    raw[-8:] = _checksum(raw[:-8])
    path.write_bytes(raw)
    handle = C.c_void_p(123)
    assert api.perfsage_facts_open(str(path).encode(), C.byref(handle)) != 0
    assert handle.value is None


def test_compacting_rejects_a_non_object_block_request(api, tmp_path):
    path = tmp_path / 'facts.psfacts'
    path.write_bytes(_legacy({'block_requests': [1]}))
    handle = C.c_void_p(123)
    assert api.perfsage_facts_open(str(path).encode(), C.byref(handle)) != 0
    assert handle.value is None
    assert b'invalid block request fact' in api.perfsage_facts_error()


@pytest.mark.parametrize('version', [2, 3, 4])
def test_unsupported_binder_wrapper_is_preserved_as_metadata(api, tmp_path, version):
    metadata = {'binder_pairs': [{'start_ns': 1, 'end_ns': 2, 'extra': [1, 2]}]}
    source, saved = tmp_path / 'legacy.psfacts', tmp_path / 'new.psfacts'
    source.write_bytes(_legacy(metadata, version))
    handle = _open(api, source)
    try:
        assert _project(api, handle)['binder_pairs'] == metadata['binder_pairs']
        assert api.perfsage_facts_save(handle, str(saved).encode()) == 0
    finally:
        api.perfsage_facts_free(handle)
    handle = _open(api, saved)
    try:
        assert _project(api, handle)['binder_pairs'] == metadata['binder_pairs']
    finally:
        api.perfsage_facts_free(handle)


def test_legacy_short_state_does_not_invalidate_the_thread(api, tmp_path):
    raw = _u(0x34544341465350) + struct.pack('<6q', 0, 10, 0, 0, -1, 0) + _value({})
    raw += _u(1) + struct.pack('<qQ', 42, 2)
    raw += struct.pack('<5qi', 1001, 1999, 1, 2, 0, 1)
    raw += struct.pack('<5qi', 1999, 2001, 2, 3, 0, 2) + _u(0) * 8
    path = tmp_path / 'short-state.psfacts'
    path.write_bytes(raw + _checksum(raw))
    handle = _open(api, path)
    try:
        state, = _project(api, handle)['states']['42']
        assert state[:2] == [1000, 2000]
        assert state[3:5] == [2, 3]
    finally:
        api.perfsage_facts_free(handle)


@pytest.mark.parametrize('segment', [1, 256, 410000])
def test_segmented_endpoints_preserve_one_row_across_segments(api, tmp_path, segment):
    span = (1 << 32) * 1000
    boundary = segment * span
    start, end = boundary - 1000, boundary + 2 * span + 2000
    raw = _u(0x34544341465350) + struct.pack('<6q', 0, 10, 0, 0, -1, 0) + _value({})
    raw += _u(1) + struct.pack('<qQ', 42, 2)
    raw += struct.pack('<5qi', start, boundary, 1, 2, 0, 1)
    raw += struct.pack('<5qi', boundary, end, 2, 3, 0, 2)
    raw += _u(1) + struct.pack('<qQ', 42, 2)
    for a, b, parent in [(start, end, -1), (boundary, boundary + 1000, 0)]:
        raw += struct.pack('<8q', a, b, 1, 3, 42, -1, 7, parent)
        raw += _string('work') + _string('') + bytes([0])
    raw += _u(0) * 7
    path = tmp_path / 'segments.psfacts'
    path.write_bytes(raw + _checksum(raw))
    for _ in range(2):
        handle = _open(api, path)
        try:
            facts = _project(api, handle)
            assert [r[:2] for r in facts['states']['42']] == [[start, boundary], [boundary, end]]
            outer, inner = facts['functions']['42']
            assert (outer['start_ns'], outer['end_ns']) == (start, end)
            assert (inner['start_ns'], inner['end_ns'], inner['parent_id']) == (boundary, boundary + 1000, 0)
            assert api.perfsage_facts_save(handle, str(path).encode()) == 0
        finally:
            api.perfsage_facts_free(handle)


def test_function_dictionary_grouped_ids_and_optional_async_cookies(api, tmp_path):
    raw = _u(0x34544341465350) + struct.pack('<6q', 0, 10, 0, 0, -1, 0) + _value({})
    raw += _u(0)  # states
    raw += _u(1) + struct.pack('<qQ', 42, 3)
    for name, cookie, async_marker, finish in [
            ('线程/🙂', '', False, -1), ('线程/🙂', 'cookie', True, 7),
            ('another', '', True, 42)]:
        raw += struct.pack('<8q', 1, 2, 1, 2, 42, finish, 7, -1)
        raw += _string(name) + _string(cookie) + bytes([async_marker])
    raw += _u(1) + struct.pack('<qQ', 42, 1)
    raw += struct.pack('<6qiiB', 2, 7, 42, 1, 1, 2, 3, 1, 0)
    raw += _u(0) * 6  # timelines, names, processes, resource paths, IO, BIO
    path = tmp_path / 'typed.psfacts'
    path.write_bytes(raw + _checksum(raw))
    h = _open(api, path)
    try:
        expected = _project(api, h)
        assert api.perfsage_facts_save(h, str(path).encode()) == 0
    finally:
        api.perfsage_facts_free(h)
    h = _open(api, path)
    try:
        assert _project(api, h) == expected
    finally:
        api.perfsage_facts_free(h)
