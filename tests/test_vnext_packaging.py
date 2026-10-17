from pathlib import Path
import json
import os
import subprocess
import sys

from perfsage.vnext.build_native import _source_directory
from perfsage.vnext import build_native


ROOT=Path(__file__).resolve().parents[1]


def test_packaging_declares_entry_assets_and_native_sources():
    project=(ROOT/'pyproject.toml').read_text(encoding='utf-8')
    assert 'perfsage-vnext = "perfsage.vnext.cli:main"' in project
    assert 'perfsage-vnext-build-native = "perfsage.vnext.build_native:main"' in project
    assert '"share/perfsage/native"' in project
    declaration=next(line for line in project.splitlines() if line.startswith('"share/perfsage/native" = '))
    packaged=set(json.loads(declaration.split(' = ',1)[1]))
    for path in (ROOT/'native').iterdir():
        if path.suffix in ('.cpp','.h'):
            assert path.relative_to(ROOT).as_posix() in packaged,path.name
    assert 'Jinja2' in project
    manifest=(ROOT/'MANIFEST.in').read_text(encoding='utf-8')
    for directory in ('outputs','cache','tmp','.git'):
        assert 'prune '+directory in manifest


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
    for relative in json.loads(declaration.split(' = ',1)[1]):
        (native/Path(relative).name).write_text('// packaged source',encoding='utf-8')
    monkeypatch.setattr(build_native,'__file__',str(package/'build_native.py'))
    monkeypatch.setattr(build_native.sys,'prefix',str(tmp_path))
    assert build_native._source_directory()==native




















def test_python_script_entry_propagates_doctor_failure_to_shell(tmp_path):
    command=[sys.executable,str(ROOT/'scripts'/'run_trace_vnext.py'),'doctor',
             '--workspace',str(tmp_path/'workspace'),'--require-native']
    result=subprocess.run(command,cwd=str(ROOT),capture_output=True,text=True,
                          env=dict(os.environ,PERFSAGE_DISABLE_NATIVE='1'))
    assert result.returncode==1
    payload=json.loads(result.stdout)
    assert payload['ok'] is False
    assert any(row['name']=='native_acceleration' and row['status']=='failed'
               for row in payload['checks'])
