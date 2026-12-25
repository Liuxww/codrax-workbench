"""Retention for job-owned logs, disposable scratch and verified archives."""
from contextlib import ExitStack
import json
import re
from pathlib import Path

from ..result_retention import _owned_files
from ..vnext.task_publication import PublicationGate
from .deletion_safety import require_engine_stopped
from .job_progress import progress_directory
from .result_cleanup_plan import ProtectedPathSnapshot, _live
from .version_trace_retention import gate
from .worker import execution_run, execution_workspace

DAY = 86400
AGE = {'failed_work':7,'worker_logs':30,'agent_metrics':14,'archive':30}
SCRATCH = ('tmp','temp','stage-cache','trace-parse-cache','trace_cache','io-conversion-cache.sqlite.artifacts')
METRIC = re.compile(r'(?:codrax-progress-[0-9a-f]{24}|[0-9]+)\.(?:json|tmp)')


def _targets(store, job, category, attempts):
    if category=='failed_work':
        run=execution_run(store,job)
        if not run.is_dir() or run.is_symlink() or run.resolve()!=run.absolute():return
        if any((run/name).exists() for name in ('native-continuation-pending.json','case-receipts.json',
                                                'native-unit-order.json','native-unit-checkpoints','case-checkpoints')):
            return
        if any(run.glob('checkpoint-*.json')):return
        for name in SCRATCH:
            path=run/name
            if path.is_dir():yield run,path
        for path in run.iterdir():
            if path.is_file() and path.suffix in ('.tmp','.part'):yield run,path
        return
    for number in attempts:
        if category=='worker_logs':
            yield store.root,store.root/'logs'/(job['id']+'-'+str(number)+'.log')
        else:
            root=progress_directory(store.root,job['id'],number)
            for name in ('codrax','codrax-metrics'):
                directory=root/name
                if directory.is_dir() and not directory.is_symlink():
                    for path in directory.iterdir():
                        if METRIC.fullmatch(path.name) and path.is_file():yield store.root,path


def _dispose(store,db,snapshot,job,category,attempts,report):
    from .version_trace_history import _unchanged
    cutoff=report.now-AGE[category]*DAY
    protected=snapshot.paths
    for root,path in _targets(store,job,category,attempts):
        if not path.exists():continue
        if protected.blocks(path):
            report.skip(category,'registered')
            continue
        tree=_owned_files(root,path)
        files=[(p,p.stat()) for p in tree if p.is_file()]
        if not files or any(s.st_mtime>cutoff or s.st_nlink!=1 for _,s in files):
            report.skip(category,'recent_or_shared')
            continue
        if not report.plan(category,[p for p,_ in files]):continue
        for p,info in files:
            if not _unchanged(p,info) or p.resolve()!=p.absolute():
                report.skip(category,'file_changed')
                continue
            # A new resume or registration invalidates this sweep's read snapshot.
            with store.db(write=True,write_wait_seconds=.2):
                if db.execute('PRAGMA data_version').fetchone()[0]!=snapshot.version:
                    report.skip(category,'catalog_changed')
                    return
                p.unlink()
            report.done(category,1,info.st_size)
        for directory in sorted((p for p in tree if p.is_dir()),key=lambda p:len(p.parts),reverse=True):
            if not any(directory.iterdir()):directory.rmdir()


def _archive(store,db,archives,job,report,actor):
    from .result_artifact_names import RESULT_NAMES
    from .artifacts import _controlled
    saved=db.execute('SELECT state,updated FROM result_archives WHERE job_id=?',(job['id'],)).fetchone()
    if saved and (saved['state']!='local' or saved['updated']>report.now-30*DAY):
        report.skip('archive','stored_or_recent')
        return
    rows=list(db.execute("SELECT name,path,state FROM artifacts WHERE job_id=?",(job['id'],)))
    if not rows or any(r['state']!='published' or r['name'] not in RESULT_NAMES for r in rows):
        report.skip('archive','incomplete')
        return
    paths=[]
    for row in rows:
        path=_controlled(store,job['project_id'],row['path'])
        if (not path.is_file() or path.name!=row['name'] or path.stat().st_mtime>report.now-30*DAY or
                db.execute('SELECT 1 FROM artifacts WHERE path=? AND job_id<>? UNION ALL SELECT 1 FROM assets WHERE storage_path=?',
                           (str(path),job['id'],str(path))).fetchone()):
            report.skip('archive','recent_or_shared')
            return
        paths.append(path)
    if db.execute("SELECT 1 FROM jobs WHERE project_id=? AND status NOT IN ('completed','partial','failed','cancelled') LIMIT 1",
                  (job['project_id'],)).fetchone():
        report.skip('archive','project_in_use')
        return
    if not report.plan('archive',paths):return
    sizes=[p.stat().st_size for p in paths]
    archives.submit(job,'archive',dict(actor or {'id':job['creator']},maintenance=True,automatic=actor is None)).result()
    removed=[size for size,path in zip(sizes,paths) if not path.exists()]
    report.done('archive',len(removed),sum(removed))
    if len(removed)!=len(paths):
        report.skip('archive','transfer_incomplete')
        report.errors['archive']+=1


def clean_cancelled(store,archives,report,stopped,actor):
    from .contracts import WorkbenchError
    from .job_deletion import delete_job
    category='cancelled_jobs'
    report.items[category].update(candidate_jobs=0,removed_jobs=0)
    # A queued resume can be cancelled before a new attempt is allocated.
    with store.db() as db:
        jobs=db.execute("""SELECT j.id,j.updated,j.attempt FROM jobs j
            LEFT JOIN attempts a ON j.explicit_resume=0 AND a.job_id=j.id
                AND a.number=j.attempt AND a.status='cancelled'
            WHERE j.status='cancelled' AND COALESCE(a.finished,j.updated) < ?
            ORDER BY j.updated,j.id""",(report.now-14*DAY,)).fetchall()
    for job in jobs:
        if stopped and stopped():return
        if report.protected(category,'jobs',job['id']):continue
        try:
            delete_job(store,job['id'],actor,archives,maintenance=report,expected=job)
        except TimeoutError:
            report.skip(category,'busy')
        except WorkbenchError as error:
            if error.code in ('task_data_in_use','task_must_stop_before_delete','state_conflict','not_found'):
                report.skip(category,error.code)
            else:report.failed(category)
        except Exception:
            report.failed(category)


def clean_jobs(store,archives,report,stopped,actor):
    categories=[k for k in AGE if k in report.items]
    if 'archive' in categories and not (archives and archives.root):
        categories.remove('archive')
        report.skip('archive','not_configured')
    if not categories:return
    with store.db() as db:
        snapshot=ProtectedPathSnapshot(db)
        jobs=[dict(row) for row in db.execute('SELECT * FROM jobs WHERE updated<=?',
                                              (report.now-min(AGE[k] for k in categories)*DAY,))]
        for job in jobs:
            if stopped and stopped():return
            key=job['id']
            if not re.fullmatch('[A-Za-z0-9_-]+',key):continue
            for category in categories:
                if stopped and stopped():return
                if job['updated']>report.now-AGE[category]*DAY:continue
                if category=='archive' and (job['kind']!='analysis' or job['status']!='completed'):continue
                if job['status']=='cancelled':continue  # Retain the entire job for 14 days.
                if category=='failed_work' and (job['status']!='failed' or not job['engine_run_id']):continue
                if report.protected(category,'jobs',key):continue
                try:
                    with ExitStack() as locks:
                        for lock in (PublicationGate(store.root/'task-deletions',key),gate(store,key)):
                            locks.enter_context(lock.hold(timeout_seconds=0))
                        snapshot.read()
                        current=db.execute('SELECT * FROM jobs WHERE id=?',(key,)).fetchone()
                        if (not current or dict(current)!=job or job['explicit_resume'] or _live(job)
                                or job['status'] not in ('completed','cancelled','failed','partial')
                                or json.loads(job['projection'] or '{}').get('deletion_plan')):
                            report.skip(category,'active_or_changed')
                            continue
                        if category in ('archive','failed_work'):
                            if not job['engine_run_id'] or db.execute(
                                    'SELECT 1 FROM jobs WHERE project_id=? AND engine_run_id=? AND id<>?',
                                    (job['project_id'],job['engine_run_id'],key)).fetchone():
                                report.skip(category,'shared_or_unknown_run')
                                continue
                            require_engine_stopped(store,job)
                        if category=='archive':
                            _archive(store,db,archives,job,report,actor)
                            continue
                        if category=='failed_work':
                            run=execution_run(store,job)
                            if not run.is_dir() or run.resolve()!=run.absolute():continue
                            locks.enter_context(PublicationGate(execution_workspace(store,job),
                                                job['engine_run_id']).hold(timeout_seconds=0))
                            locks.enter_context(PublicationGate(run.parent,run.name,
                                                filename='native-execution.lock').hold(timeout_seconds=0))
                        attempts=[r[0] for r in db.execute('SELECT number FROM attempts WHERE job_id=?',(key,))]
                        _dispose(store,db,snapshot,job,category,attempts,report)
                except TimeoutError:
                    report.skip(category,'busy')
                except Exception:
                    report.failed(category)
