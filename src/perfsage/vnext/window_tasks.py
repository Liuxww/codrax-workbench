"""Thin platform task protocol. Hosting, auth and queue ownership stay external.

Window and Trace tasks delegate to their existing execution engines.
"""
from pathlib import Path
from functools import lru_cache
from threading import Event, local
from contextlib import closing, contextmanager, ExitStack
from time import time
from uuid import uuid4
import json
import logging
import re
import sqlite3
from .catalog import Catalog, _acquire_transaction, _acquire_writer
from .contracts import stable_id
from .importer import digest, registered_input_path as _input_path
from .window_inputs import validate_window_rows
from ..report_recovery import atomic_text
from .task_publication import PublicationGate
from ..failure_diagnostics import preserve_failure

SCHEMA='''CREATE TABLE IF NOT EXISTS window_task(
 request_id TEXT PRIMARY KEY,run_id TEXT UNIQUE,payload TEXT,status TEXT,
 cancel_requested INTEGER DEFAULT 0,owner TEXT,lease_until REAL DEFAULT 0);'''
TASK_DATABASE='window-tasks.sqlite'
VERSION='window-task/1'
TASK_LEASE_SECONDS=120
HEARTBEAT_INTERVAL_SECONDS=20
HEARTBEAT_RETRY_SECONDS=.1
LOG=logging.getLogger(__name__)


def _terminal_status(result,kind):
    """Task completion follows execution, not startup explanation coverage."""
    terminal=str(result.get('status','completed')).lower()
    if (kind=='startup' and terminal=='partial' and not result.get('errors') and
            str(result.get('execution_status','')).lower() in ('succeeded','completed','pass')):
        terminal='completed'
    return ('cancelled' if terminal=='cancelled' else 'failed' if terminal in ('failed','fail')
            else 'partial' if terminal=='partial' else 'completed')


class EngineChangedError(ValueError):
    """Stable classification for a frozen task that cannot reuse checkpoints."""
    code='analysis_engine_changed'


class _TaskStore(Catalog):
    """Use the catalog transaction policy with a task-only schema."""

    def initialize(self):
        if self.path.is_file():
            with self.db(write=False) as db:
                if db.execute('PRAGMA user_version').fetchone()[0]==1:return
        legacy=self.path.with_name('catalog.sqlite')
        with ExitStack() as stack:
            source=None
            if legacy.is_file():
                existing=stack.enter_context(read_task_database(legacy))
                if existing is not None:
                    source=stack.enter_context(closing(sqlite3.connect(str(legacy),timeout=30)))
                    _acquire_transaction(source)
                    if source.execute("SELECT 1 FROM window_task WHERE status='running' AND lease_until>? LIMIT 1",(time(),)).fetchone():
                        raise RuntimeError('stop legacy window task workers and wait for their leases to expire before migration')
            db=stack.enter_context(closing(sqlite3.connect(str(self.path),timeout=30)))
            _acquire_writer(db,'PRAGMA journal_mode=WAL')
            _acquire_transaction(db)
            if db.execute('PRAGMA user_version').fetchone()[0]==1:return
            with db:
                db.execute(SCHEMA)
                if source is not None:
                    rows=source.execute('SELECT request_id,run_id,payload,status,cancel_requested,owner,lease_until FROM window_task')
                    db.executemany('INSERT INTO window_task VALUES(?,?,?,?,?,?,?)',rows)
                db.execute('PRAGMA user_version=1')


def _catalog(workspace):return _TaskStore(Path(workspace).resolve()/TASK_DATABASE)


def task_database_path(workspace):
    """Select the task authority, including workspaces awaiting migration."""
    workspace=Path(workspace).absolute()
    path=workspace/TASK_DATABASE
    return path if path.exists() or path.is_symlink() else workspace/'catalog.sqlite'


@contextmanager
def read_task_database(path):
    """Read task rows without creating a database for an unknown workspace."""
    if path.name==TASK_DATABASE:
        with _TaskStore(path).db(write=False) as db:
            yield db
    elif path.is_file():
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
            yield db if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='window_task'").fetchone() else None
    else:
        yield None


def _engine_revision():
    return _engine_revisions(canonical_only=True)[0]


@lru_cache(maxsize=4096)
def _source_digest(path,stamp,digest_file):
    return digest_file(path)


def _engine_revisions(*,canonical_only=False,expected=None):
    """Exact reviewed source aliases; all other code and kernel bytes stay frozen."""
    policy=json.loads(Path(__file__).with_name('resume_compatibility.json').read_text(encoding='utf-8'))
    if policy.get('schema')!='task-resume-compatibility/1':
        raise ValueError('unsupported task resume compatibility policy')
    root=Path(__file__).resolve().parents[1]
    versions=[]
    canonical_sources=policy.get('canonical_sources',{})
    for path in sorted(root.rglob('*.py')):
        relative=path.relative_to(root)
        if relative.parts[0]=='workbench':continue
        stat=path.stat()
        stamp=stat.st_mtime_ns,stat.st_size,stat.st_ctime_ns,stat.st_ino
        value=_source_digest(path,stamp,digest)
        value=canonical_sources.get(relative.as_posix(),{}).get(value,value)
        groups=policy['sources'].get(relative.as_posix(),[])
        equivalents=next((group for group in groups if value in group),[value])
        versions.append([(str(relative),candidate) for candidate in equivalents])
    from ..evolution.runtime import analysis_identity
    governed=analysis_identity()
    if governed is not None:versions.append([('capability_snapshot',governed)])
    from ..native_unit import implementation_identity
    versions.append([('native_unit_implementation',implementation_identity())])
    if canonical_only:return (stable_id('window-engine',[choices[0] for choices in versions]),)
    values=_reviewed_engine_revisions(versions,policy.get('historical_profiles',{}).values())
    return expected in values if expected is not None else tuple(values)


def _reviewed_engine_revisions(versions,profiles):
    """Hash the canonical source set and each explicitly reviewed historical set."""
    canonical=[choices[0] for choices in versions]
    yield stable_id('window-engine',canonical)
    aliases={path.replace('\\','/'):(index,{digest for _,digest in choices})
             for index,(choices,(path,_)) in enumerate(zip(versions,canonical)) if len(choices)>1}
    for profile in profiles:
        if not all(path in aliases and digest in aliases[path][1] for path,digest in profile.items()):continue
        historical=canonical.copy()
        for path,digest in profile.items():
            index=aliases[path][0]
            historical[index]=(canonical[index][0],digest)
        yield stable_id('window-engine',historical)


def _task(db,run_id):
    row=db.execute('SELECT payload,status,cancel_requested,owner FROM window_task WHERE run_id=?',(run_id,)).fetchone()
    if not row:raise ValueError('unknown window task')
    return json.loads(row[0]),row[1],bool(row[2]),row[3]


def _task_lease_control(db,run_id):
    """Read only live fencing columns, never the frozen task payload."""
    row=db.execute('SELECT cancel_requested,owner,status,lease_until FROM window_task WHERE run_id=?',(run_id,)).fetchone()
    if not row:raise ValueError('unknown window task')
    return bool(row[0]),row[1],row[2],row[3]


def _input_identity(path,configuration,registered_digests=None):
    canonical=_input_path(path,configuration,registered_digests)
    identity=((configuration.get('source_contexts') or {}).get(str(canonical)) or {}).get('file_identity')
    if identity:
        return identity['key']
    saved=(registered_digests or {}).get(str(canonical))
    if saved is not None:
        if not isinstance(saved,str) or len(saved)!=64 or any(c not in '0123456789abcdef' for c in saved):
            raise ValueError('invalid registered input digest')
        return saved
    return digest(path)


def _snapshot_files(snapshots,paths,registered_digests=None):
    """Reuse registered identities; hash unregistered auxiliaries once."""
    resolved={}
    for path in paths:
        key=str(path)
        if key not in resolved:resolved[key]=str(_input_path(path,{},registered_digests))
        canonical=resolved[key]
        if canonical not in snapshots:snapshots[canonical]=_input_identity(canonical,{},registered_digests)


def _verify_task_inputs(request,*,imported=False):
    """Analysis inputs need availability; tools/other inputs keep their checks."""
    inputs=list(request.get('inputs',[]))+list(request.get('baseline') or [])
    if request.get('metrics'):inputs.append(request['metrics'])
    inputs.extend(row['trace'] for row in request.get('rows',[]))
    inputs.extend(row['path'] for row in request.get('planned_sources',[]))
    contexts=list((request['configuration'].get('source_contexts') or {}).values())
    contexts.extend((request.get('acquisition_metadata',{}).get('source_contexts') or {}).values())
    for context in contexts:
        inputs.extend(context.get('operation_files',[]))
        inputs.extend(context.get('io_map_files',[]))
        if context.get('io_map_file'):inputs.append(context['io_map_file'])
    analysis_inputs={str(Path(path).absolute() if imported else _input_path(path,request['configuration'],request['sources']))
                     for path in inputs}
    # A durable import owns the observation set. Admission of unfinished
    # units checks the actual files; tools still need their frozen digests.
    sources={path:key for path,key in request['sources'].items()
             if not imported or path not in analysis_inputs}
    if not sources:return
    def verify(item):
        path,identity=item
        if str(_input_path(path,request['configuration'],request['sources'])) in analysis_inputs:
            with Path(path).open('rb'):pass
        elif digest(path)!=identity:raise ValueError('task input content changed')
    from concurrent.futures import ThreadPoolExecutor
    from ..query_runtime import bounded_results
    from .phase_progress import PhaseProgress
    workers=max(1,int(request['configuration'].get('workers',8)))
    with PhaseProgress('task_input_availability',inputs=len(sources),workers=workers) as progress:
        with ThreadPoolExecutor(max_workers=min(workers,len(sources))) as pool:
            for count,_ in enumerate(bounded_results(pool,verify,sources.items(),workers),1):
                progress.update(finished=count)


def submit_window_task(workspace,request_id,rows,*,kind,configuration,registered_digests=None,storage=None,run_id=None):
    if not isinstance(request_id,str) or not request_id.strip():raise ValueError('request_id must be nonempty')
    if kind not in ('fence-gap','startup'):raise ValueError('unsupported window kind')
    if not isinstance(configuration,dict):raise ValueError('configuration must be an operator-provided object')
    rows=validate_window_rows(rows)
    sources={}
    for row in rows:
        path=Path(row['trace']).resolve()
        if not path.is_file():raise ValueError('platform must acquire local Trace before submission')
        row['trace']=str(path)
        if str(path) not in sources:sources[str(path)]=_input_identity(path,configuration,registered_digests)
    request=dict(schema=VERSION,kind=kind,rows=rows,configuration=configuration,sources=sources,
        engine_revision=_engine_revision())
    return _submit(workspace,request_id,request,storage,run_id=run_id)


def submit_trace_task(workspace,request_id,inputs,*,configuration,baseline=None,metrics=None,source_bindings=None,acquisition_metadata=None,registered_digests=None,storage=None,run_id=None):
    return _submit_trace_inputs(workspace,request_id,inputs,configuration=configuration,baseline=baseline,metrics=metrics,kind='trace',source_bindings=source_bindings,acquisition_metadata=acquisition_metadata,registered_digests=registered_digests,storage=storage,run_id=run_id)


def submit_startup_task(workspace,request_id,inputs,*,configuration,baseline=None,registered_digests=None,storage=None,run_id=None):
    """Freeze whole Trace inputs for automatic launch discovery."""
    return _submit_trace_inputs(workspace,request_id,inputs,configuration=configuration,baseline=baseline,kind='startup',registered_digests=registered_digests,storage=storage,run_id=run_id)


def submit_source_plan(workspace,request_id,sources,*,configuration,metrics=None,registered_digests=None,storage=None,run_id=None):
    """Freeze immutable locators; the owning worker acquires bytes per execution."""
    from .source_lifecycle import validate_plan
    if not isinstance(configuration,dict):raise ValueError('configuration must be an object')
    sources=validate_plan(sources)
    if not any(row['side']=='target' for row in sources):raise ValueError('source plan needs target inputs')
    snapshots={}
    _snapshot_files(snapshots,(path for context in (configuration.get('source_contexts') or {}).values()
        for path in list(context.get('operation_files',[]))+list(context.get('io_map_files',[]))+([context['io_map_file']] if context.get('io_map_file') else [])),registered_digests)
    for row in sources:
        if not row.get('acquisition_ref'):snapshots[row['path']]=_input_identity(row['path'],configuration,registered_digests)
    if configuration.get('local_tool_directory'):
        for name in ('scope_catalog.py','io_file_map.py'):
            path=Path(configuration['local_tool_directory'])/name
            if path.is_file():snapshots[str(path.resolve())]=digest(path)
    if metrics is not None:
        metrics=str(Path(metrics).resolve())
        if not Path(metrics).is_file():raise ValueError('metric file missing')
        snapshots[metrics]=_input_identity(metrics,{},registered_digests)
    request=dict(schema=VERSION,kind='trace',metrics=metrics,inputs=[row['path'] for row in sources if row['side']=='target'],
        baseline=[row['path'] for row in sources if row['side']=='baseline'],planned_sources=sources,
        configuration=configuration,sources=snapshots,engine_revision=_engine_revision())
    return _submit(workspace,request_id,request,storage,run_id=run_id)


def _submit_trace_inputs(workspace,request_id,inputs,*,configuration,baseline=None,metrics=None,kind,source_bindings=None,acquisition_metadata=None,registered_digests=None,storage=None,run_id=None):
    """Freeze an explicit Trace file set, not a mutable directory glob."""
    from .importer import _directory_candidates,_trace_candidate
    if not isinstance(configuration,dict):raise ValueError('configuration must be an object')
    def expand(values):
        if not isinstance(values,list) or not values:raise ValueError('inputs must be a nonempty path list')
        found=[]
        for value in values:
            if not isinstance(value,str) or not value:raise ValueError('input path must be a string')
            registered=((configuration.get('source_contexts') or {}).get(str(Path(value).absolute())) or {}).get('file_identity')
            root=_input_path(value,configuration,registered_digests)
            if registered:paths=[root]  # Availability was checked at the facade; execution opens it again.
            elif root.is_file():paths=[root]
            else:
                if not root.exists():raise ValueError('input path missing')
                paths=_directory_candidates(root,configuration.get('trace_conversion'))
            found.extend(str(p) for p in paths if _trace_candidate(p,configuration.get('trace_conversion')))
        if not found:raise ValueError('input has no Trace files')
        return list(dict.fromkeys(found))
    targets=expand(inputs);baselines=expand(baseline) if baseline else []
    # Direct callers may supply a registered identity without a workbench
    # availability check. Preserve the file-only contract, but overlap these
    # single metadata reads instead of resolving every ancestor serially.
    registered=[path for path in targets+baselines if
        ((configuration.get('source_contexts') or {}).get(path) or {}).get('file_identity')]
    if registered:
        from concurrent.futures import ThreadPoolExecutor
        from ..query_runtime import bounded_results
        from .phase_progress import PhaseProgress
        def check_file(path):
            if not Path(path).is_file():raise ValueError('registered input is no longer a file')
        workers=max(1,int(configuration.get('workers',8)))
        with PhaseProgress('trace_submission_availability',inputs=len(registered),workers=workers) as progress:
            with ThreadPoolExecutor(max_workers=min(workers,len(registered))) as pool:
                for count,_ in enumerate(bounded_results(pool,check_file,registered,workers),1):
                    progress.update(finished=count)
    if set(targets)&set(baselines):raise ValueError('same path cannot be both target and baseline')
    known=dict(registered_digests or {})
    if source_bindings is not None:
        from .source_bindings import validate_bindings
        validate_bindings(source_bindings,targets+baselines)
        known.update({path:row['sha256'] for path,row in source_bindings.items()})
    sources={path:_input_identity(path,configuration,known) for path in targets+baselines}
    if source_bindings is not None:
        for path,row in source_bindings.items():
            if row['sha256']!=sources[path] or row['side']!=('target' if path in targets else 'baseline'):
                raise ValueError('registered source content or role changed')
    _snapshot_files(sources,(path for context in (configuration.get('source_contexts') or {}).values()
        for path in list(context.get('operation_files',[]))+list(context.get('io_map_files',[]))+([context['io_map_file']] if context.get('io_map_file') else [])),registered_digests)
    if configuration.get('local_tool_directory'):
        for name in ('scope_catalog.py','io_file_map.py'):
            script=Path(configuration['local_tool_directory'])/name
            if script.is_file():sources[str(script.resolve())]=digest(script)
    if metrics is not None:
        metrics=str(Path(metrics).resolve())
        if not Path(metrics).is_file():raise ValueError('metric file missing')
        sources[metrics]=_input_identity(metrics,{},registered_digests)
    request=dict(schema=VERSION,kind=kind,inputs=targets,baseline=baselines,metrics=metrics,
        configuration=configuration,sources=sources,engine_revision=_engine_revision())
    if source_bindings is not None:request['source_bindings']=source_bindings
    if acquisition_metadata is not None:
        if (not isinstance(acquisition_metadata,dict) or set(acquisition_metadata)!={'source_contexts','prepared_local_tools'}
                or set(acquisition_metadata['source_contexts'])!=set(targets+baselines)):
            raise ValueError('acquisition metadata must cover exact input sources')
        _snapshot_files(sources,(path for context in acquisition_metadata['source_contexts'].values()
            for path in context.get('io_map_files',[])+([context['io_map_file']] if context.get('io_map_file') else [])),registered_digests)
        request['acquisition_metadata']=acquisition_metadata
    return _submit(workspace,request_id,request,storage,run_id=run_id)


def _submit(workspace,request_id,request,storage=None,*,run_id=None):
    if not isinstance(request_id,str) or not request_id.strip():raise ValueError('request_id must be nonempty')
    if run_id is not None and (not isinstance(run_id,str) or not re.fullmatch(r'run-[0-9]{8}_[0-9]{6}_[a-f0-9]{12}',run_id)):
        raise ValueError('invalid requested run identity')
    from ..analysis_execution_policy import deterministic_configuration,execution_policy
    kind=request.get('kind','trace')
    if storage:
        from ..runtime_storage import validate_storage
        request=dict(request,runtime_storage=validate_storage(storage,internal=True))
    level=request['configuration'].get('analysis_intensity','medium')
    request=dict(request,configuration=deterministic_configuration(request['configuration'],kind=kind),
                 execution_policy=execution_policy(kind,level))
    encoded=json.dumps(request,sort_keys=True,ensure_ascii=False,allow_nan=False)
    catalog=_catalog(workspace)
    with catalog.db() as db:
        prior=db.execute('SELECT run_id,payload FROM window_task WHERE request_id=?',(request_id,)).fetchone()
        if prior:
            if prior[1]!=encoded or run_id is not None and run_id!=prior[0]:raise ValueError('submission idempotency conflict')
            run_id=prior[0]
        else:
            run_id=run_id or uuid4().hex
            db.execute('INSERT INTO window_task(request_id,run_id,payload,status) VALUES(?,?,?,?)',
                (request_id,run_id,encoded,'queued'))
    run=Path(workspace).resolve()/run_id;run.mkdir(exist_ok=True)
    return window_task_status(workspace,run_id)


def window_task_status(workspace,run_id,*,artifact_base_url=None):
    with read_task_database(task_database_path(workspace)) as db:
        if db is None:raise ValueError('unknown window task')
        request,status,cancelled,_=_task(db,run_id)
        lease=db.execute('SELECT lease_until FROM window_task WHERE run_id=?',(run_id,)).fetchone()[0]
    run=Path(workspace).resolve()/run_id
    from ..runtime_storage import execution_directory
    execution=execution_directory(workspace,run_id,request['kind'],request.get('runtime_storage'))
    from ..output_branding import report_path
    artifacts={name:str(path) for name in ('result.json','analysis.json','report.html')
        if (path := report_path(execution) if name=='report.html' else execution/name).is_file()}
    if artifact_base_url:
        from urllib.parse import urlsplit
        if urlsplit(artifact_base_url).scheme not in ('https','http'):raise ValueError('artifact base must be http(s)')
        artifacts={name:artifact_base_url.rstrip('/')+'/'+run_id+'/'+Path(path).name for name,path in artifacts.items()}
    notice={}
    try:notice=json.loads((execution/'input-notice.json').read_text(encoding='utf-8'))
    except (OSError,ValueError):pass
    return dict(schema=VERSION,run_id=run_id,run_dir=str(run),kind=request['kind'],status=status,input_notice=notice,
        cancel_requested=cancelled,lease_active=status=='running' and lease>time(),artifacts=artifacts)




def task_execution_directory(workspace,run_id):
    from ..runtime_storage import execution_directory
    with read_task_database(task_database_path(workspace)) as db:
        if db is None:raise ValueError('unknown window task')
        request,_,__,___=_task(db,run_id)
    return execution_directory(workspace,run_id,request['kind'],request.get('runtime_storage'))


def lookup_window_task(workspace,request_id):
    """Recover an acknowledged submission without touching engine-owned tables.

    A missing workspace or task is a read-only miss; callers retry the same
    frozen request ID rather than inventing a new run.
    """
    with read_task_database(task_database_path(workspace)) as db:
        if db is None:return None
        row=db.execute('SELECT run_id FROM window_task WHERE request_id=?',(request_id,)).fetchone()
    return window_task_status(workspace,row[0]) if row else None


def cancel_window_task(workspace,run_id):
    catalog=_catalog(workspace)
    with PublicationGate(workspace,run_id).hold():
        with catalog.db(write=False) as db:request,status,requested,_=_task(db,run_id)
        if requested or status in ('completed','partial'):return window_task_status(workspace,run_id)
        with catalog.db() as db:
            db.execute("UPDATE window_task SET cancel_requested=1,status=CASE WHEN status='queued' THEN 'cancelled' ELSE status END WHERE run_id=?",(run_id,))
    from ..runtime_storage import execution_directory
    execution=execution_directory(workspace,run_id,request['kind'],request.get('runtime_storage'))
    # The authoritative control flag is committed already. Auxiliary result-disk
    # telemetry must not hold the task fence while waiting for that disk.
    if request['kind']=='trace' and (execution/'import.json').is_file():
        from perfsage.vnext.run_control import request_cancel
        request_cancel(execution)
    return window_task_status(workspace,run_id)


def execute_window_task(workspace,run_id,*,resume=False,defer_retention=False,source_lifecycle=None,execution_workers=None,capture_case_receipt=False,summary_model=None,summary_observer=None,resume_stage=None,compute_admission=None):
    """Execute a fenced task with lease renewal independent of analysis's GIL."""
    from .task_heartbeat import TaskHeartbeat
    with TaskHeartbeat() as heartbeat:
        return _execute_window_task(workspace,run_id,resume=resume,defer_retention=defer_retention,
            source_lifecycle=source_lifecycle,execution_workers=execution_workers,
            capture_case_receipt=capture_case_receipt,heartbeat=heartbeat,summary_model=summary_model,summary_observer=summary_observer,resume_stage=resume_stage,compute_admission=compute_admission)


def _execute_window_task(workspace,run_id,*,resume,defer_retention,source_lifecycle,execution_workers,capture_case_receipt,heartbeat,summary_model=None,summary_observer=None,resume_stage=None,compute_admission=None):
    """External queue calls this synchronously; leases prevent duplicate workers.

    Complete native units commit ordered durable receipts. The cancellation
    flag is observed inside native execution; owner/lease fencing still guards
    every publication. Partial units retain recovery inputs and budget state.
    """
    if execution_workers is not None and (type(execution_workers) is not int or not 1<=execution_workers<=64):
        raise ValueError('execution_workers must be an integer in 1..64')
    if type(capture_case_receipt) is not bool:raise ValueError('derived receipt request must be boolean')
    from .task_heartbeat import HeartbeatFailed,LeaseExpired
    from .catalog import is_database_contention
    catalog=_catalog(workspace);owner=uuid4().hex
    gate=PublicationGate(workspace,run_id)
    with gate.hold():
        with catalog.db(write=False) as db:
            request,status,cancelled,_=_task(db,run_id)
            lease=db.execute('SELECT lease_until FROM window_task WHERE run_id=?',(run_id,)).fetchone()[0]
        if capture_case_receipt and request['kind']!='trace':raise ValueError('derived case receipt is only supported for Trace tasks')
        from .summary_publication import PUBLISHED_FRAME_RESUME
        if (resume_stage not in (None,'version_summary_only',PUBLISHED_FRAME_RESUME) or
                resume_stage and (not resume or capture_case_receipt or request['kind']!='trace')):raise ValueError('invalid summary resume stage')
        pending_summary=False
        if status=='completed' and resume:
            from ..runtime_storage import execution_directory
            from .summary_publication import summary_run_pending
            pending_summary=summary_run_pending(execution_directory(workspace,run_id,request['kind'],
                request.get('runtime_storage')),capture_case_receipt=capture_case_receipt)
        if resume_stage=='version_summary_only':
            from ..runtime_storage import execution_directory
            from .summary_publication import version_summary_retry_input
            if not version_summary_retry_input(execution_directory(workspace,run_id,request['kind'],request.get('runtime_storage'))):
                raise ValueError('saved version summary retry proof is unavailable')
            pending_summary=True
        if resume_stage==PUBLISHED_FRAME_RESUME:
            from ..runtime_storage import execution_directory
            from .summary_publication import published_frame_input
            if not published_frame_input(execution_directory(workspace,run_id,'trace',request.get('runtime_storage'))):
                raise ValueError('published frame investigation input is unavailable')
            pending_summary=True
        if (status=='completed' and not pending_summary) or (status=='running' and lease>time()):
            return dict(run_id=run_id,status=status)
        if cancelled and not resume:return dict(run_id=run_id,status='cancelled')
        if status!='queued' and not resume:raise ValueError('task needs explicit resume')
        heartbeat.prepare()
        with catalog.db() as db:
            lease_until=time()+TASK_LEASE_SECONDS
            db.execute("UPDATE window_task SET status='running',owner=?,lease_until=?,cancel_requested=0 WHERE run_id=?",(owner,lease_until,run_id))
    heartbeat_failed=Event();heartbeat_state=dict(error=None)
    run=Path(workspace).resolve()/run_id
    from perfsage.vnext.run_store import append_event
    completed_sources=set()
    def fail_heartbeat(error):
        heartbeat_state['error']=error;heartbeat_failed.set()
        try:LOG.error('window_task heartbeat_failed run_id=%s owner=%s db=%s code=%s error_type=%s reason=%s',
                      run_id,owner,catalog.path,getattr(error,'code','task_heartbeat_failed'),type(error).__name__,error,
                      exc_info=(type(error),error,error.__traceback__))
        except Exception:pass  # Diagnostic handlers cannot erase the failure signal.
    def check_heartbeat():
        if not heartbeat_failed.is_set():
            try:heartbeat.check()
            except RuntimeError as error:fail_heartbeat(error)
        if heartbeat_failed.is_set():
            error=heartbeat_state['error']
            kind=LeaseExpired if isinstance(error,LeaseExpired) else HeartbeatFailed
            raise kind('task heartbeat failed before publication: %s: %s' %
                               (type(error).__name__,error)) from error
    readers=local()
    @contextmanager
    def lease_reads():
        # One read-only connection per worker scope. No BEGIN: every SELECT sees new commits.
        if hasattr(readers,'scope'):
            yield
            return
        with ExitStack() as scope:
            readers.scope=scope
            readers.db=None
            try:yield
            finally:del readers.db,readers.scope
    def lease_control():
        check_heartbeat()
        try:
            if hasattr(readers,'scope'):
                if readers.db is None:readers.db=readers.scope.enter_context(catalog.db(write=False))
                return _task_lease_control(readers.db,run_id)
            with catalog.db(write=False) as db:return _task_lease_control(db,run_id)
        except sqlite3.Error:
            # A killed WAL renewer can race a read before its observer thread
            # reports exit. Preserve that authority failure and the IO context.
            check_heartbeat()
            raise
    def authority_loss(control,stage):
        cancelled,current,state,until=control
        remaining=until-time()
        if cancelled:reason='cancel_requested'
        elif current!=owner:reason='owner_superseded'
        elif state!='running':reason='not_running'
        elif remaining<=0:reason='lease_expired'
        else:return None
        LOG.warning('window_task authority_lost run_id=%s stage=%s reason=%s owner=%s current_owner=%s '
                    'status=%s cancel_requested=%d lease_until=%.6f remaining_s=%.3f heartbeat_pid=%s db=%s',
                    run_id,stage,reason,owner,current,state,cancelled,until,remaining,heartbeat.process.pid,catalog.path)
        return reason

    def check_authority(stage):
        control=lease_control()
        cancelled,current,state,until=control
        if not cancelled and current==owner and state=='running' and until<=time():
            # A WAL reader can see the old deadline while renewal commits.
            # Wait for that writer once, without reviving an expired owner.
            try:
                with closing(sqlite3.connect(str(catalog.path),timeout=1)) as db:
                    db.execute('BEGIN IMMEDIATE')
                    control=_task_lease_control(db,run_id)
                    db.rollback()
            except sqlite3.OperationalError as error:
                if not is_database_contention(error):raise
                LOG.warning('window_task renewal_confirmation_busy run_id=%s owner=%s error=%s',run_id,owner,error)
                control=lease_control()
            check_heartbeat()
            if control[3]>until:
                LOG.warning('window_task lease_rechecked run_id=%s old_until=%.6f new_until=%.6f',run_id,until,control[3])
        reason=authority_loss(control,stage)
        if reason=='lease_expired':
            raise LeaseExpired('task lease expired during %s run_id=%s owner=%s lease_until=%.6f' %
                               (stage,run_id,owner,control[3]))
        return reason

    def is_cancelled():
        return check_authority('execution') is not None
    def commit(path,batch):
        with publication_guard():
            checkpoint=run/('checkpoint-'+stable_id('source',path)+'.json')
            old=json.loads(checkpoint.read_text(encoding='utf-8')) if checkpoint.is_file() else []
            by_row={row['window']['row']:row for row in old}
            by_row.update({row['window']['row']:row for row in batch if row.get('status') not in ('failed','cancelled')})
            atomic_text(checkpoint,json.dumps(list(by_row.values()),ensure_ascii=False,allow_nan=False))
            completed_sources.add(path)
            append_event(run,stage='windows',finished=len(completed_sources),total=len(request['sources']),unit='traces')
    def commit_native(path,reference):
        # The full source result is already atomically committed and verified by
        # the native checkpoint owner. Recovery reuses that same frozen receipt.
        with publication_guard():
            completed_sources.add(path)
            append_event(run,stage='windows',finished=len(completed_sources),total=len(request['sources']),unit='traces')
    @contextmanager
    def publication_guard():
        # Owner transitions share this per-task gate. Slow publication never
        # holds the workspace-wide SQLite writer lock.
        with gate.hold():
            reason=check_authority('publication')
            if reason=='owner_superseded':raise RuntimeError('task lease superseded before publication')
            if reason=='cancel_requested':raise RuntimeError('task cancelled before publication')
            if reason=='not_running':raise RuntimeError('task is not running before publication')
            # Claim/cancel/terminal owner transitions share this gate. Each
            # small file checkpoint needs fencing reads, not a workspace writer.
            yield
    publication_guard.lease_reads=lease_reads
    from .catalog import LOCK_WAIT_SECONDS
    failure=None
    try:
        heartbeat.activate(catalog.path,run_id,owner,lease_until,lease_seconds=TASK_LEASE_SECONDS,
            interval=HEARTBEAT_INTERVAL_SECONDS,retry=HEARTBEAT_RETRY_SECONDS,
            lock_wait=LOCK_WAIT_SECONDS,on_error=fail_heartbeat)
        if resume_stage!=PUBLISHED_FRAME_RESUME:
            revision=_engine_revision()
            if revision!=request['engine_revision'] and not _engine_revisions(expected=request['engine_revision']):
                raise EngineChangedError('engine changed; submit a new task')
            if request['kind']!='trace':_verify_task_inputs(request)
        if request['kind']=='trace':
            from .engine import create_run,analyze_run
            from ..runtime_storage import execution_directory
            execution=execution_directory(workspace,run_id,'trace',request.get('runtime_storage'))
            imported=(execution/'import.json').is_file()
            if resume_stage!=PUBLISHED_FRAME_RESUME:
                _verify_task_inputs(request,imported=resume and imported)
            if not imported:
                marker=execution/'task-initialization.json'
                initialization=stable_id('task-initialization',request)
                if execution.exists():
                    if not marker.is_file() or json.loads(marker.read_text(encoding='utf-8')).get('identity')!=initialization:
                        raise ValueError('incomplete import does not belong to this frozen task')
                else:
                    execution.mkdir(parents=True)
                    atomic_text(marker,json.dumps(dict(identity=initialization)))
                options=dict(planned_sources=request['planned_sources']) if request.get('planned_sources') else {}
                if options and source_lifecycle is None:raise ValueError('source plan requires acquisition owner')
                if execution_workers is not None:options['runtime_workers']=execution_workers
                if request.get('source_bindings') is not None:options['source_bindings']=request['source_bindings']
                if request.get('acquisition_metadata') is not None:options['acquisition_metadata']=request['acquisition_metadata']
                options['registered_digests']=request['sources']
                create_run(request['inputs'],execution.parent,run_id=run_id,baseline=request['baseline'],
                    metrics=request.get('metrics'),analysis_config=request['configuration'],tool_dir=request['configuration'].get('local_tool_directory') or run/'tools',resume_import=True,runtime_storage=request.get('runtime_storage'),**options)
            if is_cancelled():
                result={'status':'cancelled'}
            else:
                options=dict(source_lifecycle=source_lifecycle) if request.get('planned_sources') else {}
                if execution_workers is not None:options['workers']=execution_workers
                if capture_case_receipt:options['capture_case_receipt']=True
                if defer_retention:options['defer_retention']=True
                if summary_model is not None:options['summary_model']=summary_model
                if summary_observer is not None:options['summary_observer']=summary_observer
                if resume_stage is not None:options['resume_stage']=resume_stage
                if compute_admission is not None:options['compute_admission']=compute_admission
                with lease_reads():
                    result=analyze_run(execution,resume=resume,publication_guard=publication_guard,cancelled=is_cancelled,**options)
        else:
            from .mode_execution import run_rows,run_startup_inputs
            from ..runtime_storage import execution_directory
            run=execution_directory(workspace,run_id,request['kind'],request.get('runtime_storage'))
            config=request['configuration']
            runtime_workers=config.get('workers',2) if execution_workers is None else execution_workers
            startup_policy=({'legacy_startup_agent':True}
                if request.get('execution_policy')=='startup-codrax-agent/1' else {})
            runtime_options=dict(compute_admission=compute_admission) if compute_admission is not None else {}
            if request['kind']=='startup' and 'inputs' in request:
                result=run_startup_inputs(request['inputs'],run,baselines=request.get('baseline',()),
                    configuration=config,workers=runtime_workers,cancelled=is_cancelled,
                    publication_guard=publication_guard,resume=resume,registered_digests=request['sources'],runtime_storage=request.get('runtime_storage'),**startup_policy,**runtime_options)
            else:
                legacy_path=run/'startup-checkpoints.json'
                completed_records={}
                if request['kind']=='startup' and legacy_path.is_file():
                    from ..startup_checkpoint import decode_decision
                    completed_records={key:decode_decision(value) for key,value in
                        json.loads(legacy_path.read_text(encoding='utf-8')).items()}
                completed={path:json.loads((run/('checkpoint-'+stable_id('source',path)+'.json')).read_text(encoding='utf-8'))
                    for path in request['sources'] if (run/('checkpoint-'+stable_id('source',path)+'.json')).is_file()}
                result=run_rows(request['rows'],run,kind=request['kind'],configuration=config,
                    summary_model=summary_model,registered_digests=request['sources'],
                    workers=runtime_workers,cancelled=is_cancelled,publication_guard=publication_guard,runtime_storage=request.get('runtime_storage'),
                    resume=resume,completed_batches=completed,completed_records=completed_records,
                    on_batch=commit if request['kind']=='fence-gap' else None,
                    on_batch_checkpoint=commit_native if request['kind']=='fence-gap' else None,allow_partial=True,
                    **startup_policy,**runtime_options)
        check_heartbeat()
        final='cancelled' if is_cancelled() else _terminal_status(result,request['kind'])
    except Exception as exc:
        failure=exc;cancelled=False
        if not isinstance(exc,HeartbeatFailed) and not heartbeat_failed.is_set():
            with preserve_failure(exc,'task_failure_cancel_probe',run_id=run_id,owner=owner):
                cancelled=is_cancelled()
        if cancelled:final='cancelled'
        else:
            with preserve_failure(exc,'task_failure_registration',run_id=run_id,owner=owner):
                with gate.hold(),catalog.db() as db:db.execute("UPDATE window_task SET status='failed',lease_until=0 WHERE run_id=? AND owner=? AND status='running'",(run_id,owner))
            raise
    finally:
        with preserve_failure(failure,'task_heartbeat_close',run_id=run_id,owner=owner):heartbeat.close()
    with gate.hold():
        with catalog.db() as db:
            state=db.execute('SELECT cancel_requested,owner,status,lease_until FROM window_task WHERE run_id=?',(run_id,)).fetchone()
            check_heartbeat()
            # Admission may have waited behind another workspace writer. An
            # expired worker cannot promote its late result to completed.
            reason=authority_loss(state,'terminal')
            if reason:final='failed' if reason=='lease_expired' else 'cancelled'
            changed=db.execute("UPDATE window_task SET status=?,lease_until=0 WHERE run_id=? AND owner=? AND status='running'",(final,run_id,owner)).rowcount
    if reason=='lease_expired':
        raise LeaseExpired('task lease expired during terminal update run_id=%s owner=%s' % (run_id,owner))
    if changed and final=='completed' and not defer_retention:
        from ..result_retention import clean_completed_run
        clean_completed_run(execution_directory(workspace,run_id,request['kind'],request.get('runtime_storage')),final)
    return window_task_status(workspace,run_id)
