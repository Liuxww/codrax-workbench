"""Negotiated large streams preserve the legacy bounded ABI."""
import ctypes
from types import SimpleNamespace

import pytest

from perfsage import native_unit


def test_large_stream_capability_is_separate_from_legacy_abi():
    library = native_unit.available_library()
    legacy = library.perfsage_analysis_unit_stream_abi
    legacy.argtypes = ()
    legacy.restype = ctypes.c_int
    assert legacy() == 1
    capability = getattr(library, 'perfsage_analysis_unit_stream64_abi', None)
    assert capability is not None, 'streaming still has the legacy INT_MAX ceiling'
    capability.argtypes = ()
    capability.restype = ctypes.c_int
    assert capability() == 1
    for operation in ('perfsage_execute_analysis_unit_stream64',
                      'perfsage_reduce_analysis_units_stream64',
                      'perfsage_native_outcome_checkpoint64'):
        assert hasattr(library, operation), operation


def test_missing_large_stream_capability_rejects_without_legacy_fallback(tmp_path, monkeypatch):
    calls = []

    def operation(*args):
        calls.append('legacy')
        raise AssertionError('legacy stream must not be selected')

    def legacy_capability():
        return 1

    library = SimpleNamespace(perfsage_reduce_analysis_units=operation,
        perfsage_reduce_analysis_units_stream=operation,
        perfsage_analysis_unit_stream_abi=legacy_capability,
        perfsage_analysis_unit_result_free=lambda *args: None)
    monkeypatch.setattr(native_unit, 'available_library', lambda: library)
    with pytest.raises(native_unit.NativeUnitUnavailable, match='64'):
        native_unit.reduce_streamed({'schema': 'native-analysis-unit-reduce/1'},
            workspace=tmp_path)
    assert not calls
    assert not list(tmp_path.iterdir())
