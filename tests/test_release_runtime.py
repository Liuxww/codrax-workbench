import json
from pathlib import Path
import subprocess
import sys

import pytest

import release_runtime as release
import update
from source_deployment_fixture import source_project,service_unit,native_candidate,runtime_command


def test_workbench_build_follows_git_and_stays_with_sealed_release(tmp_path):
    from datetime import datetime, timezone
    from perfsage.workbench.ui_assets import workbench_version
    project, *_ = installation(tmp_path)
    for stage in ('first','second'):
        (tmp_path/stage).mkdir()
    def git(*args):
        return subprocess.check_output(['git','-C',str(project),*args],text=True).strip()
    git('init','-q')
    git('add','src','native','static','templates','deploy','docs','pyproject.toml')
    git('-c','user.name=Test','-c','user.email=test@example.invalid','commit','-qm','first')
    day=datetime.now(timezone.utc).strftime('%Y%m%d')
    old,_=release.prepare_release(project,tmp_path/'first',commands([]))
    expected=dict(workbench='0.1.'+day,workbench_revision=git('rev-parse','HEAD'),
                  workbench_dirty=False,workbench_date_source='build')
    assert workbench_version(old)==expected
    web=project/'src/perfsage/workbench/web'
    web.mkdir()
    (web/'app.js').write_text('// new UI')
    assert workbench_version(project)['workbench_dirty']
    git('add','src')
    git('-c','user.name=Test','-c','user.email=test@example.invalid','commit','-qm','second')
    new,_=release.prepare_release(project,tmp_path/'second',commands([]),online_anchor=old)
    assert workbench_version(new)==dict(expected,workbench_revision=git('rev-parse','HEAD'))
    assert workbench_version(old)==expected
    assert workbench_version(new)!=expected


@pytest.mark.parametrize('previous_git', ['absent', 'unreadable', 'older'])
def test_extracted_source_zip_seals_archive_commit(tmp_path,monkeypatch,previous_git):
    import runpy
    import zipfile
    from datetime import datetime, timezone
    from perfsage.workbench.ui_assets import workbench_version

    root=Path(__file__).resolve().parents[1]
    checkout=tmp_path/'checkout'
    ui=Path('src/perfsage/workbench/ui_assets.py')
    (checkout/ui.parent).mkdir(parents=True)
    for path in (Path('.gitattributes'),ui):
        (checkout/path).write_bytes((root/path).read_bytes())
    def git(*args):
        return subprocess.check_output(['git','-C',str(checkout),*args],text=True).strip()
    git('init','-q')
    git('add','.')
    git('-c','user.name=Test','-c','user.email=test@example.invalid','commit','-qm','archive')
    revision=git('rev-parse','HEAD')
    archive=tmp_path/'source.zip'
    project,*_=installation(tmp_path)
    git('archive','--format=zip','--prefix='+project.name+'/','-o',str(archive),'HEAD')
    if previous_git=='unreadable':
        (project/'.git').mkdir()
    elif previous_git=='older':
        subprocess.run(['git','init','-q',str(project)],check=True)
        subprocess.run(['git','-C',str(project),'-c','user.name=Test','-c','user.email=test@example.invalid',
                        'commit','--allow-empty','-qm','old checkout'],check=True)
    with zipfile.ZipFile(archive) as source:
        assert source.comment.decode()==revision
        source.extractall(tmp_path)
    read_version=runpy.run_path(str(project/ui))['workbench_version']
    assert read_version(project)['workbench_revision']==revision
    # Run the updater from the extracted source, as on the server.
    monkeypatch.setattr(release,'__file__',str(project/'deploy/workbench-linux/release_runtime.py'))
    stage=tmp_path/'from-zip'
    stage.mkdir()
    deployed,_=release.prepare_release(project,stage,commands([]))
    day=datetime.now(timezone.utc).strftime('%Y%m%d')
    assert workbench_version(deployed)==dict(workbench='0.1.'+day,workbench_revision=revision,
                                             workbench_dirty=False,workbench_date_source='build')


def test_release_rejects_wrong_workbench_version(tmp_path):
    project, *_ = installation(tmp_path)
    (tmp_path/'wrong').mkdir()
    run=commands([])
    def wrong_version(args,env):
        run(args,env)
        if any(str(value).endswith('release_probe.py') for value in args):
            receipt=Path(args[-1])/'acceptance.json'
            data=json.loads(receipt.read_text())
            data['workbench_build']['workbench_revision']='b'*40
            receipt.write_text(json.dumps(data))
    with pytest.raises(ValueError,match='workbench version mismatch'):
        release.prepare_release(project,tmp_path/'wrong',wrong_version)


def test_update_overrides_stale_model_environment_for_service_and_children(tmp_path):
    import shlex
    project,venv,workspace,unit=installation(tmp_path)
    model=unit.parent/'model.env'
    model.write_text('PYTHONPATH=/old/src\nPERFSAGE_NATIVE_LIBRARY=/old/kernel.so\n'
                     'PERFSAGE_INTERVAL_LIBRARY=/old/interval.so\nPERFSAGE_DISABLE_NATIVE=1\n'
                     'MODEL_TOKEN=private-value\n')
    unit.write_text(unit.read_text()+'EnvironmentFile=-"'+model.as_posix()+'"\n[Install]\nWantedBy=multi-user.target\n')
    calls=[]
    update.perform(project,project/'runtime/build/v1',venv,workspace,project/'runtime/backups',commands(calls),
        check=lambda _:[],ready=lambda _:None,backup_enabled=False,full=True)
    candidate=project/'runtime/releases/v1'
    assert unit.read_text().index('native-runtime.env')<unit.read_text().index('[Install]')
    # EnvironmentFile values override Environment=, even when Environment= is
    # written later. Resolve files in systemd order, including the private file.
    environment={}
    for line in unit.read_text().splitlines():
        if line.startswith('EnvironmentFile='):
            path=Path(line.split('=',1)[1].lstrip('-'))
            for assignment in path.read_text().splitlines():
                name,value=assignment.split('=',1)
                environment[name]=shlex.split(value)[0]
    assert environment['PYTHONPATH']==(candidate/'src').as_posix()
    assert environment['PERFSAGE_NATIVE_LIBRARY']==(candidate/'build/libperfsage_vnext.so').as_posix()
    assert environment['PERFSAGE_INTERVAL_LIBRARY']==environment['PERFSAGE_NATIVE_LIBRARY']
    assert environment['PERFSAGE_DISABLE_NATIVE']=='0'
    assert environment['MODEL_TOKEN']=='private-value'
    probe=next(v for v in calls if any(x.endswith('release_probe.py') for x in v))
    assert 'PERFSAGE_NATIVE_LIBRARY='+environment['PERFSAGE_NATIVE_LIBRARY'] in probe
    # Repeated fixed-generation updates replace the managed file, while private
    # configuration remains byte-for-byte unchanged.
    original=model.read_bytes()
    update.perform(project,project/'runtime/build/v2',venv,workspace,project/'runtime/backups',commands([]),
        check=lambda _:[],ready=lambda _:None,backup_enabled=False,full=True)
    text=unit.read_text()
    assert text.count('native-runtime.env')==1
    assert (project/'runtime/releases/v2/native-runtime.env').as_posix() in text
    assert model.read_bytes()==original


def test_pinned_environment_supports_project_path_with_spaces(tmp_path):
    project,venv,workspace,unit=installation(tmp_path/'path with spaces')
    calls=[]
    update.perform(project,project/'runtime/build/v1',venv,workspace,project/'runtime/backups',commands(calls),
        check=lambda _:[],ready=lambda _:None,backup_enabled=False,full=True)
    import shlex
    candidate=project/'runtime/releases/v1'
    values={name:shlex.split(value)[0] for name,value in
        (line.split('=',1) for line in (candidate/'native-runtime.env').read_text().splitlines())}
    assert values==release.native_environment(candidate)
    assert 'EnvironmentFile='+(candidate/'native-runtime.env').as_posix()+'\n' in unit.read_text()


@pytest.mark.parametrize('compile_failure',[False,True])
def test_master_overlay_retires_removed_native_modules_before_compilation(tmp_path,compile_failure):
    project,venv,workspace,unit=installation(tmp_path)
    root=Path(__file__).resolve().parents[1]
    manifest=(root/'deploy/workbench-linux/retired-source.json').read_bytes()
    paths=[name for name in json.loads(manifest)['paths']
           if name.startswith('native/') and name.endswith(('.cpp','.h'))]
    assert 'native/unit_cross_frame_opportunities.cpp' in paths
    assert 'native/unit_oh_rs_frames.cpp' in paths
    assert 'native/unit_work_evidence.cpp' in paths
    assert 'native/unit_oh_frame_dependencies.cpp' in paths
    assert 'native/unit_oh_frame_dependencies.h' in paths
    for name in paths:
        path=project/name;path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(b'operator modified retired native source')
    (project/'deploy/workbench-linux/retired-source.json').write_bytes(manifest)
    trace=workspace/'private.sys';trace.write_bytes(b'private input')
    stage=project/'runtime/build/overlay-update'
    calls=[];run=commands(calls);compiled=[];original_unit=unit.read_bytes()
    def inspect(args,env):
        if 'perfsage.vnext.build_native' in list(map(str,args)):
            candidate=Path(env['PYTHONPATH']).parent
            assert all(not (candidate/name).exists() for name in paths)
            assert all((stage/'retired-source'/name).read_bytes()==b'operator modified retired native source'
                       for name in paths)
            assert all((project/name).exists() for name in paths)
            compiled.append(True)
            if compile_failure:raise RuntimeError('controlled compiler failure')
        run(args,env)
    if compile_failure:
        with pytest.raises(RuntimeError,match='controlled compiler failure'):
            update.perform(project,stage,venv,workspace,project/'runtime/backups',inspect,
                           check=lambda _:[],ready=lambda _:None,backup_enabled=False,full=True)
        assert ['systemctl','stop','perfsage'] not in calls
        assert unit.read_bytes()==original_unit
    else:
        update.perform(project,stage,venv,workspace,project/'runtime/backups',inspect,
                       check=lambda _:[],ready=lambda _:None,backup_enabled=False,full=True)
    assert compiled==[True]
    assert trace.read_bytes()==b'private input'


@pytest.mark.parametrize('compile_failure',[False,True])
def test_master_overlay_retires_every_deleted_runtime_file_and_preserves_installation(tmp_path,compile_failure):
    project,venv,workspace,unit=installation(tmp_path)
    root=Path(__file__).resolve().parents[1]
    paths=json.loads((root/'tests/fixtures/deployment/master_cleanup_removed_runtime.json').read_text('utf8'))['paths']
    for name in paths:
        path=project/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(('old '+name).encode())
    (project/'deploy/workbench-linux/retired-source.json').write_bytes(
        (root/'deploy/workbench-linux/retired-source.json').read_bytes())
    trace=workspace/'private.sys';trace.write_bytes(b'private trace')
    config=project/'runtime/config/model.env';config.write_bytes(b'PRIVATE_SETTING=preserve\n')
    original=unit.read_bytes();calls=[];run=commands(calls);stage=project/'runtime/build/master-overlay'
    def inspect(args,env):
        if 'perfsage.vnext.build_native' in list(map(str,args)):
            candidate=Path(env['PYTHONPATH']).parent
            assert all(not (candidate/name).exists() for name in paths)
            assert all((stage/'retired-source'/name).read_bytes()==('old '+name).encode() for name in paths
                       if (stage/'retired-source'/name).exists())
            if compile_failure:raise RuntimeError('controlled compiler failure')
        run(args,env)
    if compile_failure:
        with pytest.raises(RuntimeError,match='compiler failure'):
            update.perform(project,stage,venv,workspace,project/'runtime/backups',inspect,
                           check=lambda _:[],ready=lambda _:None,backup_enabled=False,full=True)
        assert ['systemctl','stop','perfsage'] not in calls
        assert unit.read_bytes()==original
    else:
        update.perform(project,stage,venv,workspace,project/'runtime/backups',inspect,
                       check=lambda _:[],ready=lambda _:None,backup_enabled=False,full=True)
    assert all((project/name).read_bytes()==('old '+name).encode() for name in paths)
    assert trace.read_bytes()==b'private trace'
    assert config.read_bytes()==b'PRIVATE_SETTING=preserve\n'


def test_release_manifest_protects_pinned_native_environment(tmp_path):
    project,venv,workspace,unit=installation(tmp_path)
    stage=project/'runtime/build/v1';stage.mkdir(parents=True);(stage/'tmp').mkdir()
    candidate,_=release.prepare_release(project,stage,commands([]))
    path=candidate/'native-runtime.env'
    assert path.is_file()
    path.chmod(0o644);path.write_text('PERFSAGE_NATIVE_LIBRARY=/old/kernel.so\n')
    with pytest.raises(ValueError,match='release files differ'):release.verify_release(candidate)


def installation(root):
    project=source_project(root/'project');venv=project/'runtime/venv'
    (venv/'bin').mkdir(parents=True);(venv/'bin/python').write_text('old interpreter')
    workspace=project/'runtime/data';workspace.mkdir();(workspace/'service.sqlite').touch()
    unit=service_unit(project,venv,workspace)
    return project,venv,workspace,unit


def commands(calls,failure=None):
    def run(args,env):
        values=list(map(str,args));calls.append(values)
        if failure and failure(values):raise OSError('controlled candidate failure')
        runtime_command(args,env)
        if 'perfsage.vnext.build_native' in values:
            root=Path(env['PYTHONPATH']).parent
            native_candidate(root,Path(values[-1]),b'candidate library')
    return run


def directory_link(path,target,monkeypatch):
    try:path.symlink_to(target,target_is_directory=True)
    except OSError as error:
        if getattr(error,'winerror',None)!=1314:raise
        # Windows CI may lack symlink privilege. Model only link classification;
        # the real directory traversal and file reads still run. Linux uses an
        # actual symlink, including the venv lib64 -> lib layout.
        path.mkdir()
        original=Path.is_symlink
        monkeypatch.setattr(Path,'is_symlink',lambda current:current==path or original(current))


@pytest.mark.parametrize('runtime_link',[False,True])
def test_update_excludes_legacy_deployment_runtime_before_scanning_links(tmp_path,monkeypatch,runtime_link):
    project,venv,workspace,unit=installation(tmp_path)
    legacy=project/'deploy/workbench-linux/runtime'
    data=tmp_path/'private-runtime' if runtime_link else legacy
    lib=data/'usermode/venv/lib';lib.mkdir(parents=True)
    link=lib.with_name('lib64');directory_link(link,'lib',monkeypatch)
    secret=data/'private.env';secret.write_text('private runtime data')
    if runtime_link:directory_link(legacy,data,monkeypatch)
    digest=release._digest
    def guard(path):
        if legacy in path.parents or data in path.parents:
            raise AssertionError('snapshot read private runtime: '+str(path))
        return digest(path)
    monkeypatch.setattr(release,'_digest',guard)
    calls=[]
    update.perform(project,project/'runtime/build/v1',venv,workspace,project/'runtime/backups',commands(calls),
        check=lambda _:[],ready=lambda _:None,backup_enabled=False,full=True)
    candidate=project/'runtime/releases/v1'
    assert not (candidate/'deploy/workbench-linux/runtime').exists()
    assert (candidate/'deploy/workbench-linux/release_probe.py').is_file()
    assert secret.read_text()=='private runtime data' and link.is_symlink()
    assert ['systemctl','start','perfsage'] in calls
    release.verify_release(candidate)


def test_source_snapshot_still_rejects_nonruntime_directory_links(tmp_path,monkeypatch):
    project=source_project(tmp_path/'project');outside=tmp_path/'outside';outside.mkdir()
    directory_link(project/'src/linked-package',outside,monkeypatch)
    with pytest.raises(ValueError,match='release directory link'):
        release.snapshot(project,tmp_path/'candidate')
    assert not (tmp_path/'candidate').exists()


@pytest.mark.parametrize('fault',['src/perfsage/workbench/cli.py','templates/report.html',
    'static/report.css','native/core.cpp','venv/bin/python','added.py','removed'])
def test_complete_release_manifest_rejects_resource_and_dependency_drift(tmp_path,fault):
    project,venv,workspace,unit=installation(tmp_path)
    stage=project/'runtime/build/v1';stage.mkdir(parents=True);(stage/'tmp').mkdir()
    candidate,env=release.prepare_release(project,stage,commands([]))
    release.verify_release(candidate)
    target=candidate/('static/report.css' if fault=='removed' else fault)
    if target.exists():target.chmod(0o644)
    if fault=='removed':target.unlink()
    else:target.write_bytes(b'changed')
    with pytest.raises(ValueError,match='release files differ'):release.verify_release(candidate)


@pytest.mark.parametrize('failure',['install','compile','probe','health','switch'])
def test_candidate_failure_preserves_old_pair_and_rolls_back_switched_unit(tmp_path,monkeypatch,failure):
    project,venv,workspace,unit=installation(tmp_path);original=unit.read_bytes();calls=[]
    old=project/'build/libperfsage_vnext.so';old.parent.mkdir();old.write_bytes(b'old library')
    def fails(values):
        return ((failure=='install' and 'install' in values) or
                (failure=='compile' and 'perfsage.vnext.build_native' in values) or
                (failure=='probe' and any(v.endswith('release_probe.py') for v in values)))
    runner=commands(calls,fails);health_calls=[]
    def ready(_):
        health_calls.append(unit.read_text())
        if failure=='health' and len(health_calls)==1:raise ValueError('candidate unhealthy')
    replace=update.os.replace
    def publish(a,b):
        if failure=='switch' and Path(b)==unit and '/releases/' in Path(a).read_text():raise OSError('switch failed')
        return replace(a,b)
    monkeypatch.setattr(update.os,'replace',publish)
    with pytest.raises((OSError,ValueError)):
        update.perform(project,project/'runtime/build/v1',venv,workspace,project/'runtime/backups',
            runner,check=lambda _:[],ready=ready,backup_enabled=False,full=True)
    assert unit.read_bytes()==original and old.read_bytes()==b'old library'
    if failure in ('install','compile','probe'):assert ['systemctl','stop','perfsage'] not in calls
    else:
        assert calls[-1]==['systemctl','daemon-reload'] # legacy launch remains stopped


def test_successful_update_runs_fixed_source_and_preserves_operator_paths(tmp_path):
    project,venv,workspace,unit=installation(tmp_path)
    unit.write_text(unit.read_text()+'ExecStartPre=/operator/check\nTimeoutStopSec=120s\n')
    calls=[];stage=project/'runtime/build/v1'
    update.perform(project,stage,venv,workspace,project/'runtime/backups',commands(calls),
        check=lambda _:[],ready=lambda _:None,backup_enabled=False,full=True)
    candidate=project/'runtime/releases/v1';text=unit.read_text()
    assert str(candidate/'venv/bin/python').replace('\\','/') in text
    assert str(workspace).replace('\\','/') in text
    assert 'ExecStartPre=/operator/check' in text and 'TimeoutStopSec=120s' in text
    import shlex
    gate=next(line.split('=',1)[1] for line in text.splitlines() if line.startswith('ExecStartPre=') and 'native_deployment.py' in line)
    arguments=shlex.split(gate)
    assert Path(arguments[0])==candidate/'venv/bin/python'
    assert Path(arguments[1])==candidate/'deploy/workbench-linux/native_deployment.py'
    assert arguments[2]=='--runtime' and Path(arguments[3])==candidate/'build/libperfsage_vnext.so'
    assert Path(arguments[4])==candidate
    assert calls.index(next(v for v in calls if any(x.endswith('release_probe.py') for x in v)))<calls.index(['systemctl','stop','perfsage'])
    creation=next(v for v in calls if '-m' in v and 'venv' in v)
    assert Path(creation[0])==Path(sys.executable)
    install=next(v for v in calls if 'install' in v)
    assert 'jsonschema>=4' in install and 'jsonschema==4.17.3' not in install
    assert release.launch_identity(text,project,venv)==(candidate,candidate/'venv')
    (project/'src/perfsage/workbench/cli.py').write_text('next mutable checkout')
    release.verify_release(candidate)
    assert (candidate/'src/perfsage/workbench/cli.py').read_text()=='# synthetic source\n'


def test_snapshot_missing_resources_or_source_links_is_rejected(tmp_path):
    project=source_project(tmp_path/'project');(project/'static/report.css').unlink()
    # Missing a complete required tree is an invalid candidate, never a partial copy.
    (project/'static').rmdir()
    with pytest.raises(ValueError,match='release source missing'):release.snapshot(project,tmp_path/'candidate')


def test_dependency_metadata_comes_from_snapshot_and_agent_setting_from_installation(tmp_path,monkeypatch):
    project,venv,workspace,unit=installation(tmp_path)
    config=project/'runtime/config/deployment.json'
    config.write_text(json.dumps({'agent_chat':{'enabled':True}}))
    metadata=project/'pyproject.toml'
    original=metadata.read_text(encoding='utf8')
    original=original.replace('[project.optional-dependencies]',
        '[project.optional-dependencies]\nagent = ["acceptance-agent==1.0"]') if '\nagent =' not in original else original
    metadata.write_text(original,encoding='utf8')
    expected=release.requirements(project)
    capture=release.snapshot
    def snapshot(*args):
        result=capture(*args)
        metadata.write_text(original.replace('jsonschema>=4','jsonschema>=999'),encoding='utf8')
        return result
    monkeypatch.setattr(release,'snapshot',snapshot)
    stage=project/'runtime/build/v1';stage.mkdir(parents=True);(stage/'tmp').mkdir()
    calls=[]
    release.prepare_release(project,stage,commands(calls))
    install=next(value for value in calls if 'install' in value)
    assert all(value in install for value in expected)
    assert not any(value.startswith('jsonschema>=999') for value in install)


def test_source_generation_must_not_change_during_copy(tmp_path,monkeypatch):
    project=source_project(tmp_path/'project');copy=release.shutil.copytree
    def change(source,destination,*args,**kwargs):
        result=copy(source,destination,*args,**kwargs)
        if Path(source)==project/'src':(project/'src/perfsage/workbench/cli.py').write_text('concurrent edit')
        return result
    monkeypatch.setattr(release.shutil,'copytree',change)
    with pytest.raises(ValueError,match='source changed during snapshot'):release.snapshot(project,tmp_path/'candidate')


def test_os_lock_rejects_simultaneous_update_and_releases_on_failure(tmp_path):
    with pytest.raises(ValueError):
        with release.deployment_lock(tmp_path):
            with pytest.raises(OSError):
                with release.deployment_lock(tmp_path):pytest.fail('second updater acquired the lock')
            raise ValueError('updater failed')
    with release.deployment_lock(tmp_path):pass


@pytest.mark.parametrize('reported,accepted',[('expected',True),('old',False)])
def test_health_requires_the_candidate_ui_identity(tmp_path,reported,accepted):
    import io
    config=tmp_path/'config';config.mkdir()
    (config/'deployment.json').write_text(json.dumps({'allowed_hosts':['testserver']}))
    now=[0]
    def sleep(seconds):now[0]+=seconds
    def response(*args,**kwargs):return io.BytesIO(json.dumps({'status':'ok','release':reported}).encode())
    kwargs=dict(open_url=response,clock=lambda:now[0],sleep=sleep,seconds=2,expected_release='expected')
    if accepted:update.wait_ready(tmp_path/'data',**kwargs)
    else:
        with pytest.raises(ValueError,match='did not become healthy'):update.wait_ready(tmp_path/'data',**kwargs)


def test_failed_rollback_retains_the_candidate_start_failure(tmp_path):
    project,venv,workspace,unit=installation(tmp_path);calls=[];run=commands(calls)
    primary=ValueError('candidate unhealthy')
    def runner(args,env):
        if list(map(str,args))==['systemctl','stop','perfsage'] and ['systemctl','start','perfsage'] in calls:
            raise OSError('rollback stop failed')
        run(args,env)
    def ready(_):raise primary
    with pytest.raises(ValueError) as caught:
        update.perform(project,project/'runtime/build/v1',venv,workspace,project/'runtime/backups',runner,
            check=lambda _:[],ready=ready,backup_enabled=False,full=True)
    assert caught.value is primary and isinstance(caught.value.__cause__,OSError)


def test_fixed_to_fixed_health_failure_restores_the_complete_previous_generation(tmp_path):
    project,venv,workspace,unit=installation(tmp_path)
    update.perform(project,project/'runtime/build/v1',venv,workspace,project/'runtime/backups',commands([]),
        check=lambda _:[],ready=lambda _:None,backup_enabled=False,full=True)
    original=unit.read_bytes();old=project/'runtime/releases/v1';files=release.inventory(old)
    (project/'static/report.css').write_text('next version')
    health=[];calls=[]
    def ready(_):
        health.append(unit.read_bytes())
        if len(health)==1:raise ValueError('new generation unhealthy')
    with pytest.raises(ValueError,match='new generation unhealthy'):
        update.perform(project,project/'runtime/build/v2',venv,workspace,project/'runtime/backups',commands(calls),
            check=lambda _:[],ready=ready,backup_enabled=False,full=True)
    assert unit.read_bytes()==original and health[-1]==original
    assert release.verify_release(old)['files']==files
    assert (old/'static/report.css').read_text()=='body{}'
    assert calls[-2:]==[['systemctl','start','perfsage'],['systemctl','is-active','perfsage']]
