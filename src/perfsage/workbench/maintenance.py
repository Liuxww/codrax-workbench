"""Operator storage inventory and bounded, category-specific maintenance."""
from collections import Counter
import logging
import os
from pathlib import Path
import shutil
import time

from fastapi import Header, Request

from ..vnext.task_publication import PublicationGate
from .contracts import API_PREFIX, WorkbenchError
from .storage import audit

LOG = logging.getLogger(__name__)
CATEGORIES = ('traces','uploads','completed_work','failed_work','cancelled_jobs','prepared_datasets','worker_logs','agent_metrics','archive')


class Report:
    def __init__(self, selected, dry_run):
        self.now = time.time()
        self.dry_run = dry_run
        self.items = {name:dict(candidate_files=0,candidate_bytes=0,removed_files=0,
                                removed_bytes=0,skipped=Counter()) for name in selected}
        self.errors = Counter()
        self.exempt={'datasets':set(),'jobs':set()}
        self.opened = set()
        if os.name != 'nt':
            import psutil
            for proc in psutil.process_iter():
                try:
                    self.opened.update(os.path.normcase(item.path) for item in proc.open_files())
                except (psutil.NoSuchProcess,psutil.AccessDenied):
                    continue

    def skip(self, category, reason):
        self.items[category]['skipped'][reason] += 1

    def protected(self,category,kind,key):
        if key not in self.exempt[kind]:return False
        self.skip(category,'cleanup_exempt')
        return True

    def plan(self, category, paths):
        size = 0
        for p in paths:
            if os.name == 'nt':
                # Share mode zero conflicts with live read/write/delete handles.
                # Probe only cleanup candidates, including for preview.
                import _winapi
                try:
                    handle = _winapi.CreateFile(str(p), _winapi.GENERIC_READ, 0, 0,
                                                _winapi.OPEN_EXISTING, 0, 0)
                except OSError as error:
                    if error.winerror != 32:  # ERROR_SHARING_VIOLATION
                        raise
                    self.skip(category,'open_file')
                    return False
                _winapi.CloseHandle(handle)
            elif os.path.normcase(str(p.absolute())) in self.opened:
                self.skip(category,'open_file')
                return False
            size += p.stat().st_size
        item = self.items[category]
        if category=='cancelled_jobs':item['candidate_jobs']+=1
        if category=='prepared_datasets':item['candidate_datasets']+=1
        item['candidate_files'] += len(paths)
        item['candidate_bytes'] += size
        return not self.dry_run

    def done(self, category, count, size):
        item = self.items[category]
        item['removed_files'] += count
        item['removed_bytes'] += size

    def failed(self, category):
        self.errors[category] += 1
        LOG.exception('stage=storage_maintenance category=%s status=deferred',category)

    def result(self):
        totals = {field:sum(item[field] for item in self.items.values())
                  for field in ('candidate_bytes','candidate_files','removed_files','removed_bytes')}
        return dict(dry_run=self.dry_run, categories=self.items, errors=dict(self.errors),
                    skipped=sum(sum(v['skipped'].values()) for v in self.items.values()), **totals)


def _completed(store, report, stopped):
    from .result_cleanup_plan import completed_run_plans, ProtectedPathSnapshot
    from .worker import execution_workspace
    from ..result_retention import clean_completed_run
    with store.db() as db:
        snapshot = ProtectedPathSnapshot(db)
        for plan in completed_run_plans(store,protected_snapshot=snapshot):
            if stopped and stopped():return
            try:
                with PublicationGate(execution_workspace(store,plan),plan['run_id']).hold(timeout_seconds=0):
                    current = next((p for p in completed_run_plans(store,plan['job_id'],protected_snapshot=snapshot)
                                    if p['run']==plan['run']),None)
                    if not current:
                        report.skip('completed_work','changed')
                        continue
                    clean_completed_run(current['run'],'completed',protected_paths=current['protected'],maintenance=report)
            except TimeoutError:
                report.skip('completed_work','busy')
            except Exception:
                report.failed('completed_work')


def _prepared_datasets(store, report, stopped, actor):
    from .dataset_deletion import delete_dataset
    category='prepared_datasets'
    report.items[category].update(candidate_datasets=0,removed_datasets=0)
    with store.db() as db:
        rows=db.execute("""SELECT id,status,created,revision FROM datasets
            WHERE status != 'deleted' AND created < ? ORDER BY created,id""",
            (report.now-30*86400,)).fetchall()
    for row in rows:
        if stopped and stopped():return
        if report.protected(category,'datasets',row['id']):continue
        try:
            delete_dataset(store,row['id'],actor or dict(id=None,admin=True),maintenance=report,expected=row)
        except TimeoutError:
            report.skip(category,'busy')
        except WorkbenchError as error:
            if error.code in ('dataset_in_use','task_must_stop_before_delete','state_conflict','not_found'):
                report.skip(category,error.code)
            else:report.failed(category)
        except Exception:
            report.failed(category)


def run_cleanup(store, archives=None, *, dry_run=True, categories=CATEGORIES, stopped=None, actor=None):
    from .version_trace_retention import reconcile
    from .version_trace_history import sweep_history
    from .input_capacity import recover_stopped_writers
    from .maintenance_jobs import clean_jobs, clean_cancelled
    started=time.monotonic()
    LOG.info('stage=storage_maintenance status=started dry_run=%s categories=%s',dry_run,categories)
    report = Report(categories,dry_run)
    # Both maintenance entry points and exemption updates share the nightly gate.
    with store.db() as db:
        for (setting,) in db.execute("SELECT key FROM settings WHERE key GLOB 'cleanup-exempt:*'"):
            _,kind,key=setting.split(':',2)
            report.exempt[kind].add(key)
    actions = [('cancelled_jobs',lambda:clean_cancelled(store,archives,report,stopped,actor)),
               ('prepared_datasets',lambda:_prepared_datasets(store,report,stopped,actor)),
               ('traces',lambda:reconcile(store,stopped=stopped,report=report)),
               ('traces',lambda:sweep_history(store,stopped=stopped,report=report)),
               ('uploads',lambda:recover_stopped_writers(store,maintenance=report)),
               ('completed_work',lambda:_completed(store,report,stopped))]
    for category,action in actions:
        if category not in report.items or (stopped and stopped()):continue
        LOG.info('stage=storage_maintenance category=%s elapsed_seconds=%.3f',category,time.monotonic()-started)
        try:action()
        except Exception:report.failed(category)
    if set(categories).intersection(('worker_logs','agent_metrics','failed_work','archive')):
        LOG.info('stage=storage_maintenance category=jobs elapsed_seconds=%.3f',time.monotonic()-started)
        try:clean_jobs(store,archives,report,stopped,actor)
        except Exception:report.failed('jobs')
    LOG.info('stage=storage_maintenance status=finished elapsed_seconds=%.3f',time.monotonic()-started)
    return report.result()


def _tree_size(roots):
    # Only the explicit inventory GET walks directory trees. Do not traverse links.
    def paths():
        for root in set(roots):
            if root.is_symlink() or not root.is_dir() or root.resolve()!=root.absolute():continue
            for directory,_,files in os.walk(root,followlinks=False):
                for name in files:yield Path(directory)/name
    return _size(paths())


def filesystem_usage(store, archives):
    """Only filesystem counters. No inventory, directory walks or publication gates."""
    from ..runtime_storage import ROOTS,SHARDS
    result = {}
    storage=store.runtime_storage()
    roots=dict(workspace=store.root)
    roots.update((role,storage[role]) for role in ROOTS if role in storage)
    for role in SHARDS.values():
        for index,path in enumerate(storage.get(role,()),1):
            roots[f'{role}:{index}']=path
    if archives and archives.root:roots['archive']=archives.root
    for name,path in roots.items():
        try:
            usage = shutil.disk_usage(path)
            result[name] = dict(total_bytes=usage.total,used_bytes=usage.used,free_bytes=usage.free)
        except OSError:
            result[name] = dict(unavailable=True)
    return result


def inventory(store, archives):
    result=filesystem_usage(store,archives)
    counts = {}
    with store.db() as db:
        for name,sql in [('registered_inputs','SELECT DISTINCT storage_path FROM assets WHERE available=1'),
                         ('published_results',"SELECT DISTINCT path FROM artifacts WHERE state='published'")]:
            paths = [Path(row[0]) for row in db.execute(sql)]
            counts[name] = _size(paths)
        from .version_lifecycle import _RETAINED_VERSION_DATASETS
        from .version_trace_files import cache_directory
        from .worker import execution_run
        storage=store.runtime_storage(db=db)
        datasets=list(db.execute('SELECT id,project_id '+_RETAINED_VERSION_DATASETS))
        jobs=[dict(r) for r in db.execute("SELECT * FROM jobs WHERE engine_run_id IS NOT NULL AND kind='analysis'")]
    counts['version_downloads']=_tree_size(cache_directory(store,row['project_id'],row['id'],storage=storage)
                                           for row in datasets)
    counts['agent_metrics']=_tree_size((store.root/'progress').glob('*/codrax*'))
    runs=set()
    for job in jobs:
        try:runs.add(execution_run(store,job))
        except (WorkbenchError,ValueError,KeyError):continue
    from ..result_retention import WORK_DIRECTORIES
    counts['analysis_work']=_tree_size(run/name for run in runs for name in WORK_DIRECTORIES)
    counts['worker_logs'] = _size((store.root/'logs').glob('*.log'))
    return dict(filesystems=result,local_files=counts,archive_configured=bool(archives and archives.root))


def _size(paths):
    count = size = missing = 0
    for path in paths:
        try:
            if path.is_symlink() or not path.is_file():
                missing += 1
                continue
            size += path.stat().st_size
            count += 1
        except OSError:
            missing += 1
    return dict(files=count,bytes=size,unavailable=missing)


def register_maintenance(app,store,auth,user,archives):
    def authorize(request,mutation):
        return auth.require_admin(user(request,mutation))

    def execute(actor,dry_run,names,include_storage=False):
        selected=tuple(dict.fromkeys(x.strip() for x in names.split(',')))
        if selected==('all',):selected=CATEGORIES
        if not set(selected).issubset(CATEGORIES):
            raise WorkbenchError('invalid_cleanup_category',422)
        acquired=False
        try:
            with PublicationGate(store.root/'version-trace-recovery','nightly').hold(timeout_seconds=0):
                acquired=True
                if not dry_run:
                    with store.db(write=True) as db:
                        audit(db,actor['id'],'maintenance.cleanup_requested',details=dict(categories=selected))
                result=run_cleanup(store,archives,dry_run=dry_run,categories=selected,actor=actor)
                if include_storage:result.update(inventory(store,archives))
                if not dry_run:
                    with store.db(write=True) as db:
                        audit(db,actor['id'],'maintenance.cleanup_completed',details=result)
                return result
        except TimeoutError as error:
            if not acquired:
                raise WorkbenchError('maintenance_busy',409,'存储维护锁已被占用，请检查正在执行的清理或预览。',retryable=True) from error
            LOG.exception('stage=storage_maintenance status=timeout dry_run=%s categories=%s',dry_run,selected)
            raise WorkbenchError('maintenance_timeout',504,'存储维护执行超时，请检查服务日志并核对执行结果。') from error

    @app.get(API_PREFIX+'/maintenance/storage',tags=['存储维护'],summary='查看磁盘占用及清理预估',
             description='各存储位置可能共用磁盘。候选字节为文件逻辑大小，归档占用另计。')
    def storage_inventory(request:Request):
        return execute(authorize(request,False),True,'all',True)

    @app.post(API_PREFIX+'/maintenance/cleanup',tags=['存储维护'],summary='预览或执行存储清理',
              description='管理员从 GET /api/workbench/v1/session 获取 csrf。默认仅预览。设置 dry_run=false 会删除过期数据。'
                          'categories 填 all 或逗号分隔的 '+', '.join(CATEGORIES)+'。'
                          'all 和 cancelled_jobs 会永久删除取消超过 14 天的任务、结果及独占的托管数据，保留共享输入和外部原件。'
                          'all 和 prepared_datasets 会清理创建超过 30 天的所有状态的数据集及独占托管文件，跳过任务占用的数据，保留历史任务和报告，重跑需重新接入数据。'
                          '配置归档后，归档报告需要加载后查看。')
    def cleanup(request:Request,dry_run:bool=True,categories:str='all',
                csrf:str=Header(...,alias='X-CSRF-Token')):
        return execute(authorize(request,True),dry_run,categories)
