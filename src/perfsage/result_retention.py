"""Release task-owned working data only after durable result publication."""
import json
import logging
import sqlite3
from contextlib import closing
from pathlib import Path
from .report_recovery import atomic_text
from .output_branding import report_path

LOG=logging.getLogger(__name__)
WORK_DIRECTORIES=('c','stage-cache','trace_cache','trace-parse-cache','trace-downloads',
                  'codrax-workspaces','converted-traces','extracted-traces','codrax','codrax-text-traces',
                  'case-inputs','case-checkpoints','case-caches','io-conversion','local-tools',
                  'compact-indices','official-traces','native-facts','native-tool-checkpoints','tmp','temp')
WORK_FILES=('fact-query-cache.sqlite','analysis-cache.sqlite','codrax-cache.sqlite',
            'io-conversion-cache.sqlite','startup-checkpoints.json')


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


def source_cache_path(run, source, manifest):
    identity=source.get('sha256') or source['source_id']
    # Stage inputs still carry the full digest. Short physical names avoid
    # Win32 lease-path overflow after moving caches underneath the run.
    owned=manifest.get('cache_scope')=='run'
    return source_cache_root(run,manifest)/((identity[:20] if owned else identity)+'.sqlite')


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
    for parent in (root.parent,root.parent.parent):
        catalog=parent/'catalog.sqlite'
        if not catalog.is_file():continue
        try:
            if catalog.is_symlink() or catalog.resolve()!=catalog.absolute():return False
            with closing(sqlite3.connect(catalog.as_uri()+'?mode=ro',uri=True)) as db:
                if db.execute("SELECT 1 FROM sqlite_master WHERE name='run'").fetchone():
                    state=db.execute('SELECT status FROM run WHERE run_id=?',(root.name,)).fetchone()
                    if state and str(state[0]).lower() not in ('succeeded','completed','pass'):return False
                if db.execute("SELECT 1 FROM sqlite_master WHERE name='window_task'").fetchone():
                    task=db.execute('SELECT status,cancel_requested FROM window_task WHERE run_id=?',(root.name,)).fetchone()
                    if task and (task[0]!='completed' or task[1]):return False
        except (OSError,sqlite3.Error):return False
    return True


def working_targets(root):
    """Recognized regenerable names only; conclusions and identity are not targets."""
    root=Path(root)
    targets=[root/name for name in WORK_DIRECTORIES+WORK_FILES]
    targets.extend(root.glob('checkpoint-*.json'))
    targets.extend(path for pattern in ('*.part','*.tmp') for path in root.glob(pattern) if not path.is_dir())
    for name in (name for name in WORK_FILES if name.endswith('.sqlite')):
        targets.extend(root/(name+suffix) for suffix in ('-wal','-shm','-journal','.artifacts','.leases'))
    return list(dict.fromkeys(targets))


def clean_completed_run(run, status, *, protected_paths=()):
    """No external inputs, shared caches, reports or metadata are deleted."""
    root=Path(run).absolute()
    if root.resolve()!=root or root.is_symlink():return None
    if str(status).lower() not in ('succeeded','completed','pass'):return None
    if not _confirmed_completed(root):return None
    if not report_path(root).is_file() or not any(
            (root/name).is_file() for name in ('analysis.json','result.json')):
        return None
    protected=[Path(path).absolute() for path in protected_paths]
    order=root/'native-unit-order.json'
    if order.is_file():
        try:
            saved=json.loads(order.read_text(encoding='utf-8'))
            if any(row.get('continuation_observation_ids') for row in saved.get('receipts',[])):
                protected.append(root/'native-facts')
        except (OSError,ValueError,TypeError,AttributeError):
            # An unreadable recovery inventory is not proof that facts are disposable.
            return None
    manifest=root/'import.json'
    if manifest.is_file():
        try:
            value=json.loads(manifest.read_text(encoding='utf-8'))
            protected.extend(Path(source.get('original_path') or source['path']).absolute()
                             for source in value.get('sources',[]) if isinstance(source,dict) and source.get('path'))
        except (OSError,ValueError,TypeError,AttributeError):return None
    targets=[target for target in working_targets(root) if not any(target==path or target in path.parents for path in protected)]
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
            paths=_owned_files(root,target)
            for path in sorted(paths,key=lambda p:len(p.parts),reverse=True):
                if path.is_dir():path.rmdir()
                else:
                    size=path.stat().st_size
                    path.unlink();removed_bytes+=size
            removed.append(target.name)
        except (OSError,ValueError) as exc:
            errors.append(dict(name=target.name,error_type=type(exc).__name__))
            LOG.warning('stage=result_retention status=cleanup_pending path=%s error=%s',target,exc)
    receipt=dict(policy='results_only',removed_bytes=removed_bytes,removed=removed,
                 status='pending' if errors else 'completed',errors=errors,
                 external_inputs_deleted=False)
    try:atomic_text(root/'result-retention.json',json.dumps(receipt,ensure_ascii=False,indent=2))
    except OSError:
        LOG.exception('stage=result_retention status=receipt_failed root=%s',root)
    LOG.info('stage=result_retention status=%s run=%s removed_bytes=%s',receipt['status'],root.name,removed_bytes)
    return receipt
