"""Human task names from registered metadata; no filesystem or provider IO."""
import json
import re

from ..output_branding import public_output_name
from .input_inventory import input_kind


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


def _selection_labels(db,project,data,override=None,*,shared_versions=None):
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
            path=source.get('relative_path')
            name=(shared_versions or {}).get(source['root_id'],{}).get(path) or _leaf(path)
            if not name:
                root=db.execute('SELECT path,label FROM import_roots WHERE id=? AND project_id=?',
                    (source['root_id'],project)).fetchone()
                name=(_leaf(root['path']) or root['label']) if root else '共享目录'
            labels.append((override or source.get('side'),name))
        return labels
    return labels


def version_report(request):
    return request.get('kind','trace')=='trace' and bool(request.get('test_case_names') or
        request.get('test_case_name') or request.get('workbench_agent_policy') or request.get('analysis_intent'))


def report_version_names(db,project,request,*,for_filename=False):
    """Selected version/directory labels with task-local roles, in selection order."""
    labels=[]
    roles=request.get('dataset_roles') or {}
    version_scope=version_report(request)
    for identity in dict.fromkeys(request.get('dataset_ids') or []):
        row=db.execute("SELECT d.request,json_extract(s.summary,'$.shared_versions') AS versions "
                       'FROM datasets d LEFT JOIN dataset_manifest_summaries s '
                       'ON s.dataset_id=d.id WHERE d.id=? AND d.project_id=?',
                       (identity,project)).fetchone()
        data=_object(row['request']) if row else {}
        versions=_object(row['versions']) if row and version_scope else None
        selected=_selection_labels(db,project,data,roles.get(identity),shared_versions=versions)
        if for_filename and not selected:return {}
        if for_filename and not (data.get('version_groups') or data.get('version_selection')):
            # Shared version directories may carry a build number. Individual
            # Trace paths and generic side labels are not version numbers.
            if not version_scope or any(input_kind(name) or not re.search(r'\d',name) for _,name in selected):
                return {}
        labels.extend((side or 'target',name) for side,name in selected)
    return {side:'、'.join(dict.fromkeys(name for role,name in labels if role==side))
            for side in ('target','baseline') if any(role==side for role,_ in labels)}


def artifact_name(db,job,name):
    """Use the overview's version labels without changing stored artifact keys."""
    default=public_output_name(name)
    if name!='report.html':return default
    request=_object(job['request'])
    if request.get('kind','trace')!='trace':return default
    versions=report_version_names(db,job['project_id'],request,for_filename=True)
    if 'target' not in versions:return default
    parts=[]
    for side in ('target','baseline'):
        if side not in versions:continue
        label=versions[side]
        part=re.sub(r'[<>:"/\\|?*\x00-\x1f]+','_',label).strip(' .')
        if not part:return default
        # Leave room for both labels, "vs" and ".html" within 255 bytes.
        parts.append(part.encode('utf-8')[:120].decode('utf-8','ignore'))
    return 'vs'.join(parts)+'.html'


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
