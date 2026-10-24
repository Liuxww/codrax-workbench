"""Prepare OS sandbox prerequisites before a candidate can replace the service."""
import json
import shutil
from pathlib import Path
import os
import subprocess
import sys
import hashlib
import tempfile
from urllib.request import urlopen
from uuid import uuid4


def requirements():
    return json.loads((Path(__file__).resolve().parents[2]/'src/perfsage/workbench/sandbox-requirements.json').read_text(encoding='utf8'))


def supported(binary):
    if not binary:return False
    try:
        result=subprocess.run([str(binary),'--help'],capture_output=True,text=True,check=True,timeout=5)
    except (OSError,subprocess.SubprocessError):return False
    return set(requirements()['required_options'])<=set(result.stdout.split())


def install_packages(manager,names,runner,env,*,refresh=False):
    if manager=='apt-get':
        if refresh:runner([manager,'update'],env)
        runner([manager,'install','-y',*names],env)
    else:runner([manager,'install','-y',*names],env)


def prepare_archive(policy,target,wheelhouse=None):
    local=Path(wheelhouse)/policy['archive'] if wheelhouse else None
    if local and local.is_file():shutil.copyfile(local,target)
    elif wheelhouse:raise ValueError('Offline sandbox source missing: '+str(local))
    else:
        with urlopen(policy['url'],timeout=60) as stream,target.open('wb') as output:
            total=0
            for block in iter(lambda:stream.read(1024*1024),b''):
                total+=len(block)
                if total>64*1024*1024:raise ValueError('Sandbox source archive exceeds 64MiB')
                output.write(block)
    digest=hashlib.sha256()
    with target.open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):digest.update(block)
    if digest.hexdigest()!=policy['sha256']:raise ValueError('Sandbox source SHA256 mismatch; nothing extracted or installed')


def build_prerequisites():
    if not all(shutil.which(name) for name in ('gcc','ninja','pkg-config','tar','xz')):return False
    try:subprocess.run(['pkg-config','--exists','libcap'],check=True,capture_output=True,timeout=5)
    except (OSError,subprocess.SubprocessError):return False
    return True


def install_managed(project,runner,env,manager,wheelhouse=None):
    policy=requirements();project=Path(project).resolve()
    tools=project/'runtime/tools';builds=project/'runtime/build'
    for directory in (tools,builds):
        if directory.is_symlink() or not directory.resolve().is_relative_to(project):
            raise ValueError('Sandbox installation directory must stay inside the project: '+str(directory))
        directory.mkdir(parents=True,exist_ok=True,mode=0o755)
    prefix=tools/('bubblewrap-'+policy['version']);binary=prefix/'bin/bwrap'
    launcher=tools/policy['launcher']
    if launcher.exists() or launcher.is_symlink():
        target=launcher.resolve()
        if (not launcher.is_symlink() or not target.is_relative_to(tools.resolve()) or
                target.parent.name!='bin' or not target.parent.parent.name.startswith('bubblewrap-')):
            raise ValueError('Refusing to replace an unowned sandbox launcher: '+str(launcher))
    if not supported(binary):
        if prefix.exists():raise ValueError('Existing sandbox version is incomplete; preserve and inspect: '+str(prefix))
        if not build_prerequisites():
            if not manager or wheelhouse:raise ValueError('Preinstall gcc, ninja, pkg-config, tar, xz, libcap headers and Python venv support; service was not stopped.')
            packages=['gcc','ninja-build','pkg-config','tar','xz-utils' if manager=='apt-get' else 'xz',
                      'libcap-dev' if manager=='apt-get' else 'libcap-devel']
            if manager=='apt-get':packages.append('python3-venv')
            install_packages(manager,packages,runner,env)
        with tempfile.TemporaryDirectory(prefix='bubblewrap-',dir=builds) as temporary:
            work=Path(temporary);archive=work/policy['archive']
            prepare_archive(policy,archive,wheelhouse)
            source=work/'source';source.mkdir()
            runner(['tar','-xJf',archive,'-C',source,'--strip-components=1'],env)
            venv=work/'venv';python=venv/'bin/python'
            runner([sys.executable,'-m','venv',venv],env)
            options=['--no-index','--find-links',str(wheelhouse)] if wheelhouse else []
            runner([python,'-m','pip','install',*options,'meson=='+policy['meson']],env)
            compiled=work/'build'
            runner([python,'-m','mesonbuild.mesonmain','setup',compiled,source,
                    '--buildtype=release','-Dman=disabled','-Dtests=false',
                    '-Dbash_completion=disabled','-Dzsh_completion=disabled'],env)
            runner(['ninja','-C',compiled,'-j','2','bwrap'],env)
            if not supported(compiled/'bwrap'):raise ValueError('Built bubblewrap lacks required isolation options; nothing installed')
            with tempfile.TemporaryDirectory(prefix='.bubblewrap-install-',dir=tools) as publication:
                payload=Path(publication)/'payload';(payload/'bin').mkdir(parents=True)
                shutil.copyfile(compiled/'bwrap',payload/'bin/bwrap');(payload/'bin/bwrap').chmod(0o755)
                payload.chmod(0o755);(payload/'bin').chmod(0o755)
                if (source/'COPYING').is_file():shutil.copyfile(source/'COPYING',payload/'COPYING')
                payload.rename(prefix)
    temporary=tools/(policy['launcher']+'.'+uuid4().hex+'.part')
    try:
        temporary.symlink_to(binary)
        os.replace(temporary,launcher)
    finally:
        if temporary.is_symlink():temporary.unlink()
    print('Prepared managed bubblewrap '+policy['version']+'; system binary and deployment configuration unchanged.',flush=True)
    return launcher


def required(config):
    if not config.is_file():return False
    settings=json.loads(config.read_text(encoding='utf-8-sig')).get('agent_chat',{})
    return bool(settings.get('enabled') and settings.get('mcp_servers'))


def ensure(config,runner,env,*,force=False,project=None,wheelhouse=None):
    if not force and not required(config):return
    policy=requirements()
    managed=Path(project)/'runtime/tools'/policy['launcher'] if project else None
    if managed and managed.is_file():
        if supported(managed):return
    elif supported(shutil.which('bwrap')):return
    manager=next((name for name in ('apt-get','dnf','yum') if shutil.which(name)),None)
    if manager and not wheelhouse:install_packages(manager,['bubblewrap'],runner,env,refresh=True)
    if not (managed and managed.is_file()) and supported(shutil.which('bwrap')):return
    if project is None:
        raise ValueError('Compatible bubblewrap required; run the current project update or MCP installer. Service was not stopped.')
    install_managed(project,runner,env,manager,wheelhouse)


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
    ensure(Path(sys.argv[1]),lambda args,env:subprocess.run(args,env=env,check=True),dict(os.environ),
           project=Path(sys.argv[2]) if len(sys.argv)>2 else None,
           wheelhouse=Path(sys.argv[3]) if len(sys.argv)>3 and sys.argv[3] else None)
