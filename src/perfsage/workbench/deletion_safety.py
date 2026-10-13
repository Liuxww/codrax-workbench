"""Filesystem bounds and engine ownership checks shared by cleanup actions."""
import os
import time
from pathlib import Path
from .contracts import WorkbenchError
from .inputs import _linked


def safe_target(path,root):
    path=Path(path).absolute();root=Path(root).absolute()
    if '..' in path.parts or '..' in root.parts:raise WorkbenchError('unsafe_deletion_path',409)
    try:relative=path.relative_to(root)
    except ValueError:raise WorkbenchError('unsafe_deletion_path',409)
    if not relative.parts:raise WorkbenchError('unsafe_deletion_path',409)
    for item in (path,*path.parents):
        if item.exists() or item.is_symlink():
            if _linked(item):raise WorkbenchError('unsafe_deletion_path',409)
        if item==root:break
    if path.is_dir():
        for current,dirs,files in os.walk(path,followlinks=False):
            for name in dirs+files:
                if _linked(Path(current)/name):raise WorkbenchError('unsafe_deletion_path',409)
    return path


def require_engine_stopped(store,job):
    if not job['engine_run_id']:return
    from ..vnext.catalog import Catalog
    from .worker import execution_workspace
    path=safe_target(execution_workspace(store,job)/'catalog.sqlite',store.root)
    if not path.exists():return
    with Catalog(path).db(write=False) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='window_task'").fetchone():return
        row=db.execute('SELECT owner,lease_until FROM window_task WHERE run_id=?',(job['engine_run_id'],)).fetchone()
    if row and row[0] and (row[1] or 0)>time.time():raise WorkbenchError('task_must_stop_before_delete',409)
