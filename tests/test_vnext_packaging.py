from pathlib import Path
import json
import os
import subprocess
import sys
import pytest

from perfsage.vnext.build_native import _source_directory
from perfsage.vnext import build_native


ROOT=Path(__file__).resolve().parents[1]


def test_production_builder_compiles_every_shipped_native_translation_unit(tmp_path,monkeypatch):
    from perfsage.vnext import native_build_cache
    captured=[]
    class InventoryCaptured(Exception):pass
    class CaptureBuild:
        def __init__(self,*args,**kwargs):pass
        def objects(self,sources,flags):
            captured.extend(sources)
            raise InventoryCaptured
        def close(self):pass
    monkeypatch.setattr(native_build_cache,'NativeBuild',CaptureBuild)
    with pytest.raises(InventoryCaptured):
        build_native.main(['--compiler','clang++','--output',str(tmp_path/'candidate.dll')])
    expected={path.resolve() for path in (ROOT/'native').glob('*.cpp')}
    observed=[path.resolve() for path in captured]
    assert len(observed)==len(set(observed))
    assert set(observed)==expected


def test_packaging_declares_entry_assets_and_native_sources():
    project=(ROOT/'pyproject.toml').read_text(encoding='utf-8')
    assert 'perfsage-workbench = "perfsage.workbench.cli:main"' in project
    assert 'perfsage-vnext = ' not in project
    assert 'perfsage-vnext-build-native = "perfsage.vnext.build_native:main"' in project
    assert '"share/perfsage/native"' in project
    declaration=next(line for line in project.splitlines() if line.startswith('"share/perfsage/native" = '))
    packaged={path.relative_to(ROOT).as_posix()
              for pattern in json.loads(declaration.split(' = ',1)[1])
              for path in ROOT.glob(pattern)}
    for path in (ROOT/'native').iterdir():
        if path.suffix in ('.cpp','.h'):
            assert path.relative_to(ROOT).as_posix() in packaged,path.name
    assert 'Jinja2' in project
    lz4 = next(line for line in project.splitlines() if line.startswith('"share/perfsage/native/third_party/lz4" = '))
    assets = json.loads(lz4.split(' = ', 1)[1])
    assert {Path(item).name for item in assets} == {'lz4.c', 'lz4.h', 'LICENSE'}
    assert all((ROOT / item).is_file() for item in assets)
    manifest=(ROOT/'MANIFEST.in').read_text(encoding='utf-8')
    for directory in ('outputs','cache','tmp','.git'):
        assert 'prune '+directory in manifest


def test_console_service_entry_is_importable_without_the_retired_analysis_cli():
    result=subprocess.run([sys.executable,'-m','perfsage.workbench.cli','--help'],
                          cwd=str(ROOT),capture_output=True,text=True,
                          env=dict(os.environ,PYTHONPATH=str(ROOT/'src')))
    assert result.returncode==0,result.stderr
    assert 'serve' in result.stdout
    assert not (ROOT/'scripts/run_trace_vnext.py').exists()


def test_native_builder_finds_complete_source_pair():
    source=_source_directory()
    assert (source/'interval_ops.cpp').is_file()
    assert (source/'trace_lexer.cpp').is_file()


def test_native_builder_falls_back_to_installed_share(tmp_path,monkeypatch):
    package=tmp_path/'lib'/'site-packages'/'perfsage'/'vnext'
    package.mkdir(parents=True)
    native=tmp_path/'share'/'perfsage'/'native';native.mkdir(parents=True)
    # Model the installed source distribution, including all current headers;
    # the old frozen list predates the source completeness gate.
    declaration=next(line for line in (ROOT/'pyproject.toml').read_text(encoding='utf-8').splitlines()
                     if line.startswith('"share/perfsage/native" = '))
    for pattern in json.loads(declaration.split(' = ',1)[1]):
        for source in ROOT.glob(pattern):
            (native/source.name).write_text('// packaged source',encoding='utf-8')
    monkeypatch.setattr(build_native,'__file__',str(package/'build_native.py'))
    monkeypatch.setattr(build_native.sys,'prefix',str(tmp_path))
    assert build_native._source_directory()==native
