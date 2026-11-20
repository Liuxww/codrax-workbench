"""Legacy release protocol and available-input retention outside SQL writers.

Successful unit completion uses this primitive for legacy registered assets.
New temporary unit directories use version_trace_files.release instead.
"""
import json
from pathlib import Path

from .contracts import WorkbenchError
from .storage import encode
from .inputs import resolve_relative
from ..vnext.task_publication import PublicationGate


def _mark_pending(store,dataset_id,key,job,asset,path):
    for revision_attempt in range(8):
        with store.db() as db:
            data=db.execute('SELECT request FROM datasets WHERE id=?',(dataset_id,)).fetchone()
        if not data:raise WorkbenchError('input_changed',409)
        original=data['request'];frozen=json.loads(original)
        if frozen.get('version_completed',{}).get(key)!=asset['id'] or frozen.get('deletion'):
            raise WorkbenchError('input_changed',409)
        frozen.setdefault('version_release_pending',{})[key]=asset['id']
        frozen.setdefault('version_observed_content',{})[key]=[asset['size'],asset['sha256']]
        replacement=encode(frozen)
        with store.db(write=True) as db:
            current=db.execute('SELECT attempt,cancel_requested FROM jobs WHERE id=?',(job['id'],)).fetchone()
            if not current or current['attempt']!=job['attempt'] or current['cancel_requested']:
                raise WorkbenchError('cancelled',409)
            current=db.execute('SELECT request FROM datasets WHERE id=?',(dataset_id,)).fetchone()
            if not current:raise WorkbenchError('input_changed',409)
            if current['request']!=original:continue
            current_asset=db.execute('SELECT * FROM assets WHERE id=?',(asset['id'],)).fetchone()
            if not current_asset or dict(current_asset)!=dict(asset):raise WorkbenchError('input_changed',409)
            if db.execute('SELECT 1 FROM assets WHERE storage_path=? AND dataset_id!=? AND available=1',
                          (str(path),dataset_id)).fetchone():raise WorkbenchError('input_changed',409)
            changed=db.execute('UPDATE datasets SET request=? WHERE id=? AND request=?',
                               (replacement,dataset_id,original)).rowcount
            if changed!=1:raise WorkbenchError('input_changed',409)
            # A pending unlink must retain the verified owned bytes even for a
            # nested legacy asset whose availability is about to be cleared.
            from .input_capacity import key as capacity_key
            db.execute('UPDATE input_capacity_paths SET disk_bytes=MAX(disk_bytes,asset_bytes) WHERE project_id=? AND path=?',
                       (asset['project_id'],capacity_key(path)))
            db.execute('UPDATE assets SET available=0 WHERE id=?',(asset['id'],))
        return
    raise WorkbenchError('input_changed',409,retryable=True)


def _finalize_pending(store,dataset_id,key,asset_id,job=None):
    for revision_attempt in range(8):
        with store.db() as db:
            data=db.execute('SELECT request,manifest FROM datasets WHERE id=?',(dataset_id,)).fetchone()
        if not data:raise WorkbenchError('input_changed',409)
        original,original_manifest=data['request'],data['manifest']
        frozen=json.loads(original)
        if (frozen.get('version_release_pending',{}).get(key)!=asset_id or
                frozen.get('version_completed',{}).get(key)!=asset_id):
            raise WorkbenchError('input_changed',409)
        frozen['version_release_pending'].pop(key)
        if not frozen['version_release_pending']:frozen.pop('version_release_pending')
        frozen['version_completed'].pop(key,None)
        frozen['version_metadata_only']=True
        frozen['sources']=[row for row in frozen.get('sources',[]) if row.get('asset_id')!=asset_id]
        manifest=json.loads(original_manifest or '{}')
        if manifest.get('entries'):
            manifest['entries']=[row for row in manifest['entries'] if row.get('asset_id')!=asset_id]
        from .dataset_views import manifest_summary,save_manifest_summary
        replacement,manifest_text,summary=encode(frozen),encode(manifest),manifest_summary(manifest)
        with store.db(write=True) as db:
            if job is not None:
                current_job=db.execute('SELECT attempt,cancel_requested FROM jobs WHERE id=?',(job['id'],)).fetchone()
                if not current_job or current_job['attempt']!=job['attempt'] or current_job['cancel_requested']:
                    raise WorkbenchError('cancelled',409)
            current=db.execute('SELECT request,manifest FROM datasets WHERE id=?',(dataset_id,)).fetchone()
            if not current:raise WorkbenchError('input_changed',409)
            if current['request']!=original or current['manifest']!=original_manifest:continue
            changed=db.execute('UPDATE datasets SET request=?,manifest=? WHERE id=? AND request=? AND manifest IS ?',
                               (replacement,manifest_text,dataset_id,original,original_manifest)).rowcount
            if changed!=1:raise WorkbenchError('input_changed',409)
            save_manifest_summary(db,dataset_id,summary)
        return
    raise WorkbenchError('input_changed',409,retryable=True)


def release_item(store,dataset_id,key,job):
    with PublicationGate(store.root/'dataset-deletions',dataset_id).hold():
        with store.db() as db:
            data=db.execute('SELECT * FROM datasets WHERE id=?',(dataset_id,)).fetchone()
            if not data:return
            frozen=json.loads(data['request'])
            asset_id=frozen.get('version_completed',{}).get(key)
            asset=db.execute('SELECT * FROM assets WHERE id=? AND dataset_id=?',(asset_id,dataset_id)).fetchone() if asset_id else None
            if not asset:return
        root=(store.project_dir(data['project_id'])/'uploads').absolute()
        path=Path(asset['storage_path']).absolute()
        relative=path.relative_to(root)
        if path.exists():resolve_relative(root,str(relative))
        if path.is_symlink():raise WorkbenchError('path_alias_forbidden',409)
        # Retain the completed reference until unlink succeeds; both JSON
        # transformations are prepared before their short CAS transactions.
        _mark_pending(store,dataset_id,key,job,asset,path)
        path.unlink(missing_ok=True)
        from .input_capacity import forget_removed
        forget_removed(store,[path])
        _finalize_pending(store,dataset_id,key,asset_id)


def retain_pending_item(store,dataset_id,key,job,cancelled):
    """Cancel a legacy per-case deletion without unlinking any bytes.

    A file already removed by the old process is finalized as unavailable and
    can be downloaded on demand again. Retained bytes are not rehashed.
    """
    from .inputs import _require_readable_input
    with PublicationGate(store.root/'dataset-deletions',dataset_id).hold():
        for revision_attempt in range(8):
            if cancelled():raise WorkbenchError('cancelled',409)
            with store.db() as db:
                data=db.execute('SELECT * FROM datasets WHERE id=?',(dataset_id,)).fetchone()
                if not data:raise WorkbenchError('input_changed',409)
                frozen=json.loads(data['request'])
                if frozen.get('deletion') or frozen.get('version_abandoned'):
                    raise WorkbenchError('version_data_cleaned',410)
                asset_id=frozen.get('version_release_pending',{}).get(key)
                if not asset_id:return
                asset=db.execute('SELECT * FROM assets WHERE id=? AND dataset_id=?',(asset_id,dataset_id)).fetchone()
            if not asset or frozen.get('version_completed',{}).get(key)!=asset_id:
                raise WorkbenchError('input_changed',409)
            root=(store.project_dir(data['project_id'])/'uploads').absolute()
            path=Path(asset['storage_path']).absolute()
            try:relative=path.relative_to(root)
            except ValueError:raise WorkbenchError('input_changed',409)
            if path.is_symlink() or asset['root_id']:raise WorkbenchError('path_alias_forbidden',409)
            exists=path.exists()
            if exists:
                resolve_relative(root,str(relative))
                _require_readable_input(path,cancelled)
                frozen['version_release_pending'].pop(key)
                if not frozen['version_release_pending']:frozen.pop('version_release_pending')
                replacement=encode(frozen)
            # The old process may already have unlinked; do not resurrect the
            # missing asset or remove any other acquisition reference.
            with store.db(write=True) as db:
                current_job=db.execute('SELECT attempt,cancel_requested FROM jobs WHERE id=?',(job['id'],)).fetchone()
                if not current_job or current_job['attempt']!=job['attempt'] or current_job['cancel_requested']:
                    raise WorkbenchError('cancelled',409)
                current=db.execute('SELECT request,manifest FROM datasets WHERE id=?',(dataset_id,)).fetchone()
                current_asset=db.execute('SELECT * FROM assets WHERE id=?',(asset_id,)).fetchone()
                if (not current or current['request']!=data['request'] or current['manifest']!=data['manifest'] or
                        not current_asset or dict(current_asset)!=dict(asset)):
                    continue
                if exists:
                    db.execute('UPDATE datasets SET request=? WHERE id=?',(replacement,dataset_id))
                    db.execute('UPDATE assets SET available=1 WHERE id=?',(asset_id,))
            if not exists:_finalize_pending(store,dataset_id,key,asset_id,job)
            return
    raise WorkbenchError('input_changed',409,retryable=True)
