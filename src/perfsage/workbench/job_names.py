"""Human task names from registered metadata; no filesystem or provider IO."""
import json


def _object(value):
    if isinstance(value,dict):return value
    try:result=json.loads(value or '{}')
    except (ValueError,TypeError):return {}
    return result if isinstance(result,dict) else {}


def _leaf(value):
    parts=[part for part in str(value or '').replace('\\','/').split('/') if part not in ('','.')]
    return parts[-1] if parts else ''


def catalog_version_name(db,project,record,version_id):
    """Display-only lookup; an expired/missing label never blocks admission."""
    parent=db.execute('SELECT value FROM settings WHERE key=?',('version-query:'+str(record.get('parent_id','')),)).fetchone()
    catalog=_object(parent[0]) if parent else {}
    if catalog.get('project')==project and catalog.get('action')=='versions':
        for item in (catalog.get('result') or {}).get('items',[]):
            if item.get('id')==version_id and isinstance(item.get('name'),str) and item['name'].strip():return item['name']
    return version_id


def _selection_labels(db,project,data,override=None):
    labels=[]
    groups=data.get('version_groups') or data.get('version_selection') or []
    if groups:
        for group in groups:
            name=group.get('version_name') or group.get('version_id')
            if name:labels.append((override or group.get('side'),str(name)))
        return labels
    shared=[source for source in data.get('sources',[]) if source.get('root_id')]
    if shared:
        for source in shared:
            name=_leaf(source.get('relative_path'))
            if not name:
                root=db.execute('SELECT path,label FROM import_roots WHERE id=? AND project_id=?',
                    (source['root_id'],project)).fetchone()
                name=(_leaf(root['path']) or root['label']) if root else '共享目录'
            labels.append((override or source.get('side'),name))
        return labels
    return labels


def report_version_names(db,project,request):
    """Selected version/directory labels with task-local roles, in selection order."""
    labels=[]
    roles=request.get('dataset_roles') or {}
    for identity in dict.fromkeys(request.get('dataset_ids') or []):
        row=db.execute('SELECT request FROM datasets WHERE id=? AND project_id=?',
                       (identity,project)).fetchone()
        if row:labels.extend((side or 'target',name) for side,name in
            _selection_labels(db,project,_object(row['request']),roles.get(identity)))
    return {side:'、'.join(dict.fromkeys(name for role,name in labels if role==side))
            for side in ('target','baseline') if any(role==side for role,_ in labels)}


def display_name(db,job,trace_names=()):
    job=dict(job)
    projection=_object(job.get('projection'))
    saved=projection.get('display_name')
    if isinstance(saved,str) and saved.strip():return saved
    request=_object(job.get('request'))
    selected=request.get('dataset_ids')
    ids=selected[:100] if job.get('kind')=='analysis' and isinstance(selected,list) else []
    if job.get('dataset_id'):ids.append(job['dataset_id'])
    ids=list(dict.fromkeys(value for value in ids if isinstance(value,str)))
    labels=[];roles=request.get('dataset_roles') or {}
    if ids:
        datasets={row['id']:_object(row['request']) for row in db.execute(
            'SELECT id,request FROM datasets WHERE project_id=? AND id IN ('+','.join('?' for _ in ids)+')',
            [job['project_id']]+ids)}
        for identity in ids:
            data=datasets.get(identity,{})
            override=roles.get(identity)
            selected_labels=_selection_labels(db,job['project_id'],data,override)
            if selected_labels or data.get('version_groups') or data.get('version_selection'):
                labels.extend(selected_labels)
                continue
            assets=list(db.execute("SELECT name,kind,side,id FROM assets WHERE dataset_id=? AND project_id=? ORDER BY CASE WHEN kind='windows' THEN 0 ELSE 1 END,name LIMIT 100",
                (identity,job['project_id'])))
            windows=[asset for asset in assets if asset['kind']=='windows']
            source_ids={source.get('asset_id') for source in data.get('sources',[]) if source.get('asset_id')}
            original=[asset for asset in assets if asset['id'] in source_ids]
            names=windows or original or [asset for asset in assets if asset['kind']=='trace']
            for asset in names[:3]:labels.append((override or asset['side'],_leaf(asset['name'])))
            if not names:
                for link in data.get('download_links',[])[:3]:
                    if link.get('name'):labels.append((override or link.get('side'),_leaf(link['name'])))
    labels=list(dict.fromkeys((side,name) for side,name in labels if name))
    if labels:
        sides={side for side,_ in labels}
        if {'target','baseline'}<=sides:
            parts=['目标：'+'、'.join(dict.fromkeys(name for side,name in labels if side=='target')),
                   '基线：'+'、'.join(dict.fromkeys(name for side,name in labels if side=='baseline'))]
            other=[name for side,name in labels if side not in ('target','baseline')]
            if other:parts.append('、'.join(other))
            return '；'.join(parts)
        return '、'.join(dict.fromkeys(name for _,name in labels))
    fallback=trace_names or [link.get('name') for link in request.get('download_links',[])[:3] if isinstance(link,dict)]
    return '、'.join(_leaf(name) for name in fallback if name) or ('数据准备' if job.get('kind')=='prepare' else 'Trace 分析')
