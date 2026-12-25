"""Update an existing systemd installation from local code; never pulls Git."""
import argparse
import hashlib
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
import tempfile
from contextlib import closing, contextmanager, nullcontext
from source_runtime import source_root, source_environment, source_unit, ensure_dependencies, command, retire_sources, retired_targets
from native_deployment import build_native
from online_update import config_digest,incompatible,publish_online,retire_online
from release_runtime import FILES,TREES,prepare_release,release_unit,launch_identity,verify_release,deployment_lock,native_environment,source_inventory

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
    owned,owned_venv=launch_identity(text,repo,venv)
    source_unit(text,owned,owned_venv,workspace)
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


def wait_ready(workspace,*,open_url=None,clock=time.monotonic,sleep=time.sleep,seconds=60,expected_release=None,expected_runtime=None,preparing_from=None):
    config=json.loads((workspace.parent/'config/deployment.json').read_text(encoding='utf-8-sig'))
    hosts=config.get('allowed_hosts',[])
    if not hosts:raise ValueError('Deployment allowed_hosts missing; cannot verify service health.')
    request=urllib.request.Request('http://127.0.0.1:8765/health',headers={'Host':hosts[0]})
    # Probe loopback directly, bypassing proxy environment settings.
    opener=open_url or urllib.request.build_opener(urllib.request.ProxyHandler({})).open
    started=clock()
    # The warmup budget applies only while the previous release still answers.
    deadline=started+(180 if preparing_from else seconds)
    while clock()<deadline:
        serving_old=False
        try:
            with opener(request,timeout=min(3,max(0.1,deadline-clock()))) as response:
                value=json.loads(response.read(1025))
            if (value.get('status')=='ok' and isinstance(value.get('release'),str) and value['release'] and
                    (expected_release is None or value['release']==expected_release) and
                    (expected_runtime is None or value.get('runtime_release')==expected_runtime)):return value
            serving_old=value.get('status')=='ok' and value.get('runtime_release')==preparing_from
        except (OSError,ValueError,AttributeError):pass
        if preparing_from and not serving_old:
            preparing_from=None
            deadline=clock()+seconds
        sleep(min(1,max(0,deadline-clock())))
    if preparing_from:
        raise ValueError(f'Web preparation timed out after 180s for {expected_runtime}; {preparing_from} still serving.')
    raise ValueError(f'Backend did not become healthy within {seconds}s for {expected_runtime}; inspect runtime/logs/service.log (502 is not an update success).')


def perform(repo,*args,**kwargs):
    with deployment_lock(repo):return _perform(repo,*args,**kwargs)


class UpdateDeferred(Exception):
    """Normal timer outcome. The current service keeps accepting work."""


class TimerSetupError(Exception):
    """The new release is healthy, but its timer could not be confirmed."""


def auto_timer(repo):
    return subprocess.check_output(['systemd-escape','--path','--template=perfsage-update@.timer',repo],
                                   text=True).strip()


def manage_auto(repo,args):
    """Operate on this installation's timer without entering the deployment path."""
    timer=auto_timer(repo)
    service=timer.removesuffix('.timer')+'.service'
    if args.auto_logs:
        command=['journalctl','-u',service,'-n',str(args.lines or 60),'--no-pager']
        if args.follow:command.append('--follow')
        subprocess.run(command,check=True)
        return

    def show(unit):
        result=subprocess.run(['systemctl','show',unit,'--no-pager',
                               '-p','LoadState,UnitFileState,ActiveState,SubState,Result'],
                              stdout=subprocess.PIPE,text=True)
        state=dict(line.split('=',1) for line in result.stdout.splitlines() if '=' in line)
        if state.get('LoadState')!='not-found':result.check_returncode()
        return state

    state=show(timer)
    if state['LoadState']=='not-found':
        print('本项目未安装自动更新定时器。')
        return
    if args.disable_auto:
        subprocess.run(['systemctl','disable','--now',timer],check=True)
        state=show(timer)
        if state['LoadState']!='not-found' and (
                state['ActiveState']!='inactive' or state.get('UnitFileState') not in ('disabled','masked')):
            raise ValueError(f'关闭后定时器状态未确认：{state}')
        print('已关闭闲时自动更新，已取消开机自启。')
    else:
        print(f"自动更新定时器 {timer}\n开机自启：{state.get('UnitFileState','unknown')}，"
              f"运行状态：{state['ActiveState']} ({state['SubState']})",flush=True)
        if state['ActiveState']=='active':
            subprocess.run(['systemctl','list-timers','--full','--no-pager',timer],check=True)

    job=show(service)
    if job['LoadState']=='not-found':
        print('未安装自动更新服务。')
    elif job['ActiveState'] in ('activating','active','deactivating'):
        print('本轮自动检查或更新仍在执行，请等待结束后再替换源码。')
    elif job['ActiveState']=='failed':
        print(f"上次自动检查或更新失败（{job['Result']}），请用 --auto-logs 查看日志。")
    else:
        print('当前没有自动检查或更新在执行。')


def idle_tasks(database):
    with closing(sqlite3.connect(database.as_uri()+'?mode=ro',uri=True)) as db:
        # One snapshot also covers the handoff from a request to a queued job.
        return db.execute("""SELECT id,status FROM jobs WHERE status IN (%s)
            UNION ALL SELECT id,'pending' FROM analysis_requests WHERE job_id IS NULL AND error_code IS NULL
            UNION ALL SELECT job_id,state FROM result_archives WHERE state IN ('archiving','restoring')
            LIMIT 1""" % ','.join('?' for _ in ACTIVE),ACTIVE).fetchall()


def local_sources(repo):
    sources=source_inventory(repo)
    for relative,_ in retired_targets(repo):
        sources.pop(relative,None)
    return sources


@contextmanager
def idle_switch(workspace,expected):
    import fcntl
    directory=os.open(workspace,os.O_RDONLY | os.O_DIRECTORY)
    try:
        try:
            fcntl.flock(directory,fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise UpdateDeferred('写请求或流式响应仍在进行') from None
        health=wait_ready(workspace,seconds=5,expected_runtime=expected)
        if health.get('idle_update')!='ready':
            raise UpdateDeferred('总结回放仍在进行或当前服务不支持闲时更新')
        yield
    finally:
        os.close(directory)


def auto_update(repo,stage,runner,wheelhouse):
    runtime=repo/'runtime'
    workspace=runtime/'data'
    database=workspace/'service.sqlite'
    with deployment_lock(repo):
        if idle_tasks(database):
            raise UpdateDeferred('存在活动或排队任务')
        health=wait_ready(workspace,seconds=5)
        name=health.get('runtime_release')
        if not name or Path(name).name!=name or name=='..' or 'idle_update' not in health:
            raise ValueError('当前服务不支持闲时更新，请先手动执行一次 --full --no-backup。')
        if health['idle_update']!='ready':
            raise UpdateDeferred('总结回放仍在进行')
        live=runtime/'releases'/name
        manifest=json.loads((live/'release.json').read_text(encoding='utf8'))
        if manifest['schema']!='codrax-source-release/1' or manifest['root']!=str(live):
            raise ValueError('运行代次与项目不匹配：'+name)
        local=local_sources(repo)
        # Compare the sealed release, even when the new version adds required files.
        trees=tuple(tree+'/' for tree in TREES)
        current={path:digest for path,digest in manifest['files'].items()
                 if (path.startswith(trees) or path in FILES) and not path.endswith(('.pyc','.pyo'))}
        state=runtime/'build/auto-update.json'
        if local==current:
            state.unlink(missing_ok=True)
            print('本地源码与运行代次一致：'+name,flush=True)
            return
        digest=hashlib.sha256(json.dumps(local,sort_keys=True).encode()).hexdigest()
        observed=dict(runtime=name,source=digest)
        previous=json.loads(state.read_text(encoding='utf8')) if state.exists() else {}
        if previous.get('failed')==observed:
            raise ValueError('此版本上次更新失败，已暂停重复构建。请检查 '+previous['stage']+' 或手动更新。')
        if previous!=observed:
            state.write_text(json.dumps(observed),encoding='utf8')
            changed=sorted(k for k in current.keys()|local.keys() if current.get(k)!=local.get(k))
            raise UpdateDeferred(f'{name} 有 {len(changed)} 个文件变化，下次确认：{changed[:8]}')
        try:
            _perform(repo,stage,runtime/'venv',workspace,runtime/'backups',runner,check=idle_tasks,
                     wheelhouse=wheelhouse,ready=wait_ready,backup_enabled=False,full=True,automatic=(name,local))
        except UpdateDeferred:
            raise
        except Exception:
            state.write_text(json.dumps(dict(failed=observed,stage=str(stage))),encoding='utf8')
            raise
        state.unlink()
        print(f'闲时更新成功：{name} -> {stage.name}',flush=True)


def migrate_marker_statistics(repo,workspace,runner,env):
    """Snapshot the legacy default once; never replace existing learned data."""
    source=repo/'runtime/frame-marker-statistics.sqlite'
    target=workspace/'frame-marker-statistics.sqlite'
    if target.exists() or not source.is_file():return
    descriptor,name=tempfile.mkstemp(prefix='frame-marker-statistics-',suffix='.part',dir=workspace)
    os.close(descriptor);temporary=Path(name)
    try:
        with closing(sqlite3.connect(source.resolve().as_uri()+'?mode=ro',uri=True)) as src:
            with closing(sqlite3.connect(str(temporary))) as dst:src.backup(dst,pages=256)
        temporary.chmod(0o600)
        runner(['chown','perfsage:perfsage',temporary],env)
        try:os.link(temporary,target) # Atomic no-replace, including a late operator-created target.
        except FileExistsError:return
        print('Preserved legacy marker statistics: '+str(source)+' -> '+str(target),flush=True)
    except (OSError,sqlite3.Error) as error:
        raise ValueError('marker statistics migration failed: '+str(source)+' -> '+str(target)+': '+str(error)) from error
    finally:temporary.unlink(missing_ok=True)


def _perform(repo,stage,venv,workspace,backup_dir,runner,check=active_jobs,wheelhouse=None,ready=wait_ready,*,backup_enabled=True,initial=False,full=False,automatic=None,enable_auto=False):
    if (repo/'runtime').is_symlink():raise ValueError('runtime must be a real directory inside the project.')
    def active():return check(workspace/'service.sqlite') if (workspace/'service.sqlite').exists() else []
    unit=repo/'runtime/config/perfsage.service'
    if not unit.exists() and active():raise ValueError('Active or queued tasks exist; wait for completion before updating.')
    original=unit.read_text(encoding='utf8')
    config=repo/'runtime/config/deployment.json'
    def configuration():
        if not config.is_file():return None
        with config.open('rb') as stream:value=stream.read(65537)
        if len(value)>65536:raise ValueError('Deployment configuration exceeds 65536 bytes: '+str(config))
        return value
    original_config=configuration()
    old_root,old_venv=launch_identity(original,repo,venv)
    online=not initial and not full
    if online:
        if (old_root.parent!=repo/'runtime/releases' or not (old_root/'deployment.sha256').is_file()
                or not (old_root/'src/perfsage/workbench/online_release.py').is_file()):
            raise ValueError('当前版本不支持热更新，请使用 --full 完整更新。')
        if config_digest(repo/'runtime')!=(old_root/'deployment.sha256').read_text():
            raise ValueError('部署配置已变更，请使用 --full 完整更新。')
        backup_enabled=False
    if not online and active():
        if automatic:raise UpdateDeferred('出现新任务，暂不构建')
        raise ValueError('Active or queued tasks exist; wait for completion before updating.')
    if not (old_venv/'bin/python').is_file() or (not initial and not (workspace/'service.sqlite').is_file()):
        raise ValueError('Existing systemd installation required; this is not an initial installer.')
    if enable_auto:
        timer=auto_timer(repo)
    stage.mkdir(parents=True,exist_ok=False,mode=0o700)
    temporary=stage/'tmp';temporary.mkdir(mode=0o700)
    env=source_environment(repo,dict(os.environ,TMPDIR=str(temporary),TMP=str(temporary),TEMP=str(temporary),PIP_CACHE_DIR=str(stage/'pip-cache')))
    if backup_enabled:
        runner(['sudo','-u','perfsage','test','-w',backup_dir],env)
    # Candidate dependencies, native build and nonempty acceptance all precede
    # service stop. The active generation is never modified during preparation.
    release,candidate_env=prepare_release(repo,stage,runner,wheelhouse,baseline_python=Path(sys.executable),
                                          backup_enabled=backup_enabled,online_anchor=old_root if online else None)
    updated=release_unit(original,repo,venv,workspace,release)
    candidate_unit=stage/'perfsage.service';candidate_unit.write_text(updated,encoding='utf8')
    timer_units=[]
    if enable_auto:
        templates=release/'deploy/workbench-linux'
        service=stage/'perfsage-update@.service'
        template=(templates/service.name).read_text(encoding='utf8')
        if 'ExecStart=@PYTHON@' not in template:
            raise ValueError('自动更新服务模板缺少 @PYTHON@，请使用配套的部署文件。')
        # Keep the venv entry point. systemd expands % specifiers even inside quotes.
        python=json.dumps(sys.executable,ensure_ascii=False).replace('%','%%')
        service.write_text(template.replace('@PYTHON@',python),encoding='utf8')
        timer_template=templates/'perfsage-update@.timer'
        timer_units=[service,timer_template]
    runner(['systemd-analyze','verify',candidate_unit,*timer_units],candidate_env)
    if online:
        verify_release(release)
        reason=incompatible(old_root,release)
        if config_digest(repo/'runtime')!=(release/'deployment.sha256').read_text():
            raise ValueError('Deployment configuration changed during preparation.')
        if reason:raise ValueError(f'{reason} 不兼容，请使用 --full 完整更新。')
        if unit.read_text(encoding='utf8')!=original:raise ValueError('Service unit changed during preparation.')
        runner(['systemctl','is-active','perfsage'],env)
        (stage/'perfsage.service.before').write_text(original,encoding='utf8')
        shutil.copytree(repo/'runtime/config',stage/'config.before',symlinks=True)
        publish_online(old_root,release,workspace,ready)
        print('热更新成功',flush=True)
        return
    if automatic:
        expected,observed=automatic
        if source_inventory(release)!=observed or local_sources(repo)!=observed:
            raise UpdateDeferred('构建期间源码发生变化，未停服')
    with idle_switch(workspace,expected) if automatic else nullcontext():
        if active():
            if automatic:raise UpdateDeferred('构建期间有任务到达，未停服')
            raise ValueError('Tasks arrived during preparation; service was not stopped.')
        if unit.read_text(encoding='utf8')!=original:
            raise ValueError('Service unit changed during preparation; service was not stopped.')
        if configuration()!=original_config:
            raise ValueError('Deployment configuration changed during preparation; service was not stopped.')
        runner(['systemctl','stop','perfsage'],env)
    if active():raise ValueError('Tasks arrived before shutdown; service remains stopped. Resolve them before updating.')
    if old_root.parent==repo/'runtime/releases':
        retire_online(old_root,workspace/'service.sqlite')
    # Fail closed after stop: backup/install/build failure leaves the service stopped.
    # No old requests, profiles, nginx configuration or tool credentials change.
    service_tmp=workspace/'tmp'
    migrate_marker_statistics(repo,workspace,runner,env)
    if backup_enabled:
        runner(['sudo','-u','perfsage','env',*[key+'='+value for key,value in native_environment(release).items()],
            'TMPDIR='+str(service_tmp),'TMP='+str(service_tmp),'TEMP='+str(service_tmp),
            *command(release/'venv','--workspace',workspace,'backup',backup_dir/(stage.name+'.zip'),
                '--full','--omit-completed-work','--omit-raw-traces','--compression','stored','--progress')],candidate_env)
    else:
        message='Workspace data backup skipped (--no-backup). Configuration/native rollback copies remain in '+str(stage)
        print(message,flush=True)
        with (stage/'update.log').open('a',encoding='utf-8') as log:log.write(message+'\n')
    (stage/'perfsage.service.before').write_text(original,encoding='utf8')
    shutil.copytree(repo/'runtime/config',stage/'config.before',symlinks=True)
    def publish(text):
        pending=unit.with_name(unit.name+'.'+stage.name+'.part')
        try:
            pending.write_text(text,encoding='utf8');pending.chmod(0o644)
            os.replace(pending,unit)
        finally:
            if pending.exists():pending.unlink()
    def healthy(root):
        if ready is wait_ready:
            receipt=root/'interpreter.json'
            identity=json.loads(receipt.read_text(encoding='utf8')) if receipt.is_file() else {}
            return ready(workspace,expected_release=identity.get('ui_release'),expected_runtime=identity.get('runtime_release'))
        return ready(workspace)
    try:
        verify_release(release)
        if unit.read_text(encoding='utf8')!=original:
            raise ValueError('Service unit changed before switch; refusing to overwrite operator changes.')
        if configuration()!=original_config:
            raise ValueError('Deployment configuration changed before switch; service remains stopped.')
        # Schema-8 capacity census is a one-time, observable offline operation.
        # Finish it before starting the HTTP health deadline, rather than
        # increasing that deadline to hide a large workspace migration.
        if service_tmp.is_symlink():raise ValueError('Service temporary directory must not be a link.')
        runner(['sudo','-u','perfsage','mkdir','-p',service_tmp],candidate_env)
        runner(['sudo','-u','perfsage','env',*[key+'='+value for key,value in native_environment(release).items()],
                'TMPDIR='+str(service_tmp),'TMP='+str(service_tmp),'TEMP='+str(service_tmp),
                *command(release/'venv','--workspace',workspace,'doctor')],candidate_env)
        if unit.read_text(encoding='utf8')!=original:
            raise ValueError('Service unit changed during database migration; refusing to overwrite operator changes.')
        if configuration()!=original_config:
            raise ValueError('Deployment configuration changed during database migration; service remains stopped.')
        publish(updated)
        runner(['systemctl','daemon-reload'],env)
        runner(['systemctl','start','perfsage'],env)
        runner(['systemctl','is-active','perfsage'],env)
        health=healthy(release)
        if enable_auto and health.get('idle_update') not in ('ready','busy'):
            raise ValueError('新服务未提供闲时更新保护，无法启用自动更新。')
        # Earlier standalone transitions may have disabled the owned unit.
        # Enable only after a successful health check, not merely Type=simple.
        runner(['systemctl','enable','perfsage'],env)
    except Exception as failure:
        # Keep the original failure if stop, restore or restart also fails.
        try:
            runner(['systemctl','stop','perfsage'],env)
            if unit.read_text(encoding='utf8') not in (original,updated):
                raise ValueError('Service unit changed during switch; refusing to overwrite operator changes.')
            publish(original)
            runner(['systemctl','daemon-reload'],env)
            # A pre-migration mutable launch has no frozen Python/dependency
            # identity. Restore its unit, but retain the original stopped-state
            # failure contract; only a verified fixed release may auto-restart.
            if not initial and old_root!=repo:
                runner(['systemctl','start','perfsage'],env)
                runner(['systemctl','is-active','perfsage'],env)
                state=repo/'runtime/config'/('online-'+old_root.name)
                prior=old_root.parent/json.loads(state.read_text())['active'] if state.exists() else old_root
                healthy(prior)
            else:
                print('Rollback restored the prior unit; service remains stopped because no verified prior fixed release exists. '
                      'Retained stage: '+str(stage),file=sys.stderr,flush=True)
        except Exception as rollback_error:
            raise failure from rollback_error
        raise
    print('Updated. Backup: '+str(backup_dir/(stage.name+'.zip')) if backup_enabled else 'Updated. Workspace data backup skipped (--no-backup).')
    print('Check logs: sudo journalctl -u perfsage -n 100 --no-pager')
    if enable_auto:
        # Timer setup must not roll back a healthy service or interrupt new jobs.
        try:
            instance=timer.removesuffix('.timer')+'.service'
            runner(['install','-m','0644',service,'/etc/systemd/system/'+instance],env)
            runner(['install','-m','0644',timer_template,'/etc/systemd/system/'],env)
            saved=repo/'runtime/config/auto-update-wheelhouse'
            if wheelhouse:
                saved.write_text(str(wheelhouse),encoding='utf8')
            else:
                saved.unlink(missing_ok=True)
            runner(['systemctl','daemon-reload'],env)
            runner(['systemctl','enable','--now',timer],env)
            runner(['systemctl','is-enabled',timer],env)
            runner(['systemctl','is-active',timer],env)
        except (OSError,subprocess.CalledProcessError) as error:
            raise TimerSetupError(f'{timer}：{error}') from error
        print(f'闲时自动更新已启用：{timer}，Python：{sys.executable}，约 1 分钟后首次检查，之后每轮间隔约 5 分钟。',flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--auto',action='store_true',help='Check local release inputs once. After two identical observations, update when idle (--full --no-backup).')
    mode.add_argument('--enable-auto',action='store_true',help='Run a full update without a workspace ZIP, then install and enable the idle update timer.')
    mode.add_argument('--auto-status',action='store_true',help='Show the project timer schedule and current auto-update service state.')
    mode.add_argument('--auto-logs',action='store_true',help='Show automatic update logs for this project.')
    mode.add_argument('--disable-auto',action='store_true',help='Disable the project timer without interrupting a running update.')
    parser.add_argument('--lines',type=int,help='Number of recent entries for --auto-logs (default: 60)')
    parser.add_argument('--follow',action='store_true',help='Follow new entries with --auto-logs')
    parser.add_argument('--full',action='store_true',help='Require a stopped update, including the normal backup policy')
    parser.add_argument('--build-dir',help='Retained build directory under project/runtime/build; default runtime/build/updates')
    parser.add_argument('--wheelhouse',help='Offline dependencies including build requirements. Saved for timer checks with --enable-auto.')
    parser.add_argument('--no-backup',action='store_true',help='Skip workspace data ZIP backup; retain small configuration/native rollback copies')
    args=parser.parse_args()
    manage=args.auto_status or args.auto_logs or args.disable_auto
    if manage and (args.full or args.no_backup or args.wheelhouse or args.build_dir):
        parser.error('Timer management cannot be combined with deployment options.')
    if not args.auto_logs and (args.follow or args.lines is not None):
        parser.error('--lines and --follow require --auto-logs.')
    if args.lines is not None and args.lines<1:parser.error('--lines must be positive.')
    if args.auto or args.enable_auto:
        args.full=args.no_backup=True
    if sys.platform!='linux' or os.geteuid()!=0:
        parser.error('Run with sudo on the Linux systemd server.')
    if sys.version_info<(3,10):parser.error('Python 3.10 or newer required.')
    try:repo=source_root(HERE)
    except ValueError as error:parser.error(str(error))
    repo=repo.resolve();runtime=repo/'runtime'
    if manage:
        try:
            manage_auto(repo,args)
        except KeyboardInterrupt:
            return 130
        except (OSError,ValueError,KeyError,subprocess.CalledProcessError) as error:
            print('自动更新管理失败：'+str(error),file=sys.stderr)
            return 1
        return 0
    import grp
    import pwd
    root=Path(args.build_dir).expanduser().resolve() if args.build_dir else runtime/'build/updates'
    try:root.resolve().relative_to(runtime/'build')
    except ValueError:parser.error('Build directory must remain inside project/runtime/build, outside source and service data.')
    stage=root/('update-'+uuid.uuid4().hex)
    backup_dir=runtime/'backups'
    try:
        if not (runtime/'config/perfsage.service').is_file() or not (runtime/'data/service.sqlite').is_file():
            raise ValueError('Project runtime installation required. Legacy /etc and /var deployment must be migrated explicitly; no old files were changed.')
        unit=Path('/etc/systemd/system/perfsage.service')
        if args.auto:
            if not unit.is_symlink() or unit.resolve()!=(runtime/'config/perfsage.service').resolve():
                raise ValueError('Automatic updates require the registered project service link. Run manual update first.')
            subprocess.run(['systemctl','is-active','--quiet','perfsage'],check=True)
            saved=runtime/'config/auto-update-wheelhouse'
            if not args.wheelhouse and saved.is_file():
                args.wheelhouse=saved.read_text(encoding='utf8')
        else:
            ensure_project_registration(repo,unit)
        wheelhouse=Path(args.wheelhouse).resolve() if args.wheelhouse else None
        if wheelhouse and not wheelhouse.is_dir():raise ValueError('Offline wheelhouse does not exist.')
        service_tmp=runtime/'data/tmp'
        if args.full and not args.no_backup:
            for directory in (backup_dir,service_tmp):
                if directory.is_symlink():raise ValueError('Service runtime directory must not be a link: '+str(directory))
                directory.mkdir(parents=True,exist_ok=True,mode=0o700)
                directory.chmod(0o700)
                os.chown(directory,pwd.getpwnam('perfsage').pw_uid,grp.getgrnam('perfsage').gr_gid)
        stopped=False
        def run(command,env):
            nonlocal stopped
            if list(map(str,command))==['systemctl','stop','perfsage']:stopped=True
            print('Step: '+' '.join(str(item) for item in command),flush=True)
            with (stage/'update.log').open('a',encoding='utf-8') as log:
                log.write('Step: '+' '.join(str(item) for item in command)+'\n')
                process=subprocess.Popen([str(item) for item in command],env=env,cwd=stage/'tmp',stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace')
                for line in process.stdout:
                    print(line,end='',flush=True);log.write(line);log.flush()
                if process.wait():raise subprocess.CalledProcessError(process.returncode,command)
        if args.auto:
            auto_update(repo,stage,run,wheelhouse)
        else:
            perform(repo,stage,runtime/'venv',runtime/'data',backup_dir,run,wheelhouse=wheelhouse,
                    backup_enabled=not args.no_backup,full=args.full,enable_auto=args.enable_auto)
    except TimerSetupError as error:
        print(f'完整更新已成功，自动更新未确认启用：{error}\n更新日志：{stage/"update.log"}',file=sys.stderr)
        return 1
    except UpdateDeferred as reason:
        print('闲时更新暂缓：'+str(reason),flush=True)
        return 0
    except (OSError,ValueError,KeyError,sqlite3.Error,subprocess.CalledProcessError) as error:
        print(('Update stopped: ' if args.full else '无法热更新：')+str(error)+'\nUpdate files: '+str(stage)+'\n'+
              ('Service stop/switch was attempted; inspect systemd status and the error before restarting.' if locals().get('stopped') else
               'No service was stopped by this update.'),file=sys.stderr)
        return 1
    return 0


if __name__=='__main__':sys.exit(main())
