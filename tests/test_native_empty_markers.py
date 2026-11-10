"""Empty synchronous markers retain pairing without damaging native facts."""
import hashlib
import ctypes
import struct

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source
from test_sys_native_facts import capture, sw


def analyze(directory, format, shape, empty):
    directory.mkdir()
    rows = [(0, 'sched_switch', 10, sw(0, 10)),
            (.5, 'print', 10, dict(buf='B|10|Choreographer#onVsync 42')),
            (.7, 'print', 10, dict(buf='E')),
            (1, 'print', 10, dict(buf='B|10|Choreographer#doFrame 42')),
            (2, 'print', 10, dict(buf='B|10|ShaderCompile')),
            (40, 'print', 10, dict(buf='B|10|child')),
            (50, 'print', 10, dict(buf='E')),
            (101, 'print', 10, dict(buf='E')),
            (121, 'print', 10, dict(buf='E')),
            (122, 'sched_switch', 10, sw(10, 0, 'S')),
            (200, 'sched_switch', 11, sw(0, 11))]
    if empty:
        tid = 20 if shape == 'other_thread' else 10
        rows += [(20, 'print', tid, dict(buf='B|10||M0538' if shape == 'tagged' else 'B|10|')),
                 (60, 'print', tid, dict(buf='E'))]
        if shape == 'nested':
            rows += [(30, 'print', tid, dict(buf='B|10|')),
                     (55, 'print', tid, dict(buf='E'))]
    rows = [(round(stamp * 1_000_000), kind, tid, fields)
            for stamp, kind, tid, fields in sorted(rows)]
    path = directory / ('trace.sys' if format == 'openharmony_sys' else 'trace.ftrace')
    if format == 'openharmony_sys':
        capture(path, rows, names={10: 'com.demo.app', 20: 'worker', 11: 'other'},
                processes={10: 10, 20: 10, 11: 11})
    else:
        text = []
        for stamp, kind, tid, fields in rows:
            body = fields['buf'] if kind == 'print' else ' '.join('%s=%s' % item for item in fields.items())
            text.append('com.demo.app-%d (%d) [000] .... %.9f: %s: %s\n' %
                        (tid, 10 if tid == 20 else tid, 1 + stamp / 1e9, kind, body))
        path.write_text(''.join(text), encoding='utf8')
    source = _source('empty-marker', path, format=format,
                     sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config = _config()
    config['frame_platform'] = 'aosp'
    manifest = dict(run_id='empty-marker', config=config, sources=[source],
                    metrics=[], local_scopes=[], comparison_context={})
    request = _request(manifest, 'empty-marker', 'empty-marker', native_unit.implementation_identity())
    request['input_assets'] = [dict(source, cache_directory=str(directory / 'facts'))]
    analysis = native_unit.execute(request)['analysis']
    assert analysis['status'] == 'succeeded'
    return next(row for row in analysis['findings']
                if row['metric_kind'] == 'jank' and row['thread_id'] == 10)


@pytest.mark.parametrize('format', ['text_ftrace', 'openharmony_sys'])
@pytest.mark.parametrize('shape', ['nested', 'other_thread', 'tagged'])
def test_empty_marker_preserves_functions_and_root(tmp_path, format, shape, monkeypatch):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'markers.sqlite'))
    expected = analyze(tmp_path / 'plain', format, shape, False)
    actual = analyze(tmp_path / 'empty', format, shape, True)
    assert actual['query_coverage']['complete'] is True
    assert actual['query_coverage']['trace_integrity']['status'] == 'not_reported'
    assert actual['states_ns'] == expected['states_ns']
    for key in ('mechanism', 'status', 'function', 'impact_duration_ns'):
        assert actual['primary_conclusion'].get(key) == expected['primary_conclusion'].get(key)
    assert actual['primary_conclusion']['status'] == 'supported'
    for row in (expected, actual):
        assert not any(not fn['name'] for fn in row['functions'])
    def measured(row):
        return [(fn['name'], fn['wall_ns'], fn['running_ns'],
                 fn.get('exclusive_running_ns')) for fn in row['functions']]
    assert measured(actual) == measured(expected)


MARKERS = [('B|10|outer', 0), ('B|10|', 10), ('B|10|child', 20),
           ('B|10|', 30), ('E', 70), ('E', 80), ('E', 90), ('E', 100)]


@pytest.mark.parametrize('streamed', [False, True])
@pytest.mark.parametrize('tagged', [False, True])
def test_compatibility_extractors_preserve_named_parent(tmp_path, streamed, tagged):
    text = ''.join('app-10 (10) [000] .... %.9f: print: %s\n' % (1 + stamp / 1000, body)
                   for body, stamp in [(body + '|M0538' if tagged and body == 'B|10|' else body, stamp)
                                       for body, stamp in MARKERS]).encode()
    library = native_unit.available_library()
    if streamed:
        source, target = tmp_path / 'trace.ftrace', tmp_path / 'trace.index'
        source.write_bytes(text)
        call = library.perfsage_build_trace_index
        call.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_size_t,
                         ctypes.POINTER(ctypes.c_uint64), ctypes.POINTER(ctypes.c_uint64)]
        events, quality = ctypes.c_uint64(), ctypes.c_uint64()
        assert call(str(source).encode(), str(target).encode(), 65536,
                    ctypes.byref(events), ctypes.byref(quality)) == 0
        assert quality.value == 0
        content = target.read_bytes()
        header = struct.unpack_from('<8sII16Q', content)
        offset, count, strings = header[8], header[9], header[14]
        functions = []
        for i in range(count):
            row = struct.unpack_from('<5qQ4I', content, offset + i * 64)
            functions.append((content[strings + row[5]:strings + row[5] + row[6]].decode(),
                              row[0], row[1], row[4]))
    else:
        class Function(ctypes.Structure):
            _fields_ = [(key, ctypes.c_int64) for key in ('start', 'end', 'owner', 'finish', 'parent')] + [
                (key, ctypes.c_uint64) for key in ('name', 'length', 'cookie', 'cookie_length')] + [
                (key, ctypes.c_uint32) for key in ('begin_line', 'end_line', 'flags')]
        pointers = [ctypes.c_void_p() for _ in range(4)]
        counts = [ctypes.c_size_t() for _ in range(4)]
        scheduler, markers = ctypes.c_uint32(), ctypes.c_uint32()
        call = library.perfsage_extract_ftrace_alloc
        pp, sp = ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_size_t)
        call.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_size_t,
                         pp, sp, pp, sp, pp, sp, ctypes.POINTER(ctypes.c_uint32),
                         pp, sp, ctypes.POINTER(ctypes.c_uint32)]
        library.perfsage_free.argtypes = [ctypes.c_void_p]
        try:
            assert call(text, len(text), 65536, ctypes.byref(pointers[0]), ctypes.byref(counts[0]),
                        ctypes.byref(pointers[1]), ctypes.byref(counts[1]),
                        ctypes.byref(pointers[2]), ctypes.byref(counts[2]), ctypes.byref(scheduler),
                        ctypes.byref(pointers[3]), ctypes.byref(counts[3]), ctypes.byref(markers)) == 0
            assert markers.value == 1
            rows = ctypes.cast(pointers[3], ctypes.POINTER(Function))
            functions = [(text[rows[i].name:rows[i].name + rows[i].length].decode(),
                          rows[i].start, rows[i].end, rows[i].parent) for i in range(counts[3].value)]
        finally:
            for pointer in pointers:
                if pointer.value:library.perfsage_free(pointer)
    assert functions == [('outer', 1_000_000_000, 1_100_000_000, -1),
                         ('child', 1_020_000_000, 1_080_000_000, 0)]
