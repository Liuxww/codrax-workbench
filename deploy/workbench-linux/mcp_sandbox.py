"""Prepare OS sandbox prerequisites before a candidate can replace the service."""
import json
import shutil
from pathlib import Path
import os
import subprocess
import sys


def required(config):
    if not config.is_file():return False
    settings=json.loads(config.read_text(encoding='utf-8-sig')).get('agent_chat',{})
    return bool(settings.get('enabled') and settings.get('mcp_servers'))


def ensure(config,runner,env,*,force=False):
    if (not force and not required(config)) or shutil.which('bwrap'):return
    if shutil.which('apt-get'):
        runner(['apt-get','update'],env)
        runner(['apt-get','install','-y','bubblewrap'],env)
    elif (manager:=shutil.which('dnf') or shutil.which('yum')):
        runner([manager,'install','-y','bubblewrap'],env)
    else:
        raise ValueError('Install bubblewrap with the OS package manager before updating; service was not stopped.')
    runner(['bwrap','--version'],env)


def verify(config,project,release,scratch,runner,env):
    if not required(config):return
    settings=json.loads(config.read_text(encoding='utf-8-sig')).get('agent_chat',{})
    if settings.get('enabled') and any(server.get('transport',server.get('type','stdio' if 'command' in server else 'streamable_http'))!='stdio'
                                       for server in settings['mcp_servers'].values()):
        raise ValueError('Remote MCP cannot enforce source isolation; configure sandboxed stdio before updating. Service was not stopped.')
    code=('import runpy,sys; probe=runpy.run_path(sys.argv[1])["PROBE"]; '
          'sys.argv=["probe",sys.argv[2],"initialize","600"]; exec(probe)')
    runner(['systemd-run','--quiet','--wait','--pipe','--collect','--service-type=exec',
            '--property=User=perfsage','--property=Group=perfsage','--property=NoNewPrivileges=yes',
            '--property=KillMode=control-group','--property=RuntimeMaxSec='+str(30+660*len(settings['mcp_servers'])),
            '--property=EnvironmentFile=-'+str(project/'runtime/config/model.env'),
            '--','/usr/bin/env','PYTHONPATH='+str(release/'src'),
            'HOME='+str(project/'runtime/data'),'TMPDIR='+str(scratch),
            str(release/'venv/bin/python'),'-B','-c',code,str(release/'deploy/workbench-linux/install_mcp.py'),str(config)],env)


if __name__=='__main__':
    ensure(Path(sys.argv[1]),lambda args,env:subprocess.run(args,env=env,check=True),dict(os.environ))
