from pathlib import Path
import json
import os
import subprocess
import sys

from perfsage.vnext.build_native import _source_directory
from perfsage.vnext.doctor import diagnose
from perfsage.vnext.verification import verify
from perfsage.vnext import build_native,doctor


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


def test_doctor_falls_back_to_installed_report_assets(tmp_path,monkeypatch):
    package=tmp_path/'lib'/'site-packages'/'perfsage'/'vnext'
    package.mkdir(parents=True)
    for relative in doctor.REPORT_ASSETS:
        path=tmp_path/relative;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('asset',encoding='utf-8')
    monkeypatch.setattr(doctor,'__file__',str(package/'doctor.py'))
    monkeypatch.setattr(doctor.sys,'prefix',str(tmp_path))
    assert doctor._asset_root()==tmp_path


def test_doctor_accepts_core_runtime_without_optional_native(tmp_path,monkeypatch):
    monkeypatch.delenv('PERFSAGE_NATIVE_LIBRARY',raising=False)
    monkeypatch.delenv('PERFSAGE_INTERVAL_LIBRARY',raising=False)
    monkeypatch.setenv('PERFSAGE_DISABLE_NATIVE','1')
    result=diagnose(tmp_path)
    assert result['ok'] is True,result['checks']
    statuses={row['name']:row['status'] for row in result['checks']}
    assert statuses['workspace']=='ok'
    assert statuses['report_assets']=='ok'
    assert statuses['native_acceleration']=='optional_missing'


def test_doctor_can_require_native(tmp_path,monkeypatch):
    monkeypatch.delenv('PERFSAGE_NATIVE_LIBRARY',raising=False)
    monkeypatch.delenv('PERFSAGE_INTERVAL_LIBRARY',raising=False)
    monkeypatch.setenv('PERFSAGE_DISABLE_NATIVE','1')
    result=diagnose(tmp_path,require_native=True)
    assert result['ok'] is False
    assert any(row['name']=='native_acceleration' and row['status']=='failed' for row in result['checks'])


def test_doctor_rejects_codrax_without_disk_artifact_path(tmp_path):
    config=tmp_path/'invalid-codrax.json'
    config.write_text(json.dumps({'codrax':{'enabled':True,'semantic_version':'v1','executables':[
        {'path':sys.executable,'args':['--request','{request_prompt}']} ]}}),encoding='utf-8')
    result=diagnose(tmp_path/'workspace',config_path=config)
    check=next(row for row in result['checks'] if row['name']=='runtime_config')
    assert result['ok'] is False and check['status']=='failed'
    assert 'output_json' in check['detail']


def test_doctor_rejects_binary_converter_without_output_artifact_path(tmp_path):
    config=tmp_path/'invalid-converter.json'
    config.write_text(json.dumps({'trace_conversion':{
        'enabled':True,'semantic_version':'v1','executable':sys.executable,
        'args':['--input','{input_path}'],'extensions':['.pftrace']}}),encoding='utf-8')
    result=diagnose(tmp_path/'workspace',config_path=config)
    check=next(row for row in result['checks'] if row['name']=='runtime_config')
    assert result['ok'] is False and check['status']=='failed'
    assert 'output_path' in check['detail']


def test_installed_verification_runs_complete_workflow(tmp_path):
    result=verify(tmp_path/'verification',workers=1)
    assert result['ok'] is True,[key for key,value in result['checks'].items() if not value]
    assert all(result['checks'].values())
    assert Path(result['report']).is_file()
    assert Path(result['startup_report']).is_file()


def test_primary_cli_delegates_to_vnext_only(monkeypatch):
    from perfsage import cli
    captured=[]
    monkeypatch.setattr('perfsage.vnext.cli.main',lambda argv:captured.append(argv) or 0)
    assert cli.main(['vnext','status','run-dir'])==0
    assert captured==[['status','run-dir']]
    assert cli.main(['status','run-dir'])==0
    assert captured[-1]==['status','run-dir']
    parser=cli.build_parser()
    assert parser.parse_args(['status','run-dir']).command=='status'


def test_vnext_cli_exposes_durable_cancel_command(monkeypatch,capsys):
    from perfsage.vnext import cli
    monkeypatch.setattr(cli,'request_cancel',lambda run_dir,reason:{'run_dir':run_dir,'reason':reason})
    assert cli.main(['cancel','run-dir','--reason','operator'])==0
    assert json.loads(capsys.readouterr().out)=={'run_dir':'run-dir','reason':'operator'}


def test_vnext_cli_accepts_single_provider_file_option(tmp_path,monkeypatch,capsys):
    from perfsage.vnext import cli
    adapter=tmp_path/'adapter.py'
    adapter.write_text('def create_provider():\n    return object()\n',encoding='utf-8')
    captured={}
    def create(inputs,workspace,**kwargs):
        captured.update(kwargs)
        return tmp_path/'run'
    monkeypatch.setattr(cli,'create_run',create)
    assert cli.main(['import',str(tmp_path),'--provider',str(adapter)])==0
    assert captured['provider'] is not None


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
