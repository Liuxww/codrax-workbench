"""Local input reconciliation and shared quota projection; never delete bytes."""
import json
import os
from pathlib import Path

from .storage import encode, audit


def project_asset_sizes(db, project_id, *, exclude_trace_datasets=()):
    excluded=tuple(exclude_trace_datasets)
    where='';args=[project_id]
    if excluded:
        where=' AND (a.kind!=\'trace\' OR a.dataset_id NOT IN ('+','.join('?' for _ in excluded)+'))'
        args.extend(excluded)
    return {row['storage_path']:row['size'] for row in db.execute(
        "SELECT a.storage_path,MAX(a.size) AS size FROM assets a JOIN datasets d ON d.id=a.dataset_id "
        "WHERE a.project_id=? AND (a.available=1 OR d.status IN ('deleting','deletion_failed','cleanup_pending')) "
        "AND a.root_id IS NULL AND d.status!='cleaned'"+where+' GROUP BY a.storage_path',args)}


def project_asset_bytes_outside(db, project_id, directory):
    """Aggregate the same physical-path quota without returning every asset.

    Direct children are charged by the owned upload-directory scan. Nested
    extracted files remain SQL charges, as in Path(storage_path).parent.
    """
    prefix=str(directory)+os.sep
    # Windows Path compares separators and ASCII case insensitively. Retain
    # Python's Unicode path semantics where SQLite NOCASE cannot reproduce it.
    if os.name=='nt' and not prefix.isascii():
        return sum(size for path,size in project_asset_sizes(db,project_id).items()
                   if Path(path).parent!=directory)
    path_sql="replace(a.storage_path,'/',char(92))" if os.name=='nt' else 'a.storage_path'
    collate=' COLLATE NOCASE' if os.name=='nt' else ''
    return db.execute(
        'SELECT COALESCE(SUM(size),0) FROM ('
        'SELECT a.storage_path,MAX(a.size) AS size FROM assets a JOIN datasets d ON d.id=a.dataset_id '
        "WHERE a.project_id=? AND (a.available=1 OR d.status IN ('deleting','deletion_failed','cleanup_pending')) "
        "AND a.root_id IS NULL AND d.status!='cleaned' "
        f'AND (substr({path_sql},1,?)!=?{collate} OR instr(substr({path_sql},?),?)>0) '
        'GROUP BY a.storage_path)', (project_id,len(prefix),prefix,len(prefix)+1,os.sep)).fetchone()[0]


def _active(db, owner_job_id):
    protected=set()
    for row in db.execute("SELECT id,dataset_id,request FROM jobs WHERE status IN "
                          "('accepted','queued','ready','preparing','running','stopping') "
                          "OR (status='recovery_required' AND pid IS NOT NULL)"):
        if row['id']==owner_job_id:continue
        if row['dataset_id']:protected.add(row['dataset_id'])
        protected.update(json.loads(row['request'] or '{}').get('dataset_ids',[]))
    return protected


def _missing(root, path, observations=None):
    """Only a confirmed ENOENT beneath an accessible, non-aliased local root."""
    from .inputs import _linked
    cache={} if observations is None else observations
    def observed(path):
        if path not in cache:
            try:cache[path]='alias' if _linked(path) else 'present'
            except FileNotFoundError:cache[path]='missing'
            except OSError:cache[path]='unknown'
        return cache[path]
    try:
        relative=path.absolute().relative_to(root.absolute())
        if '..' in relative.parts:return False
        for parent in (*reversed(root.parents),root):
            if observed(parent)!='present':return False
        readable=('readable',root)
        if readable not in cache:
            try:
                with os.scandir(root):pass
                cache[readable]=True
            except OSError:cache[readable]=False
        if not cache[readable]:return False
        current=root
        for part in relative.parts:
            current=current/part
            state=observed(current)
            if state=='missing':return True
            if state!='present':return False
    except (OSError,ValueError):pass
    return False


def reconcile_local_inputs(store, *, project_id=None, dataset_ids=None, owner_job_id=None):
    """Snapshot, probe outside SQL, then CAS missing registrations unavailable.

    Active inputs and shared mounts are excluded. Historical records, manifests,
    observed hashes and bytes stay intact; missing datasets require re-intake.
    """
    with store.db() as db:
        sql="SELECT * FROM datasets WHERE status NOT IN ('deleted','deleting','deletion_failed','cleaned','cleanup_pending')"
        args=[]
        if project_id is not None:sql+=' AND project_id=?';args.append(project_id)
        if dataset_ids is not None:
            if not dataset_ids:return 0
            sql+=' AND id IN ('+','.join('?' for _ in dataset_ids)+')';args.extend(dataset_ids)
        datasets=[dict(row) for row in db.execute(sql,args)]
        protected=_active(db,owner_job_id)
        projects={row['project_id'] for row in datasets}
        if not projects:return 0
        assets=[dict(row) for row in db.execute('SELECT * FROM assets WHERE available=1 AND project_id IN ('+
            ','.join('?' for _ in projects)+')',tuple(projects))]
    protected_paths={row['storage_path'] for row in assets if row['dataset_id'] in protected}
    by_dataset={}
    for asset in assets:by_dataset.setdefault(asset['dataset_id'],[]).append(asset)
    changed=0;observations={}
    for data in datasets:
        if data['id'] in protected:continue
        root=store.root/'projects'/data['project_id']
        missing=[row for row in by_dataset.get(data['id'],[]) if not row['root_id'] and
                 row['storage_path'] not in protected_paths and _missing(root,Path(row['storage_path']),observations)]
        if not missing:continue
        request=json.loads(data['request'])
        previous=request.get('input_reconciliation',{}).get('missing_asset_ids',[])
        request['input_reconciliation']=dict(missing_asset_ids=sorted(set(previous)|{row['id'] for row in missing}))
        with store.db(write=True) as db:
            current=db.execute('SELECT * FROM datasets WHERE id=?',(data['id'],)).fetchone()
            if not current or dict(current)!=data:continue
            protected_now=_active(db,owner_job_id)
            paths={row[0] for row in db.execute('SELECT storage_path FROM assets WHERE available=1 AND dataset_id IN ('+
                ','.join('?' for _ in protected_now)+')',tuple(protected_now))} if protected_now else set()
            if data['id'] in protected_now or any(row['storage_path'] in paths for row in missing):continue
            if any(dict(db.execute('SELECT * FROM assets WHERE id=?',(row['id'],)).fetchone() or {})!=row for row in missing):continue
            db.executemany('UPDATE assets SET available=0 WHERE id=?',[(row['id'],) for row in missing])
            db.execute('UPDATE datasets SET request=?,revision=revision+1 WHERE id=?',(encode(request),data['id']))
            audit(db,None,'inputs.missing_reconciled',data['id'],data['project_id'],dict(missing_count=len(missing)))
            changed+=len(missing)
    return changed
