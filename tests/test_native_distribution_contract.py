"""Exercise the installed build plan without invoking a compiler.

The real wheel build is a separate deployment check. This contract checks
the builder's actual translation units and their transitive local includes
against the distribution manifest without copying the full source tree.
"""
from pathlib import Path
import re

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11, provided by pytest's dependencies
    import tomli as tomllib

import pytest

from perfsage.vnext import build_native, native_build_cache


ROOT = Path(__file__).resolve().parents[1]
LOCAL_INCLUDE = re.compile(r'^\s*#\s*include\s*"([^"\n]+)"', re.MULTILINE)


def _native_distribution_files(root):
    with (ROOT / 'pyproject.toml').open('rb') as stream:
        data_files = tomllib.load(stream)['tool']['setuptools']['data-files']
    packaged = set()
    for destination, patterns in data_files.items():
        if destination == 'share/perfsage/native' or destination.startswith('share/perfsage/native/'):
            for pattern in patterns:
                for path in root.glob(pattern):
                    assert destination == 'share/perfsage/' + path.parent.relative_to(root).as_posix()
                    packaged.add(path.resolve())
    return packaged


def test_native_distribution_tracks_new_sources_without_shipping_build_outputs(tmp_path):
    native = tmp_path / 'native'
    native.mkdir()
    expected = {native / 'new_kernel.cpp', native / 'new_kernel.h'}
    for path in expected | {native / 'kernel.obj', native / 'private.json'}:
        path.write_text('', encoding='utf-8')
    (native / 'examples').mkdir()
    (native / 'examples' / 'test.cpp').write_text('', encoding='utf-8')
    codec = native / 'third_party' / 'lz4'
    codec.mkdir(parents=True)
    for name in ('lz4.c', 'lz4.h', 'LICENSE'):
        (codec / name).touch()
        expected.add(codec / name)
    (codec / 'private.c').touch()
    packaged = _native_distribution_files(tmp_path)
    assert packaged == expected


def test_native_build_plan_has_complete_distribution_include_closure(tmp_path, monkeypatch):
    packaged = _native_distribution_files(ROOT)
    native = ROOT / 'native'
    monkeypatch.setattr(build_native, '_source_directory', lambda: native)
    monkeypatch.setattr(build_native, '_windows_build_environment', lambda env: env)

    visited = set()
    closed = []

    def inspect(path):
        path = path.resolve()
        assert native.resolve() in path.parents, 'include escapes native source tree: ' + str(path)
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
    assert (native / 'third_party/lz4/lz4.c').resolve() in visited
