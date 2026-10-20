"""Bounded directory IO for preparation; no database or content reads."""
from collections import deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from queue import SimpleQueue, Empty
import os
import stat

from ..source_identity import fingerprint
from .contracts import WorkbenchError


def _alias(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info,'st_file_attributes',0)&0x400)


def scan_input(path,workers,cancelled,report,*,filter_trace_entries=False,
               shared_trace_directory=False,on_files=None,diagnostics=None):
    """Return deterministic leaf observations, retaining before/after directory checks.

    One no-follow leaf stat supplies type, alias, size and identity discovery. Each
    directory is checked afresh before descent; no observation is reused across
    preparation phases or subsequent analysis.
    """
    from ..vnext.importer import IGNORED, IGNORED_FILES
    from .input_inventory import input_kind,shared_directory_kind
    updates=SimpleQueue()
    ignored=IGNORED|IGNORED_FILES

    def check_cancel():
        if cancelled():raise WorkbenchError('cancelled',409,retryable=True)

    def visit(directory):
        check_cancel()
        before=directory.lstat()
        if _alias(before):return [],[(directory,before)],0
        if not stat.S_ISDIR(before.st_mode):
            updates.put((1,directory,[],{}))
            return [],[(directory,before)],0
        directories,leaves=[],[]
        found=[]
        skipped=dict(ignored_names=0,filtered_files=0)
        files=0
        with os.scandir(directory) as entries:
            for entry in entries:
                check_cancel()
                if filter_trace_entries and entry.name.lower() in ignored:
                    skipped['ignored_names']+=1
                    continue
                is_dir=entry.is_dir(follow_symlinks=False)
                if not is_dir:files+=1
                if files>=128:
                    updates.put((files,directory,found,skipped))
                    found=[]
                    skipped=dict(ignored_names=0,filtered_files=0)
                    files=0
                if not is_dir and ((shared_trace_directory and not shared_directory_kind(entry.path)) or
                        (filter_trace_entries and not shared_trace_directory and not input_kind(entry.path))):
                    skipped['filtered_files']+=1
                    continue
                target=Path(entry.path)
                if is_dir:
                    # visit() checks alias and identity immediately before descent.
                    directories.append(target)
                    continue
                # Windows DirEntry.stat omits volume/file IDs (st_dev/st_ino).
                # A single no-follow stat preserves the shared identity contract.
                info=(os.stat(entry.path,follow_symlinks=False) if os.name=='nt'
                      else entry.stat(follow_symlinks=False))
                leaves.append((target,info))
                if not _alias(info) and stat.S_ISREG(info.st_mode):found.append((target,info))
        if fingerprint(directory.lstat())!=fingerprint(before):
            raise WorkbenchError('input_changed',409)
        updates.put((files,directory,found,skipped))
        return directories,leaves,1

    pending=deque([Path(path)])
    leaves=[]
    directories=files=0
    workers=max(1,int(workers or 1))
    with ThreadPoolExecutor(max_workers=workers,thread_name_prefix='input-scan') as pool:
        active={}
        try:
            while pending or active:
                check_cancel()
                while pending and len(active)<workers:
                    current=pending.popleft()
                    active[pool.submit(visit,current)]=current
                completed,_=wait(active,timeout=.5,return_when=FIRST_COMPLETED)
                for future in completed:
                    current=active.pop(future)
                    children,observed,dirs=future.result()
                    pending.extend(children)
                    leaves.extend(observed)
                    directories+=dirs
                current=next(iter(active.values()),path)
                while True:
                    try:count,current,found,skipped=updates.get_nowait()
                    except Empty:break
                    files+=count
                    if diagnostics is not None:
                        for key,count in skipped.items():diagnostics[key]=diagnostics.get(key,0)+count
                    if on_files and found:on_files(found)
                report(directories,files,str(current))
        finally:
            for future in active:future.cancel()
    return sorted(leaves,key=lambda item:item[0].parts)
