"""Small admission projections; never parse a Trace to decide capacity."""
from .case_selection import selected_cases
import json
from .contracts import runtime_limits


def allocated_workers(job, deployment_workers=None):
    projection=json.loads(job['projection'] or '{}')
    if projection.get('allocated_workers') is not None:
        return max(1,int(projection['allocated_workers']))
    if job['kind']=='prepare':return 1  # Legacy serial discovery has no persisted grant.
    # Legacy running engines must reserve their actual frozen process budget.
    # A queued task's profile is not a capacity authority.
    if job['engine_run_id']:
        frozen=json.loads(job['request']).get('configuration',{}).get('workers')
        if frozen is not None:return max(1,int(frozen))
    return max(1,int(deployment_workers if deployment_workers is not None else runtime_limits()['workers']))


def unowned_workers(job, capacity):
    # A surviving shared worker can have received any part of the former
    # pool. Scheduler recovery has no receipt for its last live grant.
    if job['kind']=='analysis' and json.loads(job['projection'] or '{}').get('shared_compute'):
        return capacity
    return allocated_workers(job,capacity)


def analysis_trace_count(store,request,*,only_side=None):
    """Frozen input observations, not unique content; None means incomplete discovery."""
    cases=selected_cases(request)
    from .case_selection import item_case,entry_case,asset_cases,platform_allows_case
    with store.db() as db:
        rows=[db.execute('SELECT id,manifest,request FROM datasets WHERE id=?',(key,)).fetchone()
              for key in request['dataset_ids']]
    count=0
    for row in rows:
        if not row:return None
        frozen=json.loads(row['request']);manifest=json.loads(row['manifest'] or '{}')
        def allowed(name,side):
            side=request.get('dataset_roles',{}).get(row['id'],side)
            if only_side is not None and side!=only_side:return False
            return (not cases or name in cases) and platform_allows_case(request,name,
                side)
        if frozen.get('version_groups'):
            count+=sum(item['kind']=='trace' and allowed(item_case(item),group.get('side'))
                       for group in frozen['version_groups'] for item in group['items'])
        else:
            if not manifest.get('complete'):return None
            assets=asset_cases(frozen)
            entries=manifest.get('entries',[])
            traces=[entry for entry in entries if entry.get('kind','trace')=='trace' and
                    allowed(entry_case(entry,assets),entry.get('side'))]
            count+=len(traces)
            if any(entry.get('kind')=='windows' for entry in entries):return None
    return count


def worker_demand(store,job,request,deployment_workers=None):
    cases=selected_cases(request)
    # A resumed engine already owns a frozen worker configuration. Do not
    # silently change that configuration or under-reserve its running tree.
    if job['engine_run_id']:
        return allocated_workers(job,deployment_workers)
    requested=max(1,int(deployment_workers if deployment_workers is not None else runtime_limits()['workers']))
    windows=request.get('windows',[])
    if windows:
        return min(requested,max(1,len(windows)))
    count=analysis_trace_count(store,request)
    if count is not None:return min(requested,max(1,count))
    with store.db() as db:
        rows=[db.execute('SELECT manifest,request FROM datasets WHERE id=?',(key,)).fetchone()
              for key in request['dataset_ids']]
    traces=set();unknown=False
    for row in rows:
        manifest=json.loads(row['manifest'] or '{}') if row else {}
        if cases and row:
            from .case_selection import item_case,entry_case,asset_cases
            frozen=json.loads(row['request'])
            if frozen.get('version_groups'):
                for group in frozen['version_groups']:
                    for item in group['items']:
                        if item['kind']=='trace' and item_case(item) in cases:
                            traces.add((group['selection_id'],item['id']))
                continue
            assets=asset_cases(frozen)
            manifest=dict(manifest,entries=[entry for entry in manifest.get('entries',[])
                if entry.get('kind')=='trace' and entry_case(entry,assets) in cases])
        if not manifest.get('complete'):unknown=True
        for entry in manifest.get('entries',[]):
            if entry.get('kind','trace')=='trace':
                traces.add(entry.get('asset_id') or entry.get('path') or str(entry))
    return requested if unknown or not traces else min(requested,len(traces))


def preparation_demand(store,job,capacity):
    """Known independent input operations; a directory has an unknown file count."""
    with store.db() as db:
        row=db.execute('SELECT request FROM datasets WHERE id=?',(job['dataset_id'],)).fetchone()
    frozen=json.loads(row[0]) if row else {}
    if frozen.get('version_groups'):
        metadata_only=json.loads(job['request']).get('metadata_only',False)
        count=0
        for group in frozen['version_groups']:
            items=group.get('items',[])
            count+=sum(item.get('kind') in ('operations','io_map') or not metadata_only for item in items)
            count+=2*len({item['path_prefix'] for item in items if item.get('path_prefix')})
    else:
        from pathlib import Path
        sources=frozen.get('sources') or []
        if any(source.get('root_id') and Path(source.get('relative_path','')).suffix.lower() not in ('.sys','.ftrace','.systrace','.trace','.zip','.json','.xlsx','.csv','.txt') for source in sources):
            return capacity
        count=len(frozen.get('download_links') or sources)
    return min(capacity,max(1,count))
