"""One-command first installation or start of an existing Linux workbench."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import uuid

from render import render
from source_runtime import source_environment
from update import wait_ready,perform
from release_runtime import launch_identity
from native_deployment import build_native, NATIVE_CHECK

HERE = Path(__file__).resolve().parent


def run(command, **kwargs):
    print('Step: '+' '.join(map(str,command)),flush=True)
    return subprocess.run([str(item) for item in command], check=True, **kwargs)


def installed_state(venv, config, unit):
    markers = [venv.exists(), config.exists(), unit.exists()]
    if any(markers) and not all(markers):
        raise ValueError('Incomplete previous installation. Preserve data; repair the failed install stage before starting.')
    return all(markers)


def write_nginx(source, target):
    if target.exists():
        if target.read_bytes() != source.read_bytes():
            raise ValueError('Existing nginx configuration differs: ' + str(target) + '. Review it; no file was overwritten.')
        if target.is_symlink() and target.resolve()==source.resolve():return
        target.unlink();target.symlink_to(source.resolve())
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.symlink_to(source.resolve())


def start(args):
    if sys.platform != 'linux' or os.geteuid() != 0:
        raise ValueError('Run this command with sudo on the target Linux server.')
    if sys.version_info < (3, 10):
        raise ValueError('Python 3.10+ required.')
    if args.public_port==8765:
        raise ValueError('Public nginx port cannot be 8765 (reserved for the loopback backend); use 80 or another port such as 8080.')
    for name in ('python3', 'nginx', 'systemctl', 'sudo', 'bash', 'useradd', 'getent', 'install', 'nologin', 'realpath'):
        if not shutil.which(name):raise ValueError('Install prerequisite first: ' + name)
    project=Path(getattr(args,'project_root',None) or (HERE.parents[1] if (HERE.parents[1]/'pyproject.toml').is_file() else HERE)).resolve()
    runtime=project/'runtime'
    if runtime.is_symlink():raise ValueError('runtime must be a real directory inside the project.')
    venv = runtime/'venv'
    config = runtime/'config/deployment.json'
    unit = Path('/etc/systemd/system/perfsage.service')
    existing = installed_state(venv, config, unit)
    native_pending=runtime/'build/initial-native.pending'
    native_root=project
    if existing:
        native_root,_=launch_identity((runtime/'config/perfsage.service').read_text(encoding='utf8'),project,venv)
    needs_native = (not existing or native_pending.exists() or
        not (native_root/'build/libperfsage_vnext.so').is_file() or
        not (native_root/'build/libperfsage_vnext.so.build.json').is_file())
    if needs_native and not any(shutil.which(name) for name in ('clang++', 'g++')):
        raise ValueError('Install a C++17 compiler first: g++ or clang++ (Ubuntu/Debian: apt install build-essential).')
    wheelhouse = Path(args.wheelhouse).resolve() if args.wheelhouse else None
    if wheelhouse and not wheelhouse.is_dir():raise ValueError('Offline wheelhouse directory does not exist.')
    build_root=runtime/'build';build_root.mkdir(parents=True,exist_ok=True)
    build_tmp=build_root/'tmp';build_tmp.mkdir(exist_ok=True)
    os.environ.update(TMPDIR=str(build_tmp),TMP=str(build_tmp),TEMP=str(build_tmp),PIP_CACHE_DIR=str(build_root/'pip-cache'))
    env=source_environment(project)
    with tempfile.TemporaryDirectory(prefix='codrax-deploy-',dir=str(build_root)) as temporary:
        temporary = Path(temporary)
        generated = temporary/'generated'
        url = render(args.server_ip, args.public_port, generated, allow_company_ip=args.allow_company_ip,project_root=project)
        expected = json.loads((generated/'deployment.json').read_text())
        if existing:
            actual = json.loads(config.read_text())
            if actual['allowed_hosts'] != expected['allowed_hosts'] or actual['allowed_origins'] != expected['allowed_origins']:
                raise ValueError('Installed address differs. Existing deployment configuration was preserved; review it before changing IP/port.')
        else:
            native_pending.touch()
            command = ['bash', HERE/'install.sh', project, generated]
            if wheelhouse:command.append(wheelhouse)
            run(command)
        installed_unit=runtime/'config/perfsage.service'
        owned,owned_venv=launch_identity(installed_unit.read_text(encoding='utf8'),project,venv)
        needs_release=needs_native or owned==project
        if not needs_release:
            run(['sudo','-u','perfsage','env','PYTHONPATH='+str(owned/'src'),owned_venv/'bin/python',
                 owned/'deploy/workbench-linux/native_deployment.py','--runtime',owned/'build/libperfsage_vnext.so',owned])
        target = Path(args.nginx_conf_dir)/'perfsage.conf'
        write_nginx(runtime/'config/perfsage.nginx.conf', target)
        run(['nginx', '-t'])
        rendered = run(['nginx', '-T'], capture_output=True, text=True)
        if str(target) not in rendered.stdout + rendered.stderr:
            raise ValueError('Nginx does not include ' + str(target) + '; specify its real include directory with --nginx-conf-dir.')
        run(['systemctl', 'daemon-reload'])
        run(['systemctl', 'enable', '--now', 'nginx'])
        run(['systemctl', 'reload', 'nginx'])
        if needs_release:
            stage=build_root/'deployments'/('release-'+uuid.uuid4().hex)
            def release_run(command,environment):
                with (stage/'build.log').open('a',encoding='utf8') as log:
                    run(command,env=environment,cwd=stage/'tmp',stdout=log,stderr=subprocess.STDOUT)
            perform(project,stage,venv,runtime/'data',runtime/'backups',release_run,
                    wheelhouse=wheelhouse,ready=wait_ready,backup_enabled=False,full=True,initial=not existing or native_pending.exists())
            if native_pending.exists():native_pending.unlink()
            print('Website: '+url)
            return
        try:
            run(['systemctl', 'start', 'perfsage'])
            run(['systemctl', 'is-active', 'perfsage'])
            print('Checking loopback backend health…',flush=True)
            wait_ready(runtime/'data')
            run(['systemctl', 'enable', 'perfsage'])
        except (OSError,ValueError,subprocess.CalledProcessError):
            run(['systemctl','stop','perfsage'])
            raise
        print('Website: ' + url)
        print('Default login (no registration required): guest / guest123. Existing account changes are preserved.')
        print('Service log: '+str(runtime/'logs/service.log'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--server-ip', required=True)
    parser.add_argument('--public-port', type=int, default=80)
    parser.add_argument('--allow-company-ip', action='store_true')
    parser.add_argument('--project-root',help='Project root; runtime files stay under this directory')
    parser.add_argument('--wheelhouse', help='Offline Linux dependency and build-requirement wheels')
    parser.add_argument('--nginx-conf-dir', default='/etc/nginx/conf.d')
    args = parser.parse_args()
    try:start(args)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        print('Deployment stopped: ' + str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':sys.exit(main())
