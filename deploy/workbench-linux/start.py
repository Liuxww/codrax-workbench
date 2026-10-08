"""One-command first installation or start of an existing Linux workbench."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from render import render

HERE = Path(__file__).resolve().parent


def run(command, **kwargs):
    return subprocess.run([str(item) for item in command], check=True, **kwargs)


def installed_state(venv, config, unit):
    markers = [venv.exists(), config.exists(), unit.exists()]
    if any(markers) and not all(markers):
        raise ValueError('Incomplete previous installation. Preserve data; repair the failed install stage before starting.')
    return all(markers)


def digest(path):
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''):value.update(block)
    return value.digest()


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
    for name in ('python3', 'nginx', 'systemctl', 'sudo', 'bash', 'useradd', 'getent', 'install', 'nologin', 'realpath'):
        if not shutil.which(name):raise ValueError('Install prerequisite first: ' + name)
    project=Path(getattr(args,'project_root',None) or (HERE.parents[1] if (HERE.parents[1]/'pyproject.toml').is_file() else HERE)).resolve()
    runtime=project/'runtime'
    if runtime.is_symlink():raise ValueError('runtime must be a real directory inside the project.')
    venv = runtime/'venv'
    config = runtime/'config/deployment.json'
    unit = Path('/etc/systemd/system/perfsage.service')
    existing = installed_state(venv, config, unit)
    wheelhouse = Path(args.wheelhouse).resolve() if args.wheelhouse else None
    if wheelhouse and not wheelhouse.is_dir():raise ValueError('Offline wheelhouse directory does not exist.')
    pip_options = ['--no-index', '--find-links', str(wheelhouse)] if wheelhouse else []
    binary = runtime/'tools/codrax'
    if args.codrax:
        source = Path(args.codrax).resolve()
        if not source.is_file():raise ValueError('Codrax executable does not exist: ' + str(source))
        if binary.exists() and source != binary.resolve() and digest(source) != digest(binary):
            raise ValueError('Codrax already installed with different contents. Update it explicitly while analysis is stopped.')
    else:
        source = binary if binary.is_file() else None
        if source is None:raise ValueError('Provide your Linux executable with --codrax /absolute/path/codrax.')
    build_root=runtime/'build';build_root.mkdir(parents=True,exist_ok=True)
    build_tmp=build_root/'tmp';build_tmp.mkdir(exist_ok=True)
    os.environ.update(TMPDIR=str(build_tmp),TMP=str(build_tmp),TEMP=str(build_tmp),PIP_CACHE_DIR=str(build_root/'pip-cache'))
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
            # Supports a Git checkout or a prebuilt release bundle.
            wheels = list(HERE.glob('perfsage-*.whl'))
            if not wheels:
                repo = HERE.parents[1]
                if not (repo/'pyproject.toml').is_file():raise ValueError('No source checkout or release wheel found.')
                build = temporary/'build'
                run([sys.executable, '-m', 'venv', build])
                wheel_dir = temporary/'wheels'
                run([build/'bin/python', '-m', 'pip', 'wheel', repo, '--no-deps', '--wheel-dir', wheel_dir, *pip_options])
                wheels = list(wheel_dir.glob('perfsage-*.whl'))
            if len(wheels) != 1:raise ValueError('Exactly one PerfSage wheel required.')
            command = ['bash', HERE/'install.sh', wheels[0], generated]
            if wheelhouse:command.append(wheelhouse)
            run(command)
        if not binary.exists():
            binary.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, binary)
        binary.chmod(0o755)
        run(['sudo', '-u', 'perfsage', binary, '--help'])
        # Read through the installed storage interface; never initializes over users.
        probe = "import sys; from perfsage.workbench.storage import Store; s=Store(sys.argv[1]).initialize();\nwith s.db() as db: print(db.execute('SELECT count(*) FROM users').fetchone()[0])"
        result = run(['sudo', '-u', 'perfsage', venv/'bin/python', '-c', probe,runtime/'data'], capture_output=True, text=True)
        if int(result.stdout.strip()) == 0:
            print('Set the initial website login account (password is not echoed).', flush=True)
            run(['sudo', '-u', 'perfsage', venv/'bin/perfsage-workbench', '--workspace', runtime/'data', 'init'])
        target = Path(args.nginx_conf_dir)/'perfsage.conf'
        write_nginx(runtime/'config/perfsage.nginx.conf', target)
        run(['nginx', '-t'])
        rendered = run(['nginx', '-T'], capture_output=True, text=True)
        if str(target) not in rendered.stdout + rendered.stderr:
            raise ValueError('Nginx does not include ' + str(target) + '; specify its real include directory with --nginx-conf-dir.')
        run(['systemctl', 'daemon-reload'])
        run(['systemctl', 'enable', '--now', 'nginx'])
        run(['systemctl', 'reload', 'nginx'])
        run(['systemctl', 'enable', '--now', 'perfsage'])
        run(['systemctl', 'is-active', 'perfsage'])
        print('Website: ' + url)
        print('Service log: '+str(runtime/'logs/service.log'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--server-ip', required=True)
    parser.add_argument('--public-port', type=int, default=80)
    parser.add_argument('--allow-company-ip', action='store_true')
    parser.add_argument('--codrax', help='Your Linux Codrax executable; copied into project runtime/tools')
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
