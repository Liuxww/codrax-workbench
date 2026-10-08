"""Update an existing systemd installation from local code; never pulls Git."""
import argparse
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import uuid

HERE=Path(__file__).resolve().parent
ACTIVE=('accepted','queued','ready','preparing','running','stopping')


def active_jobs(database):
    connection=sqlite3.connect(database.as_uri()+'?mode=ro',uri=True)
    try:
        return connection.execute('SELECT id,status FROM jobs WHERE status IN (%s)' %
                                  ','.join('?' for _ in ACTIVE),ACTIVE).fetchall()
    finally:connection.close()


def perform(repo,stage,venv,workspace,backup_dir,runner,check=active_jobs,wheelhouse=None):
    entry=venv/'bin/perfsage-workbench';python=venv/'bin/python'
    if not entry.is_file() or not (workspace/'service.sqlite').is_file():
        raise ValueError('Existing systemd installation required; this is not an initial installer.')
    if check(workspace/'service.sqlite'):raise ValueError('Active or queued tasks exist; wait for completion before updating.')
    stage.mkdir(parents=True,exist_ok=False,mode=0o700)
    temporary=stage/'tmp';temporary.mkdir(mode=0o700)
    env=dict(os.environ,TMPDIR=str(temporary),TMP=str(temporary),TEMP=str(temporary),PIP_CACHE_DIR=str(stage/'pip-cache'),PYTHONUTF8='1')
    options=['--no-index','--find-links',str(wheelhouse)] if wheelhouse else []
    build=stage/'build';wheels=stage/'wheels'
    runner([sys.executable,'-m','venv',build],env)
    runner([build/'bin/python','-m','pip','wheel',repo,'--no-deps','--wheel-dir',wheels,*options],env)
    packages=list(wheels.glob('perfsage-*.whl'))
    if len(packages)!=1:raise ValueError('Build must produce exactly one PerfSage wheel.')
    if check(workspace/'service.sqlite'):raise ValueError('Tasks arrived during build; service was not stopped.')
    runner(['systemctl','stop','perfsage'],env)
    if check(workspace/'service.sqlite'):raise ValueError('Tasks arrived before shutdown; service remains stopped. Resolve them before updating.')
    # Fail closed after stop: backup/install failure leaves the service stopped.
    # No old requests, profiles, nginx configuration or tool credentials change.
    service_tmp=workspace/'tmp'
    runner(['sudo','-u','perfsage','env','TMPDIR='+str(service_tmp),'TMP='+str(service_tmp),'TEMP='+str(service_tmp),entry,'--workspace',workspace,'backup',backup_dir/(stage.name+'.zip'),'--full'],env)
    runner([python,'-m','pip','install','--force-reinstall',str(packages[0])+'[workbench]',*options],env)
    runner(['systemctl','start','perfsage'],env)
    runner(['systemctl','is-active','perfsage'],env)
    print('Updated. Backup: '+str(backup_dir/(stage.name+'.zip')))
    print('Check logs: sudo journalctl -u perfsage -n 100 --no-pager')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build-dir',help='Directory inside project for retained builds; default runtime/build/updates')
    parser.add_argument('--wheelhouse',help='Offline dependencies including build requirements')
    args=parser.parse_args()
    if sys.platform!='linux' or os.geteuid()!=0:
        parser.error('Run with sudo on the Linux systemd server.')
    if sys.version_info<(3,10):parser.error('Python 3.10 or newer required.')
    import grp
    import pwd
    repo=HERE.parents[1]
    if not (repo/'pyproject.toml').is_file():parser.error('Run this script from a source checkout.')
    repo=repo.resolve();runtime=repo/'runtime'
    root=Path(args.build_dir).expanduser().resolve() if args.build_dir else runtime/'build/updates'
    try:root.resolve().relative_to(repo)
    except ValueError:parser.error('Build directory must remain inside the project.')
    stage=root/('update-'+uuid.uuid4().hex)
    backup_dir=runtime/'backups'
    try:
        if not (runtime/'venv/bin/perfsage-workbench').is_file() or not (runtime/'data/service.sqlite').is_file():
            raise ValueError('Project runtime installation required. Legacy /etc and /var deployment must be migrated explicitly; no old files were changed.')
        unit=Path('/etc/systemd/system/perfsage.service')
        if not unit.is_symlink() or unit.resolve()!=(runtime/'config/perfsage.service').resolve():
            raise ValueError('systemd service is not registered to this project runtime; no service was stopped.')
        wheelhouse=Path(args.wheelhouse).resolve() if args.wheelhouse else None
        if wheelhouse and not wheelhouse.is_dir():raise ValueError('Offline wheelhouse does not exist.')
        if not backup_dir.exists():
            backup_dir.mkdir(mode=0o700)
            os.chown(backup_dir,pwd.getpwnam('perfsage').pw_uid,grp.getgrnam('perfsage').gr_gid)
        service_tmp=runtime/'data/tmp'
        if not service_tmp.exists():
            service_tmp.mkdir(mode=0o700)
            os.chown(service_tmp,pwd.getpwnam('perfsage').pw_uid,grp.getgrnam('perfsage').gr_gid)
        def run(command,env):
            print('Step: '+' '.join(str(item) for item in command),flush=True)
            with (stage/'update.log').open('a',encoding='utf-8') as log:
                log.write('Step: '+' '.join(str(item) for item in command)+'\n')
                process=subprocess.Popen([str(item) for item in command],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace')
                for line in process.stdout:
                    print(line,end='',flush=True);log.write(line);log.flush()
                if process.wait():raise subprocess.CalledProcessError(process.returncode,command)
        perform(repo,stage,runtime/'venv',runtime/'data',backup_dir,run,wheelhouse=wheelhouse)
    except (OSError,ValueError,KeyError,sqlite3.Error,subprocess.CalledProcessError) as error:
        print('Update stopped: '+str(error)+'\nBuild files: '+str(stage)+'\nAfter a stop-stage failure, service remains stopped; inspect the error before restarting.',file=sys.stderr)
        return 1
    return 0


if __name__=='__main__':sys.exit(main())
