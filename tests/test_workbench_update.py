import importlib.util
from pathlib import Path
import subprocess
import pytest

SCRIPT=Path(__file__).resolve().parents[1]/'deploy/workbench-linux/update.py'
spec=importlib.util.spec_from_file_location('workbench_update',SCRIPT)
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


@pytest.mark.parametrize('failure',[None,'backup','install','health'])
def test_update_order_and_failures_leave_stopped_service(tmp_path,failure):
    venv=tmp_path/'venv';(venv/'bin').mkdir(parents=True)
    (venv/'bin/perfsage-workbench').write_text('synthetic')
    workspace=tmp_path/'service';workspace.mkdir();(workspace/'service.sqlite').write_text('synthetic')
    calls=[];stage=tmp_path/'update';backup=tmp_path/'backups';backup.mkdir()
    def run(command,env):
        values=[str(value) for value in command];calls.append(values)
        assert env['TMPDIR']==str(stage/'tmp')
        if 'wheel' in values:
            wheels=stage/'wheels';wheels.mkdir();(wheels/'perfsage-test.whl').write_bytes(b'synthetic')
        if 'backup' in values:
            assert 'TMPDIR='+str(workspace/'tmp') in values
        if failure and failure in values:raise subprocess.CalledProcessError(2,values)
    def ready(path):
        assert calls[-1]==['systemctl','is-active','perfsage']
        if failure=='health':raise ValueError('unhealthy backend')
    if failure=='health':
        with pytest.raises(ValueError,match='unhealthy'):module.perform(tmp_path,stage,venv,workspace,backup,run,check=lambda db:[],ready=ready)
        assert calls[-1]==['systemctl','stop','perfsage']
        return
    if failure:
        with pytest.raises(subprocess.CalledProcessError):module.perform(tmp_path,stage,venv,workspace,backup,run,check=lambda db:[])
        assert ['systemctl','start','perfsage'] not in calls
    else:
        module.perform(tmp_path,stage,venv,workspace,backup,run,check=lambda db:[],ready=ready)
        stop=calls.index(['systemctl','stop','perfsage']);start=calls.index(['systemctl','start','perfsage'])
        assert stop < next(index for index,row in enumerate(calls) if 'backup' in row) < next(index for index,row in enumerate(calls) if 'install' in row) < start
        assert not any('git' in row or 'init' in row or 'nginx' in row or 'codrax' in row for row in calls)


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


def test_active_tasks_prevent_even_build(tmp_path):
    venv=tmp_path/'venv';(venv/'bin').mkdir(parents=True);(venv/'bin/perfsage-workbench').touch()
    workspace=tmp_path/'service';workspace.mkdir();(workspace/'service.sqlite').touch()
    with pytest.raises(ValueError,match='tasks exist'):
        module.perform(tmp_path,tmp_path/'stage',venv,workspace,tmp_path/'backups',lambda *args:pytest.fail('command executed'),check=lambda db:[('job','running')])


@pytest.mark.parametrize('arrival',[2,3])
def test_tasks_arriving_during_update_prevent_install(tmp_path,arrival):
    venv=tmp_path/'venv';(venv/'bin').mkdir(parents=True);(venv/'bin/perfsage-workbench').touch()
    workspace=tmp_path/'service';workspace.mkdir();(workspace/'service.sqlite').touch()
    stage=tmp_path/'stage';calls=[];checks=[]
    def check(database):
        checks.append(database)
        return [('job','queued')] if len(checks)==arrival else []
    def run(command,env):
        values=[str(value) for value in command];calls.append(values)
        if 'wheel' in values:
            wheels=stage/'wheels';wheels.mkdir();(wheels/'perfsage-test.whl').touch()
    with pytest.raises(ValueError,match='Tasks arrived'):
        module.perform(tmp_path,stage,venv,workspace,tmp_path/'backups',run,check=check)
    assert not any('backup' in row or 'install' in row or 'start' in row for row in calls)
    assert (['systemctl','stop','perfsage'] in calls)==(arrival==3)
