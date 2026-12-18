"""Release task-owned working data only after durable result publication."""
import json
import logging
import os
import re
import sqlite3
from contextlib import closing
from fnmatch import fnmatch
from pathlib import Path
from .report_recovery import atomic_text
from .output_branding import report_path

LOG=logging.getLogger(__name__)
WORK_DIRECTORIES=('c','stage-cache','trace_cache','trace-parse-cache','trace-downloads',
                  'codrax-workspaces','converted-traces','extracted-traces','codrax','codrax-text-traces',
                  'case-inputs','case-checkpoints','case-caches','io-conversion','local-tools',
                  'compact-indices','official-traces','native-facts','native-tool-checkpoints',
                  'native-planning-results','native-fragment-planning','tmp','temp')
WORK_FILES=('fact-query-cache.sqlite','analysis-cache.sqlite','codrax-cache.sqlite',
            'io-conversion-cache.sqlite','startup-checkpoints.json')
COMPLETED_FRAME_WORK=('completed-frames','completed-frames.sqlite',
                      'completed-frames.sqlite-wal','completed-frames.sqlite-shm',
                      'completed-frames.sqlite-journal')


class ProtectedPaths:
    """An immutable lexical ancestor index with the existing Path semantics."""
    def __init__(self,paths):
        self.paths=tuple(Path(path).absolute() for path in paths)
        self.ancestors=frozenset(parent for path in self.paths for parent in (path,*path.parents))
    def __iter__(self):return iter(self.paths)
    def blocks(self,target):return target in self.ancestors


def protected_index(paths):
    return paths if isinstance(paths,ProtectedPaths) else ProtectedPaths(paths)


def cache_home(run, manifest=None):
    run=Path(run)
    if manifest is None:
        path=run/'import.json'
        if not path.is_file():return run
        manifest=json.loads(path.read_text(encoding='utf-8'))
    # Previously submitted tasks keep their shared-cache layout on resume.
    if manifest.get('cache_scope')!='run':return run.parent
    namespace=manifest.get('_case_cache_namespace')
    if namespace:
        if not isinstance(namespace,str) or not namespace.isalnum():
            raise ValueError('invalid case cache namespace')
        return run/'case-caches'/namespace
    return run


def source_cache_root(run, manifest):
    return cache_home(run,manifest)/('c' if manifest.get('cache_scope')=='run' else 'stage-cache')


def _owned_files(root, target):
    """Validate all descendants before deleting anything; never follow links."""
    from .stage_cache_vnext import _native_path
    target.relative_to(root)
    if target==root:raise ValueError('cannot remove result root')
    paths=[target]
    if target.is_dir():paths.extend(target.rglob('*'))
    for path in paths:
        if path.is_symlink() or Path(_native_path(path.resolve()))!=Path(_native_path(path.absolute())):
            raise ValueError('working data contains an external link')
        Path(_native_path(path.resolve())).relative_to(Path(_native_path(root)))
    return paths


def _confirmed_completed(root):
    """Do not reclaim a task's checkpoints before its final owner transition."""
    from .vnext.window_tasks import read_task_database,task_database_path
    for parent in (root.parent,root.parent.parent):
        catalog=parent/'catalog.sqlite'
        try:
            task_path=task_database_path(parent)
            if any(path.is_symlink() or path.resolve()!=path.absolute() for path in (catalog,task_path)):return False
            if catalog.is_file():
                with closing(sqlite3.connect(catalog.as_uri()+'?mode=ro',uri=True)) as db:
                    if db.execute("SELECT 1 FROM sqlite_master WHERE name='run'").fetchone():
                        state=db.execute('SELECT status FROM run WHERE run_id=?',(root.name,)).fetchone()
                        if state and str(state[0]).lower() not in ('succeeded','completed','pass'):return False
            with read_task_database(task_path) as db:
                if db is not None:
                    task=db.execute('SELECT status,cancel_requested FROM window_task WHERE run_id=?',(root.name,)).fetchone()
                    if task and (task[0]!='completed' or task[1]):return False
        except (OSError,sqlite3.Error):return False
    return True


def completed_result_available(root):
    """A published result may still have an uncommitted continuation."""
    pending=root/'native-continuation-pending.json'
    return (not (pending.exists() or pending.is_symlink())
            and report_path(root).is_file()
            and any((root/name).is_file() for name in ('analysis.json','result.json')))


def _operation_summary_targets(root):
    platforms=root/'platforms'
    directories=(root,platforms/'harmony',platforms/'guest') if platforms.is_dir() else (root,)
    for directory in directories:
        summaries=directory/'operation-summaries'
        if not summaries.is_dir() or summaries.resolve()!=summaries.absolute():continue
        # _prepare rebuilds these spools from analysis. Published frame answers
        # and reprojection reference files in the per-investigation directories.
        for child in summaries.iterdir():
            if child.is_file() and (child.name=='version-input.jsonl' or fnmatch(child.name,'input-*.jsonl')):
                yield child


def _retired_frame_files(root,names):
    # A reader can hold a preview open on Windows during terminal publication.
    # Retry cleanup only for sealed frame names after an independent export.
    files=[root/name for name in names if re.fullmatch(r'frame-data-[a-f0-9]{64}\.json',name)]
    if not files:return []
    from .vnext.result_store import ResultReader
    reader=ResultReader(root/'analysis.json')
    if reader.index_start is None or reader.frame_payload_name is not None:return []
    return [path for path in files if path.is_file()]


def working_targets(root):
    """Recognized regenerable names only; conclusions and identity are not targets."""
    root=Path(root)
    targets=[root/name for name in WORK_DIRECTORIES+WORK_FILES]
    targets.extend(root.glob('checkpoint-*.json'))
    targets.extend(path for pattern in ('*.part','*.tmp') for path in root.glob(pattern) if not path.is_dir())
    for name in (name for name in WORK_FILES if name.endswith('.sqlite')):
        targets.extend(root/(name+suffix) for suffix in ('-wal','-shm','-journal','.artifacts','.leases'))
    if (root/'analysis.json').is_file():
        if not (root/'case-receipts.json').is_file():targets.extend(root/name for name in COMPLETED_FRAME_WORK)
        targets.extend(_operation_summary_targets(root))
        targets.extend(_retired_frame_files(root,(p.name for p in root.glob('frame-data-*.json'))))
    return list(dict.fromkeys(targets))


def existing_working_targets(root):
    """One bounded directory enumeration; newly created work is never cached."""
    root=Path(root)
    try:
        with os.scandir(root) as stream:entries={os.path.normcase(item.name):item for item in stream}
    except FileNotFoundError:return []
    names=[name for name in WORK_DIRECTORIES+WORK_FILES if os.path.normcase(name) in entries]
    names.extend(item.name for item in entries.values() if fnmatch(item.name,'checkpoint-*.json'))
    for suffix in ('.part','.tmp'):
        names.extend(item.name for item in entries.values() if fnmatch(item.name,'*'+suffix) and not item.is_dir())
    names.extend(name+suffix for name in WORK_FILES if name.endswith('.sqlite')
                 for suffix in ('-wal','-shm','-journal','.artifacts','.leases') if os.path.normcase(name+suffix) in entries)
    targets=[root/name for name in dict.fromkeys(names)]
    analysis=entries.get(os.path.normcase('analysis.json'))
    if analysis is not None and analysis.is_file():
        if os.path.normcase('case-receipts.json') not in entries:
            targets.extend(root/name for name in COMPLETED_FRAME_WORK if os.path.normcase(name) in entries)
        targets.extend(_operation_summary_targets(root))
        targets.extend(_retired_frame_files(root,(item.name for item in entries.values())))
    from .runtime_storage import artifact_directories
    external=['case-inputs','native-planning-results']
    if analysis is not None and analysis.is_file() and os.path.normcase('case-receipts.json') not in entries:
        external.append('completed-frames')
    for name in external:
        for directory in artifact_directories(root,name):
            if directory!=root/name and (directory.exists() or directory.is_symlink()):targets.append(directory)
    return targets


def clean_completed_run(run, status, *, protected_paths=(), maintenance=None):
    """Serialize cleanup against native execution/continuation before selecting facts."""
    root=Path(run).absolute()
    if root.resolve()!=root or root.is_symlink() or str(status).lower() not in ('succeeded','completed','pass'):return None
    if not root.is_dir():return None
    lock=root/'native-execution.lock'
    if lock.is_symlink() or lock.resolve()!=lock.absolute():return None
    from .vnext.task_publication import PublicationGate
    try:
        # Workbench may already own its publication gate. Never wait for an
        # executor which owns native-execution and needs that gate to publish.
        with PublicationGate(root.parent,root.name,filename='native-execution.lock').hold(timeout_seconds=0):
            return _clean_completed_run(root,status,protected_paths=protected_paths,maintenance=maintenance)
    except TimeoutError:
        LOG.warning('stage=result_retention status=execution_busy root=%s',root)
        return None


def _clean_completed_run(run, status, *, protected_paths=(),maintenance=None):
    """No external inputs, shared caches, reports or metadata are deleted."""
    root=Path(run).absolute()
    if root.resolve()!=root or root.is_symlink():return None
    if str(status).lower() not in ('succeeded','completed','pass'):return None
    if not _confirmed_completed(root):return None
    if not completed_result_available(root):return None
    protected=protected_index(protected_paths)
    additional=[]
    saved=None;value={}
    order=root/'native-unit-order.json'
    if order.is_file():
        try:
            saved=json.loads(order.read_text(encoding='utf-8'))
            if not isinstance(saved,dict) or not isinstance(saved.get('receipts'),list):return None
        except (OSError,ValueError,TypeError,AttributeError):
            # An unreadable recovery inventory is not proof that facts are disposable.
            return None
    manifest=root/'import.json'
    if manifest.is_file():
        try:
            value=json.loads(manifest.read_text(encoding='utf-8'))
            additional.extend(Path(source.get('original_path') or source['path']).absolute()
                             for source in value.get('sources',[]) if isinstance(source,dict) and source.get('path'))
        except (OSError,ValueError,TypeError,AttributeError):return None
    extra=protected_index(additional)
    targets=[]
    for target in existing_working_targets(root):
        scope=target.parent if target.parent.name=='operation-summaries' else target
        if not protected.blocks(scope) and not extra.blocks(scope):targets.append(target)
    facts=root/'native-facts'
    if facts in targets and saved is not None:
        targets.remove(facts)
        from .native_fact_retention import cleanup_sources
        disposable=cleanup_sources(saved,value)
        if disposable is not None:
            # Existing path/link validation applies separately to each owned
            # source directory. Unknown children are never inferred unused.
            targets.extend(facts/identity for identity in sorted(disposable))
    previous_path=root/'result-retention.json'
    previous={}
    if previous_path.is_file():
        try:
            previous=json.loads(previous_path.read_text(encoding='utf-8'))
            if (not isinstance(previous,dict) or
                    not isinstance(previous.get('removed_bytes',0),int) or
                    previous.get('removed_bytes',0)<0 or
                    not isinstance(previous.get('removed',[]),list)):
                previous={}
        except (OSError,ValueError):
            LOG.warning('stage=result_retention status=receipt_invalid root=%s',root)
    removed_bytes=previous.get('removed_bytes',0);errors=[];removed=list(previous.get('removed',[]))
    if previous.get('status')=='completed' and not any(target.exists() or target.is_symlink() for target in targets):return previous
    for target in dict.fromkeys(targets):
        if not target.exists() and not target.is_symlink():continue
        try:
            owner=root if root in target.parents else target.parent
            paths=_owned_files(owner,target)
            if maintenance and not maintenance.plan('completed_work',[p for p in paths if p.is_file()]):
                continue
            for path in sorted(paths,key=lambda p:len(p.parts),reverse=True):
                if path.is_dir():path.rmdir()
                else:
                    size=path.stat().st_size
                    path.unlink();removed_bytes+=size
                    if maintenance:maintenance.done('completed_work',1,size)
            removed.append(str(target.relative_to(root)).replace('\\','/') if owner==root else 'external-'+target.name)
        except (OSError,ValueError) as exc:
            if maintenance:maintenance.errors['completed_work']+=1
            errors.append(dict(name=target.name,error_type=type(exc).__name__))
            LOG.warning('stage=result_retention status=cleanup_pending path=%s error=%s',target,exc)
    if maintenance and maintenance.dry_run:return None
    receipt=dict(policy='results_only',removed_bytes=removed_bytes,removed=removed,
                 status='pending' if errors else 'completed',errors=errors,
                 external_inputs_deleted=False)
    try:atomic_text(root/'result-retention.json',json.dumps(receipt,ensure_ascii=False,indent=2))
    except OSError:
        LOG.exception('stage=result_retention status=receipt_failed root=%s',root)
    LOG.info('stage=result_retention status=%s run=%s removed_bytes=%s',receipt['status'],root.name,removed_bytes)
    return receipt
