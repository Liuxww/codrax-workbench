"""Update an existing systemd installation from local code; never pulls Git."""
import argparse
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import uuid
import json
import time
import urllib.request
import shlex
import re
import shutil
import tempfile
from contextlib import closing
from source_runtime import source_root, source_environment, source_unit, ensure_dependencies, command, retire_sources
from native_deployment import build_native
from online_update import config_digest,incompatible,publish_online,retire_online
from release_runtime import prepare_release,release_unit,launch_identity,verify_release,deployment_lock,native_environment

HERE=Path(__file__).resolve().parent
ACTIVE=('accepted','queued','ready','preparing','running','stopping')


def replace_registration(unit, expected):
    temporary=unit.with_name(unit.name+'.'+uuid.uuid4().hex+'.part')
    try:
        temporary.symlink_to(expected.resolve())
        os.replace(temporary,unit)
    finally:
        if temporary.is_symlink():temporary.unlink()


def ensure_project_registration(repo, unit=Path('/etc/systemd/system/perfsage.service'), check=None):
    """Repair an identical, project-owned unit copy; never adopt another install."""
    expected=repo/'runtime/config/perfsage.service'
    if unit.is_symlink() and unit.resolve()==expected.resolve():return None
    if not unit.is_file() or not expected.is_file():
        raise ValueError('Cannot identify this project service registration. Keep runtime in the original project directory; no service was stopped.')
    text=unit.read_text(encoding='utf-8')
    if text!=expected.read_text(encoding='utf-8'):
        raise ValueError('Registered service differs from this project runtime: '+str(unit.resolve())+
                         '. Preserve the original project location/configuration; legacy deployment requires migrate.py. No service was stopped.')
    commands=re.findall(r'^ExecStart=(.*)$',text,re.M)
    if len(commands)!=1:raise ValueError('Cannot verify service command; no registration changed.')
    args=shlex.split(commands[0])
    venv=repo/'runtime/venv';workspace=repo/'runtime/data'
    owned,owned_venv=launch_identity(text,repo,venv)
    source_unit(text,owned,owned_venv,workspace)
    def option(name):
        if args.count(name)!=1:raise ValueError('Cannot verify '+name+'; no registration changed.')
        index=args.index(name)
        if index+1>=len(args):raise ValueError('Missing '+name+' value.')
        return Path(args[index+1]).resolve()
    if (option('--workspace')!=workspace.resolve() or
            option('--deployment')!=(repo/'runtime/config/deployment.json').resolve() or 'serve' not in args):
        raise ValueError('Service does not use this project workspace/configuration; no registration changed.')
    if (check or active_jobs)(workspace/'service.sqlite'):
        raise ValueError('Active or queued tasks exist; wait for completion before updating.')
    # Keep an exact recoverable copy before replacing only the registration.
    backup=repo/'runtime/build/registration-backups'/('service-registration-'+uuid.uuid4().hex+'.service')
    backup.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    backup.write_text(text,encoding='utf-8');backup.chmod(0o600)
    replace_registration(unit,expected)
    print('Repaired project service registration. Original unit backup: '+str(backup),flush=True)
    return backup


def active_jobs(database):
    connection=sqlite3.connect(database.as_uri()+'?mode=ro',uri=True)
    try:
        return connection.execute('SELECT id,status FROM jobs WHERE status IN (%s)' %
                                  ','.join('?' for _ in ACTIVE),ACTIVE).fetchall()
    finally:connection.close()


def wait_ready(workspace,*,open_url=None,clock=time.monotonic,sleep=time.sleep,seconds=60,expected_release=None,expected_runtime=None,preparing_from=None):
    config=json.loads((workspace.parent/'config/deployment.json').read_text(encoding='utf-8-sig'))
    hosts=config.get('allowed_hosts',[])
    if not hosts:raise ValueError('Deployment allowed_hosts missing; cannot verify service health.')
    request=urllib.request.Request('http://127.0.0.1:8765/health',headers={'Host':hosts[0]})
    # Probe loopback directly, bypassing proxy environment settings.
    opener=open_url or urllib.request.build_opener(urllib.request.ProxyHandler({})).open
    started=clock()
    # The warmup budget applies only while the previous release still answers.
    deadline=started+(180 if preparing_from else seconds)
    while clock()<deadline:
        serving_old=False
        try:
            with opener(request,timeout=min(3,max(0.1,deadline-clock()))) as response:
                value=json.loads(response.read(1025))
            if (value.get('status')=='ok' and isinstance(value.get('release'),str) and value['release'] and
                    (expected_release is None or value['release']==expected_release) and
                    (expected_runtime is None or value.get('runtime_release')==expected_runtime)):return
            serving_old=value.get('status')=='ok' and value.get('runtime_release')==preparing_from
        except (OSError,ValueError,AttributeError):pass
        if preparing_from and not serving_old:
            preparing_from=None
            deadline=clock()+seconds
        sleep(min(1,max(0,deadline-clock())))
    if preparing_from:
        raise ValueError(f'Web preparation timed out after 180s for {expected_runtime}; {preparing_from} still serving.')
    raise ValueError(f'Backend did not become healthy within {seconds}s for {expected_runtime}; inspect runtime/logs/service.log (502 is not an update success).')


def perform(repo,*args,**kwargs):
    with deployment_lock(repo):return _perform(repo,*args,**kwargs)


def migrate_marker_statistics(repo,workspace,runner,env):
    """Snapshot the legacy default once; never replace existing learned data."""
    source=repo/'runtime/frame-marker-statistics.sqlite'
    target=workspace/'frame-marker-statistics.sqlite'
    if target.exists() or not source.is_file():return
    descriptor,name=tempfile.mkstemp(prefix='frame-marker-statistics-',suffix='.part',dir=workspace)
    os.close(descriptor);temporary=Path(name)
    try:
        with closing(sqlite3.connect(source.resolve().as_uri()+'?mode=ro',uri=True)) as src:
            with closing(sqlite3.connect(str(temporary))) as dst:src.backup(dst,pages=256)
        temporary.chmod(0o600)
        runner(['chown','perfsage:perfsage',temporary],env)
        try:os.link(temporary,target) # Atomic no-replace, including a late operator-created target.
        except FileExistsError:return
        print('Preserved legacy marker statistics: '+str(source)+' -> '+str(target),flush=True)
    except (OSError,sqlite3.Error) as error:
        raise ValueError('marker statistics migration failed: '+str(source)+' -> '+str(target)+': '+str(error)) from error
    finally:temporary.unlink(missing_ok=True)


def _perform(repo,stage,venv,workspace,backup_dir,runner,check=active_jobs,wheelhouse=None,ready=wait_ready,*,backup_enabled=True,initial=False,full=False):
    if (repo/'runtime').is_symlink():raise ValueError('runtime must be a real directory inside the project.')
    def active():return check(workspace/'service.sqlite') if (workspace/'service.sqlite').exists() else []
    unit=repo/'runtime/config/perfsage.service'
    if not unit.exists() and active():raise ValueError('Active or queued tasks exist; wait for completion before updating.')
    original=unit.read_text(encoding='utf8')
    config=repo/'runtime/config/deployment.json'
    def configuration():
        if not config.is_file():return None
        with config.open('rb') as stream:value=stream.read(65537)
        if len(value)>65536:raise ValueError('Deployment configuration exceeds 65536 bytes: '+str(config))
        return value
    original_config=configuration()
    old_root,old_venv=launch_identity(original,repo,venv)
    online=(not initial and not full and old_root.parent==repo/'runtime/releases'
            and (old_root/'deployment.sha256').is_file()
            and (old_root/'src/perfsage/workbench/online_release.py').is_file())
    if not online and active():raise ValueError('Active or queued tasks exist; wait for completion before updating.')
    if not (old_venv/'bin/python').is_file() or (not initial and not (workspace/'service.sqlite').is_file()):
        raise ValueError('Existing systemd installation required; this is not an initial installer.')
    stage.mkdir(parents=True,exist_ok=False,mode=0o700)
    temporary=stage/'tmp';temporary.mkdir(mode=0o700)
    env=source_environment(repo,dict(os.environ,TMPDIR=str(temporary),TMP=str(temporary),TEMP=str(temporary),PIP_CACHE_DIR=str(stage/'pip-cache')))
    if backup_enabled:
        runner(['sudo','-u','perfsage','test','-w',backup_dir],env)
    # Candidate dependencies, native build and nonempty acceptance all precede
    # service stop. The active generation is never modified during preparation.
    release,candidate_env=prepare_release(repo,stage,runner,wheelhouse,baseline_python=Path(sys.executable),
                                          backup_enabled=backup_enabled and not online)
    updated=release_unit(original,repo,venv,workspace,release)
    candidate_unit=stage/'perfsage.service';candidate_unit.write_text(updated,encoding='utf8')
    runner(['systemd-analyze','verify',candidate_unit],candidate_env)
    if online:
        verify_release(release)
        reason=incompatible(old_root,release)
        if config_digest(repo/'runtime')!=(release/'deployment.sha256').read_text():
            raise ValueError('Deployment configuration changed during preparation.')
        if not reason:
            if unit.read_text(encoding='utf8')!=original:raise ValueError('Service unit changed during preparation.')
            runner(['systemctl','is-active','perfsage'],env)
            (stage/'perfsage.service.before').write_text(original,encoding='utf8')
            shutil.copytree(repo/'runtime/config',stage/'config.before',symlinks=True)
            return publish_online(old_root,release,workspace,ready)
        print('Full update required: '+reason,flush=True)
        if backup_enabled:
            runner(['sudo','-u','perfsage','env',*[key+'='+value for key,value in native_environment(release).items()],
                    *command(release/'venv','--workspace',workspace,'check-deployment','--warn-stale-registrations',
                             '--check-full-backup','--deployment',config)],candidate_env)
    if active():raise ValueError('Tasks arrived during preparation; service was not stopped.')
    if unit.read_text(encoding='utf8')!=original:
        raise ValueError('Service unit changed during preparation; service was not stopped.')
    if configuration()!=original_config:
        raise ValueError('Deployment configuration changed during preparation; service was not stopped.')
    runner(['systemctl','stop','perfsage'],env)
    if active():raise ValueError('Tasks arrived before shutdown; service remains stopped. Resolve them before updating.')
    if old_root.parent==repo/'runtime/releases':
        retire_online(old_root,workspace/'service.sqlite')
    # Fail closed after stop: backup/install/build failure leaves the service stopped.
    # No old requests, profiles, nginx configuration or tool credentials change.
    service_tmp=workspace/'tmp'
    migrate_marker_statistics(repo,workspace,runner,env)
    if backup_enabled:
        runner(['sudo','-u','perfsage','env',*[key+'='+value for key,value in native_environment(release).items()],
            'TMPDIR='+str(service_tmp),'TMP='+str(service_tmp),'TEMP='+str(service_tmp),
            *command(release/'venv','--workspace',workspace,'backup',backup_dir/(stage.name+'.zip'),
                '--full','--omit-completed-work','--omit-raw-traces','--compression','stored','--progress')],candidate_env)
    else:
        message='Workspace data backup skipped (--no-backup). Configuration/native rollback copies remain in '+str(stage)
        print(message,flush=True)
        with (stage/'update.log').open('a',encoding='utf-8') as log:log.write(message+'\n')
    (stage/'perfsage.service.before').write_text(original,encoding='utf8')
    shutil.copytree(repo/'runtime/config',stage/'config.before',symlinks=True)
    def publish(text):
        pending=unit.with_name(unit.name+'.'+stage.name+'.part')
        try:
            pending.write_text(text,encoding='utf8');pending.chmod(0o644)
            os.replace(pending,unit)
        finally:
            if pending.exists():pending.unlink()
    def healthy(root):
        if ready is wait_ready:
            receipt=root/'interpreter.json'
            identity=json.loads(receipt.read_text(encoding='utf8')) if receipt.is_file() else {}
            ready(workspace,expected_release=identity.get('ui_release'),expected_runtime=identity.get('runtime_release'))
        else:ready(workspace)
    try:
        verify_release(release)
        if unit.read_text(encoding='utf8')!=original:
            raise ValueError('Service unit changed before switch; refusing to overwrite operator changes.')
        if configuration()!=original_config:
            raise ValueError('Deployment configuration changed before switch; service remains stopped.')
        # Schema-8 capacity census is a one-time, observable offline operation.
        # Finish it before starting the HTTP health deadline, rather than
        # increasing that deadline to hide a large workspace migration.
        if service_tmp.is_symlink():raise ValueError('Service temporary directory must not be a link.')
        runner(['sudo','-u','perfsage','mkdir','-p',service_tmp],candidate_env)
        runner(['sudo','-u','perfsage','env',*[key+'='+value for key,value in native_environment(release).items()],
                'TMPDIR='+str(service_tmp),'TMP='+str(service_tmp),'TEMP='+str(service_tmp),
                *command(release/'venv','--workspace',workspace,'doctor')],candidate_env)
        if unit.read_text(encoding='utf8')!=original:
            raise ValueError('Service unit changed during database migration; refusing to overwrite operator changes.')
        if configuration()!=original_config:
            raise ValueError('Deployment configuration changed during database migration; service remains stopped.')
        publish(updated)
        runner(['systemctl','daemon-reload'],env)
        runner(['systemctl','start','perfsage'],env)
        runner(['systemctl','is-active','perfsage'],env)
        healthy(release)
        # Earlier standalone transitions may have disabled the owned unit.
        # Enable only after a successful health check, not merely Type=simple.
        runner(['systemctl','enable','perfsage'],env)
    except Exception as failure:
        # Keep the original failure if stop, restore or restart also fails.
        try:
            runner(['systemctl','stop','perfsage'],env)
            if unit.read_text(encoding='utf8') not in (original,updated):
                raise ValueError('Service unit changed during switch; refusing to overwrite operator changes.')
            publish(original)
            runner(['systemctl','daemon-reload'],env)
            # A pre-migration mutable launch has no frozen Python/dependency
            # identity. Restore its unit, but retain the original stopped-state
            # failure contract; only a verified fixed release may auto-restart.
            if not initial and old_root!=repo:
                runner(['systemctl','start','perfsage'],env)
                runner(['systemctl','is-active','perfsage'],env)
                state=repo/'runtime/config'/('online-'+old_root.name)
                prior=old_root.parent/json.loads(state.read_text())['active'] if state.exists() else old_root
                healthy(prior)
            else:
                print('Rollback restored the prior unit; service remains stopped because no verified prior fixed release exists. '
                      'Retained stage: '+str(stage),file=sys.stderr,flush=True)
        except Exception as rollback_error:
            raise failure from rollback_error
        raise
    print('Updated. Backup: '+str(backup_dir/(stage.name+'.zip')) if backup_enabled else 'Updated. Workspace data backup skipped (--no-backup).')
    print('Check logs: sudo journalctl -u perfsage -n 100 --no-pager')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--full',action='store_true',help='Require a stopped update, including the normal backup policy')
    parser.add_argument('--build-dir',help='Retained build directory under project/runtime/build; default runtime/build/updates')
    parser.add_argument('--wheelhouse',help='Offline dependencies including build requirements')
    parser.add_argument('--no-backup',action='store_true',help='Skip workspace data ZIP backup; retain small configuration/native rollback copies')
    args=parser.parse_args()
    if sys.platform!='linux' or os.geteuid()!=0:
        parser.error('Run with sudo on the Linux systemd server.')
    if sys.version_info<(3,10):parser.error('Python 3.10 or newer required.')
    import grp
    import pwd
    try:repo=source_root(HERE)
    except ValueError as error:parser.error(str(error))
    repo=repo.resolve();runtime=repo/'runtime'
    root=Path(args.build_dir).expanduser().resolve() if args.build_dir else runtime/'build/updates'
    try:root.resolve().relative_to(runtime/'build')
    except ValueError:parser.error('Build directory must remain inside project/runtime/build, outside source and service data.')
    stage=root/('update-'+uuid.uuid4().hex)
    backup_dir=runtime/'backups'
    try:
        if not (runtime/'config/perfsage.service').is_file() or not (runtime/'data/service.sqlite').is_file():
            raise ValueError('Project runtime installation required. Legacy /etc and /var deployment must be migrated explicitly; no old files were changed.')
        unit=Path('/etc/systemd/system/perfsage.service')
        ensure_project_registration(repo,unit)
        wheelhouse=Path(args.wheelhouse).resolve() if args.wheelhouse else None
        if wheelhouse and not wheelhouse.is_dir():raise ValueError('Offline wheelhouse does not exist.')
        service_tmp=runtime/'data/tmp'
        if not args.no_backup:
            for directory in (backup_dir,service_tmp):
                if directory.is_symlink():raise ValueError('Service runtime directory must not be a link: '+str(directory))
                directory.mkdir(parents=True,exist_ok=True,mode=0o700)
                directory.chmod(0o700)
                os.chown(directory,pwd.getpwnam('perfsage').pw_uid,grp.getgrnam('perfsage').gr_gid)
        stopped=False
        def run(command,env):
            nonlocal stopped
            if list(map(str,command))==['systemctl','stop','perfsage']:stopped=True
            print('Step: '+' '.join(str(item) for item in command),flush=True)
            with (stage/'update.log').open('a',encoding='utf-8') as log:
                log.write('Step: '+' '.join(str(item) for item in command)+'\n')
                process=subprocess.Popen([str(item) for item in command],env=env,cwd=stage/'tmp',stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace')
                for line in process.stdout:
                    print(line,end='',flush=True);log.write(line);log.flush()
                if process.wait():raise subprocess.CalledProcessError(process.returncode,command)
        perform(repo,stage,runtime/'venv',runtime/'data',backup_dir,run,wheelhouse=wheelhouse,backup_enabled=not args.no_backup,full=args.full)
    except (OSError,ValueError,KeyError,sqlite3.Error,subprocess.CalledProcessError) as error:
        print('Update stopped: '+str(error)+'\nUpdate files: '+str(stage)+'\n'+
              ('Service stop/switch was attempted; inspect systemd status and the error before restarting.' if locals().get('stopped') else
               'No service was stopped by this update.'),file=sys.stderr)
        return 1
    return 0


if __name__=='__main__':sys.exit(main())
