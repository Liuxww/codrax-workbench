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
