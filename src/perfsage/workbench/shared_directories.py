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


def configure(store, directories):
    """Keep old root rows for provenance; config controls current admission."""
    rows = validate_directories(directories) if directories is not None else None
    with store.db(write=True) as db:
        if rows is None:
            # Compatibility: absent setting keeps explicitly registered CLI roots.
            db.execute("DELETE FROM settings WHERE key='shared-directory-allowlist'")
            db.execute("DELETE FROM settings WHERE key='shared-trace-open-url-prefixes'")
            return
        setting = db.execute("SELECT value FROM settings WHERE key='portal_workspace'").fetchone()
        project = db.execute('SELECT id FROM projects WHERE id=?', (setting[0],)).fetchone() if setting else None
        if not project:
            project = db.execute('SELECT id FROM projects ORDER BY created,id LIMIT 1').fetchone()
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
    if setting and root_id not in json.loads(setting[0]):
        raise WorkbenchError('import_root_disabled', 409)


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
