"""Simulated orchestration; does not install services or execute Codrax."""
import argparse
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import pytest
from source_deployment_fixture import source_project,native_candidate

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


@pytest.fixture
def deployment(launcher, tmp_path, monkeypatch):
    root = tmp_path/'system'
    calls = []
    project = source_project(tmp_path/'project')
    runtime = project/'runtime'
    failure = [None]
    def path(value):
        if isinstance(value, str) and value.startswith(('/opt/', '/etc/', '/usr/', '/var/')):
            return root/value.lstrip('/')
        return Path(value)
    monkeypatch.setattr(launcher, 'Path', path)
    monkeypatch.setattr(launcher.sys, 'platform', 'linux')
    monkeypatch.setattr(launcher.sys, 'version_info', (3, 10, 0))
    monkeypatch.setattr(launcher.os, 'geteuid', lambda: 0, raising=False)
    monkeypatch.setattr(launcher.shutil, 'which', lambda name: '/usr/bin/'+name)
    monkeypatch.setattr(Path, 'symlink_to', lambda self, source: self.write_bytes(Path(source).read_bytes()))
    for name in ('TMPDIR', 'TMP', 'TEMP', 'PIP_CACHE_DIR'):
        monkeypatch.setenv(name, str(tmp_path))
    def command(values, **kwargs):
        values = [str(value) for value in values]
        calls.append(values)
        if values[0] == 'bash':
            generated = Path(values[3])
            (runtime/'venv/bin').mkdir(parents=True);(runtime/'venv/bin/python').touch()
            (runtime/'data').mkdir();(runtime/'data/tmp').mkdir()
            path('/etc/systemd/system').mkdir(parents=True)
            path('/etc/systemd/system/perfsage.service').write_text('synthetic')
            (runtime/'config').mkdir(parents=True)
            (runtime/'config/perfsage.service').write_bytes((generated/'perfsage.service').read_bytes())
            (runtime/'config/deployment.json').write_bytes((generated/'deployment.json').read_bytes())
            (runtime/'config/perfsage.nginx.conf').write_bytes((generated/'perfsage.conf').read_bytes())
        from source_deployment_fixture import runtime_command
        runtime_command(values,kwargs.get('env',{}))
        if 'perfsage.vnext.build_native' in values:
            assert '--incremental' in values
            assert Path(kwargs['env']['TMPDIR']).name=='tmp'
            assert values[values.index('--cache-dir')+1] == str(runtime/'build/native-cache')
            if failure[0] == 'compile':
                kwargs['stdout'].write('synthetic compiler failure')
                raise launcher.subprocess.CalledProcessError(1, values)
            if failure[0] != 'missing_library':
                native_candidate(Path(kwargs['env']['PYTHONPATH']).parent,values[-1],b'synthetic native library')
        if '-c' in values and 'ctypes.CDLL' in values[values.index('-c')+1]:
            kind = 'service_load' if values[0] == 'sudo' else 'load'
            if failure[0] == kind:
                raise launcher.subprocess.CalledProcessError(1, values)
        if failure[0]=='service_load' and any(v.endswith('release_probe.py') for v in values):raise launcher.subprocess.CalledProcessError(1,values)
        if values == ['nginx', '-T']:
            return SimpleNamespace(stdout=str(path('/etc/nginx/conf.d/perfsage.conf')), stderr='')
        if failure[0] == 'start' and values == ['systemctl', 'start', 'perfsage']:
            raise launcher.subprocess.CalledProcessError(1, values)
        return SimpleNamespace(stdout='', stderr='')
    monkeypatch.setattr(launcher, 'run', command)
    def ready(workspace):
        assert workspace == runtime/'data'
        assert calls[-1] == ['systemctl', 'is-active', 'perfsage']
        if failure[0] == 'health':
            raise ValueError('unhealthy backend')
    monkeypatch.setattr(launcher, 'wait_ready', ready)
    args = argparse.Namespace(project_root=str(project), server_ip='7.12.34.56', public_port=8080,
                              allow_company_ip=True, wheelhouse=None,
                              nginx_conf_dir=str(path('/etc/nginx/conf.d')))
    return SimpleNamespace(args=args, project=project, runtime=runtime, calls=calls, failure=failure, path=path)


def test_first_install_builds_then_existing_start_preserves_installation(launcher, deployment):
    d = deployment
    launcher.start(d.args)
    calls = d.calls
    assert not any('init' in row or 'wheel' in row for row in calls)
    install = next(i for i, row in enumerate(calls) if row[0] == 'bash')
    compile_step = next(i for i, row in enumerate(calls) if 'perfsage.vnext.build_native' in row)
    load = next(i for i, row in enumerate(calls) if '-c' in row and row[0] != 'sudo'
                and 'ctypes.CDLL' in row[row.index('-c')+1])
    service_load = next(i for i,row in enumerate(calls) if any(v.endswith('release_probe.py') for v in row))
    start = calls.index(['systemctl', 'start', 'perfsage'])
    assert install < compile_step < load < service_load < start
    assert calls[-1] == ['systemctl', 'enable', 'perfsage']
    active,_=launcher.launch_identity((d.runtime/'config/perfsage.service').read_text(),d.project,d.runtime/'venv')
    target=active/'build/libperfsage_vnext.so'
    assert target.read_bytes()==b'synthetic native library'
    saved = (d.runtime/'config/deployment.json').read_bytes()
    calls.clear()
    launcher.start(d.args)
    assert not any('perfsage.vnext.build_native' in row or 'init' in row or row[0] == 'bash' for row in calls)
    assert any(row[0]=='sudo' and '--runtime' in row for row in calls)
    assert (d.runtime/'config/deployment.json').read_bytes() == saved
    d.args.server_ip = '7.12.34.57'
    calls.clear()
    with pytest.raises(ValueError, match='address differs'):
        launcher.start(d.args)
    assert not calls
    assert (d.runtime/'config/deployment.json').read_bytes() == saved


@pytest.mark.parametrize('failure', ['compile', 'missing_library', 'load', 'service_load', 'start', 'health'])
def test_first_deployment_failure_does_not_enable_service(launcher, deployment, failure):
    d = deployment
    d.failure[0] = failure
    with pytest.raises((ValueError, launcher.subprocess.CalledProcessError)):
        launcher.start(d.args)
    assert ['systemctl', 'enable', 'perfsage'] not in d.calls
    if failure in ('start', 'health'):
        assert ['systemctl','stop','perfsage'] in d.calls and ['systemctl','start','perfsage'] in d.calls
    else:
        assert ['systemctl', 'start', 'perfsage'] not in d.calls
    if failure in ('compile', 'missing_library', 'load'):
        assert not (d.project/'build/libperfsage_vnext.so').exists()
    assert list((d.runtime/'build/deployments').glob('*/build.log'))
    if failure == 'compile':
        assert 'synthetic compiler failure' in next((d.runtime/'build/deployments').glob('*/build.log')).read_text()
    # A failed first build leaves installed metadata but no library. A retry
    # must build and validate, rather than treating that as a ready install.
    if failure in ('compile', 'missing_library', 'load'):
        d.failure[0] = None
        d.calls.clear()
        launcher.start(d.args)
        assert any('perfsage.vnext.build_native' in row for row in d.calls)
        assert not any(row[0] == 'bash' for row in d.calls)
        assert ['systemctl', 'enable', 'perfsage'] in d.calls


def test_missing_compiler_fails_before_installing_anything(launcher, deployment, monkeypatch):
    monkeypatch.setattr(launcher.shutil, 'which', lambda name: None if name in ('g++', 'clang++') else '/usr/bin/'+name)
    with pytest.raises(ValueError, match=r'C\+\+17 compiler'):
        launcher.start(deployment.args)
    assert not deployment.calls
    assert not deployment.runtime.exists()


def test_failed_first_build_with_an_old_library_still_rebuilds_on_retry(launcher, deployment):
    d = deployment
    target = d.project/'build/libperfsage_vnext.so'
    target.parent.mkdir()
    target.write_bytes(b'old library')
    d.failure[0] = 'compile'
    with pytest.raises(launcher.subprocess.CalledProcessError):
        launcher.start(d.args)
    assert target.read_bytes() == b'old library'
    assert (d.runtime/'build/initial-native.pending').exists()
    d.failure[0] = None
    d.calls.clear()
    launcher.start(d.args)
    assert any('perfsage.vnext.build_native' in row for row in d.calls)
    assert not any(row[0] == 'bash' for row in d.calls)
    assert target.read_bytes()==b'old library'
    active,_=launcher.launch_identity((d.runtime/'config/perfsage.service').read_text(),d.project,d.runtime/'venv')
    assert (active/'build/libperfsage_vnext.so').read_bytes()==b'synthetic native library'
    assert not (d.runtime/'build/initial-native.pending').exists()
