"""Native JSON transport boundaries without allocating/dereferencing GiB.

The fake native call writes only the ABI result descriptor. Oversized-pointer
tests replace string_at with a spy that must never be called; they cannot read
the deliberately invalid address. Small success/decoding tests use a real
ctypes buffer and the actual string_at implementation.
"""
import ctypes
import sys
from types import SimpleNamespace

import pytest

from perfsage import native_unit


class Function:
    def __init__(self, call):
        self.call = call

    def __call__(self, *args):
        return self.call(*args)


def _library(monkeypatch, *, raw=b'{"status":"completed"}', size=None,
             data=None, owner=73, code=0, cancelled=False, call_error=None):
    allocation = ctypes.create_string_buffer(raw)
    state = dict(calls=0, freed=[], allocation=allocation)

    def execute(encoded, length, flag, output, observer=None, context=None):
        state['calls'] += 1
        result = ctypes.cast(output, ctypes.POINTER(native_unit._Result)).contents
        result.data = ctypes.addressof(allocation) if data is None else data
        result.size = len(raw) if size is None else size
        result.owner = owner
        if observer is not None:
            observer(context, b'native_completed', 1, 1, 1, 10, 10)
        if cancelled:
            ctypes.cast(flag, ctypes.POINTER(ctypes.c_uint32)).contents.value = 1
        if call_error:
            raise call_error
        return code

    library = SimpleNamespace(
        perfsage_execute_analysis_unit=Function(execute),
        perfsage_reduce_analysis_units=Function(execute),
        perfsage_reduce_analysis_units_observed=Function(execute),
        perfsage_analysis_unit_result_free=Function(state['freed'].append))
    monkeypatch.setattr(native_unit, 'available_library', lambda: library)
    return library, state


def _forbid_copy(monkeypatch):
    calls = []

    def forbidden(*args):
        calls.append(args)
        raise AssertionError('unsafe native result must be rejected before copy')

    monkeypatch.setattr(native_unit.ctypes, 'string_at', forbidden)
    return calls


TOO_LARGE = [
    0,
    (1 << (ctypes.sizeof(ctypes.c_int) * 8 - 1)),
    sys.maxsize + 1,
    ctypes.c_size_t(-1).value,
    1 << (ctypes.sizeof(ctypes.c_size_t) * 8),  # ABI field wraps to zero.
]


@pytest.mark.parametrize('operation', ['execute', 'reduce'])
@pytest.mark.parametrize('size', TOO_LARGE, ids=[
    'zero', 'c-int-max-plus-one', 'py-ssize-max-plus-one', 'negative-size-t-wrap',
    'size-t-overflow-wrap-zero'])
def test_unsafe_size_is_rejected_before_copy_and_owner_freed(monkeypatch, operation, size):
    _, state = _library(monkeypatch, size=size, data=1)
    copies = _forbid_copy(monkeypatch)
    with pytest.raises(native_unit.NativeUnitRejected, match='transport size rejected'):
        getattr(native_unit, operation)({})
    assert state['calls'] == 1
    assert copies == []
    assert state['freed'] == [73]


@pytest.mark.parametrize('data,owner,freed', [(0, 73, [73]), (1, 0, []), (0, 0, [])])
def test_pointer_and_owner_are_both_required(monkeypatch, data, owner, freed):
    _, state = _library(monkeypatch, data=data, owner=owner)
    copies = _forbid_copy(monkeypatch)
    with pytest.raises(native_unit.NativeUnitRejected, match='invalid result ownership'):
        native_unit.execute({})
    assert copies == []
    assert state['freed'] == freed


def test_limit_is_conservative_even_with_wide_python_size(monkeypatch):
    assert native_unit._MAX_RESULT_BYTES <= sys.maxsize
    assert native_unit._MAX_RESULT_BYTES == min(sys.maxsize, (1 << (ctypes.sizeof(ctypes.c_int) * 8 - 1)) - 1)
    _, state = _library(monkeypatch, size=native_unit._MAX_RESULT_BYTES, data=1)
    copies = []

    def copy_spy(pointer, size):
        copies.append((pointer, size))
        return b'{}'  # Never allocate/read the claimed boundary-sized buffer.

    monkeypatch.setattr(native_unit.ctypes, 'string_at', copy_spy)
    assert native_unit.execute({}) == {}
    assert copies == [(1, native_unit._MAX_RESULT_BYTES)]
    assert state['freed'] == [73]


@pytest.mark.parametrize('operation', ['execute', 'reduce'])
def test_small_valid_buffer_is_copied_and_released_before_json_parse(monkeypatch, operation):
    _, state = _library(monkeypatch)
    loads = native_unit.json.loads

    def parse_after_free(*args, **kwargs):
        assert state['freed'] == [73]
        return loads(*args, **kwargs)

    monkeypatch.setattr(native_unit.json, 'loads', parse_after_free)
    assert getattr(native_unit, operation)({}) == {'status': 'completed'}
    assert state['freed'] == [73]


@pytest.mark.parametrize('raw', [b'\xff', b'not-json', b'[]'])
def test_invalid_decoding_or_document_still_releases_once(monkeypatch, raw):
    _, state = _library(monkeypatch, raw=raw)
    with pytest.raises(native_unit.NativeUnitRejected):
        native_unit.execute({})
    assert state['freed'] == [73]


@pytest.mark.parametrize('error', [OverflowError('size'), SystemError('negative size')])
def test_copy_conversion_errors_are_explicit_rejections(monkeypatch, error):
    _, state = _library(monkeypatch)

    def failed_copy(*args):
        raise error

    monkeypatch.setattr(native_unit.ctypes, 'string_at', failed_copy)
    with pytest.raises(native_unit.NativeUnitRejected, match='transport copy rejected') as caught:
        native_unit.execute({})
    assert caught.value.__cause__ is error
    assert state['freed'] == [73]


def test_copy_memory_error_is_not_disguised_as_size_rejection(monkeypatch):
    _, state = _library(monkeypatch)

    def exhausted(*args):
        raise MemoryError('bounded allocation failed')

    monkeypatch.setattr(native_unit.ctypes, 'string_at', exhausted)
    with pytest.raises(MemoryError, match='bounded allocation'):
        native_unit.execute({})
    assert state['freed'] == [73]


@pytest.mark.parametrize('code,error', [(4, MemoryError), (5, native_unit.NativeUnitCancelled)])
def test_native_cancel_or_allocation_failure_precedes_copy(monkeypatch, code, error):
    _, state = _library(monkeypatch, size=sys.maxsize + 1, data=1, code=code)
    copies = _forbid_copy(monkeypatch)
    with pytest.raises(error):
        native_unit.execute({})
    assert copies == [] and state['freed'] == [73]


def test_late_cancel_prevents_copy_even_with_oversized_result(monkeypatch):
    _, state = _library(monkeypatch, size=sys.maxsize + 1, data=1, cancelled=True)
    copies = _forbid_copy(monkeypatch)
    with pytest.raises(native_unit.NativeUnitCancelled):
        native_unit.execute({})
    assert copies == [] and state['freed'] == [73]


def test_native_error_document_preserves_message_and_frees_once(monkeypatch):
    _, state = _library(monkeypatch, raw=b'{"error":"invalid source"}', code=2)
    with pytest.raises(native_unit.NativeUnitRejected, match='invalid source'):
        native_unit.execute({})
    assert state['freed'] == [73]


def test_native_call_exception_reclaims_already_assigned_owner(monkeypatch):
    failure = OSError('native entry failed')
    _, state = _library(monkeypatch, call_error=failure)
    copies = _forbid_copy(monkeypatch)
    with pytest.raises(OSError, match='native entry') as caught:
        native_unit.execute({})
    assert caught.value is failure
    assert copies == [] and state['freed'] == [73]


@pytest.mark.parametrize('phase', ['native_completed', 'result_decoding'])
def test_progress_exception_keeps_original_and_reclaims_owner(monkeypatch, phase):
    _, state = _library(monkeypatch)
    copies = _forbid_copy(monkeypatch)
    failure = RuntimeError('progress failed')

    def progress(event):
        if event['phase'] == phase:
            raise failure

    with pytest.raises(RuntimeError, match='progress failed') as caught:
        native_unit.reduce({}, progress=progress)
    assert caught.value is failure
    assert copies == [] and state['freed'] == [73]


def test_release_exception_cannot_release_owner_twice(monkeypatch):
    library, state = _library(monkeypatch)

    def failed_release(owner):
        state['freed'].append(owner)
        raise RuntimeError('release failed')

    library.perfsage_analysis_unit_result_free.call = failed_release
    with pytest.raises(RuntimeError, match='release failed'):
        native_unit.execute({})
    assert state['freed'] == [73]
