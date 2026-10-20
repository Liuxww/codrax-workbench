"""Bounded native receipt reads retain serial results and exception priority."""
import copy
import ctypes
import hashlib
import json
from pathlib import Path
from threading import Event, Thread
import time

import psutil
import pytest

from perfsage import native_unit
from test_native_version_memory import request


def rewrite(reference, document):
    raw = json.dumps(document, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    Path(reference['path']).write_bytes(raw)
    reference.update(bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())


def failure(data, workers):
    with pytest.raises(native_unit.NativeUnitRejected) as caught:
        native_unit.reduce(dict(data, execution_slots=workers))
    return str(caught.value)


def test_serial_two_four_workers_complete_output_and_input_unchanged(tmp_path):
    data = request(tmp_path, 9, 40, comparison=True)
    before = copy.deepcopy(data)
    hashes = {ref['path']: hashlib.sha256(Path(ref['path']).read_bytes()).hexdigest() for ref in data['receipts']}
    serial = native_unit.reduce(dict(data, execution_slots=1))
    for workers in (2, 4):
        assert native_unit.reduce(dict(data, execution_slots=workers)) == serial
    assert data == before
    assert hashes == {path: hashlib.sha256(Path(path).read_bytes()).hexdigest() for path in hashes}


@pytest.mark.parametrize('case', ['early_digest_late_header', 'early_header_late_missing',
    'early_digest_late_json', 'business_before_late_digest', 'late_invalid_path_and_digest', 'large_actual_size'])
def test_exception_order_matches_serial_across_both_passes(tmp_path, case):
    data = request(tmp_path, 4, 20)
    first, second = data['receipts'][:2]
    if case == 'early_header_late_missing':
        first['analysis_fingerprint'] = 'wrong'
        second['path'] = str(tmp_path / 'absent.json')
    elif case == 'business_before_late_digest':
        doc = json.loads(Path(first['path']).read_text(encoding='utf-8'))
        doc['analysis']['metrics'] = 42
        rewrite(first, doc)
        second['sha256'] = '0' * 64
    elif case == 'late_invalid_path_and_digest':
        second.update(path='bad\0path', sha256='bad')
    elif case == 'large_actual_size':
        with Path(first['path']).open('wb') as stream:
            stream.truncate(65 * 1024**2)
        first['bytes'] = 0
    else:
        first['sha256'] = '0' * 64
        if case == 'early_digest_late_header':
            second['analysis_fingerprint'] = 'wrong'
        else:
            Path(second['path']).write_bytes(b'{')
            second.update(bytes=1, sha256=hashlib.sha256(b'{').hexdigest())
    original = failure(data, 1)
    assert failure(data, 2) == original
    assert failure(data, 4) == original
    if case in ('early_digest_late_header', 'early_digest_late_json', 'business_before_late_digest'):
        assert 'integrity check failed' in original


def test_embedded_receipt_is_a_serial_compatibility_barrier(tmp_path):
    data = request(tmp_path, 5, 10)
    original = json.loads(Path(data['receipts'][2]['path']).read_text(encoding='utf-8'))
    data['receipts'][2] = dict(original['receipt'], analysis=original['analysis'])
    serial = native_unit.reduce(dict(data, execution_slots=1))
    assert native_unit.reduce(dict(data, execution_slots=4)) == serial


@pytest.mark.parametrize('workers', [0, -1, True, 1.5, '2'])
def test_invalid_runtime_lease_rejected(tmp_path, workers):
    data = request(tmp_path, 1, 1)
    assert 'invalid leased native workers' in failure(data, workers)


def test_cancelled_call_joins_native_workers_and_keeps_receipts(tmp_path):
    data = request(tmp_path, 12, 4000)
    native_unit.reduce(dict(request(tmp_path / 'warm', 1, 1), execution_slots=4))
    process = psutil.Process()
    before_threads = process.num_threads()
    original = {r['path']: hashlib.sha256(Path(r['path']).read_bytes()).hexdigest() for r in data['receipts']}
    # Encode before starting the observer: cancellation must occur after real
    # C++ workers exist and native CPU work has happened, not during Python IO.
    encoded = json.dumps(dict(data, execution_slots=4), separators=(',', ':')).encode('utf-8')
    call = native_unit.available_library().perfsage_reduce_analysis_units
    call.argtypes = (ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(native_unit._Result))
    call.restype = ctypes.c_int
    free = native_unit.available_library().perfsage_analysis_unit_result_free
    free.argtypes = (ctypes.c_void_p,)
    free.restype = None
    flag, result = ctypes.c_uint32(), native_unit._Result()
    observed, stop = Event(), Event()
    initial_cpu = sum(process.cpu_times()[:2])
    def cancel_native_workers():
        while not stop.wait(.001):
            if process.num_threads() > before_threads + 1 and sum(process.cpu_times()[:2]) - initial_cpu >= .02:
                flag.value = 1
                observed.set()
                return
    observer = Thread(target=cancel_native_workers)
    observer.start()
    try:
        code = call(encoded, len(encoded), ctypes.byref(flag), ctypes.byref(result))
        assert observed.is_set()
        assert code == 5
    finally:
        stop.set()
        observer.join()
        if result.owner:
            free(result.owner)
    deadline = time.monotonic() + 1
    while process.num_threads() > before_threads and time.monotonic() < deadline:
        time.sleep(.01)
    assert process.num_threads() <= before_threads
    assert original == {p: hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in original}
    assert native_unit.reduce(dict(request(tmp_path / 'after', 1, 1), execution_slots=4))['unit_count'] == 1


@pytest.mark.parametrize('leased,expected', [(1,1), (2,2), (24,2)])
def test_orchestrator_passes_runtime_lease_outside_frozen_input(monkeypatch, leased, expected):
    from perfsage.vnext import native_execution, native_result_projection
    manifest = dict(run_id='lease-run', config=dict(workers=64))
    captured = []
    def reduce(data, **kwargs):
        captured.append(data)
        return dict(schema='perfsage-vnext-analysis/1', run_id='lease-run',
            analysis_fingerprint='fp', status='succeeded')
    monkeypatch.setattr(native_unit, 'reduce', reduce)
    monkeypatch.setattr(native_result_projection, 'trace_result', lambda value, frozen: value)
    native_execution._reduce(manifest, [], 'fp', {}, cancelled=lambda: False, workers=leased)
    assert captured[0]['execution_slots'] == expected
    assert 'execution_slots' not in captured[0]['frozen_input']
    assert captured[0]['frozen_input']['manifest'] == manifest
    assert manifest['config']['workers'] == 64


@pytest.mark.parametrize('invalid', [True, '3', 3.5, 2**70])
def test_orchestrator_does_not_turn_invalid_lease_into_two_workers(tmp_path, invalid):
    from perfsage.vnext import native_execution
    data = request(tmp_path, 1, 1)
    reason='native unit JSON integer exceeds int64' if type(invalid) is int else 'invalid leased native workers'
    with pytest.raises(native_unit.NativeUnitRejected, match=reason):
        native_execution._reduce(data['frozen_input']['manifest'], data['receipts'], 'fp',
            data['frozen_input']['implementation'], cancelled=lambda: False, workers=invalid)
