"""Authorized original Trace sources for report queries and same-host stdio MCP."""
import json
import re
from pathlib import Path

from .contracts import WorkbenchError


def trace_grants(store,authorize,dataset_ids,job_id=None,cancelled=lambda:False,*,source_identity=None):
    """Parent-only, exact-file grants selected by the request, never by the model."""
    datasets=set(dataset_ids)
    if source_identity is not None and (not isinstance(source_identity,dict) or set(source_identity)!={'kind','key'}
            or not isinstance(source_identity['kind'],str) or not 1<=len(source_identity['kind'])<=128
            or not isinstance(source_identity['key'],str) or not re.fullmatch(r'[a-f0-9]{64}',source_identity['key'])):
        raise WorkbenchError('invalid_agent_query')
    with store.db() as db:
        if job_id:
            row=db.execute('SELECT project_id,dataset_id,request FROM jobs WHERE id=?',(job_id,)).fetchone()
            if not row:raise WorkbenchError('not_found',404)
            authorize(row['project_id'],'report.read')
            if row['dataset_id']:datasets.add(row['dataset_id'])
            datasets.update(json.loads(row['request']).get('dataset_ids',[]))
        identities=[]
        if source_identity:
            for dataset_id in datasets:identifier(dataset_id)
            # Saved identity selects metadata before opening/hashing any file.
            # Keep below older SQLite variable limits without requiring JSON1.
            selected=sorted(datasets)
            row=None
            for start in range(0,len(selected),500):
                batch=selected[start:start+500]
                params=','.join('?' for _ in batch)
                candidate=db.execute(f"SELECT id,project_id FROM assets WHERE dataset_id IN ({params}) "
                    "AND kind='trace' AND available=1 AND sha256=? ORDER BY id LIMIT 1",
                    (*batch,source_identity['key'])).fetchone()
                if candidate and (not row or candidate['id']<row['id']):
                    row=candidate
            if row:
                authorize(row['project_id'],'raw_trace.read')
                identities.append(row['id'])
        else:
            for dataset_id in sorted(datasets):
                identifier(dataset_id)
                row=db.execute('SELECT project_id FROM datasets WHERE id=?',(dataset_id,)).fetchone()
                if not row:raise WorkbenchError('not_found',404)
                authorize(row['project_id'],'raw_trace.read')
                identities.extend(row[0] for row in db.execute("SELECT id FROM assets WHERE dataset_id=? AND kind='trace' AND available=1 ORDER BY id LIMIT 33",(dataset_id,)))
                if len(identities)>32:raise WorkbenchError('agent_trace_scope_exceeded',413,message='单轮最多授权32份 Trace，请选择更少的源文件。')
    granted={identity:get_trace_source(store,authorize,identity,cancelled,grant=True) for identity in identities}
    if source_identity and any(source['source_identity']!=source_identity for source in granted.values()):
        raise WorkbenchError('source_changed',409,message='已定位帧的来源身份与授权Trace不一致；未启动MCP。')
    return granted


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', value):
        raise WorkbenchError('invalid_agent_query')


def version_frame_input(store,authorize,job,frame):
    """Resolve a published version source against the job's current frozen selection."""
    from .dataset_roles import apply_role
    from .version_registration import _replayable
    from .version_provider import create_provider
    from .version_source_lifecycle import version_source_identity,validate_version_provider

    project=job['project_id']
    authorize(project,'report.read')
    authorize(project,'raw_trace.read')
    with store.db() as db:
        row=db.execute('SELECT request FROM jobs WHERE id=? AND project_id=?',(job['id'],project)).fetchone()
        if not row:raise WorkbenchError('source_unavailable',409)
        request=json.loads(row[0])
        for dataset in request.get('dataset_ids',()):
            data=db.execute('SELECT status,request FROM datasets WHERE id=? AND project_id=?',(dataset,project)).fetchone()
            if not data or data['status']!='ready':continue
            frozen=json.loads(data['request'])
            if not _replayable(data['status'],frozen) or frozen.get('deletion'):continue
            for group in frozen.get('version_groups',()):
                side=apply_role(dict(side=group['side']),request,dataset)['side']
                if side!=frame['side']:continue
                for item in group['items']:
                    if item['kind']!='trace':continue
                    _,snapshot,sid=version_source_identity(dataset,frozen,group,item,side)
                    if sid!=frame['source_id']:continue
                    settings=db.execute("SELECT value FROM settings WHERE key='version-provider'").fetchone()
                    if not settings:raise WorkbenchError('provider_unavailable',503)
                    provider=create_provider(json.loads(settings[0]),store.root)
                    validate_version_provider(frozen,provider)
                    return provider,dict(group=group,item=item,request=frozen,
                                         source=dict(source_id=sid,acquisition_identity=snapshot))
    raise WorkbenchError('source_unavailable',409)


def download_frame_source(store,authorize,job,frame,identity,cancelled,resources):
    """Borrow one version object for native measurement; never register an asset."""
    import tempfile
    from .inputs import _fingerprint
    from .version_trace_budget import TraceBudget,UNKNOWN
    from .version_trace_files import acquire,trace_project_directory
    from .version_trace_retention import gate

    provider,entry=version_frame_input(store,authorize,job,frame)
    if provider.settings.get('transport')=='local' and not provider.settings.get('download'):
        raise WorkbenchError('provider_unavailable',503)
    root=trace_project_directory(store,job['project_id'])/'tmp'
    root.mkdir(parents=True,exist_ok=True)
    def check():
        if cancelled():raise WorkbenchError('cancelled',409)
    with gate(store,job['id']).hold(timeout_seconds=0):
        budget=TraceBudget(store,job['id'])
        directory=tempfile.TemporaryDirectory(dir=root,prefix='frame-source-')
        key=Path(directory.name).name
        resources.callback(budget.settle,key,retired=True)
        entry['unit_directory']=resources.enter_context(directory)
        size=entry['item']['size']
        budget.reserve(key,[Path(directory.name)],size or UNKNOWN,check,direct=True)
        if not size:entry['extend_budget']=lambda delta:budget.extend(key,delta)
        try:
            asset=acquire(store,entry,provider,cancelled)
        finally:
            budget.close()
    if asset['sha256']!=identity['key']:
        raise WorkbenchError('version_content_changed',409)
    path=Path(asset['storage_path'])
    return dict(path=str(path),source_identity=identity,version_source=True,
                fingerprint=_fingerprint(path.stat()),size=asset['size'])


def list_trace_files(store, authorize, dataset_id, after=''):
    identifier(dataset_id)
    if after:identifier(after)
    with store.db() as db:
        dataset = db.execute('SELECT * FROM datasets WHERE id=?', (dataset_id,)).fetchone()
        if not dataset:raise WorkbenchError('not_found', 404)
        authorize(dataset['project_id'], 'raw_trace.read')
        rows = db.execute("SELECT id,name,size,sha256 FROM assets WHERE dataset_id=? AND kind='trace' "
                          'AND available=1 AND id>? ORDER BY id LIMIT 21', (dataset_id, after)).fetchall()
    items = [dict(asset_id=row['id'], name=row['name'], size=row['size'], identity_key=row['sha256']) for row in rows[:20]]
    return dict(dataset_id=dataset_id, status=dataset['status'], files=items,
                next_after=items[-1]['asset_id'] if len(rows)>20 else None)


def get_trace_source(store, authorize, asset_id, cancelled=lambda: False,*,grant=False):
    identifier(asset_id)
    with store.db() as db:
        row = db.execute("SELECT * FROM assets WHERE id=? AND available=1 AND kind='trace'", (asset_id,)).fetchone()
        if not row:raise WorkbenchError('not_found', 404)
        authorize(row['project_id'], 'raw_trace.read')
        dataset = db.execute('SELECT manifest FROM datasets WHERE id=?', (row['dataset_id'],)).fetchone()
    entries = json.loads(dataset['manifest'] or '{}').get('entries', []) if dataset else []
    entry = next((entry for entry in entries if entry.get('asset_id') == asset_id), None)
    if entry is None:
        raise WorkbenchError('source_unavailable', 409, message='Trace 源文件尚未完成输入准备或已不可用；没有创建分析任务。')
    # Same authorization, path containment, identity and digest gate as raw download.
    from .agent_filesystem import deny_source_path
    deny_source_path(entry['path'])
    from .inputs import validate_manifest_entry, _fingerprint, _entry_identity
    # Task admission reuses the registration. A report follow-up must reopen the
    # observation's source, including when a file was replaced after admission.
    try:
        granted_fingerprint = _fingerprint(Path(entry['path']).stat())
    except OSError as error:
        raise WorkbenchError('source_unavailable', 409, message='Trace 源文件已不可用；没有启动调查。') from error
    path = validate_manifest_entry(store, row['project_id'], entry, cancelled)
    if _fingerprint(path.stat()) != granted_fingerprint:
        raise WorkbenchError('source_changed', 409, message='Trace 在授权校验期间发生变化，调查已停止。')
    expected = entry.get('fingerprint')
    if expected and expected != granted_fingerprint:
        import os
        # Only an old Windows volume serial may differ, and only with matching bytes.
        if os.name!='nt' or expected != [granted_fingerprint[0] & 0xffffffff, *granted_fingerprint[1:]]:
            raise WorkbenchError('input_changed', 409)
    if entry.get('file_identity') or expected != granted_fingerprint:
        if _entry_identity(path, entry, cancelled) != entry['sha256']:
            raise WorkbenchError('input_changed', 409)
        if _fingerprint(path.stat()) != granted_fingerprint:
            raise WorkbenchError('source_changed', 409)
    authorize(row['project_id'], 'raw_trace.read')
    immutable=entry.get('file_identity')
    identity=dict(kind=immutable['kind'] if immutable else 'content_sha256',key=entry['sha256'])
    return dict(asset_id=asset_id, dataset_id=row['dataset_id'], name=row['name'],
                **({'fingerprint':granted_fingerprint, 'format':entry.get('format')} if grant else {}),
                path=str(path.absolute()), size=entry['size'], source_identity=identity,
                sha256=None if immutable else entry['sha256'],
                transport='stdio', scope='仅交给同机已配置 MCP 读取源文件；不是 codrax 分析结果或任务。')
