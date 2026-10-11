"""Small admission projections; never parse a Trace to decide capacity."""
import json


def allocated_workers(job):
    projection=json.loads(job['projection'] or '{}')
    return int(projection.get('allocated_workers') or
               json.loads(job['request']).get('configuration',{}).get('workers',2))


def worker_demand(store,job,request):
    # A resumed engine already owns a frozen worker configuration. Do not
    # silently change that configuration or under-reserve its running tree.
    if job['engine_run_id']:
        return allocated_workers(job)
    requested=int(request['configuration'].get('workers',2))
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
