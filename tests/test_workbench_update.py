import importlib.util
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import pytest
from source_deployment_fixture import source_project, service_unit
from native_deployment import NATIVE_CHECK
from source_deployment_fixture import native_candidate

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
def test_fixed_candidate_precedes_stop_and_failure_retains_old_runtime(tmp_path,failure,backup_enabled):
    from source_deployment_fixture import runtime_command
    if not backup_enabled and failure=='backup':failure=None
    source_project(tmp_path)
    venv=tmp_path/'venv';(venv/'bin').mkdir(parents=True);(venv/'bin/python').touch()
    workspace=tmp_path/'service';workspace.mkdir();(workspace/'service.sqlite').touch()
    unit=service_unit(tmp_path,venv,workspace);original=unit.read_text()
    target=tmp_path/'build/libperfsage_vnext.so';target.parent.mkdir();target.write_bytes(b'old library')
    stage=tmp_path/'update';calls=[];health=[]
    def run(args,env):
        values=list(map(str,args));calls.append(values)
        if failure=='install' and 'install' in values:raise subprocess.CalledProcessError(2,values)
        if failure=='backup' and 'backup' in values:raise subprocess.CalledProcessError(2,values)
        if failure=='load' and NATIVE_CHECK in values:raise subprocess.CalledProcessError(2,values)
        runtime_command(args,env)
        if 'perfsage.vnext.build_native' in values:
            if failure=='compile':raise subprocess.CalledProcessError(2,values)
            if failure!='missing_library':native_candidate(Path(env['PYTHONPATH']).parent,values[-1],b'new library')
    def ready(_):
        health.append(unit.read_text())
        if failure=='health' and len(health)==1:raise ValueError('unhealthy backend')
    if failure:
        with pytest.raises((ValueError,subprocess.CalledProcessError)):
            module.perform(tmp_path,stage,venv,workspace,tmp_path/'backups',run,check=lambda _:[],ready=ready,backup_enabled=backup_enabled,full=True)
        assert unit.read_text()==original
        if failure in ('install','compile','load','missing_library'):assert ['systemctl','stop','perfsage'] not in calls
    else:
        module.perform(tmp_path,stage,venv,workspace,tmp_path/'backups',run,check=lambda _:[],ready=ready,backup_enabled=backup_enabled,full=True)
        stop=calls.index(['systemctl','stop','perfsage'])
        assert next(i for i,v in enumerate(calls) if 'perfsage.vnext.build_native' in v)<stop
        assert (tmp_path/'runtime/releases/update/build/libperfsage_vnext.so').read_bytes()==b'new library'
        assert ('backup' in [x for row in calls for x in row])==backup_enabled
        assert calls[-1]==['systemctl','enable','perfsage']
        # sudo resets inherited PYTHONPATH: doctor must receive the frozen
        # release environment explicitly, just like backup and service launch.
        from release_runtime import native_environment
        doctor=next(row for row in calls if 'doctor' in row)
        assert doctor[:4]==['sudo','-u','perfsage','env']
        for key,value in native_environment(tmp_path/'runtime/releases/update').items():
            assert key+'='+value in doctor
    assert target.read_bytes()==b'old library'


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


@pytest.mark.parametrize('scenario,elapsed',[('ready',76),('stuck',180),('offline',135)])
def test_online_preparation_requires_healthy_previous_web(tmp_path,scenario,elapsed):
    import io,json
    workspace=tmp_path/'data';workspace.mkdir()
    config=tmp_path/'config';config.mkdir()
    (config/'deployment.json').write_text(json.dumps({'allowed_hosts':['7.1.2.3']}))
    now=[0]
    def sleep(seconds):now[0]+=seconds
    def open_url(request,timeout):
        if now[0]<75 or scenario=='stuck':
            return io.BytesIO(b'{"status":"ok","release":"same","runtime_release":"old"}')
        if now[0]==75 or scenario=='offline':raise OSError('connection refused')
        return io.BytesIO(b'{"status":"ok","release":"same","runtime_release":"new"}')
    def probe():
        module.wait_ready(workspace,open_url=open_url,clock=lambda:now[0],sleep=sleep,
                          expected_release='same',expected_runtime='new',preparing_from='old')
    if scenario=='ready':probe()
    else:
        message='preparation timed out' if scenario=='stuck' else 'healthy within 60s'
        with pytest.raises(ValueError,match=message):probe()
    assert now[0]==elapsed


@pytest.mark.parametrize('backup_enabled',[True,False])
def test_active_tasks_prevent_even_build(tmp_path,backup_enabled):
    venv=tmp_path/'venv';(venv/'bin').mkdir(parents=True);(venv/'bin/python').touch()
    workspace=tmp_path/'service';workspace.mkdir();(workspace/'service.sqlite').touch()
    with pytest.raises(ValueError,match='tasks exist'):
        module.perform(tmp_path,tmp_path/'stage',venv,workspace,tmp_path/'backups',lambda *args:pytest.fail('command executed'),check=lambda db:[('job','running')],backup_enabled=backup_enabled,full=True)


@pytest.mark.parametrize('breaking',[False,True])
def test_active_dispatcher_only_accepts_compatible_release(tmp_path,monkeypatch,breaking,capsys):
    source_project(tmp_path)
    runtime=tmp_path/'runtime'
    workspace=runtime/'data'
    workspace.mkdir(parents=True)
    (workspace/'service.sqlite').touch()
    anchor=runtime/'releases/update-a'
    candidate=runtime/'releases/update-b'
    for root in (anchor,candidate):
        (root/'venv/bin').mkdir(parents=True)
        (root/'venv/bin/python').touch()
        (root/'src/perfsage/workbench').mkdir(parents=True)
        (root/'src/perfsage/workbench/online_release.py').touch()
        (root/'deployment.sha256').write_text(module.config_digest(runtime))
    (runtime/'config').mkdir()
    (runtime/'config/perfsage.service').write_text('original')
    monkeypatch.setattr(module,'launch_identity',lambda *_:(anchor,anchor/'venv'))
    monkeypatch.setattr(module,'prepare_release',lambda *args,**kw:(candidate,{}))
    monkeypatch.setattr(module,'release_unit',lambda *_:'candidate')
    monkeypatch.setattr(module,'verify_release',lambda *_:None)
    monkeypatch.setattr(module,'incompatible',lambda *_:'storage.py' if breaking else None)
    switched=[]
    monkeypatch.setattr(module,'publish_online',lambda old,new,*_:switched.append((old,new)))
    calls=[]
    def update():
        module.perform(tmp_path,tmp_path/'stage',runtime/'venv',workspace,runtime/'backups',
                       lambda command,env:calls.append(command),check=lambda db:[] if breaking else [('busy','running')])
    if breaking:
        with pytest.raises(ValueError,match='storage.py'):update()
        assert not switched
    else:
        update()
        assert "热更新成功" in capsys.readouterr().out
        assert switched==[(anchor,candidate)]
    assert not any('stop' in cmd or 'backup' in cmd for cmd in calls)


def test_candidate_has_own_dependencies_and_keeps_operator_unit_options(tmp_path):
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
        from source_deployment_fixture import runtime_command
        runtime_command(args,env)
        if 'perfsage.vnext.build_native' in args:native_candidate(Path(env['PYTHONPATH']).parent,args[-1],b'new library')
    module.perform(tmp_path,tmp_path/'stage',venv,workspace,backup,
                   run,check=lambda db:[],ready=lambda path:None,full=True)
    assert any('install' in row for row in calls) # new generation owns its dependencies
    assert next(i for i,row in enumerate(calls) if 'compileall' in row) < calls.index(['systemctl','stop','perfsage'])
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
        from source_deployment_fixture import runtime_command
        runtime_command(command,env)
        if 'perfsage.vnext.build_native' in values:native_candidate(Path(env['PYTHONPATH']).parent,values[-1],b'new library')
        if 'wheel' in values:
            wheels=stage/'wheels';wheels.mkdir();(wheels/'perfsage-test.whl').touch()
    with pytest.raises(ValueError,match='Tasks arrived'):
        module.perform(tmp_path,stage,venv,workspace,tmp_path/'backups',run,check=check,backup_enabled=backup_enabled,full=True)
    assert not any('backup' in row or 'start' in row for row in calls)
    assert (['systemctl','stop','perfsage'] in calls)==(arrival==3)


@pytest.mark.parametrize('failure',[False,True])
def test_no_backup_cli_skips_backup_directory_and_passes_option(tmp_path,monkeypatch,capsys,failure):
    source_project(tmp_path)
    venv=tmp_path/'runtime/venv';(venv/'bin').mkdir(parents=True);(venv/'bin/python').touch()
    workspace=tmp_path/'runtime/data';workspace.mkdir();(workspace/'service.sqlite').touch()
    service_unit(tmp_path,venv,workspace)
    calls=[]
    monkeypatch.setattr(module.sys,'argv',['update.py','--no-backup'])
    monkeypatch.setattr(module.sys,'platform','linux')
    monkeypatch.setattr(module.sys,'version_info',(3,10,0,'final',0))
    monkeypatch.setattr(module.os,'geteuid',lambda:0,raising=False)
    monkeypatch.setitem(sys.modules,'pwd',SimpleNamespace(getpwnam=lambda _:pytest.fail('backup ownership lookup')))
    monkeypatch.setitem(sys.modules,'grp',SimpleNamespace(getgrnam=lambda _:pytest.fail('backup ownership lookup')))
    monkeypatch.setattr(module,'source_root',lambda _:tmp_path)
    monkeypatch.setattr(module,'ensure_project_registration',lambda *args:None)
    if failure:
        monkeypatch.setattr(module.sys,'argv',['update.py'])
        assert module.main()==1
        output=capsys.readouterr()
        assert '无法热更新' in output.err and '--full' in output.err
        assert '热更新成功' not in output.out
        assert not (tmp_path/'runtime/releases').exists()
        return
    monkeypatch.setattr(module,'perform',lambda *args,**kwargs:calls.append((args,kwargs)))
    assert module.main()==0
    assert len(calls)==1 and calls[0][1]['backup_enabled'] is False
    assert not (tmp_path/'runtime/backups').exists()
    assert not (workspace/'tmp').exists()


@pytest.mark.parametrize('change,blocked', [
    ('replay', None),
    ('lz4', None),
    ('dependencies', 'pyproject.toml'),
    ('python', 'pyproject.toml'),
    ('later_section', 'pyproject.toml'),
    ('worker', 'src/perfsage/workbench/worker.py'),
    ('reporting', 'src/perfsage/reporting.py'),
])
def test_online_packaging_changes_at_both_checks(tmp_path, change, blocked):
    from test_release_runtime import commands, installation
    project, *_ = installation(tmp_path)
    (tmp_path/'old').mkdir()
    (tmp_path/'new').mkdir()
    helpers = [project/'deploy/workbench-linux'/name for name in ('online_update.py', 'release_runtime.py')]
    for helper in helpers:
        helper.write_text('# previous updater')
    anchor, _ = module.prepare_release(project, tmp_path/'old', commands([]))
    for helper in helpers:
        helper.write_text('# updated updater')
    metadata = project/'pyproject.toml'
    text = metadata.read_text(encoding='utf8')
    entry = ('"share/perfsage/native/test" = ["native/test.c"]' if change == 'lz4'
             else '"static/test" = ["static/test.js"]')
    text = text.replace('[tool.setuptools.data-files]', '[tool.setuptools.data-files]\n' + entry)
    if change == 'dependencies':
        text = text.replace('jsonschema>=4', 'jsonschema>=5')
    if change == 'python':
        text = text.replace('requires-python = ">=3.8"', 'requires-python = ">=3.10"')
    if change == 'later_section':
        text += '\n[project.urls]\nHomepage = "https://example.org"\n'
    if change in ('worker', 'reporting'):
        (project/blocked).touch()
    metadata.write_text(text, encoding='utf8')
    calls = []
    if blocked:
        with pytest.raises(ValueError, match=blocked):
            module.prepare_release(project, tmp_path/'new', commands(calls), online_anchor=anchor)
        assert not calls
    else:
        candidate, _ = module.prepare_release(project, tmp_path/'new', commands(calls), online_anchor=anchor)
        assert module.incompatible(anchor, candidate) is None
        before = module.verify_release(anchor)['files']['pyproject.toml']
        assert module.verify_release(candidate)['files']['pyproject.toml'] != before


def test_online_frame_report_update_keeps_worker_generation(tmp_path):
    import json
    from perfsage.workbench.online_release import launch, worker_release
    from test_release_runtime import commands, installation

    project, *_ = installation(tmp_path)
    for stage in ('old', 'new', 'mixed'):
        (tmp_path/stage).mkdir()
    package = project/'src/perfsage'
    (package/'vnext').mkdir()
    files = [Path('report_html_projection.py')] + [
        Path('vnext')/name for name in ('ledger_overview.py', 'legacy_report_adapter.py',
            'operation_behavior_report.py', 'problem_overview.py', 'run_identity.py', 'version_summary.py')]
    for path in files:
        (package/path).write_text('# original')
    scheduler = package/'workbench/scheduler.py'
    scheduler.write_text('# original')
    anchor, _ = module.prepare_release(project, tmp_path/'old', commands([]))
    for path in files:
        (package/path).write_text('# updated')
    candidate, _ = module.prepare_release(project, tmp_path/'new', commands([]), online_anchor=anchor)
    assert module.incompatible(anchor, candidate) is None
    state = project/'runtime/config'/('online-'+anchor.name)
    state.write_text(json.dumps(dict(active=candidate.name)))
    for projection, expected in [({}, '# updated'), (dict(worker_release=anchor.name), '# original')]:
        _, env = launch(worker_release(anchor, projection))
        assert all((Path(env['PYTHONPATH'])/'perfsage'/path).read_text() == expected for path in files)

    scheduler.write_text('# changed')
    with pytest.raises(ValueError, match='scheduler.py'):
        module.prepare_release(project, tmp_path/'mixed', lambda *_: pytest.fail('build started'), online_anchor=anchor)


def test_online_probe_update_still_requires_candidate_acceptance(tmp_path):
    import json
    from test_release_runtime import commands, installation

    project, *_ = installation(tmp_path)
    for stage in ('old', 'new', 'failed'):
        (tmp_path/stage).mkdir()
    deploy = project/'deploy/workbench-linux'
    (deploy/'acceptance-sys.json').write_text('{}')
    anchor, _ = module.prepare_release(project, tmp_path/'old', commands([]))
    for name in ('release_probe.py', 'release_probe_service.py', 'acceptance-sys.json', 'native_deployment.py'):
        with (deploy/name).open('a') as stream:
            stream.write('\n')
    calls = []
    runner = commands(calls)
    candidate, _ = module.prepare_release(project, tmp_path/'new', runner, online_anchor=anchor)
    assert module.incompatible(anchor, candidate) is None
    assert any(str(candidate/'deploy/workbench-linux/release_probe.py') in args for args in calls)

    def incomplete_probe(args, env):
        runner(args, env)
        if any(str(arg).endswith('release_probe.py') for arg in args):
            receipt = Path(args[-1])/'acceptance.json'
            report = json.loads(receipt.read_text())
            report['scenarios'].pop()
            receipt.write_text(json.dumps(report))

    with pytest.raises(ValueError, match='scenario coverage'):
        module.prepare_release(project, tmp_path/'failed', incomplete_probe, online_anchor=anchor)


def test_online_markdown_keeps_prompts_with_the_worker_release(tmp_path):
    from perfsage.workbench.online_release import launch, worker_release
    from test_release_runtime import commands, installation
    import json

    project, *_ = installation(tmp_path)
    (tmp_path/'old').mkdir()
    (tmp_path/'new').mkdir()
    guide = Path('src/perfsage/vnext/guides/operation-comparison.md')
    (project/guide).parent.mkdir(parents=True)
    (project/guide).write_text('original')
    readme = project/'deploy/workbench-linux/README.md'
    readme.write_text('original')
    anchor, _ = module.prepare_release(project, tmp_path/'old', commands([]))
    readme.write_text('updated')
    (project/guide).write_text('updated')
    candidate, _ = module.prepare_release(project, tmp_path/'new', commands([]), online_anchor=anchor)
    assert module.incompatible(anchor, candidate) is None
    assert module.verify_release(candidate)['files'][guide.as_posix()] != module.verify_release(anchor)['files'][guide.as_posix()]
    state = project/'runtime/config'/('online-'+anchor.name)
    state.write_text(json.dumps(dict(active=candidate.name)))
    for projection, expected in [({}, 'updated'), (dict(worker_release=anchor.name), 'original')]:
        _, env = launch(worker_release(anchor, projection))
        assert (Path(env['PYTHONPATH']).parent/guide).read_text() == expected


def test_incompatible_source_exits_before_build(tmp_path):
    import json
    from release_runtime import inventory,snapshot
    source_project(tmp_path)
    anchor=tmp_path/'runtime/releases/old'
    snapshot(tmp_path,anchor)
    (anchor/'release.json').write_text(json.dumps({'files':inventory(anchor)}))
    (tmp_path/'src/perfsage/workbench/cli.py').write_text('# changed')
    with pytest.raises(ValueError,match='cli.py'):
        module.prepare_release(tmp_path,tmp_path/'stage',lambda *_:pytest.fail('build started'),online_anchor=anchor)


def test_root_update_help_exposes_no_backup():
    result=subprocess.run([sys.executable,str(SCRIPT.parents[2]/'update.py'),'--help'],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    assert '--no-backup' in result.stdout
    assert '--enable-auto' in result.stdout
