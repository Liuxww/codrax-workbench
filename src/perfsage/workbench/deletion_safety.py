"""Filesystem bounds and engine ownership checks shared by cleanup actions."""
import os
import time
from pathlib import Path
from .contracts import WorkbenchError
from .inputs import _linked


def safe_path(path,root):
    """Check the path and its ancestors without visiting sibling trees."""
    path=Path(path).absolute();root=Path(root).absolute()
    if '..' in path.parts or '..' in root.parts:raise WorkbenchError('unsafe_deletion_path',409)
    try:relative=path.relative_to(root)
    except ValueError:raise WorkbenchError('unsafe_deletion_path',409)
    if not relative.parts:raise WorkbenchError('unsafe_deletion_path',409)
    for item in (path,*path.parents):
        if item.exists() or item.is_symlink():
            if _linked(item):raise WorkbenchError('unsafe_deletion_path',409)
        if item==root:break
    return path


def safe_target(path,root):
    path=safe_path(path,root)
    if path.is_dir():
        for current,dirs,files in os.walk(path,followlinks=False):
            for name in dirs+files:
                if _linked(Path(current)/name):raise WorkbenchError('unsafe_deletion_path',409)
    return path


def require_engine_stopped(store,job):
    if not job['engine_run_id']:return
    from ..vnext.window_tasks import read_task_database,task_database_path
    from .worker import execution_workspace
    path=safe_target(task_database_path(execution_workspace(store,job)),store.root)
    with read_task_database(path) as db:
        if db is None:return
        row=db.execute('SELECT owner,lease_until FROM window_task WHERE run_id=?',(job['engine_run_id'],)).fetchone()
    if row and row[0] and (row[1] or 0)>time.time():raise WorkbenchError('task_must_stop_before_delete',409)
