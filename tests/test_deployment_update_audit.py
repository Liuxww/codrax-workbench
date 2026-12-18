"""Failure scenarios across source, dependency, native and service generations."""
import io
import json
import os
from pathlib import Path
import shutil
import sys

import pytest

import release_runtime as release
import update
from source_runtime import source_environment,source_unit
from test_release_runtime import installation,commands


def test_dependency_metadata_supports_binary_extras_in_multiline_arrays(tmp_path):
    from source_runtime import requirements
    (tmp_path/'pyproject.toml').write_text(
        '[project]\ndependencies = ["jsonschema>=4"]\n'
        '[project.optional-dependencies]\nworkbench = [\n'
        '  "psycopg[binary]>=3.1,<4",\n  "psycopg2-binary>=2.9,<3",\n] # drivers\n',
        encoding='utf8')
    assert requirements(tmp_path)==['jsonschema>=4','psycopg[binary]>=3.1,<4','psycopg2-binary>=2.9,<3']


def test_default_deployment_installs_summary_dependencies_without_mcp(tmp_path):
    from packaging.requirements import Requirement
    from render import deployment_config
    from source_runtime import requirements

    project=Path(__file__).resolve().parents[1]
    deployment=tmp_path/'deployment.json'
    deployment.write_text(json.dumps(deployment_config('10.0.0.1',80)),encoding='utf8')
    selected={requirement.name:requirement for requirement in map(Requirement,requirements(project,deployment=deployment))}
    for name in ('langchain','langchain-openai'):
        assert selected[name].marker.evaluate({'python_version':'3.10'})
        assert not selected[name].marker.evaluate({'python_version':'3.8'})
    assert {'langchain-mcp-adapters','mcp'}.isdisjoint(selected)


def test_build_environment_removes_old_python_and_pip_destinations(tmp_path):
    project,_,_,_=installation(tmp_path)
    old=dict(PYTHONHOME='/old/python',PYTHONUSERBASE='/old/user',PYTHONPYCACHEPREFIX='/old/cache',
        VIRTUAL_ENV='/old/venv',PIP_TARGET='/old/target',PIP_PREFIX='/old/prefix',PIP_USER='1',
        PYTHONPATH='/old/src',PIP_INDEX_URL='https://company.example/simple',HOME='/operator')
    env=source_environment(project,old)
    for key in ('PYTHONHOME','PYTHONUSERBASE','PYTHONPYCACHEPREFIX','VIRTUAL_ENV','PIP_TARGET','PIP_PREFIX','PIP_USER'):
        assert key not in env
    assert env['PYTHONNOUSERSITE']=='1' and env['PYTHONDONTWRITEBYTECODE']=='1'
    assert env['PIP_INDEX_URL']==old['PIP_INDEX_URL'] and env['HOME']==old['HOME']


@pytest.mark.parametrize('residue',['src/perfsage.egg-info','src/perfsage-0.1.dist-info',
    'deploy/workbench-linux/.venv','deploy/workbench-linux/venv',
    'deploy/workbench-linux/build','deploy/workbench-linux/dist','native/build','native/CMakeFiles'])
def test_snapshot_never_hashes_or_copies_old_installation_residue(tmp_path,monkeypatch,residue):
    project,_,_,_=installation(tmp_path);old=project/residue;old.mkdir(parents=True)
    (old/'private-data').write_text('keep')
    digest=release._digest
    def guarded(path):
        if old in path.parents:raise AssertionError('read old environment: '+str(path))
        return digest(path)
    monkeypatch.setattr(release,'_digest',guarded)
    candidate=release.snapshot(project,tmp_path/'candidate')
    assert not (candidate/residue).exists()
    assert (old/'private-data').read_text()=='keep'


@pytest.mark.parametrize('name',['old.o','old.obj','old.dll','libold.so','libold.so.1','old.dll.build.json'])
def test_snapshot_excludes_old_native_artifacts_without_reading_or_removing_them(tmp_path,monkeypatch,name):
    project,_,_,_=installation(tmp_path);old=project/'native'/name;old.write_bytes(b'old build artifact')
    digest=release._digest
    def guarded(path):
        if path==old:raise AssertionError('hashed obsolete build artifact')
        return digest(path)
    monkeypatch.setattr(release,'_digest',guarded)
    candidate=release.snapshot(project,tmp_path/'candidate')
    assert not (candidate/'native'/name).exists()
    assert old.read_bytes()==b'old build artifact'


def test_candidate_dependencies_do_not_pin_obsolete_environment(tmp_path):
    project,venv,workspace,unit=installation(tmp_path);calls=[]
    update.perform(project,project/'runtime/build/v1',venv,workspace,project/'runtime/backups',commands(calls),
        check=lambda _:[],ready=lambda _:None,backup_enabled=False,full=True)
    install=next(row for row in calls if 'install' in row)
    assert 'jsonschema==4.17.3' not in install
    assert 'jsonschema>=4' in install
    assert 'psycopg[binary]>=3.1,<4' in install
    assert 'psycopg2-binary>=2.9,<3' in install
    create=next(row for row in calls if '-m' in row and 'venv' in row)
    assert Path(create[0])==Path(sys.executable)
    candidate=project/'runtime/releases/v1'
    assert (candidate/'requirements.lock').is_file()
    assert 'requirements.lock' in release.verify_release(candidate)['files']


def test_missing_service_temp_parent_is_owned_by_service_before_probe(tmp_path):
    project,venv,workspace,unit=installation(tmp_path);calls=[]
    update.perform(project,project/'runtime/build/v1',venv,workspace,project/'runtime/backups',commands(calls),
        check=lambda _:[],ready=lambda _:None,backup_enabled=False,full=True)
    probe=next(i for i,row in enumerate(calls) if any(v.endswith('release_probe.py') for v in row))
    owners=[row for row in calls[:probe] if row[:2]==['chown','perfsage:perfsage']]
    assert any(str(workspace/'tmp') in row[2:] for row in owners)


def test_fixed_update_does_not_require_retired_legacy_venv(tmp_path):
    project,venv,workspace,unit=installation(tmp_path)
    update.perform(project,project/'runtime/build/v1',venv,workspace,project/'runtime/backups',commands([]),
        check=lambda _:[],ready=lambda _:None,backup_enabled=False,full=True)
    assert venv.resolve().parent==project/'runtime'
    shutil.rmtree(venv)
    update.perform(project,project/'runtime/build/v2',venv,workspace,project/'runtime/backups',commands([]),
        check=lambda _:[],ready=lambda _:None,backup_enabled=False,full=True)
    assert '/releases/v2/' in unit.read_text()


def test_unit_conversion_keeps_other_assignments_on_pythonpath_line(tmp_path):
    project,venv,workspace,unit=installation(tmp_path)
    text=unit.read_text()+'Environment="MODEL_SETTING=keep this" "PYTHONPATH=/old/src"\n'
    converted=source_unit(text,project,venv,workspace)
    assert 'MODEL_SETTING=keep this' in converted
    assert source_unit(converted,project,venv,workspace)==converted
    unquoted=unit.read_text().replace('"'+venv.as_posix()+'/bin/perfsage-workbench"',venv.as_posix()+'/bin/python -m perfsage.workbench.cli')
    assert ' -m perfsage.workbench.cli ' in source_unit(unquoted,project,venv,workspace)


@pytest.mark.parametrize('runtime',['old-backend',None,'candidate'])
def test_health_rejects_old_backend_with_identical_ui(tmp_path,runtime):
    config=tmp_path/'config';config.mkdir()
    (config/'deployment.json').write_text(json.dumps({'allowed_hosts':['testserver']}))
    now=[0]
    def sleep(seconds):now[0]+=seconds
    def response(*args,**kwargs):
        return io.BytesIO(json.dumps(dict(status='ok',release='same-ui',runtime_release=runtime)).encode())
    options=dict(open_url=response,clock=lambda:now[0],sleep=sleep,seconds=1,
        expected_release='same-ui',expected_runtime='candidate')
    if runtime=='candidate':update.wait_ready(tmp_path/'data',**options)
    else:
        with pytest.raises(ValueError,match='did not become healthy'):update.wait_ready(tmp_path/'data',**options)


def test_service_unit_drift_during_build_does_not_stop_service(tmp_path):
    project,venv,workspace,unit=installation(tmp_path);calls=[];run=commands(calls)
    def runner(args,env):
        run(args,env)
        if any(str(v).endswith('release_probe.py') for v in args):
            unit.write_text(unit.read_text()+'# operator changed during build\n')
    with pytest.raises(ValueError,match='unit changed'):
        update.perform(project,project/'runtime/build/v1',venv,workspace,project/'runtime/backups',runner,
            check=lambda _:[],ready=lambda _:None,backup_enabled=False,full=True)
    assert ['systemctl','stop','perfsage'] not in calls
    assert '# operator changed during build' in unit.read_text()


def test_backup_command_does_not_initialize_or_migrate_database(tmp_path,monkeypatch):
    import sqlite3
    from zipfile import ZipFile
    from perfsage.workbench.storage import Store
    from perfsage.workbench.cli import main
    store=Store(tmp_path/'service').initialize()
    with sqlite3.connect(store.path) as db:db.execute('PRAGMA user_version=5')
    def no_migration(*args):raise AssertionError('backup must not migrate the database')
    monkeypatch.setattr(Store,'initialize',no_migration)
    destination=tmp_path/'before.zip'
    main(['--workspace',str(store.root),'backup',str(destination)])
    with sqlite3.connect(store.path) as db:assert db.execute('PRAGMA user_version').fetchone()[0]==5
    with ZipFile(destination) as archive:
        saved=tmp_path/'saved.sqlite';saved.write_bytes(archive.read('service.sqlite'))
    with sqlite3.connect(saved) as db:assert db.execute('PRAGMA user_version').fetchone()[0]==5


def test_health_reports_imported_source_generation_not_environment(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from perfsage.workbench import app as application
    root=tmp_path/'actually-imported';root.mkdir();(root/'release.json').write_text('{}')
    monkeypatch.setattr(application,'__file__',str(root/'src/perfsage/workbench/app.py'))
    monkeypatch.setenv('CODRAX_RUNTIME_RELEASE','wrong-environment')
    client=TestClient(application.create_app(tmp_path/'service'),base_url='http://127.0.0.1:8765')
    try:assert client.get('/health').json()['runtime_release']=='actually-imported'
    finally:
        client.close();client.app.state.result_archives.pool.shutdown(wait=True)


def test_release_includes_all_shipped_research_and_product_documents(tmp_path):
    from perfsage.workbench.research_knowledge import DOCUMENTS,PROJECT_DOCUMENTS
    required={name for name,_ in (*DOCUMENTS,*PROJECT_DOCUMENTS)}
    assert required.issubset(release.FILES)
    project,_,_,_=installation(tmp_path)
    candidate=release.snapshot(project,tmp_path/'candidate')
    assert all((candidate/name).is_file() for name in required)


@pytest.mark.parametrize('problem',['backup','layout','invalid'])
def test_workspace_preflight_fails_before_stop(tmp_path,problem):
    from perfsage.workbench.cli import main
    from perfsage.workbench.contracts import WorkbenchError
    from perfsage.workbench.storage import Store
    from test_workbench_deployment import config
    project,venv,workspace,unit=installation(tmp_path)
    store=Store(workspace).initialize()
    store.configure_storage({'results':str(tmp_path/'results')})
    if problem=='invalid':
        config(unit.parent,shared_directories=[dict(id='lab',label='lab',path='relative')])
    else:
        config(unit.parent,storage={'results':str(tmp_path/('new' if problem=='layout' else 'results'))})
    calls=[];run=commands(calls)
    def runner(args,env):
        if 'check-deployment' in args:
            main(list(map(str,args[args.index('--workspace'):])))
        run(args,env)
    reason={'layout':'storage layout changed','backup':'多盘存储','invalid':'invalid_shared_directories'}[problem]
    with pytest.raises((ValueError,WorkbenchError),match=reason):
        update.perform(project,project/'runtime/build/v1',venv,workspace,project/'runtime/backups',
                       runner,ready=lambda _:None,backup_enabled=problem=='backup',full=True)
    assert ['systemctl','stop','perfsage'] not in calls
    assert store.runtime_storage()['results']==str(tmp_path/'results')


def test_configuration_validation_failure_precedes_service_stop(tmp_path):
    import subprocess
    project,venv,workspace,unit=installation(tmp_path);calls=[];run=commands(calls)
    def runner(args,env):
        if 'check-deployment' in args:
            assert args[args.index('--workspace')+1]==workspace
            assert args[-1]==project/'runtime/config/deployment.json'
            raise subprocess.CalledProcessError(1,args)
        run(args,env)
    with pytest.raises(subprocess.CalledProcessError):
        update.perform(project,project/'runtime/build/v1',venv,workspace,project/'runtime/backups',runner,
            check=lambda _:[],ready=lambda _:None,backup_enabled=False,full=True)
    assert ['systemctl','stop','perfsage'] not in calls


@pytest.mark.parametrize('version',[3,4,5,9])
def test_preserved_legacy_backup_can_be_restored(tmp_path,version):
    import sqlite3
    from perfsage.workbench.storage import Store,SCHEMA_VERSION
    from perfsage.workbench.operations import backup,restore
    store=Store(tmp_path/'service').initialize()
    with sqlite3.connect(store.path) as db:
        if version<9:db.execute('DROP TABLE dataset_manifest_summaries')
        db.execute('DROP TABLE personal_skills')
        db.execute('DROP TABLE inquiry_methods')
        db.execute('PRAGMA user_version='+str(version))
    archive=tmp_path/'before.zip';backup(store,archive)
    clone=tmp_path/'restored';restore(archive,clone)
    with sqlite3.connect(clone/'service.sqlite') as db:
        assert db.execute('PRAGMA user_version').fetchone()[0]==SCHEMA_VERSION


def test_config_drift_during_build_does_not_stop_service(tmp_path):
    project,venv,workspace,unit=installation(tmp_path);calls=[];run=commands(calls)
    config=project/'runtime/config/deployment.json';config.write_text('{}')
    def runner(args,env):
        run(args,env)
        if any(str(v).endswith('release_probe.py') for v in args):config.write_text('{"agent_chat":{"enabled":true}}')
    with pytest.raises(ValueError,match='configuration changed'):
        update.perform(project,project/'runtime/build/v1',venv,workspace,project/'runtime/backups',runner,
            check=lambda _:[],ready=lambda _:None,backup_enabled=False,full=True)
    assert ['systemctl','stop','perfsage'] not in calls


def test_service_unit_drift_during_backup_is_not_overwritten(tmp_path):
    project,venv,workspace,unit=installation(tmp_path);calls=[];run=commands(calls)
    def runner(args,env):
        run(args,env)
        if 'backup' in list(map(str,args)):unit.write_text(unit.read_text()+'# late operator change\n')
    with pytest.raises(ValueError,match='unit changed'):
        update.perform(project,project/'runtime/build/v1',venv,workspace,project/'runtime/backups',runner,
            check=lambda _:[],ready=lambda _:None,full=True)
    assert '# late operator change' in unit.read_text()
    assert ['systemctl','start','perfsage'] not in calls


def test_systemd_unit_validation_precedes_service_stop(tmp_path):
    project,venv,workspace,unit=installation(tmp_path);calls=[];run=commands(calls)
    def runner(args,env):
        if str(args[0])=='systemd-analyze':raise ValueError('unit syntax rejected')
        run(args,env)
    with pytest.raises(ValueError,match='unit syntax rejected'):
        update.perform(project,project/'runtime/build/v1',venv,workspace,project/'runtime/backups',runner,
            check=lambda _:[],ready=lambda _:None,backup_enabled=False,full=True)
    assert ['systemctl','stop','perfsage'] not in calls


def test_unwritable_backup_destination_is_rejected_before_build_or_stop(tmp_path):
    project,venv,workspace,unit=installation(tmp_path);calls=[];run=commands(calls)
    def runner(args,env):
        if list(map(str,args[:5]))==['sudo','-u','perfsage','test','-w']:
            raise PermissionError('backup directory is not writable by service')
        run(args,env)
    with pytest.raises(PermissionError,match='backup directory'):
        update.perform(project,project/'runtime/build/v1',venv,workspace,project/'runtime/backups',runner,
            check=lambda _:[],ready=lambda _:None,full=True)
    assert not calls


@pytest.mark.parametrize('quote',['','"'])
def test_single_path_directives_use_literal_paths_on_systemd_249(tmp_path,quote):
    project,venv,workspace,unit=installation(tmp_path/'path with spaces');calls=[]
    model=(project/'runtime/config/model.env').as_posix()
    unit.write_text(unit.read_text()+f'EnvironmentFile=-{quote}{model}{quote}\n'
                    f'WorkingDirectory={quote}{workspace.as_posix()}{quote}\n')
    update.perform(project,project/'runtime/build/v1',venv,workspace,project/'runtime/backups',commands(calls),
        check=lambda _:[],ready=lambda _:None,backup_enabled=False,full=True)
    assert 'EnvironmentFile=-'+model+'\n' in unit.read_text()
    assert 'WorkingDirectory='+workspace.as_posix()+'\n' in unit.read_text()


def test_final_native_environment_follows_repeated_service_sections(tmp_path):
    project,venv,workspace,unit=installation(tmp_path)
    unit.write_text(unit.read_text()+'[Install]\nWantedBy=multi-user.target\n[Service]\nEnvironmentFile=-/late/operator.env\n')
    update.perform(project,project/'runtime/build/v1',venv,workspace,project/'runtime/backups',commands([]),
        check=lambda _:[],ready=lambda _:None,backup_enabled=False,full=True)
    text=unit.read_text()
    assert text.index('native-runtime.env')>text.index('EnvironmentFile=-/late/operator.env')


def test_offline_migration_precedes_service_health_deadline(tmp_path):
    project,venv,workspace,unit=installation(tmp_path);calls=[];run=commands(calls)
    update.perform(project,project/'runtime/build/v1',venv,workspace,project/'runtime/backups',run,
        check=lambda _:[],ready=lambda _:None,backup_enabled=False,full=True)
    tokens=[list(map(str,args)) for args in calls]
    doctor=next(i for i,args in enumerate(tokens) if 'doctor' in args)
    assert tokens.index(['systemctl','stop','perfsage'])<doctor<tokens.index(['systemctl','start','perfsage'])


@pytest.mark.parametrize('changed',['unit','config'])
def test_migration_drift_preserves_operator_changes_and_does_not_start_candidate(tmp_path,changed):
    project,venv,workspace,unit=installation(tmp_path);calls=[];run=commands(calls)
    config=project/'runtime/config/deployment.json';config.write_text('{}')
    def runner(args,env):
        run(args,env)
        if 'doctor' in list(map(str,args)):
            if changed=='unit':unit.write_text(unit.read_text()+'# operator migration edit\n')
            else:config.write_text('{"operator":true}')
    with pytest.raises(ValueError,match='migration'):
        update.perform(project,project/'runtime/build/v1',venv,workspace,project/'runtime/backups',runner,
            check=lambda _:[],ready=lambda _:None,backup_enabled=False,full=True)
    assert ['systemctl','start','perfsage'] not in calls
    assert ('operator migration edit' in unit.read_text()) if changed=='unit' else ('operator' in config.read_text())


@pytest.mark.parametrize('version',[0,999])
def test_backup_restore_still_rejects_unknown_schema(tmp_path,version):
    import sqlite3
    from perfsage.workbench.storage import Store
    from perfsage.workbench.operations import backup,restore
    from perfsage.workbench.contracts import WorkbenchError
    store=Store(tmp_path/'service').initialize()
    with sqlite3.connect(store.path) as db:db.execute('PRAGMA user_version='+str(version))
    archive=tmp_path/'before.zip';backup(store,archive)
    with pytest.raises(WorkbenchError,match='invalid_backup_database'):restore(archive,tmp_path/'restored')


def test_releases_parent_is_traversable_even_with_restrictive_umask(tmp_path,monkeypatch):
    project,venv,workspace,unit=installation(tmp_path);calls=[]
    original=Path.chmod
    def record(path,mode,*args,**kwargs):
        calls.append((path,mode));return original(path,mode,*args,**kwargs)
    monkeypatch.setattr(Path,'chmod',record)
    previous=os.umask(0o077)
    try:
        update.perform(project,project/'runtime/build/v1',venv,workspace,project/'runtime/backups',commands([]),
            check=lambda _:[],ready=lambda _:None,backup_enabled=False,full=True)
    finally:os.umask(previous)
    assert (project/'runtime/releases',0o755) in calls


def test_backup_requires_existing_database_without_creating_one(tmp_path,capsys):
    from perfsage.workbench.cli import main
    with pytest.raises(SystemExit) as error:
        main(['--workspace',str(tmp_path/'missing'),'backup',str(tmp_path/'before.zip')])
    assert error.value.code==2 and 'existing service.sqlite' in capsys.readouterr().err
    assert not (tmp_path/'missing').exists() and not (tmp_path/'before.zip').exists()


def test_oversized_deployment_configuration_fails_before_commands(tmp_path):
    project,venv,workspace,unit=installation(tmp_path);calls=[]
    (project/'runtime/config/deployment.json').write_bytes(b' '*65537)
    with pytest.raises(ValueError,match='exceeds 65536'):
        update.perform(project,project/'runtime/build/v1',venv,workspace,project/'runtime/backups',commands(calls),
            check=lambda _:[],ready=lambda _:None,backup_enabled=False,full=True)
    assert not calls


def test_health_accepts_deployment_config_saved_with_utf8_bom(tmp_path):
    config=tmp_path/'config';config.mkdir()
    (config/'deployment.json').write_text(json.dumps({'allowed_hosts':['testserver']}),encoding='utf-8-sig')
    response=lambda *args,**kwargs:io.BytesIO(b'{"status":"ok","release":"ui","runtime_release":"candidate"}')
    update.wait_ready(tmp_path/'data',open_url=response,expected_runtime='candidate')
