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
from source_runtime import source_root, source_environment, source_unit, ensure_dependencies, command, retire_sources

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
    source_unit(text,repo,venv,workspace)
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


def wait_ready(workspace,*,open_url=None,clock=time.monotonic,sleep=time.sleep,seconds=60):
    config=json.loads((workspace.parent/'config/deployment.json').read_text(encoding='utf-8'))
    hosts=config.get('allowed_hosts',[])
    if not hosts:raise ValueError('Deployment allowed_hosts missing; cannot verify service health.')
    request=urllib.request.Request('http://127.0.0.1:8765/health',headers={'Host':hosts[0]})
    # Probe loopback directly, bypassing proxy environment settings.
    opener=open_url or urllib.request.build_opener(urllib.request.ProxyHandler({})).open
    deadline=clock()+seconds
    while clock()<deadline:
        try:
            with opener(request,timeout=min(3,max(0.1,deadline-clock()))) as response:
                value=json.loads(response.read(1025))
            if value.get('status')=='ok' and isinstance(value.get('release'),str) and value['release']:return
        except (OSError,ValueError,AttributeError):pass
        sleep(min(1,max(0,deadline-clock())))
    raise ValueError('Backend did not become healthy; inspect runtime/logs/service.log (502 is not an update success).')


def build_native(repo,stage,python,env,runner):
    """Compile and load-check before atomically replacing the service library."""
    library=stage/'libperfsage_vnext.so'
    runner([python,'-m','perfsage.vnext.build_native','--incremental',
            '--cache-dir',repo/'runtime/build/native-cache','--output',library],env)
    if not library.is_file():raise ValueError('Native compiler did not produce '+str(library))
    runner([python,'-c','import ctypes,sys; ctypes.CDLL(sys.argv[1])',library],env)
    target=repo/'build/libperfsage_vnext.so'
    if not target.parent.exists():
        target.parent.mkdir(parents=True)
        target.parent.chmod(0o755)
    if target.exists():shutil.copy2(target,stage/'libperfsage_vnext.so.before')
    library.chmod(0o644)
    os.replace(library,target)


def perform(repo,stage,venv,workspace,backup_dir,runner,check=active_jobs,wheelhouse=None,ready=wait_ready,*,backup_enabled=True):
    python=venv/'bin/python'
    if not python.is_file() or not (workspace/'service.sqlite').is_file():
        raise ValueError('Existing systemd installation required; this is not an initial installer.')
    if check(workspace/'service.sqlite'):raise ValueError('Active or queued tasks exist; wait for completion before updating.')
    stage.mkdir(parents=True,exist_ok=False,mode=0o700)
    temporary=stage/'tmp';temporary.mkdir(mode=0o700)
    env=source_environment(repo,dict(os.environ,TMPDIR=str(temporary),TMP=str(temporary),TEMP=str(temporary),PIP_CACHE_DIR=str(stage/'pip-cache')))
    unit=repo/'runtime/config/perfsage.service'
    original=unit.read_text(encoding='utf8')
    updated=source_unit(original,repo,venv,workspace)
    if check(workspace/'service.sqlite'):raise ValueError('Tasks arrived during preparation; service was not stopped.')
    runner(['systemctl','stop','perfsage'],env)
    if check(workspace/'service.sqlite'):raise ValueError('Tasks arrived before shutdown; service remains stopped. Resolve them before updating.')
    # Fail closed after stop: backup/install/build failure leaves the service stopped.
    # No old requests, profiles, nginx configuration or tool credentials change.
    service_tmp=workspace/'tmp'
    if backup_enabled:
        runner(['sudo','-u','perfsage','env','PYTHONPATH='+env['PYTHONPATH'],'TMPDIR='+str(service_tmp),'TMP='+str(service_tmp),'TEMP='+str(service_tmp),*command(venv,'--workspace',workspace,'backup',backup_dir/(stage.name+'.zip'),'--full','--omit-completed-work','--omit-raw-traces','--compression','stored','--progress')],env)
    else:
        message='Workspace data backup skipped (--no-backup). Configuration/native rollback copies remain in '+str(stage)
        print(message,flush=True)
        with (stage/'update.log').open('a',encoding='utf-8') as log:log.write(message+'\n')
    (stage/'perfsage.service.before').write_text(original,encoding='utf8')
    shutil.copytree(repo/'runtime/config',stage/'config.before',symlinks=True)
    retire_sources(repo,stage)
    ensure_dependencies(repo,venv,env,runner,wheelhouse)
    runner([python,'-c','import perfsage.workbench.cli'],env)
    build_native(repo,stage,python,env,runner)
    unit.write_text(updated,encoding='utf8')
    runner(['systemctl','daemon-reload'],env)
    try:
        runner(['systemctl','start','perfsage'],env)
        runner(['systemctl','is-active','perfsage'],env)
        ready(workspace)
        # Earlier standalone transitions may have disabled the owned unit.
        # Enable only after a successful health check, not merely Type=simple.
        runner(['systemctl','enable','perfsage'],env)
    except (OSError,ValueError,subprocess.CalledProcessError):
        runner(['systemctl','stop','perfsage'],env)
        raise
    print('Updated. Backup: '+str(backup_dir/(stage.name+'.zip')) if backup_enabled else 'Updated. Workspace data backup skipped (--no-backup).')
    print('Check logs: sudo journalctl -u perfsage -n 100 --no-pager')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build-dir',help='Directory inside project for retained builds; default runtime/build/updates')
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
    try:root.resolve().relative_to(repo)
    except ValueError:parser.error('Build directory must remain inside the project.')
    stage=root/('update-'+uuid.uuid4().hex)
    backup_dir=runtime/'backups'
    try:
        if not (runtime/'venv/bin/python').is_file() or not (runtime/'data/service.sqlite').is_file():
            raise ValueError('Project runtime installation required. Legacy /etc and /var deployment must be migrated explicitly; no old files were changed.')
        unit=Path('/etc/systemd/system/perfsage.service')
        ensure_project_registration(repo,unit)
        wheelhouse=Path(args.wheelhouse).resolve() if args.wheelhouse else None
        if wheelhouse and not wheelhouse.is_dir():raise ValueError('Offline wheelhouse does not exist.')
        if not args.no_backup and not backup_dir.exists():
            backup_dir.mkdir(mode=0o700)
            os.chown(backup_dir,pwd.getpwnam('perfsage').pw_uid,grp.getgrnam('perfsage').gr_gid)
        service_tmp=runtime/'data/tmp'
        if not args.no_backup and not service_tmp.exists():
            service_tmp.mkdir(mode=0o700)
            os.chown(service_tmp,pwd.getpwnam('perfsage').pw_uid,grp.getgrnam('perfsage').gr_gid)
        stopped=False
        def run(command,env):
            nonlocal stopped
            print('Step: '+' '.join(str(item) for item in command),flush=True)
            with (stage/'update.log').open('a',encoding='utf-8') as log:
                log.write('Step: '+' '.join(str(item) for item in command)+'\n')
                process=subprocess.Popen([str(item) for item in command],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace')
                for line in process.stdout:
                    print(line,end='',flush=True);log.write(line);log.flush()
                if process.wait():raise subprocess.CalledProcessError(process.returncode,command)
            if list(map(str,command))==['systemctl','stop','perfsage']:stopped=True
        perform(repo,stage,runtime/'venv',runtime/'data',backup_dir,run,wheelhouse=wheelhouse,backup_enabled=not args.no_backup)
    except (OSError,ValueError,KeyError,sqlite3.Error,subprocess.CalledProcessError) as error:
        print('Update stopped: '+str(error)+'\nUpdate files: '+str(stage)+'\n'+
              ('Service was stopped; inspect the error before restarting.' if locals().get('stopped') else
               'No service was stopped by this update.'),file=sys.stderr)
        return 1
    return 0


if __name__=='__main__':sys.exit(main())
