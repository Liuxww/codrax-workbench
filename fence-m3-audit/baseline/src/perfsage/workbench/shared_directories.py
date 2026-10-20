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
    if not isinstance(value, list) or len(value) > 100:
        raise WorkbenchError('invalid_shared_directories')
    result, seen = [], set()
    for row in value:
        fields(row, ('id', 'label', 'path'), ('id', 'label', 'path'))
        key, label, path = row['id'], row['label'], row['path']
        if (not isinstance(key, str) or not re.fullmatch('[A-Za-z0-9_-]{1,64}', key)
                or key in seen or not isinstance(label, str) or not label.strip() or len(label) > 200
                or not isinstance(path, str) or len(path) > 4096 or any(ord(c) < 32 for c in label + path)
                or not Path(path).is_absolute() or '..' in Path(path).parts or Path(path) == Path(Path(path).anchor)):
            raise WorkbenchError('invalid_shared_directories')
        # A disconnected mount must not prevent the web service from starting.
        seen.add(key)
        result.append(dict(id='mounted-' + key, label=label.strip(), path=str(Path(path))))
    return result


def configure(store, directories):
    """Keep old root rows for provenance; config controls current admission."""
    rows = validate_directories(directories) if directories is not None else None
    with store.db(write=True) as db:
        if rows is None:
            # Compatibility: absent setting keeps explicitly registered CLI roots.
            db.execute("DELETE FROM settings WHERE key='shared-directory-allowlist'")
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


def require_allowed(db, root_id):
    setting = db.execute("SELECT value FROM settings WHERE key='shared-directory-allowlist'").fetchone()
    if setting and root_id not in json.loads(setting[0]):
        raise WorkbenchError('import_root_disabled', 409)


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
