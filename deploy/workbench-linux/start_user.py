"""Run the portal and personal Codrax as the current Linux user, without sudo."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import signal
import time
import uuid
from render import render

HERE=Path(__file__).resolve().parent


def run(command,env):
    subprocess.run([str(item) for item in command],env=env,check=True)


def account_exists(workspace):
    database=workspace/'service.sqlite'
    if not database.is_file():return False
    connection=sqlite3.connect(database.as_uri()+'?mode=ro',uri=True)
    try:return bool(connection.execute('SELECT count(*) FROM users').fetchone()[0])
    finally:connection.close()


def same_address(existing,generated):
    if any(existing.get(key)!=generated[key] for key in ('allowed_hosts','allowed_origins','secure_cookies')):
        raise ValueError('Existing deployment address differs. Review the saved configuration; it was not overwritten.')


def process_token(pid):
    try:return (Path('/proc')/str(pid)/'stat').read_text().rpartition(')')[2].split()[19]
    except (OSError,IndexError,AttributeError):return None


def launch_background(command,env,directory):
    log=directory/'service.log';record=directory/'service-process.json'
    if record.exists():
        old=json.loads(record.read_text())
        if old.get('start') and process_token(old['pid'])==old['start']:
            raise ValueError('Background service already running; stop it explicitly before restarting.')
    with log.open('ab') as stream:
        log.chmod(0o600)
        process=subprocess.Popen(command,env=env,stdin=subprocess.DEVNULL,stdout=stream,stderr=subprocess.STDOUT,
                                 start_new_session=True,close_fds=True)
    token=process_token(process.pid)
    for _ in range(20):
        if process.poll() is not None:raise ValueError('Service exited during startup; inspect '+str(log))
        time.sleep(0.15)
    if not token:
        process.terminate()
        raise ValueError('Could not record background process identity; service was stopped.')
    try:
        temporary=directory/'service-process.json.part'
        temporary.write_text(json.dumps({'pid':process.pid,'start':token,'workspace':str(directory/'service')}))
        temporary.chmod(0o600);temporary.replace(record)
    except OSError:
        process.terminate()
        raise
    print('Background process: '+str(process.pid)+'\nLog: '+str(log),flush=True)


def stop_background(directory):
    directory=Path(directory).expanduser().resolve()
    record=directory/'service-process.json'
    if not record.is_file():raise ValueError('No recorded background service in this data directory.')
    value=json.loads(record.read_text());pid=value['pid']
    if type(pid) is not int or pid<=1 or not value.get('start') or process_token(pid)!=value['start']:
        raise ValueError('Recorded service is no longer running; no process was signalled.')
    expected=str(directory/'service')
    arguments=(Path('/proc')/str(pid)/'cmdline').read_bytes().decode().split('\0')
    if value.get('workspace')!=expected or '--workspace' not in arguments or arguments[arguments.index('--workspace')+1]!=expected:
        raise ValueError('Recorded process does not match the workspace; no process was signalled.')
    os.kill(pid,signal.SIGTERM)
    print('Stop requested; inspect service.log for shutdown completion.')


def start(args):
    if sys.platform!='linux' or os.geteuid()==0:
        raise ValueError('Run with your ordinary Linux account, without sudo/root.')
    if sys.version_info<(3,10):raise ValueError('Python 3.10+ with venv/pip required.')
    if not 1024<=args.port<=65535:raise ValueError('Use an unprivileged port between 1024 and 65535.')
    executable=Path(args.codrax).expanduser().resolve()
    if not executable.is_file() or not os.access(executable,os.X_OK):
        raise ValueError('Codrax is missing or not executable by your account.')
    cwd=Path(args.codrax_cwd).expanduser().resolve() if args.codrax_cwd else None
    if cwd and not cwd.is_dir():raise ValueError('Codrax working directory does not exist.')
    directory=Path(args.data_dir).expanduser().resolve()
    directory.mkdir(parents=True,exist_ok=True,mode=0o700)
    temporary=directory/'tmp';temporary.mkdir(exist_ok=True,mode=0o700)
    stage=directory/'deployment-runs'/uuid.uuid4().hex
    stage.mkdir(parents=True,mode=0o700)
    env=dict(os.environ,TMPDIR=str(temporary),TMP=str(temporary),TEMP=str(temporary),PYTHONUTF8='1')
    url=render(args.server_ip,args.port,stage/'generated',allow_company_ip=args.allow_company_ip)
    generated=stage/'generated/deployment.json';config=directory/'deployment.json'
    if config.exists():same_address(json.loads(config.read_text()),json.loads(generated.read_text()))
    else:shutil.copyfile(generated,config);config.chmod(0o600)
    venv=directory/'venv';python=venv/'bin/python';entry=venv/'bin/perfsage-workbench'
    if not entry.exists():
        if not python.exists():run([sys.executable,'-m','venv',venv],env)
        pip_options=[]
        if args.wheelhouse:
            wheelhouse=Path(args.wheelhouse).expanduser().resolve()
            if not wheelhouse.is_dir():raise ValueError('Offline wheelhouse directory does not exist.')
            pip_options=['--no-index','--find-links',str(wheelhouse)]
        wheels=list(HERE.glob('perfsage-*.whl'))
        if not wheels:
            repo=HERE.parents[1]
            if not (repo/'pyproject.toml').is_file():raise ValueError('No source checkout or prebuilt wheel found.')
            wheels_dir=stage/'wheels'
            run([python,'-m','pip','wheel',repo,'--no-deps','--wheel-dir',wheels_dir,*pip_options],env)
            wheels=list(wheels_dir.glob('perfsage-*.whl'))
        if len(wheels)!=1:raise ValueError('Exactly one PerfSage wheel required.')
        run([python,'-m','pip','install',str(wheels[0])+'[workbench]',*pip_options],env)
    workspace=directory/'service'
    if not account_exists(workspace):
        print('Set your website login account; password is not echoed.',flush=True)
        run([entry,'--workspace',workspace,'init'],env)
    command=[str(entry),'--workspace',str(workspace),'serve','--port',str(args.port),
             '--listen-ip',args.server_ip,'--deployment',str(config),'--codrax-executable',str(executable)]
    if cwd:command+=['--codrax-cwd',str(cwd)]
    print('Website: '+url+'\nData and temporary files: '+str(directory),flush=True)
    if args.background:
        launch_background(command,env,directory)
        return
    print('Foreground service; Ctrl+C stops it.',flush=True)
    # Keep the caller's UID, HOME, credentials and environment. No binary copying.
    os.execve(str(entry),command,env)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--server-ip')
    parser.add_argument('--port',type=int,default=8765)
    parser.add_argument('--allow-company-ip',action='store_true')
    parser.add_argument('--codrax')
    parser.add_argument('--codrax-cwd')
    parser.add_argument('--data-dir',required=True,help='Persistent directory on a disk accessible to your user')
    parser.add_argument('--wheelhouse')
    parser.add_argument('--background',action='store_true',help='Detach after interactive setup; logs remain in the data directory')
    parser.add_argument('--stop',action='store_true',help='Request graceful stop of the recorded background service')
    args=parser.parse_args()
    try:
        if args.stop:stop_background(args.data_dir)
        else:
            if not args.server_ip or not args.codrax:parser.error('--server-ip and --codrax are required for startup')
            start(args)
    except (OSError,ValueError,sqlite3.Error,subprocess.CalledProcessError) as error:
        print('Start stopped: '+str(error)+'\nBuild artifacts remain under the selected data directory.',file=sys.stderr)
        return 1
    return 0


if __name__=='__main__':sys.exit(main())
