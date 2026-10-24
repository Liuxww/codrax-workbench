"""Authorized original-file references for a same-host stdio MCP, never jobs."""
import json
import re

from .contracts import WorkbenchError


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', value):
        raise WorkbenchError('invalid_agent_query')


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


def get_trace_source(store, authorize, asset_id, cancelled=lambda: False):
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
    from .inputs import validate_manifest_entry
    path = validate_manifest_entry(store, row['project_id'], entry, cancelled)
    authorize(row['project_id'], 'raw_trace.read')
    immutable=entry.get('file_identity')
    identity=dict(kind=immutable['kind'] if immutable else 'content_sha256',key=entry['sha256'])
    return dict(asset_id=asset_id, dataset_id=row['dataset_id'], name=row['name'],
                path=str(path.absolute()), size=entry['size'], source_identity=identity,
                sha256=None if immutable else entry['sha256'],
                transport='stdio', scope='仅交给同机已配置 MCP 读取源文件；不是 codrax 分析结果或任务。')
