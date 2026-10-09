"""Project-local lifecycle, separate from source assembly and analysis policies."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import time
from urllib.parse import urlsplit
from urllib.request import build_opener, ProxyHandler, Request
import uuid

from render import deployment_config
from source_runtime import source_environment, ensure_dependencies, command


def save_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        temporary.write_text(json.dumps(value, indent=2)+'\n', encoding='utf8')
        temporary.chmod(0o600)
        os.replace(temporary,path)
    finally:
        if temporary.exists():temporary.unlink()


def active_jobs(database):
    if not Path(database).is_file():return 0
    with sqlite3.connect(Path(database).resolve().as_uri()+'?mode=ro',uri=True) as db:
        return db.execute("SELECT count(*) FROM jobs WHERE status IN ('accepted','queued','ready','preparing','running','stopping')").fetchone()[0]


def account_exists(workspace):
    database=Path(workspace)/'service.sqlite'
    if not database.is_file():return False
    with sqlite3.connect(database.resolve().as_uri()+'?mode=ro',uri=True) as db:
        return bool(db.execute('SELECT 1 FROM users LIMIT 1').fetchone())


def local_path(project, path):
    resolved=Path(path).resolve()
    try:resolved.relative_to(project.resolve())
    except ValueError:raise ValueError('Runtime path must stay inside the project: '+str(resolved))
    if resolved==project.resolve():raise ValueError('Runtime path cannot be the project root.')
    return resolved


def layout(project):
    runtime=local_path(project,project/'runtime')
    if (project/'runtime').is_symlink():raise ValueError('runtime must not be a symlink.')
    selected=runtime/'config/console.json'
    if selected.is_file():
        values=json.loads(selected.read_text(encoding='utf8'))
        return {key:local_path(project,values[key]) for key in ('workspace','venv','deployment')}
    # Preserve old project-local user-mode storage, without moving or copying it.
    candidates=[runtime/'data',runtime/'user-mode/service']
    existing=[path for path in candidates if (path/'service.sqlite').is_file()]
    if len(existing)>1:raise ValueError('Multiple existing workspaces; select the intended paths in runtime/config/console.json. No data was moved.')
    if existing and existing[0]==candidates[1]:
        return dict(workspace=local_path(project,existing[0]),venv=local_path(project,runtime/'user-mode/venv'),deployment=local_path(project,runtime/'user-mode/deployment.json'))
    return dict(workspace=local_path(project,runtime/'data'),venv=local_path(project,runtime/'venv'),deployment=local_path(project,runtime/'config/deployment.json'))


def configure(project, paths, args):
    path=paths['deployment']
    if path.is_file():
        config=json.loads(path.read_text(encoding='utf8'))
        origin=urlsplit(config['allowed_origins'][0])
        ip=origin.hostname;port=origin.port or 80
        if args.server_ip and args.server_ip!=ip:raise ValueError('Existing server IP differs; deployment.json was preserved.')
        if args.port is not None and args.port!=port:raise ValueError('Existing port differs; deployment.json was preserved.')
        if port==80:
            # The old address was an nginx proxy, not the Python listener.
            # Preserve every private/tool setting, change only the direct address.
            backup=project/'runtime/backups'/('deployment-before-direct-'+uuid.uuid4().hex+'.json')
            save_json(backup,config)
            port=8765
            config=dict(config,allowed_hosts=[ip+':'+str(port)],allowed_origins=['http://'+ip+':'+str(port)])
            save_json(path,config)
            print('旧代理端口80改为直接访问端口8765；原配置已备份: '+str(backup),flush=True)
    else:
        ip=args.server_ip or input('服务器 IPv4: ').strip()
        port=args.port if args.port is not None else int(input('端口 [8765]: ').strip() or '8765')
        if not 1024<=port<=65535:raise ValueError('Direct console requires port 1024..65535.')
        config=deployment_config(ip,port,allow_company_ip=args.allow_company_ip)
        save_json(path,config)
    if not 1024<=port<=65535:
        raise ValueError('Direct console requires port 1024..65535.')
    save_json(project/'runtime/config/console.json',{key:str(value) for key,value in paths.items()})
    return ip,port,config['allowed_hosts'][0]


def process_info(pid):
    try:
        fields=Path('/proc',str(pid),'stat').read_text().rpartition(')')[2].split()
        if fields[0]=='Z':return None
        return fields[19],Path('/proc',str(pid),'cmdline').read_bytes().decode().split('\0')
    except (OSError,IndexError,UnicodeError):return None


def owns_process(info, paths):
    if not info:return False
    args=info[1]
    if 'perfsage.workbench.cli' not in args and not any(Path(item).name=='perfsage-workbench' for item in args if item):return False
    if 'serve' not in args:return False
    try:
        executable=Path(args[0]).absolute()
        return executable in (paths['venv']/'bin/python',paths['venv']/'bin/python3',paths['venv']/'bin/perfsage-workbench') and Path(args[args.index('--workspace')+1]).resolve()==paths['workspace']
    except (ValueError,IndexError):return False


def recorded_process(record, paths):
    if not record.is_file():return None
    data=json.loads(record.read_text(encoding='utf8'))
    pid=int(data['pid'])
    if pid<=1:raise ValueError('Invalid process record; no process was stopped.')
    info=process_info(pid)
    if not info or info[0]!=data['start']:return None
    if not owns_process(info,paths):raise ValueError('Process record does not match this project; no process was stopped.')
    return pid,info[0]


def wait_stopped(pid,token,seconds=45):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        info=process_info(pid)
        if not info or info[0]!=token:return
        time.sleep(.2)
    raise ValueError('Process did not stop gracefully. No force kill was used; inspect runtime/logs/service.log.')


def stop_recorded(record,paths):
    owned=recorded_process(record,paths)
    if not owned:return False
    print('正在停止当前项目控制台…',flush=True)
    os.kill(owned[0],signal.SIGTERM)
    wait_stopped(*owned)
    record.unlink(missing_ok=True)
    return True


def detach_legacy(paths):
    """Only transition a live systemd process whose actual argv proves ownership."""
    if not shutil.which('systemctl'):return
    result=subprocess.run(['systemctl','show','perfsage.service','--property=MainPID','--value'],capture_output=True,text=True)
    if result.returncode:return
    try:pid=int(result.stdout.strip() or '0')
    except ValueError:return
    if pid<=1:return
    info=process_info(pid)
    if not owns_process(info,paths):
        # An unrelated service is not ours to change.
        print('检测到其他项目的 perfsage.service；保留该服务，不操作。',flush=True)
        return
    if active_jobs(paths['workspace']/'service.sqlite'):raise ValueError('Active tasks exist; wait for completion before switching the old service.')
    print('旧服务属于当前项目，正在停止并取消其自动启动（数据与配置保留）…',flush=True)
    subprocess.run(['systemctl','stop','perfsage.service'],check=True)
    wait_stopped(pid,info[0])
    subprocess.run(['systemctl','disable','perfsage.service'],check=True)
    if active_jobs(paths['workspace']/'service.sqlite'):raise ValueError('Tasks remain active after legacy stop; update deferred.')


def health(ip,port,host,seconds=60,process=None):
    opener=build_opener(ProxyHandler({}))
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        if process is not None and process.poll() is not None:raise ValueError('Console exited during startup; inspect runtime/logs/service.log.')
        try:
            request=Request('http://'+ip+':'+str(port)+'/health',headers={'Host':host})
            with opener.open(request,timeout=2) as response:
                if json.load(response).get('status')=='ok':return
        except (OSError,ValueError):pass
        time.sleep(.3)
    raise ValueError('Console health check timed out; inspect runtime/logs/service.log and listener configuration.')


def launch(project,paths,address,env):
    ip,port,host=address
    # Do not accept an unrelated application's health response as our startup.
    with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as probe:
        probe.bind((ip,port))
    record=project/'runtime/service-process.json'
    logfile=project/'runtime/logs/service.log';logfile.parent.mkdir(parents=True,exist_ok=True)
    argv=command(paths['venv'],'--workspace',paths['workspace'],'serve','--listen-ip',ip,'--port',port,'--deployment',paths['deployment'])
    with logfile.open('ab') as log:
        logfile.chmod(0o600)
        process=subprocess.Popen(argv,env=env,cwd=str(project),stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=True,close_fds=True)
    try:
        info=process_info(process.pid)
        if not info:raise ValueError('Cannot establish console process identity.')
        save_json(record,dict(pid=process.pid,start=info[0],workspace=str(paths['workspace'])))
        health(ip,port,host,process=process)
    except BaseException:
        if process.poll() is None:process.terminate();process.wait(timeout=45)
        if record.is_file():record.unlink()
        raise
    print('控制台已启动: http://'+host+'\n日志: '+str(logfile)+'\nPID: '+str(process.pid),flush=True)


@contextmanager
def lifecycle_lock(runtime):
    import fcntl
    runtime.mkdir(parents=True,exist_ok=True)
    with (runtime/'console.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError('Another start/update/stop is in progress.')
        try:yield
        finally:fcntl.flock(lock,fcntl.LOCK_UN)


def execute(action,project,args):
    paths=layout(project);record=project/'runtime/service-process.json'
    legacy_record=paths['workspace'].parent/'service-process.json'
    if not record.is_file() and legacy_record.is_file():record=legacy_record
    if action=='stop':
        if active_jobs(paths['workspace']/'service.sqlite'):raise ValueError('Active tasks exist; wait for completion before stopping.')
        stopped=stop_recorded(record,paths)
        if not stopped:print('当前项目没有运行中的独立控制台。',flush=True)
        return
    address=configure(project,paths,args)
    owned=recorded_process(record,paths)
    if action=='start' and owned:
        health(*address,seconds=5)
        print('控制台已在运行: http://'+address[2],flush=True);return
    if action=='update' and active_jobs(paths['workspace']/'service.sqlite'):raise ValueError('Active tasks exist; update deferred without stopping the console.')
    env=source_environment(project)
    temporary=project/'runtime/tmp';temporary.mkdir(parents=True,exist_ok=True)
    env.update(TMPDIR=str(temporary),TMP=str(temporary),TEMP=str(temporary),PIP_CACHE_DIR=str(project/'runtime/pip-cache'))
    def runner(argv,environment):subprocess.run(list(map(str,argv)),env=environment,cwd=str(project),check=True)
    detach_legacy(paths)
    if action=='update':
        stop_recorded(record,paths)
        if active_jobs(paths['workspace']/'service.sqlite'):raise ValueError('Tasks became active during stop; preserved data, update aborted.')
        if not account_exists(paths['workspace']):raise ValueError('No initialized console to update. Use python3 start.py first.')
        backup=project/'runtime/backups'/('console-'+time.strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]+'.zip')
        backup.parent.mkdir(parents=True,exist_ok=True)
        print('正在备份账号和任务数据: '+str(backup),flush=True)
        runner(command(paths['venv'],'--workspace',paths['workspace'],'backup',backup,'--full'),env)
        if backup.exists():backup.chmod(0o600)
        shutil.copy2(paths['deployment'],backup.with_suffix('.deployment.json'))
        backup.with_suffix('.deployment.json').chmod(0o600)
    print('正在检查项目内 Python 环境与依赖…',flush=True)
    ensure_dependencies(project,paths['venv'],env,runner,args.wheelhouse)
    if not account_exists(paths['workspace']):
        print('首次启动，请创建登录账号（密码不写入日志）。',flush=True)
        runner(command(paths['venv'],'--workspace',paths['workspace'],'init'),env)
    print('正在启动控制台并检查 HTTP 服务…',flush=True)
    launch(project,paths,address,env)


def main(action,project,argv=None):
    parser=argparse.ArgumentParser(description='Project-local console: no systemd/nginx installation required.')
    parser.add_argument('--server-ip');parser.add_argument('--port',type=int)
    parser.add_argument('--allow-company-ip',action='store_true')
    parser.add_argument('--wheelhouse',help='Optional offline dependency wheel directory')
    args=parser.parse_args(argv)
    try:
        if sys.platform!='linux' or sys.version_info<(3,10):raise ValueError('Linux and Python 3.10+ required; root and ordinary users are both supported.')
        project=Path(project).resolve()
        with lifecycle_lock(local_path(project,project/'runtime')):execute(action,project,args)
    except (ValueError,OSError,KeyError,sqlite3.Error,subprocess.SubprocessError) as error:
        print('控制台操作未完成: '+str(error),file=sys.stderr,flush=True);return 1
    return 0
