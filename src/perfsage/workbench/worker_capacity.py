"""Small admission projections; never parse a Trace to decide capacity."""
import json
from .contracts import runtime_limits


def allocated_workers(job, deployment_workers=None):
    projection=json.loads(job['projection'] or '{}')
    if projection.get('allocated_workers') is not None:
        return max(1,int(projection['allocated_workers']))
    # Legacy running engines must reserve their actual frozen process budget.
    # A queued task's profile is not a capacity authority.
    if job['engine_run_id']:
        frozen=json.loads(job['request']).get('configuration',{}).get('workers')
        if frozen is not None:return max(1,int(frozen))
    return max(1,int(deployment_workers if deployment_workers is not None else runtime_limits()['workers']))


def worker_demand(store,job,request,deployment_workers=None):
    # A resumed engine already owns a frozen worker configuration. Do not
    # silently change that configuration or under-reserve its running tree.
    if job['engine_run_id']:
        return allocated_workers(job,deployment_workers)
    requested=max(1,int(deployment_workers if deployment_workers is not None else runtime_limits()['workers']))
    windows=request.get('windows',[])
    if windows:
        return min(requested,max(1,len(windows)))
    with store.db() as db:
        rows=[db.execute('SELECT manifest FROM datasets WHERE id=?',(key,)).fetchone()
              for key in request['dataset_ids']]
    traces=set();unknown=False
    for row in rows:
        manifest=json.loads(row['manifest'] or '{}') if row else {}
        if not manifest.get('complete'):unknown=True
        for entry in manifest.get('entries',[]):
            if entry.get('kind','trace')=='trace':
                traces.add(entry.get('asset_id') or entry.get('path') or str(entry))
    return requested if unknown or not traces else min(requested,len(traces))
