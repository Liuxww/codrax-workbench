"""Exercise the installed build plan without invoking a compiler.

The real wheel build is a separate deployment check. This contract checks
the builder's actual translation units and their transitive local includes
against the distribution manifest without copying the full source tree.
"""
import json
from pathlib import Path
import re

import pytest

from perfsage.vnext import build_native, native_build_cache


ROOT = Path(__file__).resolve().parents[1]
LOCAL_INCLUDE = re.compile(r'^\s*#\s*include\s*"([^"\n]+)"', re.MULTILINE)


def _native_distribution_patterns():
    project = (ROOT / 'pyproject.toml').read_text(encoding='utf-8')
    declaration = next(line for line in project.splitlines()
                       if line.startswith('"share/perfsage/native" = '))
    return json.loads(declaration.split(' = ', 1)[1])


def test_native_distribution_tracks_new_sources_without_shipping_build_outputs(tmp_path):
    native = tmp_path / 'native'
    native.mkdir()
    expected = {native / 'new_kernel.cpp', native / 'new_kernel.h'}
    for path in expected | {native / 'kernel.obj', native / 'private.json'}:
        path.write_text('', encoding='utf-8')
    (native / 'examples').mkdir()
    (native / 'examples' / 'test.cpp').write_text('', encoding='utf-8')
    packaged = {path for pattern in _native_distribution_patterns()
                for path in tmp_path.glob(pattern)}
    assert packaged == expected


def test_native_build_plan_has_complete_distribution_include_closure(tmp_path, monkeypatch):
    packaged = {path.resolve() for pattern in _native_distribution_patterns()
                for path in ROOT.glob(pattern)}
    native = ROOT / 'native'
    monkeypatch.setattr(build_native, '_source_directory', lambda: native)
    monkeypatch.setattr(build_native, '_windows_build_environment', lambda env: env)

    visited = set()
    closed = []

    def inspect(path):
        path = path.resolve()
        assert path.parent == native.resolve(), 'include escapes native source tree: ' + str(path)
        assert path in packaged, 'required native file is not packaged: ' + path.name
        assert path.is_file(), 'packaged native file does not exist: ' + path.name
        if path in visited:
            return
        visited.add(path)
        for include in LOCAL_INCLUDE.findall(path.read_text(encoding='utf-8')):
            inspect(path.parent / include)

    class PlanInspected(Exception):
        pass

    class BuildProbe:
        def __init__(self, *args, **kwargs):
            pass

        def objects(self, sources, flags):
            assert sources
            for source in sources:
                inspect(source)
            raise PlanInspected()

        def close(self):
            closed.append(True)

    monkeypatch.setattr(native_build_cache, 'NativeBuild', BuildProbe)
    with pytest.raises(PlanInspected):
        build_native.main(['--compiler', 'distribution-probe-cxx',
                           '--output', str(tmp_path / 'output' / 'native.dll')])
    assert closed == [True]
    assert any(path.suffix == '.cpp' for path in visited)
    assert any(path.suffix == '.h' for path in visited)
