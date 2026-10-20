"""Crash-retryable release of checkpointed version inputs, outside SQL writers."""
import json
from pathlib import Path

from .contracts import WorkbenchError
from .storage import encode
from .inputs import resolve_relative
from ..vnext.task_publication import PublicationGate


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
        with store.db(write=True) as db:
            current=db.execute('SELECT attempt,cancel_requested FROM jobs WHERE id=?',(job['id'],)).fetchone()
            if not current or current['attempt']!=job['attempt'] or current['cancel_requested']:
                raise WorkbenchError('cancelled',409)
            current=db.execute('SELECT request FROM datasets WHERE id=?',(dataset_id,)).fetchone()
            if not current:raise WorkbenchError('input_changed',409)
            frozen=json.loads(current[0])
            if frozen.get('version_completed',{}).get(key)!=asset_id or frozen.get('deletion'):
                raise WorkbenchError('input_changed',409)
            current_asset=db.execute('SELECT * FROM assets WHERE id=?',(asset_id,)).fetchone()
            if not current_asset or dict(current_asset)!=dict(asset):raise WorkbenchError('input_changed',409)
            if db.execute('SELECT 1 FROM assets WHERE storage_path=? AND dataset_id!=? AND available=1',
                          (str(path),dataset_id)).fetchone():raise WorkbenchError('input_changed',409)
            # Keep the completed reference until unlink succeeds. The pending
            # marker permits a resumed acquisition to retry, rather than treating
            # our own tombstone as lost or externally changed input.
            frozen.setdefault('version_release_pending',{})[key]=asset_id
            frozen.setdefault('version_observed_content',{})[key]=[asset['size'],asset['sha256']]
            db.execute('UPDATE assets SET available=0 WHERE id=?',(asset_id,))
            db.execute('UPDATE datasets SET request=? WHERE id=?',(encode(frozen),dataset_id))
        path.unlink(missing_ok=True)
        with store.db(write=True) as db:
            data=db.execute('SELECT request,manifest FROM datasets WHERE id=?',(dataset_id,)).fetchone()
            frozen=json.loads(data['request'])
            if frozen.get('version_release_pending',{}).get(key)!=asset_id:
                raise WorkbenchError('input_changed',409)
            frozen['version_release_pending'].pop(key)
            if not frozen['version_release_pending']:frozen.pop('version_release_pending')
            frozen['version_completed'].pop(key,None)
            frozen['version_metadata_only']=True
            frozen['sources']=[row for row in frozen.get('sources',[]) if row.get('asset_id')!=asset_id]
            manifest=json.loads(data['manifest'] or '{}')
            if manifest.get('entries'):
                manifest['entries']=[row for row in manifest['entries'] if row.get('asset_id')!=asset_id]
            db.execute('UPDATE datasets SET request=?,manifest=? WHERE id=?',
                       (encode(frozen),encode(manifest),dataset_id))
