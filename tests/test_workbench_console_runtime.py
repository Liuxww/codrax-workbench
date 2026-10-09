"""Lifecycle behavior with simulated Linux processes; no host services changed."""
import argparse
from contextlib import nullcontext
import importlib.util
import json
from pathlib import Path
import sqlite3
import sys
from types import SimpleNamespace

import pytest


@pytest.fixture
def console(monkeypatch):
    directory=Path(__file__).resolve().parents[1]/'deploy/workbench-linux'
    monkeypatch.syspath_prepend(str(directory))
    spec=importlib.util.spec_from_file_location('console_test_runtime',directory/'console_runtime.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    module.real_check_environment=module.check_environment
    monkeypatch.setattr(module,'check_environment',lambda *_:None)
    monkeypatch.setattr(module,'source_environment',lambda _: {})
    return module


def args(**values):
    return argparse.Namespace(**dict(dict(server_ip='192.168.1.5',port=8765,allow_company_ip=False,wheelhouse=None),**values))


def database(path,active=False):
    path.parent.mkdir(parents=True,exist_ok=True)
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE users(id)');db.execute('INSERT INTO users VALUES (1)')
        db.execute('CREATE TABLE jobs(status)')
        if active:db.execute("INSERT INTO jobs VALUES ('running')")


def test_config_reused_without_private_settings_loss(console,tmp_path):
    paths=console.layout(tmp_path)
    assert console.configure(tmp_path,paths,args())==('192.168.1.5',8765,'192.168.1.5:8765')
    data=json.loads(paths['deployment'].read_text());data['codrax']={'private':'preserve'}
    console.save_json(paths['deployment'],data)
    console.configure(tmp_path,paths,args(server_ip=None,port=None))
    assert json.loads(paths['deployment'].read_text())==data
    with pytest.raises(ValueError,match='IP differs'):console.configure(tmp_path,paths,args(server_ip='192.168.1.9'))


def test_old_proxy_address_backed_up_for_direct_listener(console,tmp_path):
    paths=console.layout(tmp_path)
    config=console.deployment_config('192.168.1.5',80);config['codrax']={'slots':['original']}
    console.save_json(paths['deployment'],config)
    address=console.configure(tmp_path,paths,args(server_ip=None,port=None))
    assert address[1]==8765
    assert json.loads(paths['deployment'].read_text())['codrax']==config['codrax']
    assert json.loads(next((tmp_path/'runtime/backups').glob('*.json')).read_text())==config


def test_existing_user_layout_is_reused_and_ambiguous_storage_refused(console,tmp_path):
    database(tmp_path/'runtime/user-mode/service/service.sqlite')
    assert console.layout(tmp_path)['workspace']==tmp_path/'runtime/user-mode/service'
    database(tmp_path/'runtime/data/service.sqlite')
    with pytest.raises(ValueError,match='Multiple'):console.layout(tmp_path)


def test_layout_escape_rejected(console,tmp_path):
    console.save_json(tmp_path/'runtime/config/console.json',dict(workspace=str(tmp_path.parent),venv=str(tmp_path/'runtime/venv'),deployment=str(tmp_path/'runtime/config/deployment.json')))
    with pytest.raises(ValueError,match='inside'):console.layout(tmp_path)


def test_record_identity_mismatch_never_signals(console,tmp_path,monkeypatch):
    paths=console.layout(tmp_path);record=tmp_path/'runtime/service-process.json'
    console.save_json(record,dict(pid=123,start='start'))
    monkeypatch.setattr(console,'process_info',lambda _:('start',['other','--workspace',str(paths['workspace']),'serve']))
    monkeypatch.setattr(console.os,'kill',lambda *_:pytest.fail('must not signal'))
    with pytest.raises(ValueError,match='does not match'):console.stop_recorded(record,paths)
    monkeypatch.setattr(console,'process_info',lambda _:('reused',['other']))
    assert console.stop_recorded(record,paths) is False


def test_stop_waits_and_removes_only_own_record(console,tmp_path,monkeypatch):
    paths=console.layout(tmp_path);record=tmp_path/'runtime/service-process.json'
    console.save_json(record,dict(pid=123,start='start'))
    info=('start',[str(paths['venv']/'bin/python'),'-m','perfsage.workbench.cli','--workspace',str(paths['workspace']),'serve'])
    monkeypatch.setattr(console,'process_info',lambda _:info)
    signals=[];waits=[]
    monkeypatch.setattr(console.os,'kill',lambda *values:signals.append(values))
    monkeypatch.setattr(console,'wait_stopped',lambda *values:waits.append(values))
    assert console.stop_recorded(record,paths)
    assert signals[0][0]==123 and waits==[(123,'start')] and not record.exists()


def test_active_update_leaves_process_running(console,tmp_path,monkeypatch):
    paths=console.layout(tmp_path);database(paths['workspace']/'service.sqlite',active=True)
    monkeypatch.setattr(console,'recorded_process',lambda *_:(123,'start'))
    monkeypatch.setattr(console,'detach_legacy',lambda *_:pytest.fail('must not stop'))
    with pytest.raises(ValueError,match='Active tasks'):console.execute('update',tmp_path,args())


def test_root_start_reuses_account_and_launches_without_system_install(console,tmp_path,monkeypatch):
    paths=console.layout(tmp_path);database(paths['workspace']/'service.sqlite')
    calls=[]
    monkeypatch.setattr(console,'source_environment',lambda _: {})
    monkeypatch.setattr(console,'detach_legacy',lambda _:None)
    monkeypatch.setattr(console,'ensure_dependencies',lambda *values:pytest.fail('start must never install dependencies'))
    monkeypatch.setattr(console,'launch',lambda *values:calls.append('launch'))
    monkeypatch.setattr(console.subprocess,'run',lambda *_args,**_kwargs:pytest.fail('must not init or install services'))
    console.execute('start',tmp_path,args())
    assert calls==['launch']


def test_already_running_start_does_not_launch_twice(console,tmp_path,monkeypatch):
    database(tmp_path/'runtime/data/service.sqlite')
    calls=[]
    monkeypatch.setattr(console,'recorded_process',lambda *_:(123,'start'))
    monkeypatch.setattr(console,'health',lambda *values,**kwargs:calls.append('health'))
    monkeypatch.setattr(console,'launch',lambda *_:pytest.fail('duplicate launch'))
    console.execute('start',tmp_path,args())
    assert calls==['health']


def test_unrelated_legacy_service_preserved(console,tmp_path,monkeypatch):
    monkeypatch.setattr(console.shutil,'which',lambda _:'/usr/bin/systemctl')
    calls=[]
    def run(argv,**kwargs):calls.append(argv);return SimpleNamespace(returncode=0,stdout='123')
    monkeypatch.setattr(console.subprocess,'run',run)
    monkeypatch.setattr(console,'process_info',lambda _:('token',['other-project']))
    console.detach_legacy(console.layout(tmp_path))
    assert len(calls)==1 and 'show' in calls[0]


def test_owned_legacy_service_stops_without_rewriting_system_files(console,tmp_path,monkeypatch):
    paths=console.layout(tmp_path)
    info=('token',[str(paths['venv']/'bin/perfsage-workbench'),'--workspace',str(paths['workspace']),'serve'])
    monkeypatch.setattr(console.shutil,'which',lambda _:'/usr/bin/systemctl')
    monkeypatch.setattr(console,'process_info',lambda _:info)
    monkeypatch.setattr(console,'wait_stopped',lambda *_:None)
    calls=[]
    monkeypatch.setattr(console.subprocess,'run',lambda argv,**kwargs:(calls.append(argv) or SimpleNamespace(returncode=0,stdout='123')))
    console.detach_legacy(paths)
    assert calls[1:]==[['systemctl','stop','perfsage.service'],['systemctl','disable','perfsage.service']]


def test_update_order_backup_and_launch_without_installing(console,tmp_path,monkeypatch):
    paths=console.layout(tmp_path);database(paths['workspace']/'service.sqlite')
    events=[]
    monkeypatch.setattr(console,'source_environment',lambda _: {})
    monkeypatch.setattr(console,'detach_legacy',lambda _:events.append('legacy'))
    monkeypatch.setattr(console,'stop_recorded',lambda *_:events.append('stop'))
    monkeypatch.setattr(console.subprocess,'run',lambda argv,**kwargs:events.append('backup' if 'backup' in argv else 'other'))
    monkeypatch.setattr(console,'ensure_dependencies',lambda *_:pytest.fail('update must not install'))
    monkeypatch.setattr(console,'launch',lambda *_:events.append('launch'))
    console.execute('update',tmp_path,args())
    assert events==['legacy','stop','backup','launch']
    assert len(list((tmp_path/'runtime/backups').glob('*.deployment.json')))==1


def test_backup_failure_prevents_restart_and_preserves_config(console,tmp_path,monkeypatch):
    paths=console.layout(tmp_path);database(paths['workspace']/'service.sqlite')
    console.configure(tmp_path,paths,args());original=paths['deployment'].read_bytes()
    monkeypatch.setattr(console,'source_environment',lambda _: {})
    monkeypatch.setattr(console,'detach_legacy',lambda _:None)
    monkeypatch.setattr(console,'stop_recorded',lambda *_:None)
    def failed(*_args,**_kwargs):raise console.subprocess.CalledProcessError(1,'backup')
    monkeypatch.setattr(console.subprocess,'run',failed)
    monkeypatch.setattr(console,'launch',lambda *_:pytest.fail('backup failed'))
    with pytest.raises(console.subprocess.CalledProcessError):console.execute('update',tmp_path,args())
    assert paths['deployment'].read_bytes()==original


def test_health_failure_terminates_only_just_spawned_process(console,tmp_path,monkeypatch):
    paths=console.layout(tmp_path);events=[]
    process=SimpleNamespace(pid=123,poll=lambda:None,terminate=lambda:events.append('terminate'),wait=lambda **_:events.append('wait'))
    monkeypatch.setattr(console.socket,'socket',lambda *_:nullcontext(SimpleNamespace(bind=lambda *_:None)))
    monkeypatch.setattr(console.subprocess,'Popen',lambda *values,**kwargs:process)
    monkeypatch.setattr(console,'process_info',lambda _:('token',[]))
    def fail(*_args,**_kwargs):raise ValueError('health failed')
    monkeypatch.setattr(console,'health',fail)
    with pytest.raises(ValueError,match='health failed'):console.launch(tmp_path,paths,('192.168.1.5',8765,'192.168.1.5:8765'),{})
    assert events==['terminate','wait'] and not (tmp_path/'runtime/service-process.json').exists()


def test_main_does_not_reject_root(console,tmp_path,monkeypatch):
    monkeypatch.setattr(console.sys,'platform','linux')
    monkeypatch.setattr(console.sys,'version_info',(3,10,0))
    monkeypatch.setattr(console.os,'geteuid',lambda:0,raising=False)
    monkeypatch.setattr(console,'lifecycle_lock',lambda _:nullcontext())
    calls=[]
    monkeypatch.setattr(console,'execute',lambda *values:calls.append(values[0]))
    assert console.main('start',tmp_path,[])==0 and calls==['start']


def test_old_user_process_record_is_used_before_launch(console,tmp_path,monkeypatch):
    database(tmp_path/'runtime/user-mode/service/service.sqlite')
    paths=console.layout(tmp_path)
    config=console.deployment_config('192.168.1.5',8765);console.save_json(paths['deployment'],config)
    old_record=tmp_path/'runtime/user-mode/service-process.json';console.save_json(old_record,dict(pid=123,start='token'))
    records=[]
    monkeypatch.setattr(console,'recorded_process',lambda record,_:(records.append(record) or (123,'token')))
    monkeypatch.setattr(console,'health',lambda *values,**kwargs:None)
    monkeypatch.setattr(console,'launch',lambda *_:pytest.fail('duplicate launch'))
    console.execute('start',tmp_path,args(server_ip=None,port=None))
    assert records==[old_record]


def test_missing_dependencies_fail_before_stopping_existing_server(console,tmp_path,monkeypatch):
    database(tmp_path/'runtime/data/service.sqlite')
    def fail(*_):raise ValueError('missing dependency')
    monkeypatch.setattr(console,'check_environment',fail)
    monkeypatch.setattr(console,'stop_recorded',lambda *_:pytest.fail('must not stop'))
    monkeypatch.setattr(console,'detach_legacy',lambda *_:pytest.fail('must not stop'))
    with pytest.raises(ValueError,match='missing dependency'):console.execute('update',tmp_path,args())


def test_offline_probe_has_timeout_and_never_calls_pip(console,tmp_path,monkeypatch):
    calls=[]
    monkeypatch.setattr(console.subprocess,'run',lambda argv,**kwargs:(calls.append((argv,kwargs)) or SimpleNamespace(returncode=1,stdout='fastapi missing',stderr='')))
    with pytest.raises(ValueError,match='fastapi missing'):console.real_check_environment(console.layout(tmp_path),{})
    assert len(calls)==1 and calls[0][1]['timeout']==30
    assert '-c' in calls[0][0] and 'pip' not in calls[0][0]


def test_probe_timeout_is_actionable_and_does_not_install(console,tmp_path,monkeypatch):
    def timeout(argv,**kwargs):raise console.subprocess.TimeoutExpired(argv,kwargs['timeout'])
    monkeypatch.setattr(console.subprocess,'run',timeout)
    monkeypatch.setattr(console,'ensure_dependencies',lambda *_:pytest.fail('must not install'))
    with pytest.raises(ValueError,match='exceeded 30s'):console.real_check_environment(console.layout(tmp_path),{})


def test_foreground_and_background_use_same_command(console,tmp_path,monkeypatch):
    paths=console.layout(tmp_path);database(paths['workspace']/'service.sqlite')
    expected=console.service_command(paths,'--workspace',paths['workspace'],'serve','--listen-ip','192.168.1.5','--port',8765,'--deployment',paths['deployment'])
    monkeypatch.setattr(console,'detach_legacy',lambda _:None)
    monkeypatch.setattr(console,'process_info',lambda _:('token',[]))
    executed=[]
    monkeypatch.setattr(console.os,'execve',lambda python,argv,env:executed.append(argv))
    # Real exec replaces the process. A sentinel models its no-return behavior.
    def replace(python,argv,env):executed.append(argv);raise SystemExit(0)
    monkeypatch.setattr(console.os,'execve',replace)
    with pytest.raises(SystemExit):console.execute('start',tmp_path,args(foreground=True))
    assert executed==[expected]


def test_setup_is_only_install_path_and_preserves_existing_account(console,tmp_path,monkeypatch):
    paths=console.layout(tmp_path);database(paths['workspace']/'service.sqlite')
    calls=[]
    monkeypatch.setattr(console,'detach_legacy',lambda _:None)
    monkeypatch.setattr(console,'ensure_dependencies',lambda *_:calls.append('install'))
    monkeypatch.setattr(console.subprocess,'run',lambda *_args,**_kwargs:pytest.fail('existing account must not be initialized'))
    console.execute('setup',tmp_path,args())
    assert calls==['install']
    selected=json.loads((tmp_path/'runtime/config/console.json').read_text())
    assert selected['python']==str(paths['venv']/'bin/python')
