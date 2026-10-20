from pathlib import Path

from perfsage import native_library
from perfsage.interval_ops import StateDurationOperator


def test_project_default_build_path_is_independent_of_cwd(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    output = native_library.default_output_path()
    assert output.name == native_library.library_filename()
    assert output.parent.name == 'build'
    assert output.parent.parent.joinpath('native', 'interval_ops.cpp').is_file()


def test_discovery_uses_project_build_without_environment(monkeypatch, tmp_path):
    package = tmp_path / 'src' / 'perfsage'
    package.mkdir(parents=True)
    build = tmp_path / 'build'
    build.mkdir()
    library = build / native_library.library_filename()
    library.touch()
    monkeypatch.setattr(native_library, '__file__', str(package / 'native_library.py'))
    monkeypatch.delenv('PERFSAGE_NATIVE_LIBRARY', raising=False)
    monkeypatch.delenv('PERFSAGE_INTERVAL_LIBRARY', raising=False)
    monkeypatch.delenv('PERFSAGE_DISABLE_NATIVE', raising=False)
    assert native_library.discover_native_library() == library


def test_cpp_interval_backend_uses_default_library_without_environment(monkeypatch):
    monkeypatch.delenv('PERFSAGE_NATIVE_LIBRARY', raising=False)
    monkeypatch.delenv('PERFSAGE_INTERVAL_LIBRARY', raising=False)
    monkeypatch.delenv('PERFSAGE_DISABLE_NATIVE', raising=False)
    if native_library.discover_native_library() is None:
        import pytest
        pytest.skip('native library has not been built')
    operator = StateDurationOperator([(0, 100, 'running')], ('running',))
    assert operator.query([(10, 20)], backend='cpp').tolist() == [[10, 0]]
