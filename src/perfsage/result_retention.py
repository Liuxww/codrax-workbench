"""Release task-owned working data only after durable result publication."""
import json
import logging
from pathlib import Path
from .report_recovery import atomic_text
from .output_branding import report_path

LOG=logging.getLogger(__name__)
WORK_DIRECTORIES=('c','stage-cache','trace_cache','trace-parse-cache','trace-downloads',
                  'codrax-workspaces','converted-traces','codrax','codrax-text-traces',
                  'case-inputs','case-checkpoints','case-caches','io-conversion','local-tools','codrax-metrics')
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
    target.relative_to(root)
    if target==root:raise ValueError('cannot remove result root')
    paths=[target]
    if target.is_dir():paths.extend(target.rglob('*'))
    for path in paths:
        if path.is_symlink() or path.resolve()!=path.absolute():
            raise ValueError('working data contains an external link')
        path.resolve().relative_to(root)
    return paths


def clean_completed_run(run, status):
    """No external inputs, shared caches, reports or metadata are deleted."""
    root=Path(run).resolve()
    if str(status).lower() not in ('succeeded','completed','pass'):return None
    if not report_path(root).is_file() or not any(
            (root/name).is_file() for name in ('analysis.json','result.json')):
        return None
    targets=[root/name for name in WORK_DIRECTORIES+WORK_FILES]
    targets.extend(root.glob('checkpoint-*.json'))
    for name in (name for name in WORK_FILES if name.endswith('.sqlite')):
        targets.extend(root.glob(name+'*'))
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
    return receipt
