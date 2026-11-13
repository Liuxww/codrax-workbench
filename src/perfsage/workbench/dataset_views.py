"""Readable dataset metadata shared by ingestion lists and analysis selection."""
import json
from .version_registration import is_deferred_version


def public_dataset(db, row):
    value=dict(row)
    manifest=json.loads(value.get('manifest') or '{}')
    metadata=manifest.get('prepared_metadata') or {}
    value['comparison_capabilities']=metadata.get('comparison_capabilities')
    value['preparation_warnings']=metadata.get('warnings',[])
    request=json.loads(value.pop('request', None) or '{}')
    missing=request.get('input_reconciliation',{}).get('missing_asset_ids',[])
    value['input_availability']='missing' if missing else 'registered'
    value['missing_asset_count']=len(missing)
    from .case_selection import choices
    if not value.get('manifest'):
        saved=db.execute('SELECT manifest FROM datasets WHERE id=?',(row['id'],)).fetchone()
        manifest=json.loads(saved[0] or '{}') if saved else {}
    value['test_cases']=choices(request,manifest)
    if is_deferred_version(request):
        # Frozen members count selected Traces even before (or during) download.
        value['trace_count']=sum(len(unit['members']) for unit in
                                 request.get('version_execution_units',{}).get('units',[]))
    else:
        value['trace_count']=sum(entry['kind']=='trace' for entry in manifest.get('entries',[]))
    sources=request.get('sources', [])
    assets=[dict(asset) for asset in db.execute(
        'SELECT id,name,side,kind,available FROM assets WHERE dataset_id=? ORDER BY id LIMIT 20', (row['id'],))]
    names=[]
    for source in sources[:3]:
        if source.get('root_id'):
            root=db.execute('SELECT label FROM import_roots WHERE id=?',(source['root_id'],)).fetchone()
            names.append((root[0] if root else '共享目录')+' · '+source.get('relative_path','.'))
        elif source.get('asset_id'):
            asset=db.execute('SELECT name FROM assets WHERE id=?',(source['asset_id'],)).fetchone()
            if asset:names.append(asset[0])
    groups=request.get('version_groups', [])
    if groups:
        names=[group['product_id']+' / '+group['version_id'] for group in groups]
    links=request.get('download_links',[])
    if links:names=[link['name'] for link in links[:3]]
    if not names:names=[asset['name'] for asset in assets[:3]]
    shared=any(source.get('root_id') for source in sources)
    selection=request.get('trace_selection')
    value['trace_selection']=dict(mode='excel' if selection else 'all',
        source_name=selection['source_name'] if selection else None,**manifest.get('trace_selection',{})) if shared else None
    if shared:
        names=[name+(' · Excel筛选 · '+selection['source_name'] if selection else ' · 全量') for name in names]
    sides={source.get('side','target') for source in (groups or sources)}
    if links:sides={link['side'] for link in links}
    if not sides:sides={asset['side'] for asset in assets}
    job=db.execute("SELECT id FROM jobs WHERE dataset_id=? AND kind='prepare' ORDER BY created DESC LIMIT 1",(row['id'],)).fetchone()
    value.update(source_type='link' if links else 'version' if groups else 'shared' if any(source.get('root_id') for source in sources) else 'upload',
                 name='；'.join(names) or row['id'], sides=sorted(sides), assets=assets,
                 auxiliary_preparation_required=bool(request.get('version_auxiliary_prepare')),
                 download_on_analysis=is_deferred_version(request) and
                     not request.get('version_abandoned') and
                     request.get('version_cleanup',{}).get('status') not in ('cleaning','failed','released'),
                 has_excel_windows=bool(db.execute("SELECT 1 FROM assets WHERE dataset_id=? AND kind='windows' AND lower(name) LIKE '%.xlsx' LIMIT 1",(row['id'],)).fetchone()),
                 asset_count=db.execute('SELECT COUNT(*) FROM assets WHERE dataset_id=?',(row['id'],)).fetchone()[0],
                 prepare_job_id=job[0] if job else None)
    return value
