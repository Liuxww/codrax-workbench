"""Migrate a stopped legacy systemd deployment into this source project's runtime.

Legacy files are retained for rollback. Never pulls Git or invokes Codrax.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from urllib.parse import urlsplit
import uuid

from render import render

HERE=Path(__file__).resolve().parent


def require_no_tasks(database):
    connection=sqlite3.connect(database.as_uri()+'?mode=ro',uri=True)
    try:
        if connection.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('accepted','queued','ready','preparing','running','stopping')").fetchone()[0]:
            raise ValueError('Finish or cancel active and queued tasks before migration.')
    finally:connection.close()


def migrate(project,runner,owner,nginx_target,wheelhouse=None):
    project=Path(project).resolve();runtime=project/'runtime'
    if runtime.is_symlink():raise ValueError('runtime must be a real project directory, not a symlink.')
    old=Path('/var/lib/perfsage');entry=Path('/opt/perfsage/venv/bin/perfsage-workbench')
    unit=Path('/etc/systemd/system/perfsage.service')
    config=Path('/etc/perfsage/deployment.json')
    if (runtime/'venv').exists() or (runtime/'data').exists():
        raise ValueError('Project runtime already contains an installation; do not overwrite it.')
    if not entry.is_file() or not config.is_file() or not (old/'service.sqlite').is_file() or not unit.is_file():
        raise ValueError('Complete legacy systemd installation required.')
    if unit.is_symlink():raise ValueError('Service is already linked; inspect its project before migration.')
    require_no_tasks(old/'service.sqlite')
    raw=config.read_bytes()
    if len(raw)>65536:raise ValueError('Deployment config exceeds size limit.')
    settings=json.loads(raw)
    if len(settings['allowed_origins'])!=1:raise ValueError('Migration requires one HTTP origin; review custom proxy configuration manually.')
    origin=urlsplit(settings['allowed_origins'][0])
    if origin.scheme!='http':raise ValueError('Migration helper only supports the existing HTTP deployment.')
    # Preserve operator proxy changes instead of silently generating a new policy.
    old_nginx=Path('/etc/perfsage/perfsage.nginx.conf')
    if not old_nginx.is_file():raise ValueError('Legacy nginx source configuration missing.')
    if nginx_target.exists() and nginx_target.read_bytes()!=old_nginx.read_bytes():
        raise ValueError('Registered nginx configuration differs; review it manually before migration.')
    stage=runtime/'build'/('migration-'+uuid.uuid4().hex)
    stage.mkdir(parents=True,mode=0o700)
    generated=stage/'generated'
    render(origin.hostname,origin.port or 80,generated,
           allow_company_ip=settings.get('allow_company_http',False),project_root=project)
    # Copy the existing proxy policy, adding only project-owned logs/temp paths.
    proxy=old_nginx.read_text()
    marker='    access_log off;'
    if proxy.count(marker)!=1 or 'client_body_temp_path' in proxy or 'error_log' in proxy:
        raise ValueError('Custom nginx temp/log policy requires manual migration.')
    proxy=proxy.replace(marker,marker+'\n    error_log "'+(runtime/'logs/nginx-error.log').as_posix()+'";\n    client_body_temp_path "'+(runtime/'nginx-tmp').as_posix()+'";')
    temporary=stage/'tmp';temporary.mkdir(mode=0o700)
    env=dict(os.environ,TMPDIR=str(temporary),TMP=str(temporary),TEMP=str(temporary),PIP_CACHE_DIR=str(stage/'pip-cache'),PYTHONUTF8='1')
    options=['--no-index','--find-links',str(wheelhouse)] if wheelhouse else []
    build=stage/'build';wheels=stage/'wheels'
    runner([sys.executable,'-m','venv',build],env)
    runner([build/'bin/python','-m','pip','wheel',project,'--no-deps','--wheel-dir',wheels,*options],env)
    packages=list(wheels.glob('perfsage-*.whl'))
    if len(packages)!=1:raise ValueError('Exactly one wheel required.')
    venv=runtime/'venv'
    runner([sys.executable,'-m','venv',venv],env)
    runner([venv/'bin/python','-m','pip','install',str(packages[0])+'[workbench]',*options],env)
    for name,mode in (('config',0o750),('logs',0o755),('backups',0o700),('tmp',0o700),('nginx-tmp',0o1777),('tools',0o755)):
        directory=runtime/name;directory.mkdir(exist_ok=True,mode=mode)
        if name in ('backups','tmp'):owner(directory)
    # Migrate the default tool binaries; credentials and provider files require
    # explicit operator handling, never crawl personal or external directories.
    codrax=settings.get('codrax')
    if codrax is None:
        with sqlite3.connect(old/'service.sqlite') as db:
            row=db.execute("SELECT config FROM profiles WHERE project_id IS NULL AND name IN ('默认分析','基础规则（无模型）') ORDER BY id LIMIT 1").fetchone()
        if row:codrax=json.loads(row[0]).get('codrax')
    if codrax and codrax.get('enabled'):
        codrax=dict(codrax);endpoints=[];copied={}
        for item in codrax.get('executables',[]):
            endpoint={'path':item} if isinstance(item,str) else dict(item)
            source=Path(endpoint['path']).expanduser().resolve()
            name='codrax-'+hashlib.sha256(str(source).encode()).hexdigest()[:16]
            target=runtime/'tools'/name
            if source not in copied:
                if target.exists():raise ValueError('Tool destination already exists; inspect partial migration.')
                shutil.copyfile(source,target);target.chmod(0o755);copied[source]=target
            endpoint['path']=str(target);endpoint.pop('cwd',None);endpoints.append(endpoint)
        codrax['executables']=endpoints;settings['codrax']=codrax
        raw=(json.dumps(settings,ensure_ascii=False,indent=2)+'\n').encode()
    service_env=['env','TMPDIR='+str(runtime/'tmp'),'TMP='+str(runtime/'tmp'),'TEMP='+str(runtime/'tmp')]
    runner(['systemctl','stop','perfsage'],env)
    require_no_tasks(old/'service.sqlite')
    archive=runtime/'backups'/('legacy-'+stage.name+'.zip')
    # The backup API rechecks dispatch ownership and in-progress jobs under lock.
    runner(['sudo','-u','perfsage',*service_env,entry,'--workspace',old,'backup',archive,'--full'],env)
    # Restore needs to create a sibling staging directory under root-owned
    # runtime. Keep runtime root-owned; only restored data belongs to the worker.
    runner([venv/'bin/perfsage-workbench','--workspace',runtime/'data','restore',archive],env)
    data=runtime/'data'
    for current,directories,files in os.walk(data,followlinks=False):
        for name in directories+files:owner(Path(current)/name)
    owner(data)
    tmp=data/'tmp';tmp.mkdir(exist_ok=True,mode=0o700);owner(tmp)
    newconfig=runtime/'config'
    (newconfig/'deployment.json').write_bytes(raw);(newconfig/'deployment.json').chmod(0o640)
    owner(newconfig,group_only=True);owner(newconfig/'deployment.json',group_only=True)
    model_env=config.parent/'model.env'
    if model_env.is_file():
        shutil.copyfile(model_env,newconfig/'model.env');(newconfig/'model.env').chmod(0o640)
        owner(newconfig/'model.env',group_only=True)
    for name in ('perfsage.service','layout.json'):
        shutil.copyfile(generated/name,newconfig/name);(newconfig/name).chmod(0o644)
    (newconfig/'perfsage.nginx.conf').write_text(proxy);(newconfig/'perfsage.nginx.conf').chmod(0o644)
    shutil.copyfile(unit,runtime/'backups/legacy-perfsage.service')
    if nginx_target.exists():shutil.copyfile(nginx_target,runtime/'backups/legacy-perfsage.nginx.conf')
    # Register pointers only after backup/restore succeeds. Old stores stay intact.
    unit.unlink();unit.symlink_to(newconfig/'perfsage.service')
    if nginx_target.exists() or nginx_target.is_symlink():nginx_target.unlink()
    nginx_target.parent.mkdir(parents=True,exist_ok=True);nginx_target.symlink_to(newconfig/'perfsage.nginx.conf')
    runner(['systemctl','daemon-reload'],env)
    runner(['nginx','-t'],env)
    runner(['systemctl','reload','nginx'],env)
    runner(['systemctl','start','perfsage'],env)
    runner(['systemctl','is-active','perfsage'],env)
    print('Migrated: '+str(runtime)+'\nBackup: '+str(archive))
    print('Re-login; re-register approved directory sources. Old checkpoints may need new analysis; old files were retained.')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--nginx-conf-dir',default='/etc/nginx/conf.d')
    parser.add_argument('--wheelhouse')
    args=parser.parse_args()
    if sys.platform!='linux' or os.geteuid()!=0 or sys.version_info<(3,10):parser.error('Run with sudo and Python 3.10+ on the Linux server.')
    import pwd
    import grp
    project=HERE.parents[1]
    if not (project/'pyproject.toml').is_file():parser.error('Source checkout required.')
    def owner(path,group_only=False):os.chown(path,-1 if group_only else pwd.getpwnam('perfsage').pw_uid,grp.getgrnam('perfsage').gr_gid,follow_symlinks=False)
    def runner(command,env):
        print('Step: '+' '.join(map(str,command)),flush=True)
        subprocess.run(list(map(str,command)),env=env,check=True)
    try:
        wheels=Path(args.wheelhouse).resolve() if args.wheelhouse else None
        if wheels and not wheels.is_dir():raise ValueError('Offline wheelhouse does not exist.')
        migrate(project,runner,owner,Path(args.nginx_conf_dir)/'perfsage.conf',wheels)
    except (ValueError,OSError,KeyError,sqlite3.Error,subprocess.CalledProcessError) as error:
        print('Migration stopped: '+str(error)+'\nIf shutdown already occurred, service remains stopped. Preserve runtime and legacy files; inspect the failed step.',file=sys.stderr)
        return 1
    return 0


if __name__=='__main__':sys.exit(main())
