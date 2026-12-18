"""Explicit local administration and single-process loopback service."""
import argparse
import getpass
import json
import sys
from pathlib import Path
from .storage import Store,identity,encode,audit


def basic_profile(store):
    config=json.loads((Path(__file__).parents[1]/'vnext'/'default_config.json').read_text(encoding='utf-8'))
    config['workers']=2;config['history_runs']=[];config['source_index']=None
    for key in ('llm','codrax','trace_conversion','io_conversion'):config[key]['enabled']=False
    with store.db(write=True) as db:
        db.execute("UPDATE profiles SET name='默认分析' WHERE project_id IS NULL AND name='基础规则（无模型）'")
        if not db.execute("SELECT 1 FROM profiles WHERE project_id IS NULL AND name IN ('默认分析','基础规则（无模型）')").fetchone():
            db.execute('INSERT INTO profiles(id,name,config) VALUES(?,?,?)',(identity('profile'),'默认分析',encode(config)))


def main(argv=None):
    parser=argparse.ArgumentParser(description='codrax workbench 多用户服务')
    parser.add_argument('--workspace',default='outputs/workbench-local/service')
    commands=parser.add_subparsers(dest='command',required=True)
    commands.add_parser('init');commands.add_parser('doctor')
    check=commands.add_parser('check-deployment',help='只读检查部署配置与已登记共享输入')
    check.add_argument('--deployment',required=True)
    check.add_argument('--port',type=int,default=8765)
    check.add_argument('--warn-stale-registrations',action='store_true',help='共享目录历史登记失效时仅告警，配置或数据库检查失败仍退出')
    check.add_argument('--check-full-backup',action='store_true',help='检查现有工作区能否使用单目录完整备份')
    reset=commands.add_parser('reset-account', aliases=['reset-admin']);reset.add_argument('username')
    serve=commands.add_parser('serve');serve.add_argument('--port',type=int,default=8765);serve.add_argument('--deployment',help='显式部署配置文件')
    serve.add_argument('--listen-ip',default='127.0.0.1',help='默认回环；指定公司IPv4须提供匹配的部署配置')
    serve.add_argument('--codrax-executable',help='为尚未登记的默认槽位指定当前账号可执行的Codrax路径')
    serve.add_argument('--codrax-cwd',help='新登记Codrax的工作目录，不覆盖已有槽位配置')
    root=commands.add_parser('add-root');root.add_argument('project');root.add_argument('path');root.add_argument('--label',required=True)
    profile=commands.add_parser('add-profile');profile.add_argument('config');profile.add_argument('--name',required=True);profile.add_argument('--project')
    backup=commands.add_parser('backup');backup.add_argument('destination');backup.add_argument('--full',action='store_true')
    backup.add_argument('--compression',choices=('deflated','stored'),default='deflated')
    backup.add_argument('--progress',action='store_true')
    backup.add_argument('--omit-completed-work',action='store_true',help='排除已完成任务的可重建工作数据，需 --full')
    backup.add_argument('--omit-raw-traces',action='store_true',help='原始 Trace 留在原处，仅备份其登记信息，需 --full')
    restore=commands.add_parser('restore');restore.add_argument('archive')
    reindex=commands.add_parser('reindex-report',help='只升级指定任务的报告查询索引，不运行Trace分析')
    reindex.add_argument('--job-id',required=True,help='完整任务ID或唯一八位尾号')
    locate=commands.add_parser('locate-task',help='按前端任务编号定位执行日志、结果和过程目录')
    locate.add_argument('job',help='完整任务 ID、去掉 job- 的编号或唯一八位尾号')
    args=parser.parse_args(argv)
    if args.command=='restore':
        from .operations import restore
        restore(args.archive,args.workspace);print('恢复完成；检查授权和待恢复任务后再启动。');return
    # Backup must snapshot the existing schema before the new service migrates
    # it. Constructing Store is read-only; initialize belongs to other commands.
    store=Store(args.workspace)
    if args.command=='check-deployment':
        from .deployment import load_deployment
        from .shared_directories import deployment_impact
        settings=load_deployment(args.deployment,args.port)
        if not store.path.is_file():parser.error('须指定已有服务工作目录。')
        with store.db() as db:
            store.check_storage_layout(db,settings.get('storage'))
            if args.check_full_backup:
                from .operations import require_full_backup_support
                require_full_backup_support(store.runtime_storage(db=db))
            impact=deployment_impact(db,settings.get('shared_directories'))
        print(json.dumps(impact,ensure_ascii=False),flush=True)
        if impact['datasets']:
            if not args.warn_stale_registrations:
                raise SystemExit('共享目录授权与已准备数据不一致，请核对目录或处理失效登记。')
            print(f"告警：共享目录授权变更影响 {len(impact['datasets'])} 份已准备数据、{len(impact['jobs'])} 个关联任务。"
                  "继续部署，仍拦截依赖失效输入的分析、重跑和恢复。请核对原授权或重新接入数据。",file=sys.stderr)
        return
    if args.command=='locate-task':
        if not store.path.is_file():parser.error('须指定已有服务工作目录。')
        from .job_progress import progress_directory
        from .worker import execution_run
        from ..runtime_storage import artifact_directories

        with store.db() as db:
            matches=db.execute('SELECT * FROM jobs WHERE id=? OR id=? OR substr(id,-8)=? LIMIT 2',
                               (args.job,'job-'+args.job,args.job)).fetchall()
            if not matches:raise SystemExit('未找到任务。')
            if len(matches)>1:raise SystemExit('尾号对应多个任务，请使用完整任务 ID。')
            job=matches[0];job_id=job['id']
            attempts=db.execute('SELECT number FROM attempts WHERE job_id=? ORDER BY number',(job_id,)).fetchall()
            artifacts=[dict(row) for row in db.execute('SELECT name,path,state FROM artifacts WHERE job_id=? ORDER BY name',(job_id,))]
        locations=[]
        for (number,) in attempts:
            log=store.root/'logs'/f'{job_id}-{number}.log'
            progress=progress_directory(store.root,job_id,number)
            locations.append(dict(attempt=number,log=str(log) if log.is_file() else None,
                                  progress=str(progress) if progress.is_dir() else None))
        process={}
        if job['engine_run_id']:
            run=execution_run(store,job)
            process['run']=str(run)
            storage=json.loads(job['projection'] or '{}').get('runtime_storage')
            for name in ('native-unit-checkpoints','native-planning-results','case-inputs','completed-frames'):
                paths=[str(p) for p in artifact_directories(run,name,storage=storage) if p.is_dir()]
                if paths:process[name]=paths[0] if len(paths)==1 else paths
        print(json.dumps(dict(job_id=job_id,run_id=job['engine_run_id'],attempts=locations,
                              artifacts=artifacts,process=process),ensure_ascii=False,indent=2))
        return
    if args.command=='reindex-report':
        if not store.path.is_file():parser.error('须指定已有服务工作目录，不创建新数据库。')
        from .agent_frame_scope import select_report
        from .report_index import backfill
        with store.db() as db:
            jobs=[dict(row) for row in db.execute('SELECT id,status FROM jobs WHERE id=? OR substr(id,-8)=? LIMIT 2',
                                                (args.job_id,args.job_id))]
        selected=select_report(args.job_id,dict(jobs=jobs))
        if selected['status']!='selected':raise SystemExit(selected['message'])
        job=next(row for row in jobs if row['id']==selected['job_id'])
        if job['status'] not in ('completed','partial'):raise SystemExit('仅允许升级已完成或部分完成任务的查询索引。')
        path=backfill(store,job['id'])
        print(json.dumps(dict(job_id=job['id'],report_index=str(path),analysis_rerun=False),ensure_ascii=False))
        return
    if args.command=='backup' and not store.path.is_file():
        parser.error('Backup requires an existing service.sqlite; no source database was created.')
    if args.command!='backup':store.initialize()
    if args.command=='init':
        from .auth import Auth
        with store.db() as db:
            if db.execute('SELECT 1 FROM users LIMIT 1').fetchone():raise SystemExit('已有账号；不覆盖初始化。')
        username=input('初始登录账号: ').strip()
        password=getpass.getpass('密码（非空，不回显）: ')
        if password!=getpass.getpass('再次输入密码: '):raise SystemExit('两次密码不一致。')
        Auth(store).create_user(username,password,admin=True)
        basic_profile(store);print('初始化完成；账号和密码未写入日志。')
    elif args.command in ('reset-account','reset-admin'):
        from .auth import Auth
        password=getpass.getpass('新的账号密码（服务须先停止）: ')
        if password!=getpass.getpass('再次输入密码: '):raise SystemExit('两次密码不一致。')
        Auth(store).recover_local_admin(args.username,password);print('离线恢复完成；请重新登录。')
    elif args.command=='doctor':
        import importlib.metadata
        for name in ('fastapi','uvicorn','argon2-cffi','psutil','numpy'):
            print(name,importlib.metadata.version(name))
        from .processes import process_identity
        import os
        print('Python',sys.version.split()[0]);print('进程身份',process_identity(os.getpid()))
        with store.db() as db:print('账号已初始化',bool(db.execute('SELECT 1 FROM users LIMIT 1').fetchone()))
        with store.db() as db:
            for row in db.execute('SELECT p.project_id,p.used_bytes,p.reserved_bytes,p.available_files,'
                                  '(SELECT COUNT(*) FROM input_capacity_reservations r WHERE r.project_id=p.project_id AND r.external_owner=2) '
                                  'FROM input_capacity_projects p ORDER BY p.project_id'):
                print('input_capacity project=%s used_bytes=%s reserved_bytes=%s available_files=%s unconfirmed_external_owners=%s'%tuple(row))
        print('监听策略: 仅 127.0.0.1；不会开放防火墙。')
    elif args.command=='add-root':
        # A local administrator grants an explicit directory, never an HTTP path.
        from .inputs import resolve_relative
        path=Path(args.path).absolute();resolve_relative(path,'.')
        with store.db(write=True) as db:
            if not db.execute('SELECT 1 FROM projects WHERE id=?',(args.project,)).fetchone():raise SystemExit('项目不存在。')
            key=identity('root');db.execute('INSERT INTO import_roots(id,project_id,path,label) VALUES(?,?,?,?)',(key,args.project,str(path),args.label));audit(db,None,'root.grant',key,args.project)
        print(key)
    elif args.command=='backup':
        from .operations import backup
        from .backup_progress import BackupProgress
        backup(store,args.destination,full=args.full,compression=args.compression,
               progress=BackupProgress() if args.progress else None,omit_completed_work=args.omit_completed_work,
               omit_raw_traces=args.omit_raw_traces);print('备份完成。')
    elif args.command=='add-profile':
        data=Path(args.config).read_bytes()
        if len(data)>1024*1024:raise SystemExit('配置文件超过1MiB。')
        config=json.loads(data)
        if not isinstance(config,dict) or config.get('schema')!='perfsage-vnext-config/1' or type(config.get('workers')) is not int or config['workers']<1:raise SystemExit('须提供完整、已批准的vNext配置。')
        with store.db(write=True) as db:
            if args.project and not db.execute('SELECT 1 FROM projects WHERE id=?',(args.project,)).fetchone():raise SystemExit('项目不存在。')
            key=identity('profile');db.execute('INSERT INTO profiles(id,project_id,name,config) VALUES(?,?,?,?)',(key,args.project,args.name,encode(config)));audit(db,None,'profile.register',key,args.project)
        print(key)
    else:
        if not 1024<=args.port<=65535:raise SystemExit('端口须为1024～65535。')
        basic_profile(store)
        from .default_codrax import connect_defaults
        import os
        os.environ.setdefault('PERFSAGE_FRAME_MARKER_STATS',str(store.root/'frame-marker-statistics.sqlite'))
        if args.codrax_executable:
            path=Path(args.codrax_executable).expanduser().resolve()
            if not path.is_file() or not os.access(path,os.X_OK):raise SystemExit('Codrax路径不存在或当前账号不可执行。')
            args.codrax_executable=str(path)
        if args.codrax_cwd:
            cwd=Path(args.codrax_cwd).expanduser().resolve()
            if not cwd.is_dir():raise SystemExit('Codrax工作目录不存在。')
            args.codrax_cwd=str(cwd)
        from .scheduler import Scheduler
        from .app import create_app
        import uvicorn
        host='127.0.0.1:'+str(args.port)
        settings=dict(hosts=(host,),origins=('http://'+host,),secure=False,limits=None)
        if args.deployment:
            from .deployment import load_deployment
            settings=load_deployment(args.deployment,args.port)
        connect_defaults(store,executable=args.codrax_executable,cwd=args.codrax_cwd,
                         configuration=settings.pop('codrax',None))
        if args.listen_ip!='127.0.0.1' and not args.deployment:raise SystemExit('指定监听IP时须提供 --deployment 配置文件。')
        from .deployment import validate_listener
        validate_listener(settings,args.listen_ip,args.port)
        store.configure_storage(settings.get('storage'))
        from .shared_directories import configure, deployment_impact
        directories=settings.pop('shared_directories',None)
        def install_directories():
            with store.db() as db:impact=deployment_impact(db,directories)
            if impact['datasets']:
                print('共享目录不可用，相关任务将被拦截 '+json.dumps(impact),file=sys.stderr,flush=True)
            configure(store,directories)
        scheduler=Scheduler(store,limits=settings['limits'],summary_model=settings.get('assistant_model'),
                            before_recovery=install_directories)
        root=Path(__file__).resolve().parents[3]
        if (sys.platform=='linux' and args.deployment and root.parent.name=='releases'
                and root.parent.parent==store.root.parent and (root/'release.json').is_file()):
            import signal
            from .online_release import supervise
            from .result_archives import ResultArchives
            from .evolution_collection import configure as configure_gaps
            configure_gaps(store,settings.get('evolution_gap_collection'))
            archives=ResultArchives(store,settings.get('result_archive_root'))
            scheduler.result_cleanup.archives=archives
            scheduler.release_root=root
            signal.signal(signal.SIGUSR1,lambda *_: scheduler.notify_revocation())
            scheduler.start()
            try:supervise(root,store.root,args.deployment,args.listen_ip,args.port)
            finally:
                scheduler.stop()
                archives.pool.shutdown(wait=True)
            return
        scheduler.start()
        try:
            from ..runtime.cluster_monitor import from_environment
            app=create_app(store.root,scheduler=scheduler,cluster_monitor=from_environment(),**settings)
            uvicorn.run(app,host=args.listen_ip,port=args.port,workers=1,proxy_headers=False,access_log=False)
        finally:scheduler.stop()


if __name__=='__main__':main()
