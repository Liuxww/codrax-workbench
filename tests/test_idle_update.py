"""Exercise real snapshots and SQLite with the same simulated build as manual updates."""
from contextlib import nullcontext
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from types import SimpleNamespace

import pytest

import update
from test_release_runtime import installation, commands


@pytest.fixture
def deployed(tmp_path,monkeypatch):
    project,venv,workspace,unit=installation(tmp_path)
    with sqlite3.connect(workspace/'service.sqlite') as db:
        db.executescript("""
            CREATE TABLE jobs(id,status,projection);
            CREATE TABLE analysis_requests(id,job_id,error_code);
            CREATE TABLE result_archives(job_id,state);
        """)
    update.perform(project,project/'runtime/build/base',venv,workspace,project/'runtime/backups',
                   commands([]),ready=lambda _:None,backup_enabled=False,full=True)
    health=dict(runtime_release='base',idle_update='ready')
    monkeypatch.setattr(update,'wait_ready',lambda *a,**kw:health)
    if sys.platform!='linux':
        monkeypatch.setattr(update,'idle_switch',lambda *a:nullcontext())
    return project,health


def test_idle_compares_live_web_and_ignores_generated_and_retired_files(deployed):
    project,health=deployed
    stage=project/'runtime/build/online'
    (project/'static/report.css').write_text('updated')
    from release_runtime import prepare_release
    stage.mkdir()
    (stage/'tmp').mkdir()
    prepare_release(project,stage,commands([]))
    health['runtime_release']='online'
    (project/'native/old.so').write_bytes(b'unused')
    (project/'src/unused.pyc').touch()
    (project/'runtime/config/model.env').write_text('MODEL=unrelated')
    update.auto_update(project,project/'runtime/build/next',commands([]),None)
    assert not (project/'runtime/build/auto-update.json').exists()
    manifest=project/'deploy/workbench-linux/retired-source.json'
    manifest.write_text(json.dumps(dict(schema='codrax-retired-source/1',paths=['src/perfsage/old.py'])))
    old=project/'src/perfsage/old.py'
    old.touch()
    assert 'src/perfsage/old.py' not in update.local_sources(project)
    assert old.exists()


@pytest.mark.parametrize('sql',[
    *[f"INSERT INTO jobs VALUES('j','{status}',NULL)" for status in update.ACTIVE],
    "INSERT INTO analysis_requests VALUES('r',NULL,NULL)",
    "INSERT INTO result_archives VALUES('j','restoring')",
    "INSERT INTO result_archives VALUES('j','archiving')",
])
def test_idle_busy_defers_before_build(tmp_path,sql):
    project,_,workspace,_=installation(tmp_path)
    with sqlite3.connect(workspace/'service.sqlite') as db:
        db.executescript('CREATE TABLE jobs(id,status,projection); CREATE TABLE analysis_requests(id,job_id,error_code);'
                         'CREATE TABLE result_archives(job_id,state);'+sql)
    with pytest.raises(update.UpdateDeferred,match='任务'):
        update.auto_update(project,project/'runtime/build/next',commands([]),None)
    assert not (project/'runtime/build/next').exists()


def test_idle_stable_change_updates_once_without_backup(deployed):
    project,health=deployed
    stage=project/'runtime/build/next'
    calls=[]
    for content in ('one','two'):
        (project/'static/report.css').write_text(content)
        with pytest.raises(update.UpdateDeferred,match='下次确认'):
            update.auto_update(project,stage,commands(calls),None)
        assert not stage.exists()
    update.auto_update(project,stage,commands(calls),None)
    assert calls.count(['systemctl','stop','perfsage'])==1
    assert not any('backup' in args for args in calls)
    assert next(i for i,row in enumerate(calls) if any(s.endswith('release_probe.py') for s in row)) < calls.index(['systemctl','stop','perfsage'])
    assert (stage/'perfsage.service.before').is_file() and (stage/'config.before').is_dir()
    assert 'releases/next' in (project/'runtime/config/perfsage.service').read_text()
    health['runtime_release']='next'
    update.auto_update(project,stage,commands(calls),None)
    assert not (project/'runtime/build/auto-update.json').exists()


@pytest.mark.parametrize('event',['build_failed','source_changed','job_arrived'])
def test_no_stop_when_candidate_fails_or_work_arrives(deployed,event):
    project,_=deployed
    stage=project/'runtime/build/next'
    css=project/'static/report.css'
    css.write_text('change')
    calls=[]
    with pytest.raises(update.UpdateDeferred):
        update.auto_update(project,stage,commands(calls),None)
    def during_build(args):
        if not any(s.endswith('release_probe.py') for s in args):return False
        if event=='build_failed':return True
        if event=='job_arrived':
            with sqlite3.connect(project/'runtime/data/service.sqlite') as db:
                db.execute("INSERT INTO jobs VALUES('j','queued',NULL)")
        else:css.write_text('newer')
        return False
    with pytest.raises(OSError if event=='build_failed' else update.UpdateDeferred):
        update.auto_update(project,stage,commands(calls,during_build),None)
    assert ['systemctl','stop','perfsage'] not in calls
    if event=='build_failed':
        with pytest.raises(ValueError,match='暂停重复构建'):
            update.auto_update(project,stage,commands(calls),None)
    else:
        assert 'failed' not in json.loads((project/'runtime/build/auto-update.json').read_text())


def test_no_automatic_bootstrap_or_replay_interruption(deployed):
    project,health=deployed
    health['idle_update']='busy'
    with pytest.raises(update.UpdateDeferred,match='回放'):
        update.auto_update(project,project/'runtime/build/next',commands([]),None)
    del health['idle_update']
    with pytest.raises(ValueError,match='--full --no-backup'):
        update.auto_update(project,project/'runtime/build/next',commands([]),None)


@pytest.fixture
def timer_cli(deployed,monkeypatch):
    project,_=deployed
    monkeypatch.setattr(update,'source_root',lambda _:project)
    monkeypatch.setattr(sys,'argv',['update.py','--auto'])
    monkeypatch.setattr(sys,'platform','linux')
    monkeypatch.setattr(os,'geteuid',lambda:0,raising=False)
    monkeypatch.setitem(sys.modules,'pwd',SimpleNamespace())
    monkeypatch.setitem(sys.modules,'grp',SimpleNamespace())
    registered=type(project)('/etc/systemd/system/perfsage.service')
    resolve=type(project).resolve
    monkeypatch.setattr(type(project),'is_symlink',lambda p:p==registered)
    monkeypatch.setattr(type(project),'resolve',lambda p,*a,**kw:
                        project/'runtime/config/perfsage.service' if p==registered else resolve(p,*a,**kw))
    calls=[]
    monkeypatch.setattr(update.subprocess,'run',lambda command,check:calls.append(command))
    return project,calls


def test_timer_cli_skips_busy_without_build_or_registration_repair(timer_cli,capsys):
    project,calls=timer_cli
    with sqlite3.connect(project/'runtime/data/service.sqlite') as db:
        db.execute("INSERT INTO jobs VALUES('j','running',NULL)")
    assert update.main()==0
    assert '暂缓' in capsys.readouterr().out
    assert calls==[['systemctl','is-active','--quiet','perfsage']]
    assert not (project/'runtime/build/updates').exists()


@pytest.mark.parametrize('failure',[None,'busy','old_template','verify','health','enable','is-active'])
def test_enable_auto_runs_full_update_before_enabling_timer(timer_cli,monkeypatch,capsys,failure):
    project,calls=timer_cli
    wheels=project/'offline wheels'
    wheels.mkdir()
    unit=project/'runtime/config/perfsage.service'
    before=unit.read_bytes()
    timer='perfsage-update@opt-example.timer'
    for name in ('perfsage-update@.service','perfsage-update@.timer'):
        (project/'deploy/workbench-linux'/name).write_bytes((Path(update.__file__).parent/name).read_bytes())
    if failure=='old_template':
        template=project/'deploy/workbench-linux/perfsage-update@.service'
        template.write_text(template.read_text().replace('@PYTHON@','/usr/bin/python3'))
    if failure=='busy':
        with sqlite3.connect(project/'runtime/data/service.sqlite') as db:
            db.execute("INSERT INTO jobs VALUES('j','queued',NULL)")
    def escape(args,text):
        assert args==['systemd-escape','--path','--template=perfsage-update@.timer',project]
        return timer+'\n'
    def fail(row):
        return (failure=='verify' and row[0]=='systemd-analyze' or
                failure in ('enable','is-active') and row[1]==failure and row[-1]==timer)
    def ready(_):
        calls.append(['health'])
        return {} if failure=='health' else dict(idle_update='ready')
    perform=update.perform
    def run(repo,stage,venv,workspace,backup,runner,**options):
        return perform(repo,stage,venv,workspace,backup,commands(calls,fail),ready=ready,**options)
    monkeypatch.setattr(sys,'executable','/opt/Workbench Python/100%ready/bin/python3.11')
    monkeypatch.setattr(sys,'argv',['update.py','--enable-auto','--wheelhouse',str(wheels)])
    monkeypatch.setattr(update.subprocess,'check_output',escape)
    monkeypatch.setattr(update,'perform',run)
    assert update.main()==int(failure is not None)
    output=capsys.readouterr()
    assert ('闲时自动更新已启用' in output.out)==(failure is None)
    if failure=='busy':
        assert not calls
        return
    if failure=='old_template':
        assert '@PYTHON@' in output.err and unit.read_bytes()==before
        assert ['systemctl','stop','perfsage'] not in calls
        assert not any(row[0]=='install' for row in calls)
        return
    verify=next(row for row in calls if row[0]=='systemd-analyze')
    assert [Path(p).name for p in verify[2:]]==['perfsage.service','perfsage-update@.service','perfsage-update@.timer']
    service=Path(verify[3])
    assert 'ExecStart="/opt/Workbench Python/100%%ready/bin/python3.11" -B update.py --auto' in service.read_text()
    assert service.parent==Path(verify[2]).parent
    assert not any('backup' in row for row in calls)
    assert any('--no-index' in row and str(wheels) in row for row in calls)
    stop=['systemctl','stop','perfsage']
    if failure in ('verify','health'):
        assert (stop in calls)==(failure=='health')
        assert unit.read_bytes()==before
        assert not any(row[0]=='install' for row in calls)
        return
    install=['install','-m','0644',verify[3],'/etc/systemd/system/perfsage-update@opt-example.service']
    assert calls.index(verify)<calls.index(stop)<calls.index(['health'])<calls.index(install)
    assert ['install','-m','0644',verify[4],'/etc/systemd/system/'] in calls
    assert calls.count(stop)==1 and unit.read_bytes()!=before
    if failure:
        assert '完整更新已成功，自动更新未确认启用' in output.err
        return
    assert calls[-4:]==[['systemctl','daemon-reload'],['systemctl','enable','--now',timer],
                        ['systemctl','is-enabled',timer],['systemctl','is-active',timer]]
    assert sys.executable in output.out
    monkeypatch.setattr(sys,'argv',['update.py','--auto'])
    monkeypatch.setattr(update,'auto_update',lambda repo,stage,runner,wheelhouse:calls.append(wheelhouse))
    assert update.main()==0 and calls[-1]==wheels


def test_enable_auto_and_timer_check_are_exclusive(monkeypatch):
    monkeypatch.setattr(sys,'argv',['update.py','--auto','--enable-auto'])
    with pytest.raises(SystemExit) as exc:
        update.main()
    assert exc.value.code==2


@pytest.fixture
def management(tmp_path,monkeypatch):
    project=tmp_path/'project with-dash'
    timer=r'perfsage-update@opt-project\x20with\x2ddash.timer'
    monkeypatch.setattr(update,'source_root',lambda _:project)
    monkeypatch.setattr(sys,'platform','linux')
    monkeypatch.setattr(os,'geteuid',lambda:0,raising=False)
    def escape(command,text):
        assert command==['systemd-escape','--path','--template=perfsage-update@.timer',project.resolve()]
        return timer+'\n'
    monkeypatch.setattr(subprocess,'check_output',escape)
    yield timer,timer.removesuffix('.timer')+'.service'
    assert not (project/'runtime').exists()


@pytest.mark.parametrize('action,case,expected',[
    ('--auto-status','active','active (waiting)'),
    ('--auto-status','disabled','inactive (dead)'),
    ('--auto-status','failed','exit-code'),
    ('--auto-status','missing','未安装'),
    ('--disable-auto','missing','未安装'),
    ('--disable-auto','working','仍在执行'),
    ('--disable-auto','unchanged','关闭后定时器状态未确认'),
])
def test_auto_management_targets_only_project_timer(management,monkeypatch,capsys,action,case,expected):
    timer,service=management
    calls=[]
    disable=['systemctl','disable','--now',timer]
    schedule=['systemctl','list-timers','--full','--no-pager',timer]
    def run(command,**kwargs):
        calls.append(command)
        if command in (schedule,disable):return
        assert command[:2]==['systemctl','show']
        if command[2]==timer:
            if case=='missing':return subprocess.CompletedProcess(command,4,'LoadState=not-found\n')
            if case=='disabled' or (disable in calls and case!='unchanged'):
                state='UnitFileState=disabled\nActiveState=inactive\nSubState=dead'
            else:state='UnitFileState=enabled\nActiveState=active\nSubState=waiting'
        else:
            assert command[2]==service
            state={'working':'ActiveState=activating','failed':'ActiveState=failed\nResult=exit-code',
                   'active':'ActiveState=inactive','disabled':'ActiveState=inactive'}[case]
        return subprocess.CompletedProcess(command,0,'LoadState=loaded\n'+state)
    monkeypatch.setattr(subprocess,'run',run)
    monkeypatch.setattr(sys,'argv',['update.py',action])
    assert update.main()==int(case=='unchanged')
    out=capsys.readouterr()
    assert expected in out.out+out.err
    assert calls.count(disable)==int(action=='--disable-auto' and case!='missing')
    assert calls.count(schedule)==int(case in ('active','failed'))
    if case=='unchanged':assert '已关闭闲时自动更新' not in out.out


@pytest.mark.parametrize('options,lines,follow',[([],60,False),(['--lines','25','--follow'],25,True)])
def test_auto_logs_only_read_project_journal(management,monkeypatch,options,lines,follow):
    _,service=management
    calls=[]
    monkeypatch.setattr(subprocess,'run',lambda command,check:calls.append(command))
    monkeypatch.setattr(sys,'argv',['update.py','--auto-logs',*options])
    assert update.main()==0
    assert calls==[['journalctl','-u',service,'-n',str(lines),'--no-pager']+(['--follow'] if follow else [])]


def test_failed_status_query_never_disables_timer(management,monkeypatch,capsys):
    def unavailable(command,**kwargs):
        assert command[:2]==['systemctl','show']
        return subprocess.CompletedProcess(command,1,'')
    monkeypatch.setattr(subprocess,'run',unavailable)
    monkeypatch.setattr(sys,'argv',['update.py','--disable-auto'])
    assert update.main()==1
    assert 'systemctl' in capsys.readouterr().err


@pytest.mark.parametrize('options',[
    ['--disable-auto','--enable-auto'],['--auto-status','--auto'],['--auto-logs','--full'],
    ['--follow'],['--lines','10'],['--auto-logs','--lines','0'],
])
def test_management_rejects_mixed_actions(monkeypatch,options):
    monkeypatch.setattr(sys,'argv',['update.py',*options])
    with pytest.raises(SystemExit) as exc:update.main()
    assert exc.value.code==2


@pytest.mark.skipif(sys.platform!='linux',reason='Linux directory flock')
def test_switch_blocks_mutations_and_defers_to_inflight_requests(tmp_path,monkeypatch):
    import fcntl
    from fastapi.testclient import TestClient
    from perfsage.workbench import app as application
    root=tmp_path/'live';root.mkdir();(root/'release.json').write_text('{}')
    monkeypatch.setattr(application,'__file__',str(root/'src/perfsage/workbench/app.py'))
    workspace=tmp_path/'data'
    with TestClient(application.create_app(workspace),base_url='http://127.0.0.1:8765') as client:
        monkeypatch.setattr(update,'wait_ready',lambda *a,**kw:client.get('/health').json())
        assert client.get('/health').json()['idle_update']=='ready'
        with update.idle_switch(workspace,'live'):
            assert client.get('/health').status_code==200
            response=client.post('/test')
            assert response.status_code==503 and response.json()['retryable']
        assert client.post('/test').status_code==404
        fd=os.open(workspace,os.O_RDONLY)
        try:
            fcntl.flock(fd,fcntl.LOCK_SH)
            with pytest.raises(update.UpdateDeferred),update.idle_switch(workspace,'live'):
                pytest.fail('stopped despite an in-flight request')
        finally:os.close(fd)
