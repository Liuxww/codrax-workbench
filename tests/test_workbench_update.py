import importlib.util
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import pytest
from source_deployment_fixture import source_project, service_unit

SCRIPT=Path(__file__).resolve().parents[1]/'deploy/workbench-linux/update.py'
spec=importlib.util.spec_from_file_location('workbench_update',SCRIPT)
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


def _registration_unit(tmp_path):
    expected=tmp_path/'runtime/config/perfsage.service'
    expected.parent.mkdir(parents=True)
    expected.write_text('[Service]\nExecStart="%s/runtime/venv/bin/python" -m perfsage.workbench.cli --workspace "%s/runtime/data" serve --port 8765 --deployment "%s/runtime/config/deployment.json"\n' %
                        (tmp_path.as_posix(),tmp_path.as_posix(),tmp_path.as_posix()),encoding='utf-8')
    registered=tmp_path/'system/perfsage.service';registered.parent.mkdir()
    registered.write_text(expected.read_text(encoding='utf-8'),encoding='utf-8')
    return expected,registered


def test_update_repairs_identical_project_service_copy(tmp_path,monkeypatch):
    expected,registered=_registration_unit(tmp_path)
    original=registered.read_text(encoding='utf-8')
    calls=[]
    monkeypatch.setattr(module,'replace_registration',lambda unit,target:calls.append((unit,target)))
    backup=module.ensure_project_registration(tmp_path,registered,check=lambda _:[])
    assert calls==[(registered,expected)]
    assert backup.read_text(encoding='utf-8')==original


def test_update_registered_link_needs_no_repair(tmp_path,monkeypatch):
    expected,registered=_registration_unit(tmp_path)
    original_resolve=Path.resolve
    monkeypatch.setattr(Path,'is_symlink',lambda path:path==registered)
    monkeypatch.setattr(Path,'resolve',lambda path,*a,**kw:original_resolve(expected if path==registered else path,*a,**kw))
    monkeypatch.setattr(module,'replace_registration',lambda *args:pytest.fail('already registered'))
    assert module.ensure_project_registration(tmp_path,registered) is None


@pytest.mark.parametrize('reason',['different','wrong_workspace','active','missing'])
def test_update_registration_never_adopts_unknown_or_active_service(tmp_path,reason):
    expected,registered=_registration_unit(tmp_path)
    check=lambda _:[]
    if reason=='different':registered.write_text('[Service]\nExecStart=/other/server\n')
    elif reason=='wrong_workspace':
        text=expected.read_text().replace((tmp_path/'runtime/data').as_posix(),(tmp_path/'other-data').as_posix())
        expected.write_text(text);registered.write_text(text)
    elif reason=='active':check=lambda _:[('job','running')]
    else:registered.unlink()
    original=registered.read_bytes() if registered.exists() else None
    with pytest.raises(ValueError):module.ensure_project_registration(tmp_path,registered,check=check)
    assert not registered.is_symlink()
    assert (registered.read_bytes() if registered.exists() else None)==original
    assert not (tmp_path/'runtime/build/registration-backups').exists()


@pytest.mark.parametrize('failure',[None,'backup','install','compile','load','missing_library','health'])
@pytest.mark.parametrize('backup_enabled',[True,False])
def test_update_order_and_failures_leave_stopped_service(tmp_path,failure,backup_enabled):
    if not backup_enabled and failure=='backup':failure=None
    venv=tmp_path/'venv';(venv/'bin').mkdir(parents=True)
    (venv/'bin/python').write_text('synthetic')
    workspace=tmp_path/'service';workspace.mkdir();(workspace/'service.sqlite').write_text('synthetic')
    source_project(tmp_path);service_unit(tmp_path,venv,workspace)
    calls=[];stage=tmp_path/'update';backup=tmp_path/'backups';backup.mkdir()
    target=tmp_path/'build/libperfsage_vnext.so';target.parent.mkdir();target.write_bytes(b'old library')
    def run(command,env):
        values=[str(value) for value in command];calls.append(values)
        assert env['TMPDIR']==str(stage/'tmp')
        if 'wheel' in values:
            wheels=stage/'wheels';wheels.mkdir();(wheels/'perfsage-test.whl').write_bytes(b'synthetic')
        if 'backup' in values:
            assert 'TMPDIR='+str(workspace/'tmp') in values
            assert values[-3:]==['--compression','stored','--progress']
            assert '--omit-completed-work' in values
            assert '--omit-raw-traces' in values
        if 'perfsage.vnext.build_native' in values:
            assert '--incremental' in values
            assert values[values.index('--cache-dir')+1]==str(tmp_path/'runtime/build/native-cache')
            if failure=='compile':raise subprocess.CalledProcessError(2,values)
            if failure!='missing_library':Path(values[-1]).write_bytes(b'new library')
        if 'import ctypes,sys; ctypes.CDLL(sys.argv[1])' in values and failure=='load':
            raise subprocess.CalledProcessError(2,values)
        if failure and failure in values:raise subprocess.CalledProcessError(2,values)
    def ready(path):
        assert calls[-1]==['systemctl','is-active','perfsage']
        if failure=='health':raise ValueError('unhealthy backend')
    if failure=='health':
        with pytest.raises(ValueError,match='unhealthy'):module.perform(tmp_path,stage,venv,workspace,backup,run,check=lambda db:[],ready=ready,backup_enabled=backup_enabled)
        assert calls[-1]==['systemctl','stop','perfsage']
        return
    if failure=='missing_library':
        with pytest.raises(ValueError,match='did not produce'):
            module.perform(tmp_path,stage,venv,workspace,backup,run,check=lambda db:[],backup_enabled=backup_enabled)
        assert ['systemctl','start','perfsage'] not in calls
        assert target.read_bytes()==b'old library'
        return
    if failure:
        with pytest.raises(subprocess.CalledProcessError):module.perform(tmp_path,stage,venv,workspace,backup,run,check=lambda db:[],backup_enabled=backup_enabled)
        assert ['systemctl','start','perfsage'] not in calls
        assert target.read_bytes()==b'old library'
    else:
        module.perform(tmp_path,stage,venv,workspace,backup,run,check=lambda db:[],ready=ready,backup_enabled=backup_enabled)
        stop=calls.index(['systemctl','stop','perfsage']);start=calls.index(['systemctl','start','perfsage'])
        compile_step=next(index for index,row in enumerate(calls) if 'perfsage.vnext.build_native' in row)
        load_step=next(index for index,row in enumerate(calls) if 'import ctypes,sys; ctypes.CDLL(sys.argv[1])' in row)
        install=next(index for index,row in enumerate(calls) if 'install' in row)
        assert stop < install < compile_step < load_step < start
        if backup_enabled:
            assert stop < next(index for index,row in enumerate(calls) if 'backup' in row) < install
        else:
            assert not any('backup' in row for row in calls)
            assert list(backup.iterdir())==[]
            assert 'Workspace data backup skipped (--no-backup)' in (stage/'update.log').read_text()
        assert target.read_bytes()==b'new library'
        assert (stage/'config.before/perfsage.service').read_text()==(stage/'perfsage.service.before').read_text()
        assert (stage/'libperfsage_vnext.so.before').read_bytes()==b'old library'
        assert not any('git' in row or 'init' in row or 'nginx' in row or 'codrax' in row for row in calls)
        assert calls[-1]==['systemctl','enable','perfsage']


@pytest.mark.parametrize('healthy',[True,False])
def test_health_probe_waits_for_actual_backend(tmp_path,healthy):
    import io,json
    workspace=tmp_path/'data';workspace.mkdir();config=tmp_path/'config';config.mkdir()
    (config/'deployment.json').write_text(json.dumps({'allowed_hosts':['7.1.2.3']}))
    now=[0];calls=[]
    def sleep(seconds):now[0]+=seconds
    def open_url(request,timeout):
        calls.append(request)
        assert request.get_header('Host')=='7.1.2.3'
        if len(calls)<2 or not healthy:raise OSError('connection refused')
        return io.BytesIO(b'{"status":"ok","release":"new"}')
    if healthy:module.wait_ready(workspace,open_url=open_url,clock=lambda:now[0],sleep=sleep,seconds=3)
    else:
        with pytest.raises(ValueError,match='did not become healthy'):module.wait_ready(workspace,open_url=open_url,clock=lambda:now[0],sleep=sleep,seconds=3)
    assert len(calls)>=2


@pytest.mark.parametrize('backup_enabled',[True,False])
def test_active_tasks_prevent_even_build(tmp_path,backup_enabled):
    venv=tmp_path/'venv';(venv/'bin').mkdir(parents=True);(venv/'bin/python').touch()
    workspace=tmp_path/'service';workspace.mkdir();(workspace/'service.sqlite').touch()
    with pytest.raises(ValueError,match='tasks exist'):
        module.perform(tmp_path,tmp_path/'stage',venv,workspace,tmp_path/'backups',lambda *args:pytest.fail('command executed'),check=lambda db:[('job','running')],backup_enabled=backup_enabled)


def test_unchanged_dependencies_skip_pip_and_keep_operator_unit_options(tmp_path):
    from source_runtime import ensure_dependencies,source_environment
    source_project(tmp_path)
    venv=tmp_path/'venv';(venv/'bin').mkdir(parents=True);(venv/'bin/python').touch()
    workspace=tmp_path/'service';workspace.mkdir();(workspace/'service.sqlite').touch()
    unit=service_unit(tmp_path,venv,workspace)
    unit.write_text(unit.read_text()+'TimeoutStopSec=120s\n')
    ensure_dependencies(tmp_path,venv,source_environment(tmp_path),lambda *args:None)
    calls=[];backup=tmp_path/'backups';backup.mkdir()
    def run(args,env):
        calls.append(list(map(str,args)))
        if 'perfsage.vnext.build_native' in args:Path(args[-1]).write_bytes(b'new library')
    module.perform(tmp_path,tmp_path/'stage',venv,workspace,backup,
                   run,check=lambda db:[],ready=lambda path:None)
    assert not any('install' in row or 'wheel' in row for row in calls)
    assert any('perfsage.vnext.build_native' in row for row in calls)
    assert 'TimeoutStopSec=120s' in unit.read_text()
    assert ' -m perfsage.workbench.cli ' in unit.read_text()


@pytest.mark.parametrize('arrival',[2,3])
@pytest.mark.parametrize('backup_enabled',[True,False])
def test_tasks_arriving_during_update_prevent_install(tmp_path,arrival,backup_enabled):
    venv=tmp_path/'venv';(venv/'bin').mkdir(parents=True);(venv/'bin/python').touch()
    workspace=tmp_path/'service';workspace.mkdir();(workspace/'service.sqlite').touch()
    stage=tmp_path/'stage';calls=[];checks=[]
    source_project(tmp_path);service_unit(tmp_path,venv,workspace)
    def check(database):
        checks.append(database)
        return [('job','queued')] if len(checks)==arrival else []
    def run(command,env):
        values=[str(value) for value in command];calls.append(values)
        if 'wheel' in values:
            wheels=stage/'wheels';wheels.mkdir();(wheels/'perfsage-test.whl').touch()
    with pytest.raises(ValueError,match='Tasks arrived'):
        module.perform(tmp_path,stage,venv,workspace,tmp_path/'backups',run,check=check,backup_enabled=backup_enabled)
    assert not any('backup' in row or 'install' in row or 'start' in row for row in calls)
    assert (['systemctl','stop','perfsage'] in calls)==(arrival==3)


def test_no_backup_cli_skips_backup_directory_and_passes_option(tmp_path,monkeypatch):
    source_project(tmp_path)
    venv=tmp_path/'runtime/venv';(venv/'bin').mkdir(parents=True);(venv/'bin/python').touch()
    workspace=tmp_path/'runtime/data';workspace.mkdir();(workspace/'service.sqlite').touch()
    calls=[]
    monkeypatch.setattr(module.sys,'argv',['update.py','--no-backup'])
    monkeypatch.setattr(module.sys,'platform','linux')
    monkeypatch.setattr(module.sys,'version_info',(3,10,0,'final',0))
    monkeypatch.setattr(module.os,'geteuid',lambda:0,raising=False)
    monkeypatch.setitem(sys.modules,'pwd',SimpleNamespace(getpwnam=lambda _:pytest.fail('backup ownership lookup')))
    monkeypatch.setitem(sys.modules,'grp',SimpleNamespace(getgrnam=lambda _:pytest.fail('backup ownership lookup')))
    monkeypatch.setattr(module,'source_root',lambda _:tmp_path)
    monkeypatch.setattr(module,'ensure_project_registration',lambda *args:None)
    monkeypatch.setattr(module,'perform',lambda *args,**kwargs:calls.append((args,kwargs)))
    assert module.main()==0
    assert len(calls)==1 and calls[0][1]['backup_enabled'] is False
    assert not (tmp_path/'runtime/backups').exists()
    assert not (workspace/'tmp').exists()


def test_root_update_help_exposes_no_backup():
    result=subprocess.run([sys.executable,str(SCRIPT.parents[2]/'update.py'),'--help'],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    assert '--no-backup' in result.stdout
