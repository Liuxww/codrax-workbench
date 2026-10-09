import argparse
import importlib.util
import json
from pathlib import Path
import sqlite3
import sys
import pytest
from perfsage.workbench.deployment import validate_listener
from perfsage.workbench.contracts import WorkbenchError

DIRECTORY=Path(__file__).resolve().parents[1]/'deploy/workbench-linux'


@pytest.fixture
def launcher(monkeypatch):
    spec=importlib.util.spec_from_file_location('render',DIRECTORY/'render.py')
    renderer=importlib.util.module_from_spec(spec);spec.loader.exec_module(renderer)
    monkeypatch.setitem(sys.modules,'render',renderer)
    spec=importlib.util.spec_from_file_location('user_start',DIRECTORY/'start_user.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


def test_background_launch_detaches_and_keeps_logs(launcher,tmp_path,monkeypatch):
    seen=[]
    class Process:
        pid=4321
        def poll(self):return None
    def spawn(command,**options):seen.append(options);return Process()
    monkeypatch.setattr(launcher.subprocess,'Popen',spawn)
    monkeypatch.setattr(launcher,'process_token',lambda pid:'synthetic-start')
    monkeypatch.setattr(launcher.time,'sleep',lambda *args:None)
    launcher.launch_background(['synthetic-service'],{'HOME':'personal'},tmp_path)
    assert seen[0]['start_new_session'] and seen[0]['close_fds']
    assert seen[0]['stdin']==launcher.subprocess.DEVNULL
    assert seen[0]['env']=={'HOME':'personal'}
    assert json.loads((tmp_path/'service-process.json').read_text())['pid']==4321
    with pytest.raises(ValueError,match='already running'):launcher.launch_background([],{},tmp_path)
    assert len(seen)==1


def test_stale_background_identity_never_signals_a_reused_pid(launcher,tmp_path,monkeypatch):
    (tmp_path/'service-process.json').write_text(json.dumps({'pid':4321,'start':'old','workspace':str(tmp_path/'service')}))
    monkeypatch.setattr(launcher,'process_token',lambda pid:'new')
    monkeypatch.setattr(launcher.os,'kill',lambda *args:pytest.fail('wrong process signalled'))
    with pytest.raises(ValueError,match='no process was signalled'):launcher.stop_background(tmp_path)


def test_direct_listener_requires_exact_configured_address():
    settings={'hosts':('7.12.34.56:8765',),'origins':('http://7.12.34.56:8765',),'secure':False}
    validate_listener(settings,'7.12.34.56',8765)
    for address in ('0.0.0.0','7.12.34.57','localhost','224.0.0.1','::1'):
        with pytest.raises(WorkbenchError):validate_listener(settings,address,8765)
    with pytest.raises(WorkbenchError):validate_listener(settings,'7.12.34.56',8080)


@pytest.mark.parametrize('failure',[None,'backup','active','missing-record'])
def test_user_update_preserves_shutdown_backup_order(launcher,tmp_path,monkeypatch,failure):
    from types import SimpleNamespace
    from subprocess import CalledProcessError
    workspace=tmp_path/'service';workspace.mkdir();(workspace/'service.sqlite').touch()
    if failure!='missing-record':
        (tmp_path/'service-process.json').write_text(json.dumps(dict(pid=123,start='original')))
    monkeypatch.setattr(launcher.sys,'platform','linux')
    monkeypatch.setattr(launcher.os,'geteuid',lambda:1000,raising=False)
    monkeypatch.setitem(sys.modules,'update',SimpleNamespace(active_jobs=lambda db:[('job','running')] if failure=='active' else []))
    token=['original'];calls=[]
    monkeypatch.setattr(launcher,'process_token',lambda pid:token[0])
    def stop(directory):calls.append('stop');token[0]=None
    monkeypatch.setattr(launcher,'stop_background',stop)
    def run(command,env):
        assert 'backup' in command and env['PYTHONPATH'].endswith('src')
        calls.append('backup')
        if failure=='backup':raise CalledProcessError(1,command)
    monkeypatch.setattr(launcher,'run',run)
    monkeypatch.setattr(launcher,'start',lambda args:calls.append('start'))
    args=argparse.Namespace(data_dir=str(tmp_path),background=False)
    if failure:
        with pytest.raises((ValueError,CalledProcessError)):launcher.update(args)
        assert 'start' not in calls
        if failure in ('active','missing-record'):assert calls==[]
    else:
        launcher.update(args)
        assert calls==['stop','backup','start'] and args.background


def test_user_launcher_preserves_identity_data_and_build_files(tmp_path,monkeypatch):
    spec=importlib.util.spec_from_file_location('render',DIRECTORY/'render.py')
    renderer=importlib.util.module_from_spec(spec);spec.loader.exec_module(renderer)
    monkeypatch.setitem(sys.modules,'render',renderer)
    spec=importlib.util.spec_from_file_location('user_start',DIRECTORY/'start_user.py')
    launcher=importlib.util.module_from_spec(spec);spec.loader.exec_module(launcher)
    monkeypatch.setattr(launcher.sys,'platform','linux')
    monkeypatch.setattr(launcher.sys,'version_info',(3,10,0))
    monkeypatch.setattr(launcher.os,'geteuid',lambda:1000,raising=False)
    monkeypatch.setenv('HOME',str(tmp_path/'personal-home'))
    calls=[];launches=[];data=tmp_path/'large-disk'
    binary=tmp_path/'personal-codrax';binary.write_bytes(b'synthetic');binary.chmod(0o755)
    monkeypatch.setattr(launcher.os,'access',lambda *args:True)
    def run(command,env):
        values=[str(item) for item in command];calls.append(values)
        assert env['HOME']==str(tmp_path/'personal-home')
        assert env['TMPDIR']==str(data/'tmp')
        if 'venv' in values:
            destination=Path(values[-1])/'bin';destination.mkdir(parents=True)
            (destination/'python').write_text('synthetic')
        if 'wheel' in values:
            destination=Path(values[values.index('--wheel-dir')+1]);destination.mkdir()
            (destination/'perfsage-test.whl').write_bytes(b'synthetic')
        if 'install' in values:(data/'venv/bin/perfsage-workbench').write_text('synthetic')
        if 'init' in values:
            workspace=Path(values[values.index('--workspace')+1]);workspace.mkdir()
            connection=sqlite3.connect(workspace/'service.sqlite')
            connection.execute('CREATE TABLE users(id TEXT)');connection.execute("INSERT INTO users VALUES('original')")
            connection.commit();connection.close()
    monkeypatch.setattr(launcher,'run',run)
    monkeypatch.setattr(launcher.os,'execve',lambda executable,command,env:launches.append((command,env)))
    data.mkdir()
    renderer.render('7.12.34.56',8765,tmp_path/'generated',allow_company_ip=True)
    settings=json.loads((tmp_path/'generated/deployment.json').read_text())
    settings['codrax']={'enabled':True,'executables':[{'id':'configured','path':str(binary)}]}
    (data/'deployment.json').write_text(json.dumps(settings))
    args=argparse.Namespace(server_ip='7.12.34.56',port=8765,allow_company_ip=True,data_dir=str(data),wheelhouse=None,background=False)
    launcher.start(args)
    assert any('install' in command for command in calls)
    assert not any('wheel' in command for command in calls)
    command,env=launches[-1]
    assert command[:3]==[str(data/'venv/bin/python'),'-m','perfsage.workbench.cli']
    assert env['PYTHONPATH']==str(DIRECTORY.parents[1]/'src')
    assert '--codrax-executable' not in command and '--codrax-cwd' not in command
    assert json.loads((data/'deployment.json').read_text())['codrax']==settings['codrax']
    assert command[command.index('--listen-ip')+1]=='7.12.34.56'
    assert not any('sudo' in item or 'systemctl' in item or 'nginx' in item for command in calls for item in command)
    original=(data/'deployment.json').read_bytes()
    calls.clear();launcher.start(args)
    assert calls==[]
    assert (data/'deployment.json').read_bytes()==original
    assert launcher.account_exists(data/'service')
    args.server_ip='7.12.34.57'
    with pytest.raises(ValueError):launcher.start(args)
    assert (data/'deployment.json').read_bytes()==original
    monkeypatch.setattr(launcher.os,'geteuid',lambda:0)
    with pytest.raises(ValueError,match='without sudo'):launcher.start(args)
