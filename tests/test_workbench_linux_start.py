"""Simulated orchestration; does not install services or execute Codrax."""
import argparse
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import pytest
from source_deployment_fixture import source_project

DIRECTORY = Path(__file__).resolve().parents[1]/'deploy/workbench-linux'


@pytest.fixture
def launcher(monkeypatch):
    spec=importlib.util.spec_from_file_location('render',DIRECTORY/'render.py')
    renderer=importlib.util.module_from_spec(spec);spec.loader.exec_module(renderer)
    monkeypatch.setitem(sys.modules,'render',renderer)
    spec=importlib.util.spec_from_file_location('linux_start',DIRECTORY/'start.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    monkeypatch.setattr(module,'wait_ready',lambda workspace:None)
    return module


def test_public_port_cannot_conflict_with_backend(launcher,monkeypatch):
    monkeypatch.setattr(launcher.sys,'platform','linux')
    monkeypatch.setattr(launcher.sys,'version_info',(3,10,0))
    monkeypatch.setattr(launcher.os,'geteuid',lambda:0,raising=False)
    with pytest.raises(ValueError,match='reserved for the loopback backend'):
        launcher.start(argparse.Namespace(public_port=8765))


def test_partial_installation_is_not_overwritten(launcher,tmp_path):
    paths=[tmp_path/'venv',tmp_path/'config',tmp_path/'unit']
    assert not launcher.installed_state(*paths)
    paths[0].mkdir()
    with pytest.raises(ValueError):launcher.installed_state(*paths)
    paths[1].write_text('existing');paths[2].write_text('existing')
    assert launcher.installed_state(*paths)


def test_nginx_collision_preserves_operator_file(launcher,tmp_path,monkeypatch):
    monkeypatch.setattr(Path,'symlink_to',lambda self,source:self.write_bytes(Path(source).read_bytes()))
    source=tmp_path/'source';target=tmp_path/'target'
    source.write_text('new');target.write_text('operator')
    with pytest.raises(ValueError):launcher.write_nginx(source,target)
    assert target.read_text()=='operator'
    target.unlink();launcher.write_nginx(source,target)
    assert target.read_text()=='new'


def test_first_install_then_existing_start_do_not_rebuild_or_reinitialize(launcher,tmp_path,monkeypatch):
    root=tmp_path/'system';calls=[];accounts=[0]
    project=source_project(tmp_path/'project');runtime=project/'runtime'
    def path(value):
        if isinstance(value,str) and value.startswith(('/opt/','/etc/','/usr/','/var/')):
            return root/value.lstrip('/')
        return Path(value)
    monkeypatch.setattr(launcher,'Path',path)
    monkeypatch.setattr(launcher.sys,'platform','linux')
    monkeypatch.setattr(launcher.sys,'version_info',(3,10,0))
    monkeypatch.setattr(launcher.os,'geteuid',lambda:0,raising=False)
    monkeypatch.setattr(launcher.shutil,'which',lambda name:'/usr/bin/'+name)
    monkeypatch.setattr(Path,'symlink_to',lambda self,source:self.write_bytes(Path(source).read_bytes()))
    def command(values,**kwargs):
        command=[str(value) for value in values];calls.append(command)
        if 'wheel' in command:
            destination=Path(command[command.index('--wheel-dir')+1]);destination.mkdir()
            (destination/'perfsage-test.whl').write_bytes(b'synthetic')
        if command[0]=='bash':
            generated=Path(command[3])
            (runtime/'venv').mkdir(parents=True)
            path('/etc/systemd/system').mkdir(parents=True)
            path('/etc/systemd/system/perfsage.service').write_text('synthetic')
            (runtime/'config').mkdir(parents=True)
            (runtime/'config/deployment.json').write_bytes((generated/'deployment.json').read_bytes())
            (runtime/'config/perfsage.nginx.conf').write_bytes((generated/'perfsage.conf').read_bytes())
        if '-c' in command:return SimpleNamespace(stdout=str(accounts[0]),stderr='')
        if command[-1]=='init':accounts[0]=1
        if command==['nginx','-T']:return SimpleNamespace(stdout=str(path('/etc/nginx/conf.d/perfsage.conf')),stderr='')
        return SimpleNamespace(stdout='',stderr='')
    monkeypatch.setattr(launcher,'run',command)
    args=argparse.Namespace(project_root=str(project),server_ip='7.12.34.56',public_port=8080,allow_company_ip=True,wheelhouse=None,nginx_conf_dir=str(path('/etc/nginx/conf.d')))
    launcher.start(args)
    assert not any('wheel' in item for item in calls)
    assert sum(item[-1]=='init' for item in calls)==1
    assert ['systemctl','enable','--now','perfsage'] in calls
    saved=(runtime/'config/deployment.json').read_bytes()
    calls.clear();launcher.start(args)
    assert not any('wheel' in item or item[-1]=='init' or item[0]=='bash' for item in calls)
    assert (runtime/'config/deployment.json').read_bytes()==saved
    args.server_ip='7.12.34.57'
    with pytest.raises(ValueError,match='address differs'):launcher.start(args)
    assert (runtime/'config/deployment.json').read_bytes()==saved
    assert not (runtime/'tools/codrax').exists()
    assert not any(row[-1]=='--help' for row in calls)
    assert not path('/opt/perfsage/venv').exists()
