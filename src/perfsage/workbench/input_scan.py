"""Workbench policies for the shared master directory IO implementation."""
import os
import stat
from ..directory_scan import scan_input as _scan_input, DirectoryScanError, _alias
from ..source_identity import fingerprint
from .contracts import WorkbenchError


# Raw capture siblings without Trace or supported auxiliary inputs. Keep this
# policy local to shared intake; explicit files and legacy scans stay usable.
SHARED_IGNORED_DIRECTORIES=frozenset({
    'eventlog','static','details','log','tmp','components','failjs','pid_info','report',
    'hilogs','record','result','jankbd',
})


def _shared_directory_identity(info):
    # Sibling writes can change directory size and timestamps during discovery.
    return info.st_dev, info.st_ino, stat.S_ISDIR(info.st_mode) and not _alias(info)


def scan_input(path,workers,cancelled,report,*,filter_trace_entries=False,
               shared_trace_directory=False,on_files=None,diagnostics=None,trace_names=None):
    from ..vnext.input_formats import IGNORED, IGNORED_FILES
    from .input_inventory import input_kind,shared_directory_kind
    ignored=IGNORED|IGNORED_FILES if filter_trace_entries else ()
    selector=shared_directory_kind if shared_trace_directory else input_kind if filter_trace_entries else None
    if trace_names is not None:
        classify=selector
        from pathlib import Path
        from threading import Lock
        counter_lock=Lock()
        skipped_traces=0
        def selector(path):
            nonlocal skipped_traces
            kind=classify(path) if classify else 'trace'
            if kind=='trace' and Path(path).name not in trace_names:
                with counter_lock:skipped_traces+=1
                return None
            return kind
    try:
        return _scan_input(path,workers,cancelled,report,ignored_names=ignored,
            select_leaf=selector,on_files=on_files,diagnostics=diagnostics,
            directory_identity=_shared_directory_identity if shared_trace_directory else fingerprint,
            ignored_directories=SHARED_IGNORED_DIRECTORIES if shared_trace_directory else (),
            ignore_children_of=('hitrace',) if shared_trace_directory else ())
    except DirectoryScanError as error:
        raise WorkbenchError(error.code,409,**({'retryable':True} if error.code=='cancelled' else {})) from error
    finally:
        if trace_names is not None and diagnostics is not None:
            diagnostics['skipped_traces']=skipped_traces
