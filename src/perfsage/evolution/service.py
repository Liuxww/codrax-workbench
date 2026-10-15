"""Dedicated Linux systemd supervisor; never replaces the console service."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

NAME='codrax-capability-evolution.service'


def quote(value):
    return json.dumps(str(value).replace('%','%%'),ensure_ascii=False)


def render(config,settings,environment_file=None):
    root=Path(settings['workspace']).resolve()
    project=Path(__file__).resolve().parents[3]
    environment=''
    if environment_file:
        path=Path(environment_file).resolve()
        if not path.is_file() or path.stat().st_mode & 0o077:
            raise ValueError('credential environment file must exist with mode 600')
        environment='EnvironmentFile='+quote(path)+'\n'
    return ('# Codrax owned configuration: '+str(Path(config).resolve())+'\n'
        '[Unit]\nDescription=Codrax offline capability research\nAfter=network-online.target\n'
        '[Service]\nType=simple\nWorkingDirectory='+quote(project)+'\n'
        'Environment='+quote('PYTHONPATH='+str(project/'src'))+'\n'+environment+
        'ExecStart='+quote(sys.executable)+' -m perfsage.evolution.cli watch --config '+quote(Path(config).resolve())+'\n'
        'Restart=on-failure\nRestartSec=30\nTimeoutStopSec=30\nUMask=0077\n'
        'Nice=10\nCPUQuota=100%\nMemoryMax=1G\nTasksMax=128\n'
        'NoNewPrivileges=true\nPrivateTmp=true\nProtectSystem=strict\nProtectHome=read-only\n'
        'ReadWritePaths='+quote(root)+'\n[Install]\nWantedBy=multi-user.target\n')


def control(action,config,settings,environment_file=None):
    if not sys.platform.startswith('linux') or os.geteuid()!=0 or not shutil.which('systemctl'):
        raise RuntimeError('background service requires Linux root and systemd; use watch for foreground validation')
    root=Path(settings['workspace']).resolve();root.mkdir(parents=True,exist_ok=True)
    unit=root/NAME
    registered=subprocess.run(['systemctl','show',NAME,'--property=FragmentPath','--value'],
        check=True,stdout=subprocess.PIPE,text=True).stdout.strip()
    if registered and Path(registered).resolve()!=unit:
        raise ValueError('existing service belongs to another workspace')
    if action=='start':
        body=render(config,settings,environment_file)
        if unit.exists() and unit.read_text(encoding='utf8').splitlines()[0]!=body.splitlines()[0]:
            raise ValueError('service configuration belongs to another project')
        unit.write_text(body,encoding='utf8');unit.chmod(0o600)
        subprocess.run(['systemctl','link',str(unit)],check=True)
        subprocess.run(['systemctl','daemon-reload'],check=True)
        subprocess.run(['systemctl','enable','--now',NAME],check=True)
    elif action=='stop':
        if not registered:raise ValueError('service is not registered')
        subprocess.run(['systemctl','stop',NAME],check=True)
    elif action=='status':
        subprocess.run(['systemctl','status','--no-pager',NAME],check=False)
    else:raise ValueError('invalid service action')
