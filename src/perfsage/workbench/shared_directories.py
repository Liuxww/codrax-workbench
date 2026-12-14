"""Configured mounted roots and bounded browsing; never mount hosts or analyze."""
import heapq
import json
import os
from pathlib import Path
import re
import time

from .contracts import WorkbenchError, fields
from .storage import encode, identity


def validate_directories(value):
    from .trace_links import validate_prefix

    if not isinstance(value, list) or len(value) > 100:
        raise WorkbenchError('invalid_shared_directories')
    result, seen = [], set()
    for row in value:
        fields(row, ('id', 'label', 'path', 'trace_open_url_prefix'), ('id', 'label', 'path'))
        key, label, path = row['id'], row['label'], row['path']
        if (not isinstance(key, str) or not re.fullmatch('[A-Za-z0-9_-]{1,64}', key)
                or key in seen or not isinstance(label, str) or not label.strip() or len(label) > 200
                or not isinstance(path, str) or len(path) > 4096 or any(ord(c) < 32 for c in label + path)
                or not Path(path).is_absolute() or '..' in Path(path).parts or Path(path) == Path(Path(path).anchor)):
            raise WorkbenchError('invalid_shared_directories')
        # A disconnected mount must not prevent the web service from starting.
        seen.add(key)
        result.append(dict(id='mounted-' + key, label=label.strip(), path=str(Path(path)),
                           trace_open_url_prefix=validate_prefix(row.get('trace_open_url_prefix', ''))))
    return result


def _portal_project(db):
    project = db.execute("SELECT id FROM projects WHERE id=(SELECT value FROM settings "
                         "WHERE key='portal_workspace')").fetchone()
    return project or db.execute('SELECT id FROM projects ORDER BY created,id LIMIT 1').fetchone()


def _allowed(root_id, allowlist):
    # An omitted setting preserves CLI grants, never retired deployment mounts.
    return root_id in allowlist if allowlist is not None else not root_id.startswith('mounted-')


def deployment_impact(db, directories):
    """Compare a candidate with live registrations without touching any mount."""
    rows = validate_directories(directories) if directories is not None else None
    proposed = {row['id']: row['path'] for row in rows} if rows is not None else None
    project = _portal_project(db)
    registered = {row['id']: row for row in db.execute('SELECT * FROM import_roots')}
    affected = {}
    # This also runs against the previous release, before schema migrations.
    summary = ("(SELECT summary FROM dataset_manifest_summaries WHERE dataset_id=datasets.id)"
               if db.execute('PRAGMA user_version').fetchone()[0] >= 9 else 'NULL')
    for data in db.execute(f"SELECT id,project_id,request,{summary} AS summary FROM datasets WHERE status='ready' "
                           "AND EXISTS (SELECT 1 FROM json_each(datasets.request,'$.sources') "
                           "WHERE json_extract(value,'$.root_id') IS NOT NULL) ORDER BY id"):
        roots = dataset_roots(db, data['id'], json.loads(data['request']), json.loads(data['summary'] or '{}'))
        for key, revision in roots.items():
            root = registered.get(key)
            if not _allowed(key, proposed):
                reason = 'import_root_disabled'
            elif (not root or not root['path'] or root['project_id'] != data['project_id']
                  or revision is not None and root['revision'] != revision
                  or proposed is not None and (root['path'] != proposed[key] or root['project_id'] != project[0])):
                reason = 'import_root_changed'
            else:
                continue
            affected.setdefault(data['id'], {})[key] = reason
    jobs = []
    if affected:
        for row in db.execute("SELECT id,dataset_id,json_extract(request,'$.dataset_ids') AS ids "
                              "FROM jobs ORDER BY id"):
            if row['dataset_id'] in affected or any(key in affected for key in json.loads(row['ids'] or '[]')):
                jobs.append(row['id'])
    return dict(datasets=affected, jobs=jobs)


def configure(store, directories):
    """Keep old root rows for provenance; config controls current admission."""
    rows = validate_directories(directories) if directories is not None else None
    with store.db(write=True) as db:
        # Backfill only the small receipt on upgrade. List polling must never
        # have to decode the old 4000-Trace manifest on every refresh.
        for saved in db.execute("""
            SELECT d.id,d.manifest FROM dataset_manifest_summaries s JOIN datasets d ON d.id=s.dataset_id
            WHERE json_type(s.summary,'$.root_revisions') IS NULL AND d.status='ready'
            AND EXISTS (SELECT 1 FROM json_each(d.request,'$.sources') WHERE json_extract(value,'$.root_id') IS NOT NULL)
        """):
            revisions=root_revisions(json.loads(saved['manifest'] or '{}'))
            db.execute("UPDATE dataset_manifest_summaries SET summary=json_set(summary,'$.root_revisions',json(?)) "
                       "WHERE dataset_id=?", (encode(revisions),saved['id']))
        if rows is None:
            # Compatibility: absent setting keeps explicitly registered CLI roots.
            db.execute("DELETE FROM settings WHERE key='shared-directory-allowlist'")
            db.execute("DELETE FROM settings WHERE key='shared-trace-open-url-prefixes'")
            return
        project = _portal_project(db)
        if project:
            project_id = project[0]
        else:
            project_id = identity('prj')
            db.execute('INSERT INTO projects(id,name,created) VALUES(?,?,?)', (project_id, '共享工作区', time.time()))
        db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('portal_workspace',?)", (project_id,))
        for row in rows:
            old = db.execute('SELECT * FROM import_roots WHERE id=?', (row['id'],)).fetchone()
            if old:
                if old['path'] != row['path'] or old['project_id'] != project_id:
                    db.execute('UPDATE import_roots SET path=?,label=?,project_id=?,revision=revision+1 WHERE id=?',
                               (row['path'], row['label'], project_id, row['id']))
                else:
                    db.execute('UPDATE import_roots SET label=? WHERE id=?', (row['label'], row['id']))
            else:
                db.execute('INSERT INTO import_roots(id,project_id,path,label) VALUES(?,?,?,?)',
                           (row['id'], project_id, row['path'], row['label']))
        db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('shared-directory-allowlist',?)",
                   (encode([row['id'] for row in rows]),))
        db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('shared-trace-open-url-prefixes',?)",
                   (encode({row['id']:row['trace_open_url_prefix'] for row in rows if row['trace_open_url_prefix']}),))


def require_allowed(db, root_id):
    setting = db.execute("SELECT value FROM settings WHERE key='shared-directory-allowlist'").fetchone()
    if not _allowed(root_id, json.loads(setting[0]) if setting else None):
        raise WorkbenchError('import_root_disabled', 409)


def authorized_root(db, project, root_id, revision=None, *, registration=False):
    require_allowed(db, root_id)
    root = db.execute('SELECT path,revision FROM import_roots WHERE id=? AND project_id=?',
                      (root_id, project)).fetchone()
    if not root or not root['path']:
        if registration:raise WorkbenchError('import_root_changed', 409)
        raise WorkbenchError('resource_not_found', 404)
    if revision is not None and root['revision'] != revision:
        raise WorkbenchError('import_root_changed', 409)
    return root


def root_revisions(manifest):
    return {entry['root_id']: entry.get('root_revision')
            for entry in manifest.get('entries') or manifest.get('candidates', ())
            if entry.get('root_id')}


def dataset_roots(db, dataset, request, summary):
    """Use the compact preparation receipt. Older catalogs lack its revision map."""
    if summary.get('root_revisions'):
        return summary['root_revisions']
    roots = {item['root_id']: item.get('root_revision')
             for item in request.get('sources', ()) if item.get('root_id')}
    if roots and 'root_revisions' not in summary:
        saved = db.execute('SELECT manifest FROM datasets WHERE id=?', (dataset,)).fetchone()
        if saved and saved[0]:
            return root_revisions(json.loads(saved[0])) or roots
    return roots


def require_dataset_roots(db, dataset, project, request, summary):
    for root_id, revision in dataset_roots(db, dataset, request, summary).items():
        authorized_root(db, project, root_id, revision, registration=True)


def resolve_directory_name(store, root_id, name, *, max_directories=10000,
                           max_entries=100000, timeout_seconds=5):
    """Resolve one literal leaf within one allowed root; never read Trace data."""
    from .inputs import resolve_relative, _linked
    if (not isinstance(name,str) or not name or name in ('.','..') or
            any(char in name for char in '/\\:') or any(ord(char)<32 for char in name)):
        raise WorkbenchError('invalid_relative_path')
    with store.db() as db:
        require_allowed(db,root_id)
        root=db.execute('SELECT path,revision FROM import_roots WHERE id=?',(root_id,)).fetchone()
    if root is None:raise WorkbenchError('not_found',404)
    base=resolve_relative(root['path'],'.')
    pending=[base];matches=[];directories=0;entries=0
    deadline=time.monotonic()+timeout_seconds
    def check_budget():
        if directories>max_directories or entries>max_entries or time.monotonic()>=deadline:
            raise WorkbenchError('directory_lookup_limit',422,
                message='目录定位超过搜索范围，请提供来源根内的完整相对路径。')
    try:
        while pending:
            check_budget()
            current=pending.pop();directories+=1;check_budget()
            with os.scandir(current) as children:
                for entry in children:
                    entries+=1;check_budget()
                    if not entry.is_dir(follow_symlinks=False) or _linked(Path(entry.path)):continue
                    relative=Path(entry.path).relative_to(base).as_posix()
                    directory=resolve_relative(base,relative)
                    pending.append(directory)
                    if entry.name==name:
                        matches.append(relative)
                        if len(matches)>1:
                            raise WorkbenchError('directory_name_ambiguous',422,
                                message='共享来源内存在多个同名目录，请提供完整相对路径。')
    except OSError:
        raise WorkbenchError('input_unavailable',422,
            message='共享目录暂时不可读，无法完整定位目录，请检查连接后重试。') from None
    if not matches:
        raise WorkbenchError('directory_name_not_found',422,
            message='共享来源内未找到该目录，请核对目录名称或提供完整相对路径。')
    with store.db() as db:
        require_allowed(db,root_id)
        current=db.execute('SELECT path,revision FROM import_roots WHERE id=?',(root_id,)).fetchone()
    if current is None or tuple(current)!=tuple(root):
        raise WorkbenchError('input_unavailable',409,message='共享来源已变更，请重新定位目录。')
    resolve_relative(base,matches[0])
    return matches[0]


def public_roots(store, project=None):
    from .inputs import resolve_relative
    result = []
    with store.db() as db:
        rows = db.execute('SELECT * FROM import_roots ORDER BY label,id').fetchall()
        for row in rows:
            if project and row['project_id'] != project:
                continue
            try:
                require_allowed(db, row['id'])
            except WorkbenchError:
                continue
            available = False
            try:
                available = resolve_relative(row['path'], '.').is_dir() and os.access(row['path'], os.R_OK | os.X_OK)
            except WorkbenchError:
                pass
            result.append(dict(id=row['id'], project_id=row['project_id'], label=row['label'],
                               revision=row['revision'], available=available))
    return result


def browse(store, root_id, relative='.', after=''):
    from .inputs import resolve_relative, _linked
    from ..vnext.importer import TRACE_EXTENSIONS
    if not isinstance(after, str) or len(after) > 255:
        raise WorkbenchError('invalid_cursor')
    with store.db() as db:
        require_allowed(db, root_id)
        root = db.execute('SELECT * FROM import_roots WHERE id=?', (root_id,)).fetchone()
    if not root:
        raise WorkbenchError('not_found', 404)
    path = resolve_relative(root['path'], relative)
    if not path.is_dir():
        raise WorkbenchError('input_unavailable')

    def candidates():
        try:
            with os.scandir(path) as entries:
                for entry in entries:
                    if entry.name <= after or _linked(Path(entry.path)):
                        continue
                    directory = entry.is_dir(follow_symlinks=False)
                    if not directory and not (entry.is_file(follow_symlinks=False) and entry.name.lower().endswith(TRACE_EXTENSIONS)):
                        continue
                    # Validate platform aliases before advertising a selectable path.
                    name = str(Path(entry.path).relative_to(Path(root['path']))).replace('\\', '/')
                    try:
                        resolve_relative(root['path'], name)
                    except WorkbenchError:
                        continue
                    yield (entry.name, name, directory)
        except OSError as exc:
            raise WorkbenchError('input_unavailable') from exc
    page = heapq.nsmallest(201, candidates())
    return dict(root_id=root_id, relative_path=relative,
                items=[dict(name=name, relative_path=target, kind='directory' if directory else 'trace')
                       for name, target, directory in page[:200]],
                next_cursor=page[199][0] if len(page) > 200 else None)
